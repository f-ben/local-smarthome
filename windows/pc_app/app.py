"""Fenster der Windows-App und die Brücke zwischen Oberfläche (seite.html) und Musik.

Die Oberfläche ruft die öffentlichen Methoden von Bruecke auf und holt mit ereignisse() ab, was von selbst passiert (Antworten,
Timer, Mikrofon). Musikantworten haben dieselbe Form wie /api/app/musik (docs/API.md). Den Zugangsschlüssel des Pi bekommt sie nie zu sehen.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import webbrowser
import zlib
from pathlib import Path
from types import SimpleNamespace

from assistent.hilfen import json_dict, json_schreiben
from assistent.radio import pruefen as sender_pruefen
from assistent.steuerung import musik_aendern, musik_lesen

from . import abspieler, win
from .chat import Chat, Ereignisse
from .kuerzel import Tastenkuerzel, text_aus
from .pi import Pi, PiFehler, adresse_pruefen
from .wecker import Wecker

log = logging.getLogger(__name__)

ICON = Path(__file__).parent / "app.ico"          # aus dem Android-Icon gebaut: windows/icon_bauen.py
ICON_NEU = ICON.with_name("app_neu.ico")         # dasselbe mit rotem Punkt
STANDARD = {"musikordner": r"\\192.168.1.250\public\Musik", "ausgabe": "", "pi": "http://claude.heim.local", "schluessel": "",
            "kuerzel": "Strg + Leertaste"}
NICHT_GEKOPPELT = "Dieser PC ist nicht mehr gekoppelt."
MAX_FRAGE_ZEICHEN, MAX_ANHAENGE = 1000, 8          # wie auf dem Pi (steuerung.py, anhaenge.py)


def daten_ordner() -> Path:
    eigener = os.environ.get("LOCAL_SMARTHOME_PC_DATEN")
    return Path(eigener) if eigener else Path(os.environ["LOCALAPPDATA"]) / "LocalSmarthome"


class Einstellungen:
    def __init__(self, datei: Path):
        self.datei = datei
        try:
            gelesen = json_dict(datei.read_text(encoding="utf-8")) or {}
        except OSError:
            gelesen = {}
        self.werte = {k: str(gelesen.get(k, v)) for k, v in STANDARD.items()}

    def __getitem__(self, name: str) -> str:
        return self.werte[name]

    def setzen(self, **neu: str):
        self.werte.update(neu)
        json_schreiben(self.datei, self.werte)


class Bruecke:
    """Was die Oberfläche aufrufen darf. pywebview gibt alles ohne Unterstrich nach außen – deshalb heißt der Rest _so."""

    def __init__(self, daten: Path, musik=None, pi=Pi, ausgaben=abspieler.ausgaben, kuerzel=None, autostart=win):
        self._daten = daten
        self._e = Einstellungen(daten / "einstellungen.json")
        self._musik = musik or abspieler.musik_anlegen(daten, self._e["musikordner"], self._e["ausgabe"])
        self._pi_klasse, self._ausgaben = pi, ausgaben
        # Dieselbe Steuerung wie auf dem Pi: Sie erwartet den Assistenten, braucht davon aber nur die Musik
        self._assistent = SimpleNamespace(werkzeuge=SimpleNamespace(_musik=self._musik, musik=self._musik,
                                                                   musik_moeglich=lambda: True))
        self._pi_meldung = ""
        self._ereignisse = Ereignisse()
        self._fenster = None                       # kommt in main dazu
        self._wecker = Wecker(daten / "timer.json", self._timer_abgelaufen)
        self._chat = Chat(self._pi, self._musik, self._wecker, self._chat_melden)
        self._kuerzel = kuerzel or Tastenkuerzel(lambda: self._fenster and self._fenster.umschalten())
        self._kuerzel_frei = True
        self._autostart = autostart

    def ereignisse(self) -> dict:
        """Wartet kurz, bis etwas passiert; die Oberfläche fragt danach gleich wieder."""
        return {"liste": self._ereignisse.holen()}

    # ------------------------------------------------------------ Musik

    def stand(self) -> dict:
        return musik_lesen(self._assistent, "/musik", {})[1]

    def suche(self, text: str) -> dict:
        return musik_lesen(self._assistent, "/musik/suche", {"q": [str(text)]})[1]

    def befehl(self, daten: dict) -> dict:
        return musik_aendern(self._assistent, daten if isinstance(daten, dict) else {})[1]

    # ------------------------------------------------------------ Radio (Liste vom Pi, abgespielt wird direkt)

    def sender(self) -> dict:
        """Senderliste vom Pi holen und merken; ist er aus, gilt die zuletzt geholte."""
        if self._e["schluessel"]:
            try:
                liste, fehler = sender_pruefen(self._pi().sender())
                if fehler:
                    raise PiFehler("Die Senderliste ist nicht lesbar: " + fehler[0])
                if liste != self._musik.senderliste.liste():
                    json_schreiben(self._musik.senderliste.datei, liste)
                self._pi_meldung = ""
            except PiFehler as e:
                log.info("Senderliste: %s", e)
                self._pi_meldung = self._erklaeren(e)
        return {"sender": self._musik.senderliste.liste(), "gekoppelt": bool(self._e["schluessel"]),
                "meldung": self._pi_meldung}

    @staticmethod
    def _erklaeren(e: PiFehler) -> str:
        return NICHT_GEKOPPELT if e.code == 401 else str(e)

    def _pi(self) -> Pi:
        try:
            return self._pi_klasse(self._e["pi"], win.entschluesseln(self._e["schluessel"]))
        except (OSError, ValueError):
            raise PiFehler("", 401) from None       # von einem anderen Windows-Nutzer oder PC kopiert

    def koppeln(self, adresse: str, code: str) -> dict:
        try:
            pi = self._pi_klasse(adresse_pruefen(adresse))
            schluessel = pi.koppeln("".join(str(code).split()), f"PC {platform.node()}"[:40])
        except (PiFehler, ValueError) as e:
            return {"fehler": str(e)}
        self._e.setzen(pi=pi.adresse, schluessel=win.verschluesseln(schluessel))
        log.info("Mit %s gekoppelt", pi.adresse)
        return self.einstellungen()

    # ------------------------------------------------------------ Schnellzugriffe

    def kacheln(self) -> dict:
        """Kacheln vom Pi samt Zustand der Geräte; pc_musik: Der Pi kann Musik aus dem Chat hier spielen lassen."""
        if not self._e["schluessel"]:
            return {"gekoppelt": False, "kacheln": [], "geraete": {}, "meldung": "", "pc_musik": True}
        kacheln: list = []
        try:
            pi = self._pi()
            kacheln = [{k: str(b.get(k) or "") for k in ("titel", "satz", "symbol", "entity")} for b in pi.befehle()]
            status = pi.status(sorted({k["entity"] for k in kacheln if k["entity"]}))
            assistent = status.get("assistent")
            return {"gekoppelt": True, "kacheln": kacheln, "geraete": (assistent or {}).get("geraete") or {},
                    "meldung": "" if assistent else "Der Assistent auf dem Pi läuft gerade nicht.", "pc_musik": bool(status.get("pc_musik"))}
        except PiFehler as e:
            return {"gekoppelt": True, "kacheln": kacheln, "geraete": {}, "meldung": self._erklaeren(e), "pc_musik": True}

    def schalten(self, geraet: str) -> dict:
        try:
            return self._pi().schalten(str(geraet))
        except PiFehler as e:
            return {"fehler": self._erklaeren(e)}

    # ------------------------------------------------------------ Unterhaltung

    def fragen(self, text: str, anhaenge: list | None = None, kachel: bool = False) -> dict:
        text = str(text or "").strip()[:MAX_FRAGE_ZEICHEN]
        anhaenge = anhaenge[:MAX_ANHAENGE] if isinstance(anhaenge, list) else []
        if not text and not anhaenge:
            return {"fehler": "Es fehlt eine Frage."}
        return self._chat.fragen(text, anhaenge, bool(kachel))

    def _chat_melden(self, art: str, **daten):
        self._ereignisse.melden(art, **daten)
        if art == "chat" and daten["ereignis"] in ("fertig", "fehler"):
            d = daten["daten"]
            self._am_fenster("antwort", d.get("antwort") or d.get("fehler") or "Die Antwort ist da.")
        elif art == "timer":
            self._am_fenster("timer_zeigen")         # „stop“ im Chat räumt auch das Popup weg

    def _am_fenster(self, was: str, *werte):
        """Punkt und Popups sind Beiwerk: Geht dabei etwas schief, darf die Antwort oder der Timer nicht daran hängen."""
        if self._fenster:
            try:
                getattr(self._fenster, was)(*werte)
            except Exception:  # noqa: BLE001
                log.exception("Hinweis am Bildschirmrand")

    def abbrechen(self) -> dict:
        self._chat.abbrechen()
        return {"ok": True}

    def vergessen(self) -> dict:
        self._chat.abbrechen()
        try:
            self._pi().vergessen()
        except PiFehler as e:
            return {"fehler": self._erklaeren(e)}
        return {"ok": True}

    def hoeren(self) -> dict:
        self._chat.hoeren()
        return {"ok": True}

    def oeffnen(self, adresse: str) -> dict:
        """Link aus einer Antwort im normalen Browser öffnen."""
        if not re.fullmatch(r"https?://[^\s\"<>]+", str(adresse)):
            return {"fehler": "Diese Adresse öffne ich nicht."}
        webbrowser.open(str(adresse))
        return {"ok": True}

    # ------------------------------------------------------------ Timer

    def timer(self) -> dict:
        return self._wecker.stand()

    def timer_loeschen(self, kennung: str) -> dict:
        self._wecker.loeschen(str(kennung))
        return self._wecker.stand()

    def timer_aus(self) -> dict:
        self._timer_stoppen()
        return self._wecker.stand()

    def _timer_abgelaufen(self, text: str):
        self._ereignisse.melden("timer")
        self._am_fenster("timer_zeigen")

    def _timer_text(self) -> str:
        return " ".join(self._wecker.stand()["abgelaufen"])

    def _timer_stoppen(self):
        """Klingeln aus und abgelaufene Timer löschen, aus dem Fenster oder mit einem Klick auf das Popup."""
        self._wecker.aus()
        self._ereignisse.melden("timer")
        self._am_fenster("timer_zeigen")

    # ------------------------------------------------------------ Fenster und Tastenkürzel

    def zu(self) -> dict:
        if self._fenster:
            self._fenster.verstecken()
        return {"ok": True}

    def kuerzel_aufnehmen(self, an: bool) -> dict:
        """Solange die neuen Tasten gedrückt werden, darf das alte Kürzel sie nicht wegschnappen."""
        self._kuerzel_anmelden("" if an else self._e["kuerzel"])
        return {"kuerzel": self._e["kuerzel"], "kuerzel_frei": self._kuerzel_frei}

    def kuerzel_setzen(self, zusatz: list, taste: int) -> dict:
        """Belegt oder untauglich: Dann gilt wieder das alte."""
        try:
            neu = text_aus(zusatz, int(taste))
        except (TypeError, ValueError) as e:
            return {"fehler": str(e), **self.kuerzel_aufnehmen(False)}
        if not self._kuerzel_anmelden(neu):
            return {"fehler": f"{neu} benutzt schon ein anderes Programm.", **self.kuerzel_aufnehmen(False)}
        self._e.setzen(kuerzel=neu)
        altgr = {"Strg", "Alt"} <= set(zusatz) and "Umschalt" not in zusatz
        return {"kuerzel": neu, "kuerzel_frei": True, "hinweis": "Strg + Alt ist dasselbe wie AltGr. Zeichen wie @ oder € gehen damit "
                                                                  "eventuell nicht mehr." if altgr else ""}

    def _kuerzel_anmelden(self, text: str) -> bool:
        try:
            self._kuerzel_frei = self._kuerzel.setzen(text)
        except ValueError:                       # von Hand in die Datei geschrieben
            self._kuerzel_frei = False
        if not self._kuerzel_frei:
            log.warning("Tastenkürzel %s ist belegt", text)
        return self._kuerzel_frei

    def autostart_setzen(self, an: bool) -> dict:
        try:
            self._autostart.autostart_setzen(bool(an))
        except OSError as e:
            return {"fehler": f"Das ging nicht: {e}", "autostart": self._autostart.autostart()}
        return {"autostart": self._autostart.autostart()}

    # ------------------------------------------------------------ Einstellungen

    def einstellungen(self) -> dict:
        geraete, gewaehlt = self._ausgaben(), self._e["ausgabe"]
        if gewaehlt and gewaehlt not in [g["id"] for g in geraete]:
            geraete.append({"id": gewaehlt, "name": "Gewähltes Gerät (nicht angeschlossen)"})
        return {"ausgaben": geraete, "ausgabe": gewaehlt, "musikordner": self._e["musikordner"],
                "bibliothek": self._musik.bibliothek.info(), "pi": self._e["pi"].removeprefix("http://"),
                "gekoppelt": bool(self._e["schluessel"]), "kuerzel": self._e["kuerzel"], "kuerzel_frei": self._kuerzel_frei,
                "autostart": self._autostart.autostart()}

    def ausgabe_waehlen(self, kennung: str) -> dict:
        kennung = str(kennung or "")
        if kennung and kennung not in [g["id"] for g in self._ausgaben()]:
            return {"fehler": "Dieses Gerät ist nicht angeschlossen."}
        try:
            self._musik.mpv.ausgabe_setzen(kennung)
        except Exception as e:  # noqa: BLE001
            return {"fehler": f"Umschalten ging nicht: {e}"}
        self._e.setzen(ausgabe=kennung)
        return {"ok": True}

    # ------------------------------------------------------------ Ablauf

    def _beginnen(self):
        """Sammlung im Hintergrund auf den neuesten Stand bringen (danach stündlich, musik.pruefen)."""
        self._kuerzel_anmelden(self._e["kuerzel"])
        threading.Thread(target=self._wecker.laufen, daemon=True).start()
        self._musik.bibliothek.im_hintergrund_einlesen()

    def _pause(self):
        self._musik.steuern("pause" if self._musik.spielt() else "weiter")
        self._ereignisse.melden("musik")

    def _beenden(self):
        self._ereignisse.schliessen()
        self._chat.abbrechen()
        self._wecker.aus()
        self._musik.beenden()


def _log_einrichten(daten: Path):
    daten.mkdir(parents=True, exist_ok=True)
    ziel = logging.handlers.RotatingFileHandler(daten / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[ziel], format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main():
    from .fenster import Fenster               # erst hier: Die Tests laufen ohne pywebview

    daten = daten_ordner()
    einmal = win.Einmal(f"LocalSmarthome-{zlib.crc32(str(daten).lower().encode()):08x}")
    if not einmal.erste:
        return einmal.rufen()
    _log_einrichten(daten)
    win.eigene_taskleistengruppe("LocalSmarthome.PC")
    bruecke = Bruecke(daten)
    seite = (Path(__file__).parent / "seite.html").read_text(encoding="utf-8")

    def einstellungen():
        fenster.zeigen()
        bruecke._ereignisse.melden("einstellungen")

    fenster = Fenster(bruecke, seite, ICON, {"Öffnen": lambda: fenster.zeigen(), "Musik: Pause / Weiter": bruecke._pause,
                                             "Einstellungen": einstellungen, "Beenden": lambda: fenster.schliessen()},
                      bruecke._ereignisse.melden, bruecke._beenden, ICON_NEU, bruecke._timer_text, bruecke._timer_stoppen)
    bruecke._fenster = fenster
    einmal.warten(fenster.zeigen)
    threading.Thread(target=bruecke._beginnen, daemon=True).start()
    try:
        fenster.starten(sichtbar="--still" not in sys.argv)
    finally:
        bruecke._beenden()
