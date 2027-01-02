"""Leuchtring der XVF3800: Farben, Helligkeit und Wechsel, ohne Hardware."""
from __future__ import annotations

import struct
import sys
import threading
import time
import types

import numpy as np
import pytest

from assistent import leds
from tests.test_ablauf import baue, laufen_lassen
from tests.test_logik import _frames, _vokal


@pytest.fixture
def ring(monkeypatch):
    """Leds an einem nachgebauten USB-Gerät; ring(helligkeit) → (Leds, Liste der Befehle)."""
    befehle = []
    geraet = types.SimpleNamespace(ctrl_transfer=lambda art, anfrage, cmd, res, daten, zeit: befehle.append((cmd, daten)))
    core = types.SimpleNamespace(find=lambda **_: geraet)
    util = types.SimpleNamespace(CTRL_OUT=0, CTRL_TYPE_VENDOR=0x40, CTRL_RECIPIENT_DEVICE=0)
    monkeypatch.setitem(sys.modules, "usb", types.SimpleNamespace(core=core, util=util))
    monkeypatch.setitem(sys.modules, "usb.core", core)
    monkeypatch.setitem(sys.modules, "usb.util", util)
    return lambda helligkeit=100: (leds.Leds(True, helligkeit), befehle)


def test_zuhoeren_schickt_blau_als_richtungsfarbe(ring):
    r, befehle = ring()
    befehle.clear()
    r.setzen("zuhoeren")
    assert befehle == [(leds.CMD_RICHTUNGSFARBE, struct.pack("<II", leds.RING_ZUHOEREN, 0x0050FF)),
                       (leds.CMD_EFFECT, b"\x04")]


@pytest.mark.parametrize("prozent, wert", [(0, 0), (60, 153), (100, 255), (150, 255), (-5, 0)])
def test_helligkeit_ist_prozent(ring, prozent, wert):
    _, befehle = ring(prozent)
    assert befehle[0] == (leds.CMD_HELLIGKEIT, bytes([wert]))


@pytest.mark.parametrize("aktiv", [True, False])
def test_unbrauchbare_helligkeit_verhindert_den_start_nicht(ring, aktiv):
    ring()
    leds.Leds(aktiv, "hell").setzen("sprechen")
    leds.Leds(aktiv, None).setzen("sprechen")


def test_helligkeit_gilt_auch_fuer_einzelfarbe_und_richtung(ring):
    # LED_BRIGHTNESS wirkt laut Seeed nur bei atmen und Regenbogen
    r, befehle = ring(50)
    befehle.clear()
    r.setzen("sprechen")
    r.setzen("zuhoeren")
    r.setzen("denken")
    farben = [(c, d) for c, d in befehle if c in (leds.CMD_FARBE, leds.CMD_RICHTUNGSFARBE)]
    assert farben == [(leds.CMD_FARBE, struct.pack("<I", 0x006450)),
                      (leds.CMD_RICHTUNGSFARBE, struct.pack("<II", 0x000510, 0x002880)),
                      (leds.CMD_FARBE, struct.pack("<I", 0x8A2BE2))]     # atmen dimmt das Gerät selbst


def _eine_frage(**kw):
    stille = np.zeros(1280 * 10, dtype=np.int16)
    signal = np.concatenate([stille, _vokal(1.6), stille, stille, stille])
    return baue(_frames(signal), wake_bei=[3], stt_texte=["Wie spät ist es?"], **kw)


def _ab_wakeword(a):
    """Verlauf ab dem Zuhören; davor kann „bereit“ stehen, je nachdem, wie lange der Startton klingt."""
    return a.leds.verlauf[a.leds.verlauf.index("zuhoeren"):]


def test_fehler_bleibt_rot_waehrend_der_meldung():
    a = _eine_frage(nachfrage_s=0)

    def kaputt(*_):
        raise RuntimeError("weg")
    a.gehirn.fragen = kaputt
    laufen_lassen(a, 4.0)
    assert a.tts.texte                      # die Meldung wurde gesprochen
    assert _ab_wakeword(a) == ["zuhoeren", "denken", "fehler", "bereit"]


def test_spracherkennung_weg_bleibt_rot():
    a = _eine_frage(nachfrage_s=0)

    def kaputt(_):
        raise RuntimeError("weg")
    a.stt.transkribieren = kaputt
    laufen_lassen(a, 4.0)
    assert _ab_wakeword(a) == ["zuhoeren", "denken", "fehler", "bereit"]


def test_nach_dem_fuellsatz_wieder_violett():
    a = _eine_frage(nachfrage_s=0)

    def suchen(text, bei_text, abbruch=None):
        a.stimme.sagen("Moment, ich schau nach.")
        time.sleep(0.8)
        bei_text("Es ist halb drei. ")
        return "Es ist halb drei."
    a.gehirn.fragen = suchen
    laufen_lassen(a, 4.5)
    assert _ab_wakeword(a) == ["zuhoeren", "denken", "sprechen", "denken", "sprechen", "bereit"]


def test_nach_der_timer_ansage_wieder_aus():
    a = baue([], wake_bei=[], stt_texte=[])
    a.cfg["timer"]["klingeldauer_s"] = 0
    a._klingeln_stopp = threading.Event()
    threading.Timer(0.3, a.ansage, args=("Dein Timer ist abgelaufen.",)).start()
    laufen_lassen(a, 1.5)
    assert a.leds.verlauf == ["bereit", "sprechen", "bereit"]


def test_fehler_einer_abgebrochenen_frage_faerbt_nicht_um():
    a = baue([], wake_bei=[], stt_texte=["Wie spät ist es?"])
    abbruch = threading.Event()

    def kaputt(*_):
        abbruch.set()                       # „Alexa“ dazwischen: der Assistent hört schon wieder zu
        a.leds.setzen("zuhoeren")
        raise RuntimeError("weg")
    a.gehirn.fragen = kaputt
    a._durchgang(np.zeros(20000, dtype=np.int16), abbruch)
    assert a.leds.verlauf == ["denken", "zuhoeren"] and not a.tts.texte
