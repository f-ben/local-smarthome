"""Freigaben: was der Assistent in Home Assistant schalten und abfragen darf, gespeichert in daten/freigaben.json.

Alles ist gesperrt, außer Ben gibt es im Webinterface frei. Drei Stufen: erlaubt (schalten und abfragen), lesen (nur abfragen, gilt
ohne Einstellung) und verboten (weder noch). Einstellen lässt sich eine Integration, ein Gerät oder eine einzelne Entität, die
genauere Einstellung gewinnt. Gespeichert wird die feste Kennung aus Home Assistant, damit ein neuer Name nichts ändert.

Hier steckt kein Netz: Welche Entität zu welchem Gerät gehört, bringt der Aufrufer frisch aus Home Assistant mit. Geprüft wird an
drei Stellen: beim Planen (schalten.py), vor jedem Senden (Werkzeuge._ha) und beim Abfragen. Plan: docs/PLAN_SPERRLISTE.md."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path

from .hilfen import json_schreiben

log = logging.getLogger("assistent.freigaben")

STUFEN = ("erlaubt", "lesen", "verboten")
GRUND = "lesen"         # gilt für alles ohne Einstellung
EBENEN = ("integration", "geraet", "entitaet")
# Was sie schalten, ist nicht zu sehen. Die Freigabe der Integration oder des Geräts reicht deshalb nicht, nur die eigene
UNBEKANNTER_INHALT = ("template", "script")
HOECHSTENS = 5000       # Einträge

NOCH_NICHTS = "Es ist noch nichts freigegeben. Das geht im Webinterface unter Freigaben."
BESCHAEDIGT = "Die Datei mit den Freigaben ist beschädigt, deshalb schalte ich nichts. Bitte im Webinterface unter Freigaben neu einstellen."
KEIN_ZUGRIFF = "Darauf habe ich keinen Zugriff."


class NichtFreigegeben(ValueError):
    """Der Aufruf ist nicht hinausgegangen. Der Text kann so vorgelesen werden."""


class Beschaedigt(NichtFreigegeben):
    def __init__(self):
        super().__init__(BESCHAEDIGT)


class Freigaben:
    def __init__(self, datei: str | Path):
        self.datei = Path(datei)
        self._lock = threading.RLock()
        self._stempel: tuple | None = None
        self._daten: dict | None = _leer()      # None: beschädigt

    # ------------------------------------------------ Lesen

    def daten(self) -> dict[str, dict[str, dict]]:
        """{"integration": {domain: {"stufe", "name"}}, "geraet": {device_id: …}, "entitaet": {kennung: …}}. Schaut jedes Mal nach,
        ob die Datei geändert wurde: Was im Webinterface gespeichert ist, gilt sofort."""
        with self._lock:
            try:
                st = self.datei.stat()
                stempel = (st.st_mtime_ns, st.st_size, st.st_ino)
                if stempel != self._stempel:
                    self._daten = self._laden()
                    self._stempel = stempel
            except FileNotFoundError:
                self._daten, self._stempel = _leer(), None
            except OSError as e:        # nicht lesbar ist wie beschädigt: im Zweifel wird nichts geschaltet
                log.warning("%s nicht lesbar: %s", self.datei, e)
                self._daten, self._stempel = None, None
            if self._daten is None:
                raise Beschaedigt()
            return self._daten

    def stempel(self) -> tuple | None:
        """Ändert sich mit jeder Änderung der Datei. None: Es gibt keine."""
        try:
            st = self.datei.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size, st.st_ino

    def _laden(self) -> dict | None:
        try:
            daten, fehler = pruefen(json.loads(self.datei.read_text(encoding="utf-8")))
        except ValueError as e:
            fehler = [str(e)]
        if fehler:
            log.warning("%s ist beschädigt (%s) – es wird nichts geschaltet", self.datei, "; ".join(fehler[:3]))
            return None
        return daten

    def leer(self) -> bool:
        """Es wurde noch nie etwas eingestellt."""
        d = self.daten()
        return GRUND != "erlaubt" and not any(x["stufe"] == "erlaubt" for ebene in EBENEN for x in d[ebene].values())

    def verbietet(self) -> bool:
        """Steht irgendetwas auf „Verboten“? Sonst können sich Abfragen die Prüfung sparen."""
        d = self.daten()
        return any(x["stufe"] == "verboten" for ebene in EBENEN for x in d[ebene].values())

    def stufe(self, g: dict, d: dict | None = None) -> str:
        """Die Einstellung einer Entität für sich, ohne Rücksicht auf Gruppenmitglieder. g: {"entity_id", "kennung", "geraet",
        "integration"}; was fehlt, ist in Home Assistant nicht eingetragen."""
        d = d or self.daten()
        eigene = d["entitaet"].get(g.get("kennung") or g["entity_id"])
        if eigene:
            return eigene["stufe"]
        darueber = d["geraet"].get(g.get("geraet") or "") or d["integration"].get(g.get("integration") or "")
        if not darueber and g.get("integration") == "group" and g.get("mitglieder"):
            return "erlaubt"        # eine reine Gruppe hat nichts Eigenes, da zählen nur ihre Mitglieder
        s = darueber["stufe"] if darueber else GRUND
        return GRUND if s == "erlaubt" and inhalt_unbekannt(g) else s

    def uebersicht(self) -> dict:
        """Für das Webinterface. stand: ändert sich mit jeder Änderung."""
        try:
            d = self.daten()
        except Beschaedigt as e:
            return {"einstellungen": _leer(), "stand": "beschaedigt", "warnung": str(e)}
        return {"einstellungen": d, "stand": hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:12]}

    # ------------------------------------------------ Ändern

    def speichern(self, daten, stand: str = "") -> dict:
        """Alles ersetzen, aber nur, wenn seit dem Laden niemand anders gespeichert hat."""
        with self._lock:
            if stand and stand != self.uebersicht()["stand"]:
                return {"fehler": "Die Freigaben wurden inzwischen woanders geändert. Bitte neu laden.", "veraltet": True}
            neu, fehler = pruefen(daten)
            if fehler:
                return {"fehler": "\n".join(fehler[:5])}
            try:
                json_schreiben(self.datei, neu)     # in einem Zug: Der Assistent liest nie eine halbe Datei
            except OSError as e:
                log.warning("%s nicht schreibbar: %s", self.datei, e)
                return {"fehler": f"Freigaben nicht gespeichert: {e}"}
            self._stempel = None
            return {"ok": True, **self.uebersicht()}


def _leer() -> dict:
    return {ebene: {} for ebene in EBENEN}


def pruefen(roh) -> tuple[dict, list[str]]:
    """→ (bereinigte Einstellungen, Fehler). Ein einziger unklarer Eintrag macht alles ungültig: Fiele er still weg, wäre
    womöglich etwas frei, das gesperrt sein soll."""
    if not isinstance(roh, dict) or set(roh) - set(EBENEN):
        return _leer(), ["Freigaben: unbekannter Aufbau."]
    aus, fehler = _leer(), []
    for ebene in EBENEN:
        eintraege = roh.get(ebene) or {}
        if not isinstance(eintraege, dict) or len(eintraege) > HOECHSTENS:
            fehler.append(f"Freigaben: {ebene} ist keine gültige Liste.")
            continue
        for k, x in eintraege.items():
            if not k.strip() or len(k) > 255 or not isinstance(x, dict) or x.get("stufe") not in STUFEN:
                fehler.append(f"Freigaben: Eintrag {k[:60]!r} ist ungültig.")
                continue
            aus[ebene][k] = {"stufe": x["stufe"], "name": " ".join(str(x.get("name") or "").split())[:120]}
    return (aus, []) if not fehler else (_leer(), fehler)


def inhalt_unbekannt(g: dict) -> bool:
    """Vorlagen und Skripte immer, Szenen nur, wenn sie nicht verraten, was sie schalten."""
    return g.get("integration") in UNBEKANNTER_INHALT or (g["entity_id"].startswith(("scene.", "script.")) and not teile(g))


def teile(g: dict) -> list[str]:
    """Was mitgeschaltet wird: Mitglieder einer Gruppe, Lampen einer Szene."""
    return [*(g.get("mitglieder") or []), *(g.get("inhalt") or [])]


def einordnen(geraete: dict[str, dict], freigaben: Freigaben, gibt_es_nicht=frozenset()) -> None:
    """Trägt bei jedem Gerät ein: stufe (seine eigene) und darf (schalten: es selbst und alles, was es mitschaltet).
    gibt_es_nicht: Mitglieder, die Home Assistant nicht mehr kennt; die lassen sich auch nicht schalten."""
    d = freigaben.daten()
    for g in geraete.values():
        g["stufe"] = freigaben.stufe(g, d)

    def darf(e: str, gesehen: tuple = ()) -> bool:
        if e in gibt_es_nicht or e in gesehen:
            return True
        g = geraete.get(e)
        return g is not None and g["stufe"] == "erlaubt" and all(darf(m, (*gesehen, e)) for m in teile(g))
    for e, g in geraete.items():
        g["darf"] = darf(e)
