"""Tastenkürzel, das in jedem Programm gilt (RegisterHotKey). Die App liest dabei keine anderen Tastendrücke mit."""
from __future__ import annotations

import ctypes
import logging
import queue
import threading
from ctypes import wintypes
from typing import Callable

log = logging.getLogger(__name__)

ZUSATZ = {"Strg": 0x2, "Alt": 0x1, "Umschalt": 0x4, "Win": 0x8}
TASTEN = {0x20: "Leertaste", 0x0D: "Eingabe", 0x09: "Tab", 0x2D: "Einfg", 0x2E: "Entf", 0x24: "Pos1", 0x23: "Ende", 0x21: "Bild auf",
          0x22: "Bild ab", 0x25: "Links", 0x26: "Hoch", 0x27: "Rechts", 0x28: "Runter", 0x13: "Pause",
          **{0x70 + i: f"F{i + 1}" for i in range(24)}, **{c: chr(c) for c in (*range(0x30, 0x3A), *range(0x41, 0x5B))}}
_NUMMER = {name: nummer for nummer, name in TASTEN.items()}
_NICHT_WIEDERHOLEN, _WM_HOTKEY, _WM_ANSTOSS = 0x4000, 0x0312, 0x8001


def text_aus(zusatz, taste: int) -> str:
    """Gedrückte Tasten → „Strg + Leertaste“; ValueError mit einer Erklärung, wenn das als Kürzel nicht taugt."""
    zusatz = [z for z in ZUSATZ if z in (zusatz or [])]
    if taste not in TASTEN:
        raise ValueError("Diese Taste geht nicht. Nimm einen Buchstaben, eine Ziffer, F1 bis F24 oder die Leertaste.")
    if not set(zusatz) - {"Umschalt"}:
        raise ValueError("Bitte zusammen mit Strg, Alt oder Win drücken.")
    return " + ".join([*zusatz, TASTEN[taste]])


def lesen(text: str) -> tuple[int, int]:
    """„Strg + Leertaste“ → (Zusatztasten, Taste) für Windows; ValueError, wenn es kein gültiges Kürzel ist."""
    *zusatz, taste = [t.strip() for t in str(text).split("+")]
    if taste not in _NUMMER or any(z not in ZUSATZ for z in zusatz):
        raise ValueError("Unbekanntes Kürzel")
    text_aus(zusatz, _NUMMER[taste])
    return sum(ZUSATZ[z] for z in set(zusatz)), _NUMMER[taste]


class Tastenkuerzel:
    """Windows meldet das Kürzel nur dem Thread, der es angemeldet hat – deshalb läuft alles in einem eigenen."""

    def __init__(self, gedrueckt: Callable[[], None]):
        self._gedrueckt = gedrueckt
        self._auftraege: queue.Queue = queue.Queue()
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._bereit = threading.Event()
        self._thread = threading.Thread(target=self._lauf, daemon=True, name="Tastenkürzel")
        self._thread.start()
        self._bereit.wait(5)

    def setzen(self, text: str) -> bool:
        """Kürzel anmelden (leer: abmelden). False: Ein anderes Programm benutzt es; dann gilt keines."""
        tasten = lesen(text) if text else None
        antwort: queue.Queue = queue.Queue()
        self._auftraege.put((tasten, antwort))
        self._user32.PostThreadMessageW(self._nummer, _WM_ANSTOSS, 0, 0)
        return antwort.get(timeout=5)

    def _lauf(self):
        nachricht = wintypes.MSG()
        self._user32.PeekMessageW(ctypes.byref(nachricht), None, 0, 0, 0)        # legt die Warteschlange an
        self._nummer = ctypes.windll.kernel32.GetCurrentThreadId()
        self._bereit.set()
        while self._user32.GetMessageW(ctypes.byref(nachricht), None, 0, 0) > 0:
            if nachricht.message == _WM_HOTKEY:
                threading.Thread(target=self._gedrueckt, daemon=True).start()
            while nachricht.message == _WM_ANSTOSS and not self._auftraege.empty():
                tasten, antwort = self._auftraege.get()
                self._user32.UnregisterHotKey(None, 1)
                antwort.put(tasten is None or bool(self._user32.RegisterHotKey(None, 1, tasten[0] | _NICHT_WIEDERHOLEN, tasten[1])))
