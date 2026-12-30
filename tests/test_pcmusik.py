"""Musik per Chat aus der Windows-App: gespielt wird am PC, der Pi bekommt nur das Ergebnis (pcmusik.py)."""
from __future__ import annotations

import json
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from assistent import pcmusik  # noqa: E402
from assistent.gehirn_basis import GehirnBasis  # noqa: E402
from assistent.musik import wunsch  # noqa: E402
from assistent.werkzeuge import Werkzeuge  # noqa: E402
from test_app_api import anfrage, koppeln, pi  # noqa: E402,F401
from test_steuerung import _ereignisse  # noqa: E402


class PC:
    """Die App: nimmt Aufrufe an und meldet das Ergebnis zurück."""

    def __init__(self, text="Spiele Musik von Queen (3 Titel)."):
        self.text, self.aufrufe = text, []

    def __call__(self, daten):
        self.aufrufe.append((daten["werkzeug"], daten["eingabe"]))
        if self.text is not None:
            assert pcmusik.antwort_annehmen(daten["id"], self.text)


class _KeineMusikHier:
    def __getattr__(self, name):
        raise AssertionError("Am Pi darf nichts spielen: " + name)


@pytest.fixture
def gehirn(cfg):
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w._musik = _KeineMusikHier()
    g = GehirnBasis(cfg, w, cfg["claude"], websuche=False)
    g.app = True
    return g


def test_musik_spielt_am_pc_und_nicht_hier(gehirn):
    pc = PC()
    gehirn._pc_musik = pcmusik.PcMusik({"stand": "Musik läuft: Abba"}, pc, threading.Event())
    assert gehirn._ausfuehren("musik_abspielen", {"suche": "Queen"}) == pc.text
    gehirn._ausfuehren("musik_steuern", {"aktion": "pause"})
    gehirn._ausfuehren("lautstaerke_setzen", {"prozent": 30})
    assert pc.aufrufe == [("musik_abspielen", {"suche": "Queen"}), ("musik_steuern", {"aktion": "pause"}),
                          ("musik_steuern", {"aktion": "lautstaerke", "wert": 30})]


def test_stand_jetzt_nennt_die_musik_am_pc(gehirn):
    gehirn._frage_jetzt = "mach lauter"
    gehirn.werkzeuge.lautsprecher = type("L", (), {"lautstaerke": 77})()
    gehirn._pc_musik = pcmusik.PcMusik({"stand": "Musik läuft: Abba"}, PC(), threading.Event())
    assert "Musik läuft: Abba" in gehirn._kontext() and "77" not in gehirn._kontext()


@pytest.mark.parametrize("werkzeug", ["musik_steuern", "musik_abspielen", "lautstaerke_setzen"])
def test_geplante_musik_wird_abgelehnt(gehirn, werkzeug):
    """Der Plan liefe auf dem Pi und spielte dort."""
    gehirn._pc_musik = pcmusik.PcMusik({}, PC(), threading.Event())
    plan = {"sekunden": 600, "aktionen": [{"werkzeug": werkzeug, "eingabe": {"aktion": "stopp"}}]}
    assert gehirn._ausfuehren("aktion_planen", plan) == pcmusik.NICHT_PLANBAR and not gehirn.werkzeuge.timer


def test_pc_antwortet_nicht():
    m = pcmusik.PcMusik({}, PC(None), threading.Event(), warten_s=0.3)
    assert m.ausfuehren("musik_steuern", {"aktion": "pause"}) == pcmusik.KEINE_ANTWORT
    assert not pcmusik._offen and not pcmusik.antwort_annehmen("weg", "zu spät")


def test_app_weg_wartet_nicht_weiter():
    abbruch = threading.Event()
    m = pcmusik.PcMusik({}, lambda d: abbruch.set(), abbruch, warten_s=60)
    assert m.ausfuehren("musik_steuern", {"aktion": "pause"}) == pcmusik.KEINE_ANTWORT


def test_wunsch_bereinigt():
    assert wunsch("auto", "auto") == wunsch("egal", None) == ("", "alles")
    assert wunsch(" Queen ", "Kuenstler") == ("Queen", "kuenstler")


class _MusikGehirn:
    def __init__(self):
        self.bekommen = {}

    def gedaechtnis(self):
        return {"runden": 1, "rest_s": 9}

    def fragen(self, text, bei_text, abbruch=None, bei_bildern=None, bei_videos=None, handy_timer=None, pc_musik=None):
        self.bekommen = {"handy_timer": handy_timer, "pc_musik": pc_musik}
        if pc_musik is None:
            return "hier"
        handy_timer.ausfuehren("timer_stellen", {"sekunden": 60, "name": "Tee"})
        return pc_musik.ausfuehren("musik_abspielen", {"suche": "Queen"}) + " " + handy_timer.kontext()


def test_ganzer_weg_ueber_das_webinterface(pi):  # noqa: F811
    """Frage stellen, währenddessen das Ergebnis des PCs melden, wie es die App tut."""
    basis, admin, _, a = pi
    a._app_gehirn = _MusikGehirn()
    token = koppeln(basis, admin, "PC")
    assert anfrage(basis, "/api/app/status", token=token)[1]["pc_musik"] is True
    req = urllib.request.Request(basis + "/api/app/fragen", json.dumps(
        {"text": "Spiel Queen", "handy_timer": [], "pc_musik": {"stand": "Musik läuft: Abba"}}).encode(),
        {"X-Assistent": "1", "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    roh = ""
    with urllib.request.urlopen(req, timeout=10) as r:
        for zeile in r:
            roh += zeile.decode()
            if zeile.startswith(b"data:") and b'"werkzeug"' in zeile:
                d = json.loads(zeile[5:])
                assert d["werkzeug"] == "musik_abspielen" and d["eingabe"] == {"suche": "Queen"}
                assert anfrage(basis, "/api/app/pc_musik", {"id": d["id"], "text": "Spiele Queen."}, token=token)[1] == {"ok": True}
    e = dict(_ereignisse(roh))
    assert "Spiele Queen." in e["fertig"]["antwort"] and "Laufende Timer auf dem PC: Tee" in e["fertig"]["antwort"]
    assert a._app_gehirn.bekommen["pc_musik"].stand == "Musik läuft: Abba"
    assert anfrage(basis, "/api/app/pc_musik", {"id": "x", "text": ""})[0] == 401


def test_ohne_das_feld_bleibt_alles_wie_bisher(pi):  # noqa: F811
    basis, admin, _, a = pi
    a._app_gehirn = _MusikGehirn()
    anfrage(basis, "/api/app/fragen", {"text": "Spiel Queen"}, token=koppeln(basis, admin))
    assert a._app_gehirn.bekommen == {"handy_timer": None, "pc_musik": None}


def test_beide_gehirne_reichen_es_weiter():
    """Die Signaturen beider Gehirne: ein vergessener Parameter fiele sonst erst auf dem Pi auf."""
    from assistent.gehirn_claude import Gehirn as GehirnClaude
    from assistent.gehirn_lokal import GehirnLokal
    for klasse in (GehirnClaude, GehirnLokal):
        g = klasse.__new__(klasse)
        g._lock = threading.Lock()
        g._frage_beginnen = lambda *a: "ok" if a[-1] == "pc" else "fehlt"
        assert g.fragen("x", lambda t: None, pc_musik="pc") == "ok"
