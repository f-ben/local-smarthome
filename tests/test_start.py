"""Start und Testmodi (assistent/__main__.py): Lautsprecher aus der Konfiguration, Musik nur, wenn es sie gibt;
dazu das gemeinsame Ende der Spracherkenner."""
from __future__ import annotations

import logging
import sys
import types

import numpy as np
import pytest

from assistent import __main__ as start
from assistent import sprechen
from assistent.config import STANDARD, _mischen
from assistent.hoeren import LokalesSTT, VoskSTT


class Lautsprecher:
    gebaut: list = []

    def __init__(self, *werte):
        Lautsprecher.gebaut.append(werte)

    def abspielen(self, *a, **k):
        pass

    def beschaeftigt(self):
        return False


class TTS:
    rate = 22050

    def synthetisieren(self, text):
        return np.zeros(10, dtype=np.float32)


def test_testmodus_nimmt_die_eingestellte_ausgabe(monkeypatch):
    monkeypatch.setattr(sprechen, "tts_erstellen", lambda cfg: TTS())
    monkeypatch.setattr(start.audio, "Lautsprecher", Lautsprecher)
    monkeypatch.setattr(start.time, "sleep", lambda s: None)
    monkeypatch.setattr(sprechen, "Stimme", lambda tts, ls: types.SimpleNamespace(sagen=lambda t: None,
                                                                                beschaeftigt=lambda: False))
    Lautsprecher.gebaut.clear()
    start.test_sprache(_mischen(STANDARD, {"audio": {"ausgang": "J65", "ausgangskanaele": 2, "lautstaerke": 0.7,
                                                     "wachhalten": True}}), "Hallo")
    assert Lautsprecher.gebaut == [("J65", 22050, 2, 0.7, True)]


class Musik:
    def __init__(self):
        self.aufrufe = []

    def stoppwort(self):
        self.aufrufe.append("stoppwort")
        return True

    def assistent_beginnt(self):
        self.aufrufe.append("beginnt")

    def assistent_fertig(self):
        self.aufrufe.append("fertig")

    def beenden(self):
        self.aufrufe.append("beenden")


@pytest.mark.parametrize("werkzeuge", [None, types.SimpleNamespace(), types.SimpleNamespace(_musik=None)])
def test_ohne_musik_passiert_nichts(werkzeuge):
    a = start.Assistent.__new__(start.Assistent)
    if werkzeuge is not None:
        a.werkzeuge = werkzeuge
    assert a._stoppwort_musik("Stopp") is False
    a._musik_gespraech(True)


def test_musik_im_gespraech_und_beim_beenden(monkeypatch):
    a = start.Assistent.__new__(start.Assistent)
    musik = Musik()
    a.werkzeuge = types.SimpleNamespace(_musik=musik)
    a.leds = types.SimpleNamespace(setzen=lambda z: None)
    monkeypatch.setattr(a, "_unterbrechen", lambda: None, raising=False)
    assert a._stoppwort_musik("danke") is False and a._stoppwort_musik("Stopp") is True
    a._musik_gespraech(True)
    a._musik_gespraech(False)
    a.beenden()
    assert musik.aufrufe == ["stoppwort", "beginnt", "fertig", "beenden"] and a.laeuft is False


def test_erkenner_auf_dem_pi_protokollieren_und_bereinigen(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)

    class Whisper:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, audio, **k):
            assert audio.dtype == np.float32
            return [types.SimpleNamespace(text=" Licht"), types.SimpleNamespace(text=" an. ")], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Whisper))
    pcm = np.zeros(32000, dtype=np.int16)
    assert LokalesSTT("small").transkribieren(pcm) == "Licht  an."
    assert "STT Whisper auf dem Pi, Modell small: 0.0s" in caplog.text
    assert "für 2.0s Ton: ' Licht  an. '" in caplog.text        # im Log steht, was der Erkenner wirklich lieferte

    class Erkenner:
        def __init__(self, modell, rate):
            assert rate == 16000

        def AcceptWaveform(self, roh):
            return False

        def FinalResult(self):
            return '{"text": "a"}'

    monkeypatch.setitem(sys.modules, "vosk", types.SimpleNamespace(
        SetLogLevel=lambda n: None, Model=lambda o: None, KaldiRecognizer=Erkenner))
    (tmp_path / "am").mkdir()
    (tmp_path / "am" / "final.mdl").write_bytes(b"x")
    assert VoskSTT(tmp_path).transkribieren(pcm) == ""          # ein einzelner Buchstabe ist kein Satz
    assert "STT Vosk auf dem Pi" in caplog.text and "Ton: 'a'" in caplog.text
