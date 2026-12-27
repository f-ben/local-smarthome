"""Freigaben (assistent/freigaben.py): Welche Stufe gilt, und was passiert mit einer fehlenden oder beschädigten Datei?"""
from __future__ import annotations

import json

import pytest

from assistent import freigaben
from assistent.freigaben import Beschaedigt, Freigaben, einordnen


@pytest.fixture(autouse=True)
def _wie_ausgeliefert(monkeypatch):
    monkeypatch.setattr(freigaben, "GRUND", "lesen")        # die übrigen Tests laufen mit „alles erlaubt“, siehe conftest.py


@pytest.fixture
def f(tmp_path):
    return Freigaben(tmp_path / "freigaben.json")


def setzen(f, **ebenen):
    e = f.speichern({ebene: {k: {"stufe": s} for k, s in d.items()} for ebene, d in ebenen.items()})
    assert e.get("ok"), e


def g(e, integration="hue", geraet="", kennung="", **mehr):
    return {"entity_id": e, "integration": integration, "geraet": geraet, "kennung": kennung or "k_" + e, **mehr}


def test_ohne_einstellung_ist_alles_nur_lesbar(f):
    assert f.stufe(g("light.a")) == "lesen" and f.leer() and not f.verbietet()


def test_die_genauere_einstellung_gewinnt_in_beide_richtungen(f):
    setzen(f, integration={"hue": "erlaubt", "tasmota": "lesen", "reolink": "verboten"}, geraet={"bruecke": "lesen", "tv": "erlaubt"},
           entitaet={"k_switch.eins": "erlaubt", "k_light.zwei": "verboten"})
    assert f.stufe(g("light.a")) == "erlaubt"
    assert f.stufe(g("switch.x", geraet="bruecke")) == "lesen"
    assert f.stufe(g("switch.eins", geraet="bruecke")) == "erlaubt"
    assert f.stufe(g("light.zwei")) == "verboten"
    assert f.stufe(g("switch.tv", "tasmota", "tv")) == "erlaubt" and f.stufe(g("switch.pumpe", "tasmota", "pumpe")) == "lesen"
    assert f.stufe(g("camera.tuer", "reolink")) == "verboten" and f.stufe(g("switch.neu", "nibe_heatpump")) == "lesen"
    assert not f.leer() and f.verbietet()


def test_neuer_name_aendert_nichts_neues_geraet_schon(f):
    setzen(f, entitaet={"fest1": "erlaubt"}, integration={"hue": "erlaubt"}, geraet={"alt": "lesen"})
    assert f.stufe(g("switch.alter_name", "tasmota", kennung="fest1")) == f.stufe(g("switch.neuer_name", "tasmota", kennung="fest1")) == "erlaubt"
    assert f.stufe(g("light.a", geraet="alt")) == "lesen" and f.stufe(g("light.a", geraet="anderes")) == "erlaubt"


def test_nicht_eingetragene_entitaet_gilt_ueber_ihren_namen(f):
    setzen(f, entitaet={"light.yaml": "erlaubt"})
    assert f.stufe({"entity_id": "light.yaml"}) == "erlaubt" and f.stufe({"entity_id": "light.andere"}) == "lesen"


@pytest.mark.parametrize("wer", [g("script.a", "script"), g("switch.sauger", "template"), g("scene.leer")])
def test_unbekannter_inhalt_nur_mit_eigener_freigabe(f, wer):
    setzen(f, integration={"script": "erlaubt", "template": "erlaubt", "hue": "erlaubt"})
    assert f.stufe(wer) == "lesen"
    setzen(f, entitaet={wer["kennung"]: "erlaubt"})
    assert f.stufe(wer) == "erlaubt"
    setzen(f, integration={wer["integration"]: "verboten"})
    assert f.stufe(wer) == "verboten"


def test_gruppen_und_szenen_brauchen_jedes_mitglied(f):
    setzen(f, integration={"hue": "erlaubt"}, entitaet={"k_light.b": "lesen"})
    haus = {x["entity_id"]: x for x in (
        g("light.a"), g("light.b"), g("light.c"), g("light.raum", mitglieder=["light.a", "light.b"]), g("light.gut", mitglieder=["light.a", "light.c"]),
        g("light.gruppe", "group", mitglieder=["light.a", "light.c"]), g("light.aussen", "group", mitglieder=["light.raum"]),
        g("light.weg", mitglieder=["light.a", "light.geloescht"]), g("light.fremd", mitglieder=["light.a", "lock.tuer"]),
        g("scene.gut", inhalt=["light.a"]), g("scene.schlecht", inhalt=["light.a", "light.b"]), g("light.kreis", mitglieder=["light.kreis", "light.a"]))}
    einordnen(haus, f, gibt_es_nicht={"light.geloescht"})
    assert {e for e, x in haus.items() if x["darf"]} == {
        "light.a", "light.c", "light.gut", "light.gruppe", "light.weg", "scene.gut", "light.kreis"}


def test_gilt_sofort_und_in_einem_anderen_programm(f, tmp_path):
    anderer = Freigaben(tmp_path / "freigaben.json")        # das Webinterface ist ein eigener Prozess
    assert f.stufe(g("light.a")) == "lesen"
    setzen(anderer, integration={"hue": "erlaubt"})
    assert f.stufe(g("light.a")) == "erlaubt"
    setzen(anderer, integration={"hue": "verboten"})
    assert f.stufe(g("light.a")) == "verboten"


@pytest.mark.parametrize("inhalt", ["", "{", "[]", "null", '{"integration": {"hue": {"stufe": "vielleicht"}}}', '{"integration": {"hue": "erlaubt"}}',
                                    '{"integration": []}', '{"integration": {"hue": {"stufe": "erlaubt"}}, "neu": {}}'])
def test_beschaedigte_datei_gibt_nichts_frei(f, inhalt):
    f.datei.write_text(inhalt, encoding="utf-8")
    if inhalt == '{"integration": []}':     # eine leere Liste ist harmlos
        assert f.stufe(g("light.a")) == "lesen"
        return
    for _ in range(2):
        with pytest.raises(Beschaedigt):
            f.stufe(g("light.a"))
    u = f.uebersicht()
    assert "beschädigt" in u["warnung"] and not any(u["einstellungen"].values())
    assert f.speichern({"integration": {"hue": {"stufe": "erlaubt"}}}, u["stand"])["ok"]        # im Webinterface reparierbar
    assert f.stufe(g("light.a")) == "erlaubt"


def test_nicht_ueberschreiben_was_ein_anderer_gespeichert_hat(f):
    stand = f.uebersicht()["stand"]
    setzen(f, integration={"hue": "erlaubt"})
    e = f.speichern({"integration": {"hue": {"stufe": "verboten"}}}, stand)
    assert e["veraltet"] and "woanders geändert" in e["fehler"] and f.stufe(g("light.a")) == "erlaubt"


def test_ungueltiges_wird_nicht_gespeichert(f):
    setzen(f, integration={"hue": "erlaubt"})
    for falsch in (None, [], {"integration": {"hue": {"stufe": "ja"}}}, {"integration": {"": {"stufe": "erlaubt"}}}, {"geraete": {}}):
        assert "fehler" in f.speichern(falsch)
    assert json.loads(f.datei.read_text(encoding="utf-8"))["integration"] == {"hue": {"stufe": "erlaubt", "name": ""}}
