"""Musik am PC: dieselbe Warteschlange, Suche und dasselbe Radio wie auf dem Pi (assistent/musik.py), nur mit mpv für Windows.

PC und Wohnzimmer spielen unabhängig voneinander. Die Titel kommen direkt vom NAS, Radio direkt vom Sender.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from assistent.musik import Mpv, Musik, MpvFehler

from . import win

MPV_EXE = Path(__file__).resolve().parents[1] / "mpv" / "mpv.exe"
_GERAET = re.compile(r"^\s*'(wasapi/[^']+)' \((.*)\)\s*$")


class MpvWindows(Mpv):
    """mpv.exe aus dem Programmordner, verbunden über eine Named Pipe, Ton über WASAPI."""

    tonausgabe = "wasapi"

    def __init__(self, exe: Path = MPV_EXE, ausgabe: str = "", oeffnen=win.starten, verbinden=win.Leitung, **kw):
        super().__init__(rf"\\.\pipe\local-smarthome-mpv-{os.getpid()}", oeffnen=oeffnen, verbinden=verbinden, **kw)
        self.programm = str(exe)
        self.ausgabe = ausgabe              # mpv-Name des Geräts; leer = Windows-Standard

    def starten(self, lautstaerke: float):
        if not self.laeuft():
            if not Path(self.programm).is_file():
                raise MpvFehler("mpv fehlt. Bitte einmal windows\\einrichten.ps1 ausführen")
            # Ein abgezogenes Headset darf nicht heißen, dass mpv stumm durch die ganze Liste springt
            da = not self.ausgabe or self.ausgabe in [g["id"] for g in ausgaben(Path(self.programm))]
            self.optionen = [f"--audio-device={self.ausgabe if self.ausgabe and da else 'auto'}"]
        super().starten(lautstaerke)

    def ausgabe_setzen(self, name: str):
        self.ausgabe = name
        if self.laeuft():
            self.setzen("audio-device", name or "auto")


def ausgaben_lesen(text: str) -> list[dict]:
    """Ausgabe von „mpv --audio-device=help“ → [{id, name}]."""
    return [{"id": m.group(1), "name": m.group(2)} for z in text.splitlines() if (m := _GERAET.match(z))]


def ausgaben(exe: Path = MPV_EXE, run=subprocess.run) -> list[dict]:
    try:
        r = run([str(exe), "--no-config", "--audio-device=help"], capture_output=True, timeout=15,
                stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return ausgaben_lesen(r.stdout.decode("utf-8", "replace"))


def musik_anlegen(daten: Path, ordner: str, ausgabe: str = "", **kw) -> Musik:
    cfg = {"daten_ordner": str(daten),
           "musik": {"ordner": ordner, "freigabe": ordner, "lautstaerke": 60, "einlesen_stunden": 1}}
    kw.setdefault("mpv", MpvWindows(ausgabe=ausgabe, log_pfad=daten / "mpv.log"))
    return Musik(cfg, **kw)
