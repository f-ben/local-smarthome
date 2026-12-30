"""Schalten nur behauptet: Gemma und Qwen sagten „Das Licht ist aus“, ohne etwas aufzurufen (Log vom 28.12.2026). Dazu „Stop“ beim
klingelnden Timer, das die Musik traf."""
from __future__ import annotations

import time
from types import SimpleNamespace as N

import pytest

from assistent import schalten
from assistent.gehirn import Gehirn
from assistent.gehirn_basis import NUR_BEHAUPTET
from assistent.gehirn_saetze import AUFTRAEGE, _FRAGE, NUR_STOPP, SCHALT_AUFTRAG

from .test_lokal import _aufrufe, _text
from .test_schalten_ablauf import CFG as _CFG, L, _bauen, _ki, _sag

CFG = _CFG
WETTER_UND_LICHT = "sag mir wie das wetter wird, dann wie das wetter in vendig ist und anschließend bürolicht aus"
WETTER = "In Fleckenberg regnet es bei 6 Grad. In Venedig ist es klar bei 8 Grad."
BUERO_AUS = ("light.turn_off", {"entity_id": ["light.buro"]})


def _mit_wetter(cfg, antworten):
    g, haus, api = _bauen(cfg, antworten)
    g.werkzeuge._w_wetter = lambda **_: {"temperatur": 6}
    return g, haus, api


# ---------------------------------------------------------------- Erkennung

@pytest.mark.parametrize("satz, ja", [
    (WETTER_UND_LICHT, True), ("Bürolicht aus", True), ("Küchenrollo runter", True), ("Wann wurde das Buch veröffentlicht, auf welcher Seite", False),
    ("Schreib meine Pflichten auf", False), ("Mach eine schlichte Liste auf", False), ("Wie hell ist das Licht im Büro", False),
])
def test_als_schaltauftrag_erkannt(satz, ja):
    frage = bool(_FRAGE.search(satz))
    assert any(w == SCHALT_AUFTRAG and m.search(satz) and (b or not frage) for m, w, b in AUFTRAEGE) is ja


@pytest.mark.parametrize("satz, ja", [
    ("Wie wird das Wetter und schalte das Bürolicht aus", True), ("büro 10", True), (WETTER_UND_LICHT, True),
    ("licht büro 100", True), ("licht büro 50", True), ("llicht büro volle helligkeit", True), ("Licht Büro voll", True),
    ("Was ist 5 mal 10", False), ("Wie alt ist Kanzler 50", False), ("Ist das Bürolicht an?", False), ("Lass das Licht an", False),
    ("Wie wird das Wetter in Köln", False), ("Timer auf 10 Sekunden Hände waschen", False), ("Hallo", False),
])
def test_auftrag_irgendwo_im_satz(satz, ja):
    assert schalten.auftrag_im_satz(satz) is ja


def test_zahl_ohne_prozent_wird_geprueft():
    schalten.zahl_pruefen("licht büro 50", {"brightness_pct": 50})
    with pytest.raises(schalten.SchaltFehler):
        schalten.zahl_pruefen("licht büro 50", {"brightness_pct": 100})


@pytest.mark.parametrize("antwort, frage, ja", [
    ("Das Licht im Büro ist jetzt aus.", WETTER_UND_LICHT, True),
    ("Okay, das Bürolicht habe ich auf 100% gestellt.", "licht büro 100", True),
    ("Okay, das Bürolicht ist jetzt auf 50%.", "licht büro 50", True),
    ("Okay, das Büro-Licht habe ich auf volle Helligkeit gebracht.", "llicht büro volle helligkeit", True),
    ("Licht im Büro auf 50 Prozent gesetzt.", "licht büro 50", True),
    ("Okay, das Büro ist jetzt dunkel.", "bürolicht aus", True),
    ("Erledigt.", "bürolicht aus", True),
    ("Das Licht konnte nicht geschaltet werden.", "bürolicht aus", False),
    ("Soll ich das Licht ausschalten?", "bürolicht aus", False),
    ("Es regnet bei 6 Grad.", "wetter und bürolicht aus", False),
])
def test_behauptungen(antwort, frage, ja):
    assert bool(schalten.behauptungen(antwort, frage)) is ja


def test_auskunft_und_andere_aktion_sind_keine_behauptung():
    assert not schalten.behauptungen("Das Licht im Büro ist schon aus.", "bürolicht aus", nachgesehen=True)
    assert not schalten.behauptungen("Das Licht im Büro ist ausgeschaltet.", "bürolicht aus", nachgesehen=True)
    assert not schalten.behauptungen("Die Lautstärke ist auf 50 Prozent gestellt.", "lautstärke 50 und bürolicht aus", anderes_getan=True)


# ---------------------------------------------------------------- Ablauf

def test_wetter_und_licht_wird_wirklich_geschaltet(cfg):
    """Der letzte Logeintrag: zweimal Wetter, kein Schalten, „Das Licht im Büro ist jetzt aus.“"""
    g, haus, api = _mit_wetter(cfg, [_aufrufe(("wetter", {}), ("wetter", {"ort": "Venedig"})), _text(f"{WETTER} Das Licht im Büro ist jetzt aus."),
                                     _aufrufe(("smarthome_schalten", {"satz": "Bürolicht aus"})), _ki(L("turn_off", "Büro")), _text("Das Licht ist aus.")])
    antwort = " ".join(_sag(g, WETTER_UND_LICHT).split())
    assert haus.gesendet == [BUERO_AUS]
    assert antwort == f"{WETTER} Das Licht ist aus."            # das Wetter geht nicht verloren, nichts doppelt
    assert "noch NICHTS geschaltet" in api.anfragen[2]["messages"][-1]["content"]


def test_auch_wenn_der_satz_mit_einer_frage_beginnt(cfg):
    g, haus, _ = _mit_wetter(cfg, [_aufrufe(("wetter", {})), _text("Es regnet. Das Bürolicht ist jetzt aus."),
                                   _aufrufe(("smarthome_schalten", {"satz": "Bürolicht aus"})), _ki(L("turn_off", "Büro")), _text("Das Licht ist aus.")])
    assert " ".join(_sag(g, "Wie wird das Wetter und schalte das Bürolicht aus").split()) == "Es regnet. Das Licht ist aus."
    assert haus.gesendet == [BUERO_AUS]


def test_behauptet_es_das_modell_wieder_schaltet_das_programm(cfg):
    g, haus, _ = _mit_wetter(cfg, [_aufrufe(("wetter", {})), _text("Es regnet. Das Bürolicht ist jetzt aus."), _text("Das Bürolicht ist jetzt aus."),
                                   _ki(L("turn_off", "Büro")), _text("Das Licht ist aus.")])
    assert _sag(g, "Wie wird das Wetter und schalte das Bürolicht aus") == "Es regnet. Das Licht ist aus."
    assert haus.gesendet == [BUERO_AUS]


def test_ehrliche_antwort_und_auskunft_bleiben(cfg):
    g, haus, api = _mit_wetter(cfg, [_text("Es wurde kein Thermostat im Büro gefunden."), _text("Fünfzig.")])
    assert _sag(g, "büro 10") == "Es wurde kein Thermostat im Büro gefunden."
    assert _sag(g, "Was ist 5 mal 10") == "Fünfzig."
    assert not haus.gesendet and len(api.anfragen) == 2


def test_sieht_die_ki_nichts_zu_tun_wird_nichts_erzwungen_aber_gesagt(cfg):
    g, haus, api = _bauen(cfg, [_ki(), _text("Okay, das Bürolicht ist jetzt auf 50%.")])
    assert _sag(g, "licht büro 50").endswith(NUR_BEHAUPTET)
    assert not haus.gesendet and len(api.anfragen) == 2


def test_nur_raum_und_zahl_behauptet_wird_nachgeholt(cfg):
    g, haus, _ = _bauen(cfg, [_text("Okay, das Bürolicht ist jetzt auf 50%."), _aufrufe(("smarthome_schalten", {"satz": "Bürolicht auf 50 Prozent"})),
                              _ki(L("turn_on", "Büro", werte={"brightness_pct": 50})), _text("Das Bürolicht ist auf 50 Prozent.")])
    assert "Achtung" not in _sag(g, "büro 50")
    assert [d for d, _ in haus.gesendet] == ["light.turn_on"]


@pytest.mark.parametrize("satz, wert", [("licht büro 50", 50), ("llicht büro volle helligkeit", 100)])
def test_stufe_ohne_prozent_geht_den_kurzen_weg(cfg, satz, wert):
    g, haus, api = _bauen(cfg, [_ki(L("turn_on", "Büro", werte={"brightness_pct": wert}))])
    _sag(g, satz)
    assert [(d, w["brightness_pct"]) for d, w in haus.gesendet] == [("light.turn_on", wert)] and len(api.anfragen) == 1


class _Claude:
    """Streamt eine feste Antwort, ohne ein Werkzeug aufzurufen."""
    def __init__(self, text):
        self.text, self.messages = text, self

    def stream(self, **_):
        block = N(type="text", text=self.text)
        ereignis = N(type="content_block_delta", delta=N(type="text_delta", text=self.text))
        nachricht = N(stop_reason="end_turn", usage=N(input_tokens=1, output_tokens=1), content=[block])

        class Strom:
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: None
            __iter__ = lambda s: iter([ereignis])
            get_final_message = lambda s: nachricht
        return Strom()


def test_claude_stellt_die_falsche_behauptung_richtig(cfg):
    g, haus, _ = _bauen(cfg, [])
    c = Gehirn(cfg, g.werkzeuge, client=_Claude("Es regnet. Das Bürolicht ist jetzt aus."))
    assert _sag(c, "Wie wird das Wetter und schalte das Bürolicht aus").endswith(NUR_BEHAUPTET)
    assert not haus.gesendet and NUR_BEHAUPTET in str(c.runden[-1][-1]["content"])


# ---------------------------------------------------------------- „Stop“ beim Klingeln

@pytest.mark.parametrize("satz, ja", [
    ("stop", True), ("Stopp!", True), ("timer stop", True), ("mach den Timer aus", True), ("hör auf", True), ("ruhe", True),
    ("hör auf zu bimmeln", True), ("stopp das Gebimmel", True), ("timer stopp bitte", True),
    ("ja", False), ("ok", False), ("danke", False), ("Licht aus", False), ("Musik stopp", False), ("Timer 10 Minuten", False),
])
def test_nur_stopp(satz, ja):
    assert bool(NUR_STOPP.search(satz)) is ja


def test_stop_beendet_das_klingeln_und_nicht_die_musik(cfg):
    g, _, api = _bauen(cfg, [_text("Gut.")])
    klingelt, musik = [True], []
    g.werkzeuge.klingeln_stoppen = lambda: bool(klingelt and klingelt.pop())
    g.werkzeuge._w_musik_steuern = lambda **k: musik.append(k) or "gestoppt"
    assert _sag(g, "stop") == "Okay, das Klingeln ist aus."
    assert not api.anfragen and not musik and g.runden[-1][0]["content"] == "stop"


@pytest.mark.parametrize("satz", ["stop", "timer stop"])
def test_stop_beendet_das_klingeln_am_pc(cfg, satz):
    """„stop“ am PC löschte „0 Timer“ und hielt die Musik an, der Timer bimmelte weiter (30.12.2026)."""
    from assistent.timerliste import HandyTimer

    g, _, api = _bauen(cfg, [_text("Gut.")])
    gemeldet, gesagt = [], []
    timer = HandyTimer([{"id": "k", "name": "Tee", "dauer_s": 5, "rest_s": 0, "klingelt": True},
                        {"id": "l", "name": "Nudeln", "dauer_s": 600, "rest_s": 300}], 600, gemeldet.append, geraet="PC")
    assert g.fragen(satz, gesagt.append, handy_timer=timer) == "Okay, das Klingeln ist aus."
    assert gemeldet == [{"loeschen": ["k"]}] and not api.anfragen and [t["id"] for t in timer.timer] == ["l"]


def test_licht_aus_laesst_den_timer_klingeln(cfg):
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    gestoppt = []
    g.werkzeuge.klingeln_stoppen = lambda: gestoppt.append(1) or True
    _sag(g, "Bürolicht aus")
    assert haus.gesendet == [BUERO_AUS] and not gestoppt


def test_stopp_nach_dem_wake_word_laesst_die_musik(cfg):
    """„Alexa“ beendet das Klingeln schon selbst; das „Stopp“ danach hielt noch die Musik an."""
    from assistent.__main__ import Assistent

    a = Assistent.__new__(Assistent)
    gestoppt = []
    a.werkzeuge = N(_musik=N(stoppwort=lambda: gestoppt.append(1) or True))
    a.lautsprecher, a._klingeln_stopp, a._klingelt = N(stop=lambda: None), N(set=lambda: None), 1
    assert a.klingeln_stoppen() and not a._stoppwort_musik("Stopp") and not gestoppt
    a._klingeln_gestoppt = time.monotonic() - 60
    assert a._stoppwort_musik("Stopp") and gestoppt
