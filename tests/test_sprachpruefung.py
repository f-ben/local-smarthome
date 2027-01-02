"""Satzende: Sprache oder nur Geräusch? Und der zweite Versuch, wenn der Erkenner die falsche Sprache geraten hat."""
import copy
import logging
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from assistent.config import STANDARD
from assistent.hoeren import (Aufnahme, CloudSTT, SprachPruefung, falsche_sprache, sprachpruefung_laden, stt_erstellen,
                              zweifelhaft)
from tests.test_ablauf import baue

LAUT = (np.sin(np.arange(1280) * 0.2) * 12000).astype(np.int16)


class FakeVad:
    """Liefert die Werte der Reihe nach, danach immer den letzten."""

    def __init__(self, werte):
        self.werte, self.i, self.zurueckgesetzt = list(werte), 0, 0

    def reset_states(self):
        self.i = 0
        self.zurueckgesetzt += 1

    def predict(self, frame, teil):
        assert len(frame) % teil == 0
        self.i += 1
        return np.float32(self.werte[min(self.i, len(self.werte)) - 1])


def aufnehmen(werte, frames=100, vorlauf=0, **kw):
    a = Aufnahme(2, 800, 15, SprachPruefung(FakeVad(werte)), **kw)
    a.starten(5, vorlauf=[LAUT] * vorlauf or None)
    for i in range(frames):
        if (s := a.feed(LAUT)) not in ("aufnahme", "warten"):
            return s, i + 1, a
    return "läuft", frames, a


def test_lautes_geraeusch_haelt_die_aufnahme_nicht_offen():
    # Regression (31.12.2026): „Welche Timer hast du gerade?“ lief bis zur Höchstdauer, Geräusche galten als Sprache
    status, n, a = aufnehmen([0.95] * 15 + [0.1], vorlauf=5)
    assert (status, n) == ("fertig", 10 + 10) and a.ende == "0.8s Pause" and not a.hoechstdauer


def test_schwelle_entscheidet():
    assert aufnehmen([0.95] * 15 + [0.45], 200, vorlauf=5, sprache_ab=0.4)[2].hoechstdauer
    assert aufnehmen([0.95] * 15 + [0.45], vorlauf=5, sprache_ab=0.5)[0] == "fertig"


def test_nur_geraeusch_startet_keine_nachfrage():
    assert aufnehmen([0.1], frames=40)[0] == "läuft"


def test_jede_aufnahme_beginnt_mit_leerem_gedaechtnis():
    p = SprachPruefung(FakeVad([0.9]))
    a = Aufnahme(2, 800, 15, p)
    vorher = p.vad.zurueckgesetzt
    a.starten(5)
    assert p.vad.zurueckgesetzt == vorher + 1


def test_faellt_die_pruefung_aus_uebernimmt_der_einfache_filter(caplog):
    vad = FakeVad([0.9])
    p = SprachPruefung(vad)
    p.vad.predict = lambda *a: 1 / 0
    a = Aufnahme(2, 800, 15, p)
    a.starten(5)
    assert a.feed(np.zeros(1280, np.int16)) == "warten" and a.pruefung is None and "einfachen Geräuschfilter" in caplog.text


def test_laden_nutzt_das_modell_des_wake_words_mit_eigenem_gedaechtnis():
    vad = FakeVad([0.7])
    p = sprachpruefung_laden(STANDARD["aufnahme"], SimpleNamespace(modell=SimpleNamespace(vad=vad)))
    assert p is not None and p.vad is not vad and vad.zurueckgesetzt == 0
    assert isinstance(p(LAUT), float) and vad.i == 0


def test_laden_einfach_oder_ohne_modell(monkeypatch, caplog):
    assert sprachpruefung_laden({"sprachpruefung": "einfach"}, SimpleNamespace(modell=SimpleNamespace(vad=FakeVad([1])))) is None
    assert not caplog.text
    import openwakeword.vad

    def fehlt():
        raise OSError("silero_vad.onnx fehlt")
    monkeypatch.setattr(openwakeword.vad, "VAD", fehlt)
    assert sprachpruefung_laden({}, SimpleNamespace(modell=SimpleNamespace())) is None and "silero_vad.onnx fehlt" in caplog.text


@pytest.mark.parametrize("text", ["Alexa, you can't.", "Did you know if that one from Frankfurt is not currently?", "you can’t",
                                  "That's your time I still got it."])
def test_falsche_sprache(text):
    assert falsche_sprache(text)


@pytest.mark.parametrize("text", ["Welche Timer hast du gerade?", "Radio aus.", "Spiel The Power of Love", "Spielradio.", "Stopp.",
                                  "Yeah, bitte.", "Zutaten für Apfelkuchen auf die Einkaufsliste.", "", "Licht an", "Rollläden the"])
def test_deutsch_bleibt_deutsch(text):
    assert not falsche_sprache(text)


def test_zweifelhaft():
    assert zweifelhaft("", 2000, True) and not zweifelhaft("", 700, True)     # nur „Alexa“ gesagt
    assert zweifelhaft("", 900, False) and not zweifelhaft("Radio aus", 5000, True)


class ServerSTT:
    zweiter_versuch = True

    def __init__(self, erster, zweiter):
        self.erster, self.zweiter, self.nochmals = erster, zweiter, 0

    def transkribieren(self, pcm):
        return self.erster

    def nochmal(self, pcm):
        self.nochmals += 1
        if isinstance(self.zweiter, Exception):
            raise self.zweiter
        return self.zweiter


@pytest.mark.parametrize("erster, zweiter, sprache_s, gefragt, nochmals", [
    ("Alexa.", "Alexa, welche Timer hast du gerade?", 2.0, ["Welche Timer hast du gerade?"], 1),
    ("Alexa, you can't.", "Alexa, welche Timer hast du gerade?", 2.0, ["Welche Timer hast du gerade?"], 1),
    ("Alexa.", "Alexa, welche Timer hast du gerade?", 0.6, [], 0),                      # wirklich nur das Wake Word
    ("Alexa, Radio aus.", "falsch", 1.5, ["Radio aus."], 0),
    ("Alexa, you can't.", "Alexa.", 2.0, ["You can't."], 1),                            # beide zweifelhaft: der erste gilt
    ("Alexa, you can't.", OSError("weg"), 2.0, ["You can't."], 1),
])
def test_zweiter_versuch(erster, zweiter, sprache_s, gefragt, nochmals):
    a = baue([], [], [])
    a.cfg = copy.deepcopy(a.cfg)
    a.cfg["wakeword"]["modell"] = "alexa"
    a.stt, a._mit_wakeword, a._aufnahme_info = ServerSTT(erster, zweiter), True, (sprache_s, False)
    a._durchgang(np.zeros(32000, dtype=np.int16), threading.Event())
    assert a.gehirn.fragen_liste == gefragt and a.stt.nochmals == nochmals


def test_stille_davor_nur_beim_eigenen_server(monkeypatch):
    laengen = []

    def post(url, data, files):
        laengen.append((len(files["file"][1]) - 44) // 2)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"text": "Radio aus."})
    stt = {**STANDARD["stt"], "url": "http://192.168.1.100:8190/v1/audio/transcriptions", "modell": "m", "api_key": "x"}
    for anbieter in ("server", "groq"):
        s = stt_erstellen({"stt": {**stt, "anbieter": anbieter}})
        assert isinstance(s, CloudSTT) and s.zweiter_versuch is (anbieter == "server")
        monkeypatch.setattr(s.client, "post", post)
        s.transkribieren(np.zeros(16000, np.int16))
        if anbieter == "server":
            s.nochmal(np.zeros(16000, np.int16))
    assert laengen == [24000, 22400, 16000]


def test_einstellungen_im_log(caplog):
    a = baue([], [], [])
    a.cfg = copy.deepcopy(STANDARD)
    caplog.set_level(logging.INFO)
    a._einstellungen_loggen()
    a.aufnahme = Aufnahme(2, 800, 15, SprachPruefung(FakeVad([1])))
    a._einstellungen_loggen()
    assert "Sprache erkennen: einfach (Geräuschfilter 2)" in caplog.text and "genau (ab 0.40)" in caplog.text
