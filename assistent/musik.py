"""Musik vom NAS und Internetradio abspielen: mpv als eigener Prozess, gesteuert über seinen JSON-IPC-Socket.

mpv spielt über PipeWire auf derselben Ausgabe wie der Assistent (USB oder Bluetooth-Box). Die Abspielliste kommt
aus der Bibliothek (bibliothek.py); hier wird sie als .m3u an mpv gegeben. Sobald der Assistent zuhört oder spricht,
pausiert die Musik (oder wird leiser) und läuft danach weiter. Gestoppt wird mpv ganz beendet, damit es keinen RAM
belegt; „weiter“ startet es an derselben Stelle wieder.

Internetradio (Senderliste: radio.py) teilt sich mpv mit der Sammlung, eins ersetzt das andere. Ein Sender hat keine
Abspielliste und keine Stelle: Nach einer längeren Pause wird neu verbunden (sonst käme altes Programm), und bricht der
Strom ab, verbindet der Wachhund neu.
"""
from __future__ import annotations

import json
import logging
import os
import random
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .radio import Senderliste, finden, genau_finden, sprechschluessel

log = logging.getLogger(__name__)

AKTIONEN = ("pause", "weiter", "stopp", "naechstes", "vorheriges", "nochmal", "lauter", "leiser", "lautstaerke",
            "mischen", "info")
# Nur für App und Webinterface, nicht fürs Sprachmodell: springen = zur Sekunde wert, spulen = um wert Sekunden (± möglich)
SPUL_AKTIONEN = ("springen", "spulen")
# So beginnen die Antworten von steuern(), wenn es geklappt hat und ein Bestätigungston reicht
ERLEDIGT = ("Musik pausiert.", "Musik gestoppt.", "Musik läuft weiter.", "Weiter mit ", "Nächster Titel: ",
            "Noch einmal", "Musik auf ", "Die nächsten Titel sind gemischt.",
            "Radio: ", "Radio pausiert.", "Radio gestoppt.", "Radio läuft weiter.", "Radio auf ")
# Ergebnisse eines Radiowunsches: Das spricht das Programm selbst (gehirn._radio_antwort)
RADIO_SAETZE = ("Radio: ", "Den Sender ", "Welchen Sender meinst du", "Es ist noch kein Radiosender",
                "Radio spiele ich nur hier")
LEERLAUF_BEENDEN_S = 300      # mpv beenden, wenn so lange nichts mehr zu spielen ist
AUSGABE_PRUEFEN_S = 2.0       # so lange nach dem Start prüfen, ob mpv eine Audioausgabe geöffnet hat
RADIO_WARTEN_S = 8.0          # so lange darf ein Sender brauchen, bis er sich meldet
RADIO_LIVE_S = 10.0           # nach einer längeren Pause neu verbinden, damit wieder das laufende Programm kommt
RADIO_VERSUCHE = 8            # Abbruch: so oft neu verbinden (nach 5, 10, 20, 40, dann je 60 s), dann aufgeben
WACHHUND_S = 5.0
SPRUNG_S = 1.0                # so lange nach dem Spulen gilt das Ziel als Stelle: mpv meldet anfangs noch die alte


def mpv_lautstaerke(prozent: float) -> float:
    """Unsere Prozent → mpv-Lautstärke, mit derselben Kurve wie die Stimme (audio.Lautsprecher: Pegel = p^1,6).

    mpv rechnet kubisch (Pegel = v^3): 40 % hieß dort nur 6 % Pegel (−24 dB), die Musik lief damit fast 20 dB
    leiser als die Stimme und war über die Box kaum zu hören.
    """
    p = max(0.0, min(100.0, float(prozent))) / 100.0
    return round(100.0 * p ** (1.6 / 3.0), 1)


class MpvFehler(Exception):
    pass


def _unix_verbinden(pfad: str, timeout: float):
    s = socket.socket(getattr(socket, "AF_UNIX"))
    s.settimeout(timeout)
    s.connect(pfad)
    return s


class Mpv:
    """Ein mpv-Prozess mit IPC-Socket. Für Tests lassen sich Start (oeffnen) und Socket (verbinden) ersetzen; die Windows-App
    (windows/pc_app/abspieler.py) ersetzt außerdem Programm und Tonausgabe."""

    programm = "mpv"
    tonausgabe = "pipewire,pulse,alsa"

    def __init__(self, sock_pfad: str | Path, optionen: list[str] | None = None,
                 oeffnen: Callable = subprocess.Popen, verbinden: Callable = _unix_verbinden,
                 schlafen: Callable[[float], None] = time.sleep, log_pfad: str | Path | None = None):
        self.sock_pfad = str(sock_pfad)
        self.log_pfad = str(log_pfad) if log_pfad else None
        self.optionen = list(optionen or [])
        self._oeffnen = oeffnen
        self._verbinden = verbinden
        self._schlafen = schlafen
        self._proz = None
        self._sock = None
        self._puffer = b""
        self._id = 0
        self._lock = threading.Lock()

    def laeuft(self) -> bool:
        return self._proz is not None and self._proz.poll() is None and self._sock is not None

    def starten(self, lautstaerke: float):
        """lautstaerke: schon als mpv-Wert (mpv_lautstaerke)."""
        if self.laeuft():
            return
        self.beenden()
        for alt in (self.sock_pfad, self.log_pfad):
            try:
                if alt:
                    os.unlink(alt)      # Log je Start neu: es zeigt immer den laufenden mpv
            except OSError:
                pass
        befehl = [self.programm, "--idle=yes", "--no-video", "--no-terminal", "--no-config",
                  f"--input-ipc-server={self.sock_pfad}", f"--volume={float(lautstaerke):g}", "--volume-max=100",
                  f"--ao={self.tonausgabe}", "--gapless-audio=weak",
                  # wenig RAM: nur ein paar MB vorauslesen (Standard wären bis zu 150 MB)
                  "--cache=no", "--demuxer-max-bytes=4MiB", "--demuxer-max-back-bytes=1MiB",
                  # nur fürs Radio von Belang: tote Sender schnell merken, kurze Abbrüche selbst überbrücken
                  "--network-timeout=10", "--stream-lavf-o=reconnect_streamed=1,reconnect_delay_max=5",
                  *([f"--log-file={self.log_pfad}"] if self.log_pfad else []), *self.optionen]
        try:
            self._proz = self._oeffnen(befehl, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise MpvFehler("mpv ist nicht installiert (auf dem Pi: bash musik_einrichten.sh)") from None
        letzter = None
        for _ in range(50):                      # bis zu 5 s auf den Socket warten
            if self._proz.poll() is not None:
                break
            try:
                self._sock = self._verbinden(self.sock_pfad, 3.0)
                self._puffer = b""
                log.info("mpv gestartet (PID %s)", getattr(self._proz, "pid", "?"))
                return
            except OSError as e:
                letzter = e
                self._schlafen(0.1)
        self.beenden()
        raise MpvFehler(f"mpv startet nicht ({letzter or 'Prozess beendet'})")

    def befehl(self, *argumente) -> Any:
        """Schickt einen Befehl und wartet auf die Antwort; Ereignisse dazwischen werden übergangen."""
        with self._lock:
            if self._sock is None:
                raise MpvFehler("mpv läuft nicht")
            self._id += 1
            nummer = self._id
            try:
                self._sock.sendall(json.dumps({"command": list(argumente), "request_id": nummer}).encode() + b"\n")
                while True:
                    while b"\n" not in self._puffer:
                        stueck = self._sock.recv(65536)
                        if not stueck:
                            raise MpvFehler("Verbindung zu mpv getrennt")
                        self._puffer += stueck
                    zeile, self._puffer = self._puffer.split(b"\n", 1)
                    try:
                        antwort = json.loads(zeile)
                    except ValueError:
                        continue
                    if antwort.get("request_id") != nummer:
                        continue          # Ereignis oder alte Antwort
                    if antwort.get("error") != "success":
                        raise MpvFehler(f"{argumente[0]}: {antwort.get('error')}")
                    return antwort.get("data")
            except OSError as e:
                self._sock_schliessen()
                raise MpvFehler(f"mpv antwortet nicht ({e})") from None

    def lesen(self, name: str, standard=None):
        try:
            return self.befehl("get_property", name)
        except MpvFehler:
            return standard

    def setzen(self, name: str, wert):
        return self.befehl("set_property", name, wert)

    def _sock_schliessen(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def beenden(self):
        if self._sock is not None and self._proz is not None and self._proz.poll() is None:
            try:
                self.befehl("quit")
            except MpvFehler:
                pass
        self._sock_schliessen()
        if self._proz is not None:
            try:
                self._proz.wait(timeout=3)
            except Exception:  # noqa: BLE001
                self._proz.kill()
        self._proz = None


def wunsch(suche, art) -> tuple[str, str]:
    """(suche, art), wie das Modell sie schickt, bereinigt für Musik.abspielen."""
    suche, art = str(suche or "").strip(), str(art or "auto").strip().lower()
    # „starte Musik“ kam als suche="auto", art="auto" an – und fand den Ordner „Auto“ statt Zufallsmusik
    if art in ("auto", "alles") and suche.lower() in ("auto", "alles", "zufall", "irgendwas", "egal"):
        return "", "alles"
    return suche, art


def _titel_text(e: dict | None) -> str:
    if not e:
        return ""
    titel = e.get("titel") or Path(e.get("pfad", "")).stem
    return f"{titel} von {e['kuenstler']}" if e.get("kuenstler") else titel


class Musik:
    def __init__(self, cfg: dict, bibliothek=None, mpv: Mpv | None = None, zufall: random.Random | None = None,
                 zeit: Callable[[], float] = time.monotonic, beobachten: bool = True,
                 schlafen: Callable[[float], None] = time.sleep, sender: Senderliste | None = None):
        self.cfg = cfg
        self.m = cfg.get("musik") or {}
        daten = Path(cfg.get("daten_ordner", "daten"))
        self.ordner = Path(self.m.get("ordner") or "/mnt/local_smarthome_musik")
        if bibliothek is None:
            from .bibliothek import Bibliothek

            bibliothek = Bibliothek(self.ordner, daten / "musik.db")
        self.bibliothek = bibliothek
        self._log_pfad = daten / "mpv.log"
        optionen = ["--audio-channels=mono"] if self.m.get("mono") else []
        self.mpv = mpv or Mpv(daten / "mpv.sock", optionen + [str(o) for o in self.m.get("mpv_optionen") or []],
                              log_pfad=self._log_pfad)
        self._pruefen_nach = AUSGABE_PRUEFEN_S if beobachten else None
        self._zufall = zufall or random.Random()
        self._zeit = zeit
        self._schlafen = schlafen
        self.senderliste = sender or Senderliste(daten / "radio.json")
        self._datei = daten / "musik.json"
        self._liste_datei = daten / "warteschlange.m3u"
        self._lock = threading.RLock()
        self.liste: list[dict] = []
        self.name = ""
        self._pos = 0                      # gemerkte Stelle nach „stopp“
        self._sprung: tuple[str, float, float] | None = None     # gerade gespult: Titel, Ziel in Sekunden, wann
        self._gespraech = False            # Assistent hört zu oder spricht
        self._vom_assistenten = False      # danach weiterspielen
        self._geduckt = False
        self._leer_seit: float | None = None
        self._radio: dict | None = None    # der Sender, der läuft oder zuletzt lief; None = Sammlung
        self._radio_start = 0              # zählt Radiostarts: ein neuer Start bricht das Warten auf den alten ab
        self._radio_verbindet = False      # radio_abspielen wartet gerade noch auf den Sender
        self._pause_seit: float | None = None
        self._versuche = 0                 # Neuverbindungen seit dem Abbruch
        self._naechster_versuch = 0.0
        self._start_um = 0.0               # wann die Musik gestartet wurde (time.monotonic), fürs Log
        self._titel_gemeldet = ""          # welcher Titel zuletzt im Log stand
        gespeichert = self._laden()
        self._letzter_sender = str(gespeichert.get("sender") or "")     # Kennung; für „mach das Radio an“
        self.hoechstens = max(1, min(100, int(self.m.get("max_prozent", 100))))       # ohne Eintrag (Windows-App) keine Grenze
        self.lautstaerke = min(self.hoechstens, int(gespeichert.get("lautstaerke", self.m.get("lautstaerke", 40))))
        if beobachten:
            threading.Thread(target=self._wachhund, name="musik-wachhund", daemon=True).start()

    # ------------------------------------------------------------ Zustand

    def _laden(self) -> dict:
        try:
            return json.loads(self._datei.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _speichern(self):
        try:
            self._datei.parent.mkdir(parents=True, exist_ok=True)
            self._datei.write_text(json.dumps({"lautstaerke": self.lautstaerke, "sender": self._letzter_sender}),
                                   encoding="utf-8")
        except OSError as e:
            log.warning("musik.json nicht schreibbar: %s", e)

    def eingerichtet(self) -> bool:
        """Werkzeuge nur anbieten, wenn es überhaupt Musik gibt: eine Sammlung oder einen Radiosender."""
        return bool(self.m.get("aktiv", True)) and (self.hat_sammlung() or bool(self.senderliste.liste()))

    def hat_sammlung(self) -> bool:
        return bool(self.m.get("freigabe")) or self.bibliothek.anzahl() > 0

    def _position(self) -> int | None:
        pos = self.mpv.lesen("playlist-pos") if self.mpv.laeuft() else None
        return pos if isinstance(pos, int) and pos >= 0 else None

    def _stelle(self, e: dict) -> float | None:
        """Sekunden im laufenden Titel e. Kurz nach dem Spulen das Ziel, sonst spränge die Anzeige zurück und
        schnelles mehrfaches Antippen von „15 Sekunden vor“ zählte nur einmal."""
        if self._sprung is not None:
            pfad, ziel, wann = self._sprung
            if pfad == e["pfad"] and self._zeit() - wann < SPRUNG_S:
                return ziel
            self._sprung = None
        zeit = self.mpv.lesen("time-pos")
        return float(zeit) if isinstance(zeit, (int, float)) else None

    def _radio_an(self) -> bool:
        """Ein Sender ist eingeschaltet – auch pausiert oder während neu verbunden wird."""
        return self._radio is not None and self.mpv.laeuft()

    def _radio_eintrag(self) -> dict:
        return {"pfad": "", "kuenstler": "", "album": "", "titel": self._radio["name"], "nummer": 0, "dauer": 0.0}

    def _radio_titel(self) -> str:
        """Was der Sender gerade spielt („Toto - Africa“), falls er es mitschickt."""
        daten = self.mpv.lesen("metadata") if self._radio_an() else None
        if not isinstance(daten, dict):
            return ""
        werte = {str(k).lower(): " ".join(str(v).split()) for k, v in daten.items()}
        text = werte.get("icy-title") or " - ".join(w for w in (werte.get("artist"), werte.get("title")) if w)
        return "" if text == self._radio["name"] else text.strip(" -")[:200]

    def aktueller(self) -> dict | None:
        if self._radio is not None:
            return self._radio_eintrag() if self._radio_an() else None
        pos = self._position()
        return self.liste[pos] if pos is not None and pos < len(self.liste) else None

    def spielt(self) -> bool:
        """Läuft gerade Musik hörbar (nicht pausiert, nicht am Ende)?"""
        if self._radio is not None:
            return self._radio_an() and not self.mpv.lesen("pause", True)
        if not self.mpv.laeuft() or self._position() is None:
            return False
        return not self.mpv.lesen("pause", True) and not self.mpv.lesen("idle-active", True)

    def status(self) -> dict:
        with self._lock:
            if self._radio is not None:
                return self._radio_status()
            pos = self._position()
            e = self.liste[pos] if pos is not None and pos < len(self.liste) else None
            zustand = "aus"
            if e is not None:
                zustand = "pause" if self.mpv.lesen("pause", False) or self._vom_assistenten else "spielt"
            elif self.liste and self._pos < len(self.liste):
                zustand = "gestoppt"
            zeit = self._stelle(e) if e is not None else None
            dauer = self.mpv.lesen("duration") if e is not None else None
            return {
                "art": "sammlung", "sammlung": self.hat_sammlung(), "sender": None, "laeuft": "",
                "zustand": zustand, "name": self.name, "position": pos if pos is not None else self._pos,
                "anzahl": len(self.liste), "lautstaerke": self.lautstaerke, "lautstaerke_max": self.hoechstens,
                "titel": e or (self.liste[self._pos] if zustand == "gestoppt" else None),
                "zeit_s": round(zeit, 1) if zeit is not None else None,
                "dauer_s": round(float(dauer), 1) if isinstance(dauer, (int, float)) else None,
                "bibliothek": self.bibliothek.info(),
            }

    def _radio_status(self) -> dict:
        """Wie bei der Sammlung, damit auch ältere Apps den Sender anzeigen; ohne Zeit und Dauer, es ist live."""
        an = self._radio_an()
        pause = an and (self.mpv.lesen("pause", False) or self._vom_assistenten)
        return {
            "art": "radio", "sammlung": self.hat_sammlung(),
            "sender": {"id": self._radio["id"], "name": self._radio["name"]}, "laeuft": self._radio_titel(),
            "zustand": "pause" if pause else "spielt" if an else "gestoppt", "name": self._radio["name"],
            "position": 0, "anzahl": 1, "lautstaerke": self.lautstaerke, "lautstaerke_max": self.hoechstens,
            "titel": self._radio_eintrag(),
            "zeit_s": None, "dauer_s": None, "bibliothek": self.bibliothek.info(),
        }

    def kontext(self) -> str:
        """Für den Systemprompt: läuft Musik? (Dann gelten „lauter“/„leiser“ der Musik.)"""
        try:
            with self._lock:
                e = self.aktueller()
                if e is None:
                    return ""
                pause = self.mpv.lesen("pause", False) and not self._vom_assistenten
                if self._radio is not None:
                    return (f"Radio {'pausiert' if pause else 'läuft'}: {self._radio['name']}, "
                            f"Musiklautstärke {self.lautstaerke} Prozent.")
                return (f"Musik {'pausiert' if pause else 'läuft'}: {_titel_text(e)}, "
                        f"Musiklautstärke {self.lautstaerke} Prozent.")
        except Exception:  # noqa: BLE001
            return ""

    # ------------------------------------------------------------ Log

    def _log_was(self) -> str:
        """„Radio FFH“ bzw. „Africa von Toto (3 von 12)“."""
        if self._radio is not None:
            return f"Radio {self._radio['name']}"
        pos = self._position()
        if pos is None or pos >= len(self.liste):
            return self.name or "Sammlung"
        return f"{_titel_text(self.liste[pos])} ({pos + 1} von {len(self.liste)})"

    def _log_dauer(self) -> str:
        minuten = (time.monotonic() - self._start_um) / 60 if self._start_um else 0
        return f"{minuten:.0f} min" if minuten >= 1 else f"{minuten * 60:.0f} s"

    def titel_melden(self):
        """Wachhund: neuer Titel aus der Sammlung → eine Zeile im Log."""
        with self._lock:
            if self._radio is not None or not self.spielt():
                return
            was = self._log_was()
            if was != self._titel_gemeldet:
                self._titel_gemeldet = was
                log.info("Musik: jetzt %s", was)

    # ------------------------------------------------------------ Abspielen

    def _starten(self, liste: list[dict], start: int = 0):
        """Abspielliste an mpv geben. Im Gespräch bleibt sie pausiert, bis der Assistent fertig ist."""
        self.mpv.starten(mpv_lautstaerke(self._ziel_lautstaerke()))
        self._liste_datei.parent.mkdir(parents=True, exist_ok=True)
        zeilen = [str(self.ordner / e["pfad"]) for e in liste]
        self._liste_datei.write_text("\n".join(zeilen) + "\n", encoding="utf-8")
        self.mpv.setzen("pause", self._gespraech)
        self._puffern(False)
        self._radio = None
        self._radio_start += 1
        self._pause_seit = None
        self.mpv.befehl("loadlist", str(self._liste_datei), "replace")
        if start:
            self.mpv.setzen("playlist-pos", int(start))
        self.liste = liste
        self._pos = start
        self._start_um = time.monotonic()
        self._leer_seit = None
        self._vom_assistenten = self._gespraech
        self._ausgabe_spaeter_pruefen()

    def _puffern(self, an: bool):
        """Das Radio braucht einen Puffer gegen Aussetzer; die Sammlung läuft ohne (weniger RAM)."""
        try:
            self.mpv.setzen("cache", "yes" if an else "no")
        except MpvFehler as e:
            log.warning("Musik: Puffer nicht umstellbar (%s)", e)

    def _ausgabe_spaeter_pruefen(self):
        if self._pruefen_nach is not None:
            t = threading.Timer(self._pruefen_nach, self.ausgabe_pruefen)
            t.daemon = True
            t.start()

    def ausgabe_pruefen(self) -> bool:
        """Kurz nach dem Start: Hat mpv eine Audioausgabe geöffnet? Ins Log, damit „spielt, aber kein Ton“ auffällt."""
        try:
            with self._lock:
                if not self.mpv.laeuft() or self.mpv.lesen("pause", False):
                    return True            # pausiert (Gespräch) oder schon wieder aus: nichts zu prüfen
                ao = self.mpv.lesen("current-ao")
                werte = {n: self.mpv.lesen(n) for n in ("volume", "mute", "time-pos", "path")}
        except Exception as e:  # noqa: BLE001
            log.warning("Musik: mpv antwortet nicht (%s)", e)
            return False
        if not ao:
            log.warning("Musik: mpv hat keine Audioausgabe geöffnet (Datei %s) – Einzelheiten in %s",
                        werte["path"], self._log_pfad)
            return False
        log.info("Musik spielt über %s: mpv-Lautstärke %s (%d %%), stumm %s, Position %s s, %s", ao, werte["volume"],
                 self._ziel_lautstaerke(), werte["mute"], werte["time-pos"], werte["path"])
        return True

    def _ziel_lautstaerke(self) -> int:
        if self._geduckt:
            return int(self.lautstaerke * int(self.m.get("leiser_prozent", 30)) / 100)
        return self.lautstaerke

    def _lautstaerke_anwenden(self):
        self.mpv.setzen("volume", mpv_lautstaerke(self._ziel_lautstaerke()))

    def abspielen(self, suche: str = "", art: str = "auto", mischen: bool = False) -> str:
        """Ein gesprochener Wunsch: Musik aus der Sammlung oder ein Radiosender (art „radio“)."""
        sender = self.senderliste.liste()
        gemeint = genau_finden(suche, sender)
        # Kleine Modelle lassen die Art gern weg: Steht der Name in der Senderliste, ist der Sender gemeint. Bei
        # „Album …“ und „Künstler …“ zuerst die Sammlung. Ohne Sammlung bleibt nur das Radio.
        if art == "radio" or (sender and not self.hat_sammlung()) or (gemeint and art not in ("album", "kuenstler")) \
                or (suche and art != "alles" and sprechschluessel(suche) in ("radio", "internetradio")):
            return self.radio_wunsch(suche)
        if not self.ordner.is_dir() and not self.bibliothek.anzahl():
            return "Die Musiksammlung ist nicht erreichbar. Ist das NAS an?"
        if not self.bibliothek.anzahl():
            if self.bibliothek.status.get("laeuft"):
                return "Ich lese die Musiksammlung gerade noch ein. Versuch es gleich nochmal."
            self.bibliothek.im_hintergrund_einlesen()
            return "Ich kenne die Musiksammlung noch nicht und lese sie jetzt ein. Versuch es gleich nochmal."
        ergebnis = self.bibliothek.suchen(suche, art, int(self.m.get("max_titel", 500)), bool(mischen), self._zufall)
        if not ergebnis["titel"]:
            if gemeint:
                return self._radio_starten(gemeint)[1]
            return f"Zu '{suche}' habe ich in der Musiksammlung nichts gefunden."
        with self._lock:
            try:
                self._starten(ergebnis["titel"])
            except Exception as e:  # noqa: BLE001
                log.warning("Abspielen fehlgeschlagen: %s", e)
                return f"Abspielen geht gerade nicht: {e}"
            self.name = ergebnis["name"]
        n = len(ergebnis["titel"])
        was = {"album": "das Album", "kuenstler": "Musik von", "titel": "", "liste": "die Liste",
               "alles": "Zufallsmusik aus der ganzen Sammlung", "ordner": ""}.get(ergebnis["art"], "")
        name = "" if ergebnis["art"] == "alles" else ergebnis["name"]
        log.info("Musik: %s (%s, %d Titel)", ergebnis["name"], ergebnis["art"], n)
        return f"Spiele {' '.join(t for t in (was, name) if t)} ({n} Titel)."

    def eintraege_abspielen(self, eintraege: list[dict], start: int = 0, name: str = "") -> dict:
        """Für die App: eine fertige Liste (z. B. aus durchsuchen) ab einem Titel spielen."""
        eintraege = [e for e in eintraege if isinstance(e, dict) and e.get("pfad")]
        if not eintraege:
            return {"fehler": "Keine Titel"}
        with self._lock:
            self._starten(eintraege, max(0, min(int(start), len(eintraege) - 1)))
            self.name = name or _titel_text(eintraege[0])
        return self.status()

    # ------------------------------------------------------------ Radio

    def radio_abspielen(self, kennung: str) -> tuple[bool, str]:
        """Einen Sender aus der Liste spielen → (läuft, Text). Kehrt erst zurück, wenn er sich gemeldet hat."""
        sender = self.senderliste.nach_id(kennung)
        if sender is None:
            return False, "Den Sender gibt es nicht mehr."
        return self._radio_starten(sender)

    def radio_wunsch(self, name: str = "") -> str:
        """„Spiel SWR drei“, „mach das Radio an“ (ohne Namen: der zuletzt gehörte Sender, sonst der erste)."""
        sender = self.senderliste.liste()
        if not sender:
            return "Es ist noch kein Radiosender eingetragen. Das geht im Webinterface unter Musik."
        if sprechschluessel(name, True) in ("", "auto", "alles", "zufall", "irgendwas", "egal", "musik"):
            treffer = [self.senderliste.nach_id(self._letzter_sender) or sender[0]]
        else:
            treffer = finden(name, sender)
        if not treffer:
            namen = ", ".join(s["name"] for s in sender[:8])
            return f"Den Sender {name} kenne ich nicht. Eingetragen {'ist' if len(sender) == 1 else 'sind'}: {namen}."
        if len(treffer) > 1:
            namen = [s["name"] for s in treffer[:5]]
            return f"Welchen Sender meinst du: {', '.join(namen[:-1])} oder {namen[-1]}?"
        with self._lock:
            if self._radio_an() and not self._radio_verbindet and self._radio["id"] == treffer[0]["id"] \
                    and self._radio["url"] == treffer[0]["url"] and not self.mpv.lesen("idle-active", False):
                self._abspielen_lassen()         # läuft schon: nicht unterbrechen
                return f"Radio: {treffer[0]['name']}."
        return self._radio_starten(treffer[0])[1]

    def _radio_starten(self, sender: dict) -> tuple[bool, str]:
        """Darf nicht mit gehaltenem Lock laufen: Während des Wartens müssen Gespräch und Anzeige weiter gehen."""
        with self._lock:
            self._radio_start += 1
            nummer = self._radio_start
            try:
                self.mpv.starten(mpv_lautstaerke(self._ziel_lautstaerke()))
                self._radio, self._radio_verbindet = sender, True
                self.liste, self._pos, self.name = [], 0, sender["name"]
                self._versuche, self._leer_seit = 0, None
                self._vom_assistenten = self._gespraech
                self._puffern(True)
                self._radio_laden(pause=self._gespraech)
            except Exception as e:  # noqa: BLE001
                log.warning("Radio %s: %s", sender["name"], e)
                self._radio, self._radio_verbindet, self._vom_assistenten = None, False, False
                return False, f"Abspielen geht gerade nicht: {e}"
            log.info("Radio: verbinde mit %s", sender["name"])
            self._start_um = beginn = time.monotonic()
        erreicht = self._radio_abwarten(nummer)
        with self._lock:
            if nummer != self._radio_start:
                log.info("Radio: Start von %s abgebrochen, inzwischen gestoppt oder etwas anderes gewählt", sender["name"])
                return False, "Abgebrochen."        # gestoppt oder etwas anderes gestartet
            self._radio_verbindet = False
            if erreicht:
                log.info("Radio: %s läuft (verbunden nach %.1fs)", sender["name"], time.monotonic() - beginn)
                self._letzter_sender = sender["id"]
                self._speichern()
                self._ausgabe_spaeter_pruefen()
                return True, f"Radio: {sender['name']}."
            log.warning("Radio: %s ist nicht erreichbar (%s) – Einzelheiten in %s", sender["name"], sender["url"],
                        self._log_pfad)
            self.mpv.beenden()
            self._radio, self._vom_assistenten = None, False
            return False, f"Den Sender {sender['name']} erreiche ich gerade nicht."

    def _radio_laden(self, pause: bool):
        """(Neu) verbinden. Pausiert geladen zählt die Pause ab jetzt."""
        self.mpv.setzen("pause", pause)
        self._pause_seit = self._zeit() if pause else None
        self.mpv.befehl("loadfile", self._radio["url"], "replace")

    def _radio_abwarten(self, nummer: int) -> bool:
        """Meldet sich der Sender? Pausiert (im Gespräch) lädt mpv trotzdem, deshalb zählt nicht erst der Ton."""
        leer = 0
        for _ in range(int(RADIO_WARTEN_S / 0.25)):
            with self._lock:
                if nummer != self._radio_start or not self.mpv.laeuft():
                    return False
                if self.mpv.lesen("audio-codec-name") or isinstance(self.mpv.lesen("time-pos"), (int, float)):
                    return True
                # Leerlauf = mpv hat aufgegeben; zweimal hintereinander, falls er gerade erst mit dem Laden beginnt
                leer = leer + 1 if self.mpv.lesen("idle-active", False) else 0
            if leer >= 2:
                return False
            self._schlafen(0.25)
        return False

    def _radio_wechseln(self, jetzt: str, schritt: int) -> str:
        """Nächster oder vorheriger Sender der Liste, am Ende wieder von vorn."""
        sender = self.senderliste.liste()
        ids = [s["id"] for s in sender]
        if not sender or ids == [jetzt]:
            return "Es ist nur ein Sender eingetragen."
        # Der laufende Sender kann inzwischen aus der Liste gelöscht sein: dann der erste
        return self._radio_starten(sender[(ids.index(jetzt) + schritt) % len(ids)] if jetzt in ids else sender[0])[1]

    def radio_pruefen(self):
        """Wachhund: Ist der Strom abgebrochen, neu verbinden – mit wachsendem Abstand, irgendwann nicht mehr."""
        with self._lock:
            if not self._radio_an() or self._radio_verbindet or self.mpv.lesen("pause", False):
                return
            jetzt = self._zeit()
            if not self.mpv.lesen("idle-active", False):
                if self._versuche and self.mpv.lesen("audio-codec-name"):
                    log.info("Radio: %s läuft wieder", self._radio["name"])
                    self._versuche = 0
                return
            if self._versuche and jetzt < self._naechster_versuch:
                return
            if self._versuche >= RADIO_VERSUCHE:
                log.warning("Radio: %s bleibt weg – aufgegeben", self._radio["name"])
                self.mpv.beenden()
                return
            self._versuche += 1
            self._naechster_versuch = jetzt + min(60, 5 * 2 ** (self._versuche - 1))
            log.info("Radio: %s abgebrochen, verbinde neu (Versuch %d)", self._radio["name"], self._versuche)
            self._radio_laden(pause=False)

    def steuern(self, aktion: str, wert: int | None = None) -> str:
        aktion = (aktion or "").lower().strip()
        # Ein Sender muss sich erst melden – das Warten darauf nicht unter dem Lock
        radio = self._radio
        if radio is not None:
            if aktion in ("naechstes", "vorheriges") and self._radio_an():
                return self._radio_wechseln(radio["id"], 1 if aktion == "naechstes" else -1)
            if aktion == "weiter" and not self._radio_an():
                return self._radio_starten(self.senderliste.nach_id(radio["id"]) or radio)[1]
        with self._lock:
            try:
                return self._steuern(aktion, wert)
            except Exception as e:  # noqa: BLE001
                log.warning("Musik %s fehlgeschlagen: %s", aktion, e)
                return f"Das ging gerade nicht: {e}"

    def _steuern(self, aktion: str, wert) -> str:
        radio = self._radio is not None
        was = "Radio" if radio and self._radio_an() else "Musik"
        if aktion in ("lauter", "leiser", "lautstaerke"):
            schritt = int(self.m.get("schritt", 10))
            if aktion == "lautstaerke":
                if wert is None:
                    return f"{'Das' if was == 'Radio' else 'Die'} {was} steht auf {self.lautstaerke} Prozent."
                neu = int(wert)
            else:
                neu = self.lautstaerke + (1 if aktion == "lauter" else -1) * int(wert or schritt)
            self.lautstaerke = max(0, min(self.hoechstens, neu))
            self._speichern()
            if self.mpv.laeuft():
                self._lautstaerke_anwenden()
            if neu > self.hoechstens and self.hoechstens < 100:      # beginnt nicht wie ERLEDIGT: wird gesprochen, nicht nur ein Ton
                return f"{'Das' if was == 'Radio' else 'Die'} {was} steht jetzt auf {self.lautstaerke} Prozent, lauter geht nicht."
            return f"{was} auf {self.lautstaerke} Prozent."
        if aktion == "info":
            e = self.aktueller()
            if e is None:
                return "Es läuft gerade keine Musik."
            pause = self.mpv.lesen("pause", False) and not self._vom_assistenten
            if radio:
                titel = self._radio_titel()
                return f"{'Pausiert' if pause else 'Gerade läuft'}: {self._radio['name']}{f', {titel}' if titel else ''}."
            album = f" aus dem Album {e['album']}" if e.get("album") else ""
            return f"{'Pausiert' if pause else 'Gerade läuft'}: {_titel_text(e)}{album}."

        laeuft = self._radio_an() if radio else self.mpv.laeuft() and self._position() is not None
        if aktion == "pause":
            if not laeuft:
                return "Es läuft gerade keine Musik."
            self._pausieren()
            self._vom_assistenten = False
            log.info("Musik pausiert: %s", self._log_was())
            return f"{was} pausiert."
        if aktion == "stopp":
            if laeuft:
                self._pos = self._position() or 0
                log.info("Musik gestoppt: %s, lief seit %s", self._log_was(), self._log_dauer())
            self.mpv.beenden()
            self._vom_assistenten = False
            self._radio_start += 1               # wartet noch jemand auf einen Sender: nicht mehr nötig
            self._radio_verbindet = False
            return f"{was} gestoppt."
        if aktion == "weiter":
            if not laeuft:
                if not self.liste:
                    return "Es gibt nichts zum Fortsetzen. Sag mir, was ich spielen soll."
                self._starten(self.liste, min(self._pos, len(self.liste) - 1))
                self._abspielen_lassen()
                return f"Weiter mit {_titel_text(self.liste[self._pos])}."
            self._abspielen_lassen()
            log.info("Musik läuft weiter%s: %s", " (sobald das Gespräch zu Ende ist)" if self._gespraech else "", self._log_was())
            return f"{was} läuft weiter."
        if not laeuft:
            return "Es läuft gerade keine Musik."
        if radio:
            return "Das geht beim Radio nicht." if aktion in AKTIONEN + SPUL_AKTIONEN else f"Unbekannte Aktion '{aktion}'."
        pos = self._position() or 0
        if aktion == "naechstes":
            if pos + 1 >= len(self.liste):
                return "Das war der letzte Titel."
            self.mpv.befehl("playlist-next", "force")
            self._abspielen_lassen()
            return f"Nächster Titel: {_titel_text(self.liste[pos + 1])}."
        if aktion == "vorheriges":
            if pos == 0:
                self._springen(self.liste[pos], 0)
                self._abspielen_lassen()
                return "Das ist der erste Titel, ich fange ihn von vorn an."
            self.mpv.befehl("playlist-prev", "force")
            self._abspielen_lassen()
            return f"Noch einmal: {_titel_text(self.liste[pos - 1])}."
        if aktion in SPUL_AKTIONEN:
            return self._spulen(self.liste[pos], aktion, wert)
        if aktion == "nochmal":
            self._springen(self.liste[pos], 0)
            self._abspielen_lassen()
            return f"Noch einmal von vorn: {_titel_text(self.liste[pos])}."
        if aktion == "mischen":
            rest = self.liste[pos + 1:]
            self._zufall.shuffle(rest)
            neu = self.liste[:pos + 1] + rest
            # nur die kommenden Titel neu ordnen: den laufenden nicht unterbrechen
            for _ in range(pos + 1, len(neu)):
                self.mpv.befehl("playlist-remove", pos + 1)
            for e in rest:
                self.mpv.befehl("loadfile", str(self.ordner / e["pfad"]), "append")
            self.liste = neu
            return "Die nächsten Titel sind gemischt."
        return f"Unbekannte Aktion '{aktion}'. Möglich: {', '.join(AKTIONEN)}."

    def _spulen(self, e: dict, aktion: str, wert) -> str:
        """Im laufenden Titel an eine andere Stelle; pausiert bleibt pausiert. Leere Antwort = hat geklappt (die Anzeige
        zeigt es schon). Über das Ende hinaus geht es bis zur letzten Sekunde, danach kommt von selbst der nächste Titel."""
        if wert is None:
            return "Zum Spulen fehlt die Angabe in Sekunden."
        jetzt = self._stelle(e) or 0.0
        ziel = float(wert) if aktion == "springen" else jetzt + float(wert)
        dauer = self.mpv.lesen("duration")
        if isinstance(dauer, (int, float)) and ziel > dauer - 1:
            ziel = max(dauer - 1, min(jetzt, dauer))       # „vor“ in der letzten Sekunde darf nicht zurückspringen
        self._springen(e, round(max(0.0, ziel), 1))
        return ""

    def _springen(self, e: dict, sekunde: float):
        self.mpv.befehl("seek", sekunde, "absolute")
        self._sprung = (e["pfad"], float(sekunde), self._zeit())

    def _abspielen_lassen(self):
        """Weiterspielen – im Gespräch erst, wenn der Assistent fertig ist."""
        if self._gespraech:
            self._vom_assistenten = True
            self._pausieren()
        else:
            self._fortsetzen()

    def _pausieren(self):
        self.mpv.setzen("pause", True)
        if self._pause_seit is None:
            self._pause_seit = self._zeit()

    def _fortsetzen(self):
        """Pause aus. Beim Radio nach einer längeren Pause neu verbinden, damit wieder das laufende Programm kommt."""
        lange = self._pause_seit is not None and self._zeit() - self._pause_seit > RADIO_LIVE_S
        self._pause_seit = None
        if self._radio is not None and lange:
            self._versuche = 0
            self._radio_laden(pause=False)
        else:
            self.mpv.setzen("pause", False)

    # ------------------------------------------------------------ Gespräch

    def assistent_beginnt(self):
        """Wake Word erkannt oder Ansage: Musik pausieren bzw. leiser (musik.beim_sprechen)."""
        modus = str(self.m.get("beim_sprechen", "pausieren"))
        with self._lock:
            if self._gespraech:
                return
            self._gespraech = True
            try:
                if modus == "aus" or not self.spielt():
                    return
                if modus == "leiser":
                    self._geduckt = True
                    self._lautstaerke_anwenden()
                    log.info("Musik leiser für das Gespräch: %s", self._log_was())
                else:
                    self._pausieren()
                    self._vom_assistenten = True
                    log.info("Musik pausiert für das Gespräch: %s", self._log_was())
            except Exception as e:  # noqa: BLE001
                log.warning("Musik pausieren fehlgeschlagen: %s", e)

    def stoppwort(self) -> bool:
        """„Alexa, Stopp“ (halt, Ruhe …), während Musik lief: Die Musik bleibt angehalten, statt nach dem Gespräch
        weiterzulaufen – wie bei Alexa. „Weiter“ setzt sie fort. True = es lief Musik."""
        with self._lock:
            if not self._gespraech or not (self._vom_assistenten or self._geduckt):
                return False
            try:
                if self._geduckt and self.mpv.laeuft():
                    self._pausieren()                  # „leiser“-Modus: lief noch, jetzt anhalten
            except Exception as e:  # noqa: BLE001
                log.warning("Musik anhalten fehlgeschlagen: %s", e)
            self._vom_assistenten = False
            log.info("Musik angehalten (Stoppwort): %s", self._log_was())
            return True

    def assistent_fertig(self):
        with self._lock:
            if not self._gespraech:
                return
            self._gespraech = False
            try:
                if self._geduckt:
                    self._geduckt = False
                    if self.mpv.laeuft():
                        self._lautstaerke_anwenden()
                        log.info("Musik wieder laut nach dem Gespräch: %s", self._log_was())
                if self._vom_assistenten and self.mpv.laeuft():
                    self._fortsetzen()
                    log.info("Musik läuft nach dem Gespräch: %s", self._log_was())
            except Exception as e:  # noqa: BLE001
                log.warning("Musik fortsetzen fehlgeschlagen: %s", e)
            finally:
                self._vom_assistenten = False

    # ------------------------------------------------------------ Hintergrund

    def _wachhund(self):
        """Abgebrochenes Radio neu verbinden; mpv beenden, wenn die Liste zu Ende ist; die Bibliothek neu einlesen."""
        runde = 0
        while True:
            time.sleep(WACHHUND_S)
            runde += 1
            try:
                self.radio_pruefen()
                self.titel_melden()
                if runde % 6 == 0:                # alle 30 s
                    self.pruefen()
            except Exception as e:  # noqa: BLE001
                log.debug("Musik-Wachhund: %s", e)

    def pruefen(self):
        with self._lock:
            if self._radio is None and self.mpv.laeuft() and self.mpv.lesen("idle-active", False) \
                    and not self._gespraech:
                if self._leer_seit is None:
                    self._leer_seit = self._zeit()
                elif self._zeit() - self._leer_seit > LEERLAUF_BEENDEN_S:
                    log.info("Musik zu Ende – mpv beendet")
                    self._pos = 0
                    self.mpv.beenden()
                    self._leer_seit = None
            else:
                self._leer_seit = None
        stunden = float(self.m.get("einlesen_stunden", 1) or 0)
        info = self.bibliothek.info()
        faellig = stunden > 0 and time.time() - info["eingelesen_um"] > stunden * 3600
        if self.ordner.is_dir() and not info["laeuft"] and (faellig or self.bibliothek.veraltet()):
            self.bibliothek.im_hintergrund_einlesen()

    def beenden(self):
        with self._lock:
            if self.mpv.laeuft():
                log.info("Musik aus, das Programm wird beendet: %s", self._log_was())
            self.mpv.beenden()
