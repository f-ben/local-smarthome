"""Unterhaltung mit dem Assistenten: Frage stellen, Antwortstücke an die Oberfläche, Musik und Timer am PC ausführen."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable

from assistent.musik import wunsch

from . import mikrofon
from .pi import PiFehler

log = logging.getLogger(__name__)
ZEIGEN = ("text", "bilder", "videos", "fertig", "fehler")


class Ereignisse:
    """Was die Oberfläche mitbekommen soll. Sie holt es ab: So muss kein fremder Text in ein Skript eingesetzt werden."""

    def __init__(self):
        self._liste: deque = deque(maxlen=5000)
        self._neu = threading.Condition()
        self._zu = False

    def melden(self, art: str, **daten):
        with self._neu:
            self._liste.append({"art": art, **daten})
            self._neu.notify_all()

    def holen(self, warten_s: float = 2.0) -> list[dict]:
        ende = time.monotonic() + warten_s
        with self._neu:
            while not self._liste and not self._zu and (rest := ende - time.monotonic()) > 0:
                self._neu.wait(rest)
            aus = list(self._liste)
            self._liste.clear()
            return aus

    def schliessen(self):
        with self._neu:
            self._zu = True
            self._neu.notify_all()


class Chat:
    def __init__(self, pi: Callable, musik, wecker, melden: Callable, aufnehmen=mikrofon.aufnehmen):
        self._pi, self._musik, self._wecker, self._melden, self._aufnehmen = pi, musik, wecker, melden, aufnehmen
        self._lock = threading.Lock()
        self._laeuft = None                      # die laufende Antwort (pi.Antwort) oder True, solange sie noch verbindet
        self._nummer = 0
        self._mikro: threading.Event | None = None

    # ------------------------------------------------------------ Frage

    def fragen(self, text: str, anhaenge: list, kachel: bool) -> dict:
        with self._lock:
            if self._laeuft is not None:
                return {"fehler": "Es läuft noch eine Antwort."}
            self._laeuft = True
            self._nummer += 1
            nummer = self._nummer
        threading.Thread(target=self._lauf, args=(nummer, text, anhaenge, kachel), daemon=True).start()
        return {"nummer": nummer}

    def abbrechen(self):
        with self._lock:
            laeuft, self._laeuft = self._laeuft, None
            self._nummer += 1                    # was von der alten Antwort noch kommt, zählt nicht mehr
        if laeuft is not None and laeuft is not True:
            laeuft.trennen()

    def _lauf(self, nummer: int, text: str, anhaenge: list, kachel: bool):
        ende = {"ereignis": "fehler", "daten": {"fehler": "Die Verbindung zum Pi ist abgerissen."}}
        try:
            antwort = self._pi().fragen({"text": text, "laut": False, "kachel": kachel, "handy_timer": self._wecker.fuer_frage(),
                                         "pc_musik": {"stand": self._musik.kontext()}, **({"anhaenge": anhaenge} if anhaenge else {})})
            with self._lock:
                weg = nummer != self._nummer
                if not weg:
                    self._laeuft = antwort
            if weg:
                return antwort.trennen()
            for ereignis, daten in antwort:
                if nummer != self._nummer:
                    return
                if ereignis == "timer":
                    self._wecker.verarbeiten(daten)
                    self._melden("timer")
                elif ereignis == "musik":
                    self._musik_ausfuehren(daten)
                elif ereignis in ("fertig", "fehler"):
                    ende = {"ereignis": ereignis, "daten": daten}
                    break
                elif ereignis in ZEIGEN:
                    self._melden("chat", nummer=nummer, ereignis=ereignis, daten=daten)
        except PiFehler as e:
            ende["daten"] = {"fehler": str(e)}
        except Exception:  # noqa: BLE001
            log.exception("Antwort abgebrochen")
        finally:
            with self._lock:
                gilt = nummer == self._nummer
                if gilt:
                    self._laeuft = None
            if gilt:
                self._melden("chat", nummer=nummer, **ende)

    def _musik_ausfuehren(self, daten: dict):
        """Musikaufruf der KI am PC ausführen und ihr das Ergebnis melden (assistent/pcmusik.py wartet darauf)."""
        eingabe = daten.get("eingabe") if isinstance(daten.get("eingabe"), dict) else {}
        try:
            if daten.get("werkzeug") == "musik_abspielen":
                text = self._musik.abspielen(*wunsch(eingabe.get("suche"), eingabe.get("art")), bool(eingabe.get("mischen")))
            elif daten.get("werkzeug") == "musik_steuern":
                wert = eingabe.get("wert")
                text = self._musik.steuern(str(eingabe.get("aktion") or ""), None if wert in (None, "") else int(wert))
            else:
                text = "Das kann der PC nicht."
        except Exception as e:  # noqa: BLE001
            log.warning("Musik aus dem Chat: %s", e)
            text = f"Fehler: {e}"
        log.info("Musik aus dem Chat: %s %s → %s", daten.get("werkzeug"), eingabe, text)
        self._melden("musik")
        self._pi().musik_ergebnis(str(daten.get("id") or ""), text)

    # ------------------------------------------------------------ Mikrofon

    def hoeren(self):
        """Aufnahme starten; läuft schon eine, beendet das sie."""
        with self._lock:
            if self._mikro is not None:
                self._mikro.set()
                return
            self._mikro = threading.Event()
        threading.Thread(target=self._hoeren, args=(self._mikro,), daemon=True).start()

    def _hoeren(self, stopp: threading.Event):
        fehler = text = ""
        self._melden("mikro", stand="hoert")
        self._musik.assistent_beginnt()          # sonst hört das Mikrofon die Musik mit
        try:
            try:
                wav = self._aufnehmen(stopp)
            finally:
                self._musik.assistent_fertig()
            if wav:
                self._melden("mikro", stand="erkennt")
                text = self._pi().hoeren(wav)
            if not text:
                fehler = "Ich habe nichts verstanden."
        except (PiFehler, mikrofon.MikrofonFehler) as e:
            fehler = str(e)
        except Exception as e:  # noqa: BLE001
            log.exception("Spracheingabe")
            fehler = f"Spracheingabe ging nicht: {e}"
        with self._lock:
            self._mikro = None
        self._melden("mikro", stand="fertig", text=text, fehler=fehler)
