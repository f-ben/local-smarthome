"""Musik-Werkzeuge für Fragen aus der Windows-App: gespielt wird am PC, nicht am Lautsprecher des Pi.

Die App schickt bei der Frage `pc_musik` mit. Dann geht jeder Musikaufruf als Ereignis „musik“ an sie, und sie meldet zurück, was
daraus wurde (POST /pc_musik). Das Modell bekommt so das echte Ergebnis: ob es den Titel gibt, ob der Sender antwortet.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from typing import Callable

log = logging.getLogger(__name__)

WERKZEUGE = ("musik_abspielen", "musik_steuern", "lautstaerke_setzen")
WARTEN_S = 25           # ein Radiosender darf sich am PC so lange Zeit lassen wie hier, dazu etwas Weg
KEINE_ANTWORT = "Der PC hat nicht geantwortet. Ob die Musik spielt, ist unbekannt."
NICHT_PLANBAR = ("Nicht geplant: Musik und Lautstärke am PC lassen sich nicht für später planen. Sag das dem Nutzer, "
                 "und plane auch nichts anderes davon.")
_offen: dict[str, queue.Queue] = {}         # Aufrufe, auf deren Ergebnis gerade jemand wartet


def antwort_annehmen(kennung: str, text: str) -> bool:
    """Ergebnis von der App. False: Darauf wartet niemand (mehr)."""
    wartet = _offen.pop(str(kennung), None)
    if wartet is None:
        return False
    wartet.put(str(text)[:1000])
    return True


class PcMusik:
    """Für eine Frage. stand: Satz der App, was gerade läuft; melden(daten): schickt das Ereignis „musik“."""

    def __init__(self, daten: dict, melden: Callable[[dict], None], abbruch: threading.Event, warten_s: float = WARTEN_S):
        self.stand = " ".join(str(daten.get("stand") or "").split())[:300]
        self._melden, self._abbruch, self._warten_s = melden, abbruch, warten_s

    def kontext(self) -> str:
        return self.stand

    def ausfuehren(self, name: str, eingabe: dict) -> str:
        eingabe = eingabe if isinstance(eingabe, dict) else {}
        if name == "lautstaerke_setzen":         # vom PC aus ist damit nie der Lautsprecher des Pi gemeint
            name, eingabe = "musik_steuern", {"aktion": "lautstaerke", "wert": eingabe.get("prozent")}
        kennung, wartet = uuid.uuid4().hex, queue.Queue()
        _offen[kennung] = wartet
        try:
            self._melden({"id": kennung, "werkzeug": name, "eingabe": eingabe})
            ende = time.monotonic() + self._warten_s
            while not self._abbruch.is_set() and time.monotonic() < ende:
                try:
                    text = wartet.get(timeout=0.2)
                except queue.Empty:
                    continue
                log.info("Musik am PC: %s %s → %s", name, eingabe, text)
                return text
        finally:
            _offen.pop(kennung, None)
        log.warning("Musik am PC: keine Antwort auf %s", name)
        return KEINE_ANTWORT
