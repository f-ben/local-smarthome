"""Spracheingabe: nimmt vom Standardmikrofon auf (16 kHz, mono), bis jemand fertig gesprochen hat. Nur Bordmittel (winmm)."""
from __future__ import annotations

import array
import ctypes
import io
import math
import threading
import time
import wave
from ctypes import wintypes

RATE, STUECK_MS, PUFFER = 16000, 80, 8


class MikrofonFehler(Exception):
    pass


class SprachEnde:
    """Wie in der Handy-App (SprachEnde.kt): Sprache ist, was deutlich über dem Grundrauschen liegt; fertig nach einer Pause."""

    def __init__(self, stille_ms=1200, min_sprache_ms=300, ohne_sprache_ms=6000, max_ms=30_000):
        self.stille_ms, self.min_sprache_ms, self.ohne_sprache_ms, self.max_ms = stille_ms, min_sprache_ms, ohne_sprache_ms, max_ms
        self.zeit = self.sprache = self.stille = 0
        self.rauschen = 0.0

    def weiter(self, db: float, ms: int = STUECK_MS) -> str:
        """→ „weiter“, „fertig“ oder „nichts“ (es war nichts zu hören)."""
        self.zeit += ms
        if self.zeit <= 300:                     # Einschwingen: das leiseste Stück ist das Grundrauschen
            self.rauschen = db if self.zeit <= ms else min(self.rauschen, db)
            return "weiter"
        if db > max(-50.0, self.rauschen + 10):
            self.sprache, self.stille = self.sprache + ms, 0
        else:
            self.stille += ms
            if self.sprache < self.min_sprache_ms:
                self.rauschen = 0.95 * self.rauschen + 0.05 * db
        gesprochen = self.sprache >= self.min_sprache_ms
        if gesprochen and self.stille >= self.stille_ms or self.zeit >= self.max_ms:
            return "fertig" if gesprochen else "nichts"
        return "nichts" if not gesprochen and self.zeit >= self.ohne_sprache_ms else "weiter"


def pegel(pcm: bytes) -> float:
    """Lautstärke eines Stücks in dBFS, 0 ist voll ausgesteuert."""
    werte = array.array("h", pcm)
    rms = math.sqrt(sum(w * w for w in werte) / len(werte)) / 32768 if werte else 0
    return max(-90.0, 20 * math.log10(rms)) if rms > 0 else -90.0


class _Format(ctypes.Structure):           # WAVEFORMATEX
    _pack_ = 1
    _fields_ = [("art", wintypes.WORD), ("kanaele", wintypes.WORD), ("rate", wintypes.DWORD), ("bytes_s", wintypes.DWORD),
                ("block", wintypes.WORD), ("bits", wintypes.WORD), ("mehr", wintypes.WORD)]


class _Kopf(ctypes.Structure):             # WAVEHDR
    _fields_ = [("daten", ctypes.c_void_p), ("laenge", wintypes.DWORD), ("aufgenommen", wintypes.DWORD), ("nutzer", ctypes.c_size_t),
                ("flags", wintypes.DWORD), ("schleifen", wintypes.DWORD), ("naechster", ctypes.c_void_p), ("frei", ctypes.c_size_t)]


def stuecke(stopp: threading.Event):
    """PCM-Stücke vom Standardmikrofon, bis stopp gesetzt ist oder niemand mehr liest."""
    mm = ctypes.WinDLL("winmm")
    for name in ("waveInPrepareHeader", "waveInAddBuffer", "waveInUnprepareHeader"):
        getattr(mm, name).argtypes = [wintypes.HANDLE, ctypes.POINTER(_Kopf), wintypes.UINT]
    for name in ("waveInStart", "waveInReset", "waveInClose"):
        getattr(mm, name).argtypes = [wintypes.HANDLE]
    griff, form = wintypes.HANDLE(), _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    if mm.waveInOpen(ctypes.byref(griff), ctypes.c_size_t(0xFFFFFFFF), ctypes.byref(form), None, None, 0):
        raise MikrofonFehler("Kein Mikrofon gefunden, oder Windows erlaubt den Zugriff nicht.")
    groesse = ctypes.sizeof(_Kopf)
    speicher = [ctypes.create_string_buffer(RATE * 2 * STUECK_MS // 1000) for _ in range(PUFFER)]
    koepfe = [_Kopf(ctypes.addressof(s), len(s)) for s in speicher]
    try:
        for k in koepfe:
            mm.waveInPrepareHeader(griff, ctypes.byref(k), groesse)
            mm.waveInAddBuffer(griff, ctypes.byref(k), groesse)
        if mm.waveInStart(griff):
            raise MikrofonFehler("Das Mikrofon lässt sich nicht starten.")
        i, zuletzt = 0, time.monotonic()
        while not stopp.is_set():
            if not koepfe[i].flags & 1:            # WHDR_DONE
                if time.monotonic() - zuletzt > 3:
                    raise MikrofonFehler("Das Mikrofon liefert keinen Ton.")
                time.sleep(0.01)
                continue
            zuletzt = time.monotonic()
            pcm = speicher[i].raw[:koepfe[i].aufgenommen]
            mm.waveInAddBuffer(griff, ctypes.byref(koepfe[i]), groesse)
            i = (i + 1) % PUFFER
            yield pcm
    finally:
        mm.waveInReset(griff)
        for k in koepfe:
            mm.waveInUnprepareHeader(griff, ctypes.byref(k), groesse)
        mm.waveInClose(griff)


def aufnehmen(stopp: threading.Event, quelle=stuecke) -> bytes | None:
    """Aufnahme als WAV; None, wenn nichts zu hören war. stopp beendet sie von Hand, was bis dahin gesagt wurde, zählt."""
    ende, alles, stand = SprachEnde(), [], "weiter"
    for pcm in quelle(stopp):
        alles.append(pcm)
        stand = ende.weiter(pegel(pcm))
        if stand != "weiter":
            break
    if stand == "nichts" or not ende.sprache:
        return None
    aus = io.BytesIO()
    with wave.open(aus, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", ""))
        w.writeframes(b"".join(alles))
    return aus.getvalue()
