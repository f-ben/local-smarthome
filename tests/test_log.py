"""Was im Log stehen muss, damit man Fehler darin findet. Anlass: Log vom 31.12.2026 – ein Dauergeräusch hielt jede Aufnahme offen, zu
sehen war davon nur „10,6 s als Sprache erkannt“."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
import pytest

from assistent import steuerung
from assistent.__main__ import Assistent
from assistent.hoeren import Aufnahme, PegelWaechter, WakeWord, geraeusch_hinweis, pegel_bereich, pegel_db

from .test_ablauf import baue, laufen_lassen
from .test_logik import _frames, _vokal
from .test_musik import bib, musik  # noqa: F401  (Fixtures)
from .test_radio import radio  # noqa: F401
from .test_steuerung import _assistent
from .test_such_entscheid import _bauen, _fragen, _json, _text

BLOCK = 1280
CFG = {"gehirn": "lokal", "lokal": {"modell": "gemma-4-26b-a4b"}}      # für die Fixture cfg


@pytest.fixture(autouse=True)
def _alles_loggen(caplog):
    caplog.set_level(logging.INFO)


def _rauschen(pegel: float) -> np.ndarray:
    return np.full(BLOCK, int(32768 * 10 ** (pegel / 20)), dtype=np.int16)


# ---------------------------------------------------------------- Pegel

def test_pegel_in_db():
    assert pegel_db(np.zeros(BLOCK, dtype=np.int16)) == -90.0 and pegel_db(np.zeros(0, dtype=np.int16)) == -90.0
    assert pegel_db(_rauschen(-20)) == pytest.approx(-20, abs=0.2)
    grund, spitze = pegel_bereich([_rauschen(-40)] * 8 + [_rauschen(-12)] * 4)
    assert grund == pytest.approx(-40, abs=0.5) and spitze == pytest.approx(-12, abs=0.2)
    assert pegel_bereich([]) == (-90.0, -90.0)


def test_aufnahme_nennt_grundgeraeusch_und_lauteste_stelle(caplog, monkeypatch):
    a = Aufnahme(vad_modus=1, stille_ende_ms=800, max_sekunden=4)
    monkeypatch.setattr(a, "_ist_sprache", lambda f: pegel_db(f) > -30)
    a.starten(5.0)
    for f in [_rauschen(-12)] * 10 + [_rauschen(-40)] * 10:
        a.feed(f)
    assert "Ende durch 0.8s Pause · Grundgeräusch -40 dB, lauteste Stelle -12 dB" in caplog.text and not a.hoechstdauer
    a.starten(5.0)
    while a.feed(_rauschen(-12)) != "fertig":
        pass
    assert a.hoechstdauer
    a.starten(5.0)
    assert not a.hoechstdauer


@pytest.mark.parametrize("sprache_s, text, hoechstdauer, erwartet", [
    (10.6, "Hey Travis.", True, "Vermutlich Dauergeräusch: 10.6s als Sprache erkannt, verstanden nur 'Hey Travis.'"),
    (9.4, "", False, "Vermutlich Dauergeräusch: 9.4s als Sprache erkannt, verstanden nichts"),
    (13.5, "Alexa. Wie wird das weiter morgen?", True, "Vermutlich Dauergeräusch"),
    (5.4, "Hey Java", False, "Vermutlich Dauergeräusch"),
    (1.6, "Hey Jarvis, wie wird das Wetter heute?", False, ""),
    (1.4, "", False, ""),
    (12.0, "wort " * 25, True, "Aufnahme lief bis zur Höchstdauer"),
    (12.0, "wort " * 25, False, ""),
])
def test_geraeusch_hinweis(sprache_s, text, hoechstdauer, erwartet):
    hinweis = geraeusch_hinweis(sprache_s, text, hoechstdauer)
    assert hinweis.startswith(erwartet) and bool(hinweis) == bool(erwartet)


def test_dauergeraeusch_steht_nach_der_erkennung_im_log(caplog):
    a = baue([], wake_bei=[], stt_texte=["Hey Travis."])
    a._aufnahme_info = (10.6, True)
    a._durchgang(np.zeros(32000, dtype=np.int16), threading.Event())
    assert "Vermutlich Dauergeräusch: 10.6s" in caplog.text and a._aufnahme_info is None     # gilt nur für diese Aufnahme


def test_pegelwaechter_meldet_nur_spruenge(caplog, monkeypatch):
    monkeypatch.setattr(PegelWaechter, "FENSTER", 10)
    w = PegelWaechter()
    for db in [-50.0] * 10 + [-48.0] * 10 + [-30.0] * 10 + [-31.0] * 10 + [-52.0] * 9 + [-10.0]:
        w.feed(db)
    assert [r.getMessage() for r in caplog.records] == [
        "Mikrofon: Grundgeräusch -50 dB",
        "Mikrofon: Grundgeräusch jetzt -30 dB (vorher -50 dB) – es ist lauter geworden",
        "Mikrofon: Grundgeräusch jetzt -52 dB (vorher -30 dB) – es ist leiser geworden"]


# ---------------------------------------------------------------- Wake Word und Gesprächsablauf

def test_fast_erkanntes_wake_word(caplog, monkeypatch):
    w = WakeWord.__new__(WakeWord)
    w.schwelle, w._sperre_bis = 0.75, 0.0
    scores = iter([0.1, 0.5, 0.66, 0.4, 0.1,      # fast
                   0.5, 0.1,                      # gleich noch einmal: höchstens alle 5 s
                   0.9, 0.7, 0.1])                # erkannt
    monkeypatch.setattr(w, "pruefen", lambda frame: next(scores))
    treffer = [w.erkannt(None) for _ in range(10)]
    assert treffer == [False] * 7 + [True, False, False]
    assert caplog.text.count("fast erkannt") == 1 and "Wake Word fast erkannt (Score 0.66, nötig 0.75)" in caplog.text


def test_nichts_gesagt_und_wieder_bereit(caplog):
    a = baue(_frames(np.zeros(BLOCK * 60, dtype=np.int16)), wake_bei=[3], stt_texte=[])
    a.cfg["aufnahme"]["start_timeout_s"] = 0.3
    laufen_lassen(a, 1.5)
    assert "Nichts gesagt nach dem Wake Word – Grundgeräusch" in caplog.text and "Bereit – warte auf das Wake Word" in caplog.text


def test_nachfrage_steht_im_log(caplog):
    stille = np.zeros(BLOCK * 10, dtype=np.int16)
    a = baue(_frames(np.concatenate([stille, _vokal(1.6), stille, stille, stille])), wake_bei=[3], stt_texte=["Wie spät ist es?"])
    laufen_lassen(a, 4.0)
    assert "Höre ohne Wake Word weiter zu (Nachfrage" in caplog.text and "Nichts gesagt nach der Antwort" in caplog.text


@pytest.mark.parametrize("stt, erwartet", [
    ("", "Nichts verstanden"), ("Hey Jarvis", "Nur das Wake Word verstanden"), ("Stopp", "Schnellbefehl: Stoppwort, ohne KI beantwortet (keine Musik"),
])
def test_warum_keine_antwort_kam(caplog, stt, erwartet):
    a = baue([], wake_bei=[], stt_texte=[stt])
    a.cfg["wakeword"]["modell"], a._mit_wakeword = "hey_jarvis", True
    a._durchgang(np.zeros(32000, dtype=np.int16), threading.Event())
    assert erwartet in caplog.text and a.gehirn.fragen_liste == []


def test_stummes_mikrofon_wird_einmal_gemeldet(caplog, monkeypatch):
    monkeypatch.setattr("assistent.__main__.MIKRO_STUMM_S", 0.2)
    a = baue([], wake_bei=[], stt_texte=[])
    t = threading.Thread(target=a.starten, daemon=True)
    t.start()
    time.sleep(0.8)
    a.mikro.q.put(np.zeros(BLOCK, dtype=np.int16))
    time.sleep(0.15)
    a.laeuft = False
    t.join(2)
    assert caplog.text.count("keinen Ton") == 1 and "Mikrofon liefert wieder Ton" in caplog.text


def test_beenden_steht_im_log(caplog):
    a = baue([], wake_bei=[], stt_texte=[])
    Assistent.beenden(a)
    assert "Assistent wird beendet" in caplog.text


# ---------------------------------------------------------------- Musik

def test_musik_start_pause_titel_und_ende(musik, caplog):  # noqa: F811
    musik.abspielen("Queen")
    musik.titel_melden()
    musik.titel_melden()                    # derselbe Titel: nicht noch einmal
    assert caplog.text.count("Musik: jetzt ") == 1 and "(1 von 3)" in caplog.text
    musik.steuern("naechstes")
    musik.titel_melden()
    assert "(2 von 3)" in caplog.text
    musik.assistent_beginnt()
    musik.assistent_fertig()
    musik.steuern("pause")
    musik.titel_melden()
    musik.steuern("weiter")
    musik.steuern("stopp")
    zeilen = [r.getMessage() for r in caplog.records]
    for anfang in ("Musik pausiert für das Gespräch: ", "Musik läuft nach dem Gespräch: ", "Musik pausiert: ", "Musik läuft weiter: ",
                   "Musik gestoppt: "):
        assert sum(z.startswith(anfang) and "(2 von 3)" in z for z in zeilen) == 1, anfang
    assert "lief seit " in caplog.text
    caplog.clear()
    musik.beenden()
    assert caplog.text == ""                # lief nichts mehr
    musik.abspielen("Queen")
    musik.beenden()
    assert "Musik aus, das Programm wird beendet" in caplog.text


def test_radio_start_und_stopp(radio, caplog):  # noqa: F811
    radio.radio_abspielen(radio.ids[0])
    radio.steuern("stopp")
    assert "Radio: verbinde mit SWR3" in caplog.text and "Radio: SWR3 läuft (verbunden nach" in caplog.text
    assert "Musik gestoppt: Radio SWR3, lief seit" in caplog.text


# ---------------------------------------------------------------- App und Gehirn

def test_app_schnellbefehl_und_zeiten(tmp_path, caplog):
    a = _assistent(tmp_path)
    steuerung.fragen(a, "Mach alle Lichter aus.", False, lambda e, d: None, kachel=True)
    assert "App, Schnellbefehl: Mach alle Lichter aus." in caplog.text and "Zeiten (App): erstes Wort nach" in caplog.text
    caplog.clear()
    steuerung.fragen(a, "Hallo", False, lambda e, d: None)
    assert "App: Hallo" in caplog.text


@pytest.mark.such_entscheid
def test_einordnung_statt_vorentscheidung(cfg, monkeypatch, caplog):
    g, _, _ = _bauen(cfg, monkeypatch, [_text("Mach ich."), _text("Mach ich."), _text("Mach ich.")])
    _fragen(g, "Such mir ein Rezept für Gulasch")
    assert "Einordnung: Auftrag für websuche" in caplog.text and "Suche nötig?" not in caplog.text
    caplog.clear()
    g, _, _ = _bauen(cfg, monkeypatch, [_json({"thema": "anderes", "suche": None}), _text("Hallo!")])
    _fragen(g, "Wie geht es dir?")
    assert "Einordnung" not in caplog.text and "Suche nötig? nein" in caplog.text


def test_leere_antwort_nennt_die_token_grenze(cfg, monkeypatch, caplog):
    leer = _text("").replace(b'"stop"', b'"length"')
    assert b'"length"' in leer
    g, _, _ = _bauen(cfg, monkeypatch, [leer, _text("Hallo!")])
    _fragen(g, "Hallo")
    assert "Tokens war erreicht" in caplog.text
