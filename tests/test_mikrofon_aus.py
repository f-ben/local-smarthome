"""Knopf „Mikrofon ausschalten“ (Webinterface und App): Das Gerät im Raum hört nichts mehr, bis man es wieder einschaltet."""
from __future__ import annotations

import json
import threading
import time

import pytest

from tests.test_ablauf import EchtzeitMikro, baue
from tests.test_logik import _frames, _vokal


def _assistent(tmp_path, frames=(), wake_bei=(), texte=(), **kw):
    a = baue(list(frames), list(wake_bei), list(texte), **kw)
    a.cfg["daten_ordner"] = tmp_path
    return a


@pytest.fixture
def laufend():
    """Hauptschleife starten und nach dem Test sicher beenden."""
    gestartet = []

    def start(a):
        t = threading.Thread(target=a.starten, daemon=True)
        t.start()
        gestartet.append((a, t))

    yield start
    for a, t in gestartet:
        a.laeuft = False
        t.join(3)


def _warten(bedingung, sekunden=5.0):
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        if bedingung():
            return True
        time.sleep(0.01)
    return False


def test_ausgeschaltet_hoert_er_das_wake_word_nicht(tmp_path, laufend):
    a = _assistent(tmp_path, wake_bei=[1], texte=["Wie spät ist es?"])
    a.mikrofon_schalten(False)
    for f in _frames(_vokal(1.0)):
        a.mikro.q.put(f)
    laufend(a)
    assert _warten(a.mikro.q.empty)
    assert _warten(lambda: a.leds.verlauf[-1:] == ["stumm"])
    assert a.wakeword.n == 0 and a.zustand == "bereit" and a.gehirn.fragen_liste == []

    a.mikrofon_schalten(True)
    for f in _frames(_vokal(0.5)):
        a.mikro.q.put(f)
    assert _warten(lambda: a.wakeword.n == 1 and a.zustand == "zuhoeren")     # hört sofort wieder


def test_ausschalten_verwirft_die_laufende_aufnahme(tmp_path, laufend):
    """Wer mitten im Satz ausschaltet, will nicht, dass der Satz noch zur Spracherkennung geht."""
    a = _assistent(tmp_path, wake_bei=[1], texte=["Geheimes"])
    a.mikro = EchtzeitMikro(_frames(_vokal(8.0)))
    laufend(a)
    assert _warten(lambda: a.zustand == "zuhoeren" and a.aufnahme.sprache_ms > 0)
    a.mikrofon_schalten(False)
    assert _warten(lambda: a.zustand == "bereit", 2)
    assert a.arbeiter is None and a.stt.texte == ["Geheimes"] and a.gehirn.fragen_liste == []
    assert _warten(lambda: a.leds.verlauf[-1] == "stumm")


def test_keine_nachfrage_wenn_ausgeschaltet(tmp_path, laufend):
    """Die Antwort wird noch gesprochen, danach geht das Mikrofon aber nicht für eine Nachfrage auf."""
    import numpy as np

    a = _assistent(tmp_path, wake_bei=[1], texte=["Wie spät ist es?"], nachfrage_s=5)
    fragen = a.gehirn.fragen

    def ausschalten_waehrend_er_denkt(text, bei_text, abbruch=None):
        a.mikrofon_schalten(False)
        return fragen(text, bei_text, abbruch)      # endet mit einer Rückfrage

    a.gehirn.fragen = ausschalten_waehrend_er_denkt
    ton = np.concatenate([_vokal(1.5), np.zeros(int(16000 * 1.5), dtype=np.int16)])
    for f in _frames(ton):
        a.mikro.q.put(f)
    laufend(a)
    assert _warten(lambda: a.gehirn.fragen_liste == ["Wie spät ist es?"])
    assert _warten(lambda: a.zustand == "bereit")
    assert a.nachfrage_erlaubt and a.leds.verlauf.count("zuhoeren") == 1
    assert any("halb drei" in t for t in a.tts.texte)


def test_keine_warnung_kein_ton_wenn_ausgeschaltet(tmp_path, laufend, monkeypatch, caplog):
    monkeypatch.setattr("assistent.__main__.MIKRO_STUMM_S", 0.1)
    a = _assistent(tmp_path)
    a.mikrofon_schalten(False)
    laufend(a)
    time.sleep(0.5)
    assert "keinen Ton" not in caplog.text
    a.mikrofon_schalten(True)
    assert _warten(lambda: "keinen Ton" in caplog.text)      # eingeschaltet gilt die Warnung wieder


def test_bleibt_ueber_den_neustart_aus(tmp_path):
    a = _assistent(tmp_path)
    a.mikrofon_schalten(False)
    neu = _assistent(tmp_path)
    neu._mikrofon_laden()
    assert neu.mikro.stumm is True
    neu.mikrofon_schalten(True)
    nochmal = _assistent(tmp_path)
    nochmal._mikrofon_laden()
    assert nochmal.mikro.stumm is False


@pytest.mark.parametrize("inhalt", [None, "", "kaputt", "[]", "{}", '{"an": null}'])
def test_ohne_lesbaren_stand_ist_es_an(tmp_path, inhalt):
    if inhalt is not None:
        (tmp_path / "mikrofon.json").write_text(inhalt, encoding="utf-8")
    a = _assistent(tmp_path)
    a._mikrofon_laden()
    assert a.mikro.stumm is False


def test_speichern_geht_nicht_trotzdem_aus(tmp_path, monkeypatch, caplog):
    def voll(*_):
        raise OSError("kein Platz")

    monkeypatch.setattr("assistent.__main__.json_schreiben", voll)
    a = _assistent(tmp_path)
    a.mikrofon_schalten(False)
    assert a.mikro.stumm is True and "nicht gespeichert" in caplog.text


def test_klingelnder_timer_hoert_auf(tmp_path):
    """Ohne Mikrofon ließe er sich per Wake Word nicht stoppen und klingelte bis zu 10 Minuten."""
    a = _assistent(tmp_path)
    a._klingeln_stopp, a._klingelt = threading.Event(), 1
    a.mikrofon_schalten(False)
    assert a._klingeln_stopp.is_set() and a.mikro.stumm is True


def test_schnittstelle(tmp_path):
    import urllib.error
    import urllib.request

    from assistent.steuerung import steuerung_starten

    a = _assistent(tmp_path)
    server = steuerung_starten(a, 0)
    adresse = f"http://127.0.0.1:{server.server_address[1]}"

    def post(daten):
        return json.loads(urllib.request.urlopen(adresse + "/mikrofon", json.dumps(daten).encode()).read())

    def an():
        return json.loads(urllib.request.urlopen(adresse + "/zustand").read())["mikrofon_an"]

    try:
        assert an() is True
        assert post({"an": False}) == {"mikrofon_an": False} and an() is False
        assert post({"an": False}) == {"mikrofon_an": False} and an() is False       # kein Hin und Her
        for falsch in ({}, {"an": "false"}, {"an": 1}, {"an": None}):
            with pytest.raises(urllib.error.HTTPError) as f:
                post(falsch)
            assert f.value.code == 400 and an() is False
        assert post({"an": True}) == {"mikrofon_an": True} and an() is True
    finally:
        server.shutdown()
