"""Die offene Verbindung zu Home Assistant (WebSocket).

Über sie kommt, was die normale Schnittstelle nicht hergibt: zu welchem Gerät und zu welcher Integration eine Entität gehört, ihre
feste Kennung und die Zweitnamen (Aliase). Außerdem meldet Home Assistant darüber Änderungen von selbst, siehe mithoeren().

Gemerkt wird hier nichts: Jede Frage geht neu an Home Assistant. Ist die Verbindung weg, wird sie bei der nächsten Frage neu
aufgebaut; solange jemand mithört, auch von selbst. Hinaus gehen ausschließlich die Befehle aus LESEBEFEHLE, deshalb kann über
diesen Weg nichts geschaltet werden, auch nicht im Trockenmodus."""
from __future__ import annotations

import json
import logging
import queue
import threading
import time
from typing import Callable

log = logging.getLogger("assistent.ha_live")

LESEBEFEHLE = ("config/area_registry/list", "config/floor_registry/list", "config/entity_registry/get_entries",
               "config/entity_registry/list", "config/device_registry/list", "config_entries/get", "manifest/list",
               "subscribe_events", "config_entries/subscribe", "unsubscribe_events", "ping")
# Alles, was eine Freigabe oder die Liste im Webinterface ändern kann
REGISTER_MELDUNGEN = (*({"type": "subscribe_events", "event_type": f"{was}_registry_updated"} for was in ("entity", "device", "area", "floor")),
                      {"type": "config_entries/subscribe"})
ANTWORT_S = 4           # so lange darf eine Antwort dauern
LEBENSZEICHEN_S = 30    # kommt so lange nichts, wird nachgefragt, ob die Verbindung noch steht


def _verbinden(adresse: str, ssl_pruefen: bool):
    import ssl

    from websockets.sync.client import connect      # erst hier: braucht nur, wer Home Assistant hat

    mehr = {}
    if adresse.startswith("wss"):
        mehr["ssl"] = ssl.create_default_context() if ssl_pruefen else ssl._create_unverified_context()
    return connect(adresse, open_timeout=3, close_timeout=1, max_size=2 ** 24, **mehr)


class HaLive:
    def __init__(self, url: str, token: str, ssl_pruefen: bool = True, verbinden=_verbinden, warten: Callable[[float], None] = time.sleep):
        self.adresse = "ws" + url.rstrip("/").removeprefix("http") + "/api/websocket"
        self._token, self._ssl, self._verbinden, self._warten = token, ssl_pruefen, verbinden, warten
        self._lock = threading.RLock()      # Verbindungsaufbau und Senden
        self._ws = None
        self._nr = 0
        self._offen: dict[int, queue.SimpleQueue] = {}      # Frage → wartet auf die Antwort
        self._hoerer: list[_Hoerer] = []
        self._abos: dict[int, _Hoerer] = {}
        self._sucht = False         # ein Faden versucht gerade, die Verbindung für die Mithörer wiederherzustellen

    @property
    def verbunden(self) -> bool:
        return self._ws is not None

    # ------------------------------------------------ Fragen

    def frage(self, befehl: str, **mehr):
        return self.fragen({"type": befehl, **mehr})[0]

    def fragen(self, *befehle: dict) -> list:
        """Alle Fragen auf einmal stellen, Antworten in derselben Reihenfolge. Wirft eine Ausnahme, wenn eine ausbleibt oder
        abgelehnt wird. War die Verbindung inzwischen tot, wird genau einmal neu verbunden."""
        for b in befehle:
            if b["type"] not in LESEBEFEHLE:
                raise PermissionError(f"{b['type']} ist kein Lesebefehl")
        for versuch in (1, 2):
            ws = self._verbindung()
            try:
                return self._fragen(ws, befehle)
            except (OSError, TimeoutError, EOFError) as e:
                self._trennen(ws, e)
                if versuch == 2:
                    raise ConnectionError(f"Home Assistant antwortet nicht: {e or type(e).__name__}") from e
        raise AssertionError

    def _fragen(self, ws, befehle) -> list:
        wartende = []
        try:
            with self._lock:
                for b in befehle:
                    post: queue.SimpleQueue = queue.SimpleQueue()
                    nr = self._naechste()
                    self._offen[nr] = post
                    wartende.append((nr, post))
                    self._senden(ws, {"id": nr, **b})
            ende = time.monotonic() + ANTWORT_S
            antworten = []
            for _, post in wartende:
                try:
                    a = post.get(timeout=max(0.01, ende - time.monotonic()))
                except queue.Empty:
                    raise TimeoutError(f"keine Antwort in {ANTWORT_S} s") from None
                if a is None:
                    raise ConnectionError("Verbindung abgerissen")
                if not a.get("success"):
                    raise RuntimeError(f"Home Assistant lehnt ab: {(a.get('error') or {}).get('message', 'ohne Grund')}")
                antworten.append(a.get("result"))
            return antworten
        finally:
            for nr, _ in wartende:
                self._offen.pop(nr, None)

    def registrierung(self, entity_ids: list[str]) -> dict:
        """→ {"eintraege": {entity_id: {"kennung", "geraet", "integration"}}, "geraete": {entity_id: [Alias, …]},
        "bereiche": {Name: [Alias, …]}, "etagen": {…}}. Aliase nur, wo es welche gibt."""
        bereiche, etagen, eintraege = self.fragen(
            {"type": "config/area_registry/list"}, {"type": "config/floor_registry/list"},
            {"type": "config/entity_registry/get_entries", "entity_ids": entity_ids})
        eintraege = {e: g for e, g in (eintraege or {}).items() if g}
        return {"eintraege": {e: eintrag(g) for e, g in eintraege.items()},
                "geraete": {e: _texte(g) for e, g in eintraege.items() if _texte(g)},
                "bereiche": {b["name"]: _texte(b) for b in bereiche or [] if _texte(b)},
                "etagen": {f["name"]: _texte(f) for f in etagen or [] if _texte(f)}}

    # ------------------------------------------------ Mithören

    def mithoeren(self, befehle, melden: Callable[[dict], None]) -> Callable[[], None]:
        """Meldungen von Home Assistant abonnieren. melden bekommt {"art": "meldung", "daten": …}, dazu {"art": "verbunden"} und
        {"art": "getrennt"}. Die Verbindung wird gehalten, bis die zurückgegebene Funktion aufgerufen wird."""
        h = _Hoerer(tuple(befehle), melden)
        with self._lock:
            self._hoerer.append(h)
            steht = self._ws is not None
            if steht:
                self._abonnieren(self._ws, h)
        if not steht:
            self._wiederherstellen()

        def aufhoeren():
            with self._lock:
                if h in self._hoerer:
                    self._hoerer.remove(h)
                weg = [nr for nr, x in self._abos.items() if x is h]
                for nr in weg:
                    del self._abos[nr]
                    if self._ws is not None:
                        try:
                            self._senden(self._ws, {"id": self._naechste(), "type": "unsubscribe_events", "subscription": nr})
                        except Exception:  # noqa: BLE001 – dann ist die Verbindung ohnehin weg
                            break
        return aufhoeren

    def _abonnieren(self, ws, h: "_Hoerer") -> None:
        try:
            for b in h.befehle:
                nr = self._naechste()
                self._abos[nr] = h
                self._senden(ws, {"id": nr, **b})
        except Exception as e:  # noqa: BLE001 – der Lesefaden merkt es auch und stellt wieder her
            log.info("Mithören nicht möglich: %s", e)
            return
        h.sagen({"art": "verbunden"})

    # ------------------------------------------------ Verbindung

    def _naechste(self) -> int:
        self._nr += 1
        return self._nr

    def _senden(self, ws, d: dict) -> None:
        if d["type"] not in LESEBEFEHLE:
            raise PermissionError(f"{d['type']} ist kein Lesebefehl")
        try:
            ws.send(json.dumps(d))
        except OSError:
            raise
        except Exception as e:  # noqa: BLE001 – websockets meldet eine geschlossene Verbindung mit eigenen Ausnahmen
            raise ConnectionError(str(e)) from e

    def _verbindung(self):
        with self._lock:
            if self._ws is not None:
                return self._ws
            ws = self._verbinden(self.adresse, self._ssl).__enter__()
            try:
                json.loads(ws.recv(ANTWORT_S))      # auth_required
                ws.send(json.dumps({"type": "auth", "access_token": self._token}))
                if json.loads(ws.recv(ANTWORT_S)).get("type") != "auth_ok":
                    raise PermissionError("Home Assistant nimmt das Token nicht an")
            except BaseException:
                _schliessen(ws)
                raise
            self._ws, self._abos = ws, {}
            for h in self._hoerer:
                self._abonnieren(ws, h)
            threading.Thread(target=self._lesen, args=(ws,), daemon=True, name="ha-live").start()
            return ws

    def _lesen(self, ws) -> None:
        gefragt = False
        try:
            while True:
                try:
                    m = json.loads(ws.recv(ANTWORT_S if gefragt else LEBENSZEICHEN_S))
                except TimeoutError:
                    if gefragt:
                        raise
                    gefragt = True
                    with self._lock:
                        self._senden(ws, {"id": self._naechste(), "type": "ping"})
                    continue
                gefragt = False
                nr = m.get("id")
                if m.get("type") == "event":
                    h = self._abos.get(nr)
                    if h:
                        h.sagen({"art": "meldung", "daten": m.get("event")})
                elif nr in self._offen:
                    self._offen[nr].put(m)
                elif nr in self._abos and m.get("success") is False:
                    log.warning("Home Assistant meldet Änderungen nicht: %s", (m.get("error") or {}).get("message"))
        except Exception as e:  # noqa: BLE001 – abgerissen, HA startet neu, kein Lebenszeichen
            self._trennen(ws, e)

    def _trennen(self, ws, grund) -> None:
        with self._lock:
            if self._ws is not ws:      # hat schon jemand anders gemerkt
                return
            self._ws, self._abos = None, {}
            wartende, hoerer = list(self._offen.values()), list(self._hoerer)
        log.info("Verbindung zu Home Assistant getrennt: %s", grund or type(grund).__name__)
        for post in wartende:
            post.put(None)
        _schliessen(ws)
        for h in hoerer:
            h.sagen({"art": "getrennt"})
        if hoerer:
            self._wiederherstellen()

    def _wiederherstellen(self) -> None:
        """Im Hintergrund neu verbinden, solange jemand mithört."""
        with self._lock:
            if self._sucht:
                return
            self._sucht = True

        def versuchen():
            pause = 1.0
            while True:
                with self._lock:
                    if not self._hoerer or self._ws is not None:
                        self._sucht = False
                        return
                try:
                    self._verbindung()
                except Exception as e:  # noqa: BLE001
                    log.info("Home Assistant noch nicht erreichbar: %s", e)
                    self._warten(pause)
                    pause = min(pause * 2, 30)
        threading.Thread(target=versuchen, daemon=True, name="ha-live-verbinden").start()

    def schliessen(self) -> None:
        with self._lock:
            self._hoerer = []
            ws = self._ws
        if ws is not None:
            self._trennen(ws, "beendet")


class _Hoerer:
    def __init__(self, befehle: tuple, melden: Callable[[dict], None]):
        self.befehle, self._melden = befehle, melden

    def sagen(self, d: dict) -> None:
        try:
            self._melden(d)
        except Exception:  # noqa: BLE001 – ein Mithörer darf die Verbindung nicht mitreißen
            log.exception("Meldung nicht verarbeitet")


def _schliessen(ws) -> None:
    try:
        ws.close()
    except Exception:  # noqa: BLE001
        pass


def _texte(eintrag: dict | None) -> list[str]:
    return [a.strip() for a in (eintrag or {}).get("aliases") or [] if isinstance(a, str) and a.strip()]


def eintrag(g: dict) -> dict:
    """Was die Freigaben aus der Registrierung brauchen."""
    return {"kennung": g.get("id") or "", "geraet": g.get("device_id") or "", "integration": g.get("platform") or ""}
