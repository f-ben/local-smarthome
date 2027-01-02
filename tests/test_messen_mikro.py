"""Auswertung der Mikrofon-Messung (tests/messen_mikro.py), ohne Hardware."""
import struct

import numpy as np
import pytest

from tests import messen_mikro as mm


class Modell:
    """Score = erster Abtastwert des Blocks / 100."""
    def predict(self, block):
        return {"x": block[0] / 100}


class Vad:
    def __init__(self, stimme):
        self.stimme = iter(stimme)

    def predict(self, block, groesse):
        return next(self.stimme)


def _ton(scores):
    return np.repeat(np.array(scores, dtype=np.int16), mm.FRAME)


def test_bester_score_je_sprechfenster():
    scores = [0.0] * 200                       # 16 s: 8 s Vorlauf, zwei Fenster zu 4 s
    scores[50], scores[110], scores[180] = 0.99, 0.8, 0.3
    assert mm.beste_je_aufruf(scores, 2) == [0.8, 0.3]      # der Vorlauf zählt nicht


def test_vad_verwirft_nur_ohne_stimme_davor():
    ton = _ton([0] * 7 + [90])
    assert mm.werte(ton, Modell())[-1] == pytest.approx(0.9)
    assert mm.werte(ton, Modell(), Vad([0.0] * 8), 0.2)[-1] == 0.0
    assert mm.werte(ton, Modell(), Vad([0, 0.5, 0, 0, 0, 0, 0, 0]), 0.2)[-1] == pytest.approx(0.9)


class Usb:
    def __init__(self, *antworten):
        self.antworten, self.aufrufe = list(antworten), []

    def ctrl_transfer(self, *a):
        self.aufrufe.append(a)
        return self.antworten.pop(0)


def test_register_nur_lesen_und_bei_64_nochmal():
    usb = Usb(b"\x40" + bytes(4), b"\x00" + struct.pack("<i", 1))
    assert mm.register_lesen(usb, "AEC_AECCONVERGED") == [1]
    assert usb.aufrufe[-1][:5] == (0xC0, 0, 0x83, 33, 5)
    assert all(a[0] & 0x80 for a in usb.aufrufe)            # Richtung Gerät → Rechner, nie schreiben


def test_register_fehlerstatus():
    with pytest.raises(OSError):
        mm.register_lesen(Usb(b"\x02" + bytes(4)), "PP_ECHOONOFF")


def test_pegel():
    assert mm.pegel(np.full(1000, 32767, dtype=np.int16)) == pytest.approx(0, abs=0.1)
