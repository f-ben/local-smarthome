"""Das Schalten darf auf kein bestimmtes Haus zugeschnitten sein: Räume, Abkürzungen, Hersteller-Vorsilben und Zweitnamen
kommen aus Home Assistant, nicht aus dem Code (assistent/schalten.py, assistent/ha_live.py)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from assistent import schalten
from assistent.config import STANDARD, _mischen
from assistent.schalten import SchaltFehler, _Haus, planen
from assistent.ha_live import HaLive
from assistent.werkzeuge import Werkzeuge

from .haus_nachbau import Haus
from .haus_zwei import HausZwei

REGISTRIERUNG = Werkzeuge._registrierung        # conftest.py ersetzt sie in jedem Test


def g(entity_id, name, bereich="", **mehr):
    return {"entity_id": entity_id, "name": name, "zustand": "on", "bereich": bereich, "etage": "", "klasse": "", "mitglieder": [], **mehr}


def ids(liste, satz, **aktion):
    plan = planen([aktion], liste, satz)
    return sorted(e for s in plan.schritte for e in s.ids)


def test_im_code_stehen_keine_woerter_aus_einem_bestimmten_haus():
    text = Path(schalten.__file__).read_text(encoding="utf-8")
    fest = set(schalten._SYNONYME) | set(schalten._GATTUNG) | schalten._FUELL
    assert not fest & {"wozi", "schlazi", "kizi", "hwr", "ip", "tasmota", "shelly", "zigbee"}
    assert "_EINZELDING" not in text


@pytest.mark.parametrize("kurz, lang", [("wozi", "wohnzimmer"), ("schlazi", "schlafzimmer"), ("arbzi", "arbeitszimmer"),
                                        ("az", "arbeitszimmer"), ("hwr", "hauswirtschaftsraum")])
def test_abkuerzungen_werden_aus_den_raeumen_abgeleitet(kurz, lang):
    assert schalten._ausgeschrieben(kurz, frozenset({lang, "diele"})) == lang
    assert schalten._ausgeschrieben(lang, frozenset({kurz, "diele"})) == kurz       # der Raum selbst heißt „HWR“
    assert schalten._ausgeschrieben(kurz, frozenset({"diele"})) == kurz             # so einen Raum gibt es hier nicht


def test_mehrdeutige_abkuerzung_wird_nicht_geraten():
    assert schalten._ausgeschrieben("sz", frozenset({"schlafzimmer", "spielzimmer"})) == "sz"


def test_haeufiger_namensanfang_zaehlt_nicht_zum_namen():
    haus = _Haus(HausZwei().geraete())
    assert haus.w("Shelly Zigbee") <= haus.vorspann and haus.heisst("switch.p2", haus.w("Drucker"))
    assert "deck" not in _Haus([g(f"light.{r}", f"Decke {r}", r) for r in ("Bad", "Diele")]).vorspann


def test_haeufiger_anfang_bleibt_trotzdem_suchbar():
    """„Decke Bad, Decke Diele, Decke Küche“: Das ist kein Hersteller, die Deckenlampe muss man weiter finden."""
    geraete = [g(f"light.{i}", f"{n} {r}", r) for i, (n, r) in enumerate(
        (n, r) for r in ("Bad", "Diele", "Küche") for n in ("Decke", "Regal"))]
    assert ids(geraete, "Deckenlampe in der Diele aus", domain="light", dienst="turn_off", bereiche=["Diele"],
               geraete=["Deckenlampe"]) == ["light.2"]


@pytest.mark.parametrize("satz, domain, erwartet", [
    ("Aquarium aus", "switch", ["switch.p1"]), ("Teekocher ausschalten", "switch", ["switch.p6"]),
    ("Beamer aus", "media_player", ["media_player.m1"]), ("Turmlüfter aus", "fan", ["fan.f1"]),
])
def test_vergessener_geraetename_kommt_aus_dem_satz(satz, domain, erwartet):
    """Die KI ließ den Namen weg und schrieb „alle“. Früher half eine feste Liste (Fernseher, Pumpe …), jetzt die echten Namen."""
    assert ids(HausZwei().geraete(), satz, domain=domain, dienst="turn_off", alle=True) == erwartet


def test_einziger_ventilator_braucht_keinen_namen():
    geraete = [g("fan.x", "Dyson"), g("switch.y", "Radio")]
    assert ids(geraete, "Mach den Ventilator an", domain="fan", dienst="turn_on", alle=True) == ["fan.x"]


@pytest.mark.parametrize("satz", ["Fahr die Markise raus", "Markise einfahren", "Hol die Markise rein"])
def test_markise_geht_den_kurzen_weg(satz):
    """Über den langen Weg sprach Nemotron den Werkzeugnamen aus, statt zu schalten (24.12.2026)."""
    assert schalten.nur_schalten(satz)


def test_unbekanntes_geraet_schaltet_nichts():
    with pytest.raises(SchaltFehler):
        ids(HausZwei().geraete(), "Rasenmäher aus", domain="switch", dienst="turn_off", alle=True)


def test_lieber_nicht_laesst_sich_nicht_mit_einer_leeren_ausnahme_umgehen():
    aktion = {"domain": "light", "dienst": "turn_off", "bereiche": ["Badezimmer"], "alle": True}
    for ausser in (["Licht"], ["alle Lampen"], []):
        with pytest.raises(SchaltFehler, match="schalte nichts"):
            schalten.gesagt_pruefen("Mach das Licht im Bad lieber nicht aus", [{**aktion, "ausser": ausser}])
    schalten.gesagt_pruefen("Mach im Bad das Licht aus, die Spiegellampe lieber nicht", [{**aktion, "ausser": ["Spiegellampe"]}])


# ---------------------------------------------------------------- Aliase

@pytest.mark.parametrize("raum", ["Stube", "Wohnzimmer"])       # die KI darf den Raum oder seinen Alias schreiben
def test_alias_eines_raums(raum):
    satz = "Licht im Wohnzimmer aus"
    assert ids(HausZwei().geraete(), satz, domain="light", dienst="turn_off", bereiche=[raum], alle=True) == ["light.s1", "light.s2", "light.s3"]
    assert "Wohnzimmer" in schalten.raumliste(HausZwei().geraete())


def test_alias_eines_geraets_und_als_ausnahme():
    haus = HausZwei().geraete()
    assert ids(haus, "Mondlampe aus", domain="light", dienst="turn_off", geraete=["Mondlampe"]) == ["light.s1"]
    assert ids(haus, "In der Stube alles Licht aus außer der Mondlampe", domain="light", dienst="turn_off", bereiche=["Stube"],
               alle=True, ausser=["Mondlampe"]) == ["light.s2", "light.s3"]


def test_zusammengesetztes_wort_mit_raum_alias():
    """„Bürotür“ wird in „Büro Tür“ getrennt, auch wenn der Raum nur als Alias so heißt."""
    geraete = [g("cover.a", "Rollo Tür", "Arbeitszimmer", bereich_aliase=["Büro"]), g("cover.b", "Rollo Fenster", "Arbeitszimmer", bereich_aliase=["Büro"])]
    assert ids(geraete, "Rollo an der Bürotür zu", domain="cover", dienst="close_cover", geraete=["Rollo Bürotür"]) == ["cover.a"]


def test_echter_raum_geht_vor_alias():
    geraete = [g("light.a", "A", "Stube", bereich_aliase=["Salon"]), g("light.b", "B", "Salon")]
    assert ids(geraete, "Licht im Salon aus", domain="light", dienst="turn_off", bereiche=["Salon"], alle=True) == ["light.b"]


def test_aliase_landen_frisch_in_der_geraeteliste(tmp_path, monkeypatch):
    c = _mischen(STANDARD, {"homeassistant": {"url": "http://ha.invalid", "token": "t"}})
    c["daten_ordner"] = tmp_path
    w = Werkzeuge(c, ansage=print)
    aufrufe, name = [], "Mondlampe"
    monkeypatch.setattr(w, "_ha", lambda *a, **k: json.dumps([g("light.a", "Kugel", "Stube")]))
    monkeypatch.setattr(w, "_registrierung", lambda ids: aufrufe.append(ids) or {
        "eintraege": {"light.a": {"kennung": "k1", "geraet": "g1", "integration": "hue"}},
        "geraete": {"light.a": [name]}, "bereiche": {"Stube": ["Wohnzimmer"]}, "etagen": {}})
    a = w.schaltgeraete()[0]
    assert (a["aliase"], a["bereich_aliase"], a["integration"]) == (["Mondlampe"], ["Wohnzimmer"], "hue")
    name = "Vollmond"       # in Home Assistant geändert: gilt beim nächsten Satz, nicht erst nach 10 Minuten
    assert w.schaltgeraete()[0]["aliase"] == ["Vollmond"] and aufrufe == [["light.a"]] * 2


def test_ohne_registrierung_wird_nichts_geschaltet(tmp_path, monkeypatch):
    """Ohne sie ist nicht zu sehen, was freigegeben ist."""
    c = _mischen(STANDARD, {"homeassistant": {"url": "http://ha.invalid", "token": "t"}})
    c["daten_ordner"] = tmp_path
    w = Werkzeuge(c, ansage=print)
    monkeypatch.setattr(Werkzeuge, "_registrierung", REGISTRIERUNG)
    w._live = HaLive("http://ha.invalid", "t", verbinden=lambda *a: (_ for _ in ()).throw(OSError("weg")))
    gesendet = []
    monkeypatch.setattr(w, "_ha", lambda m, pfad, **k: gesendet.append(pfad) or json.dumps([g("light.a", "Kugel", "Stube")]))
    e, _ = w.smarthome_schalten([{"domain": "light", "dienst": "turn_off", "geraete": ["Kugel"]}], "Kugel aus")
    assert e["sagen"] == "Ich erreiche Home Assistant gerade nicht." and gesendet == ["/api/template"]


def test_erstes_haus_versteht_seine_abkuerzungen_weiter():
    haus = _Haus(Haus().geraete())
    assert haus.w("WoZi") == haus.w("Wohnzimmer") and haus.w("SchlaziDeck") == haus.w("Schlafzimmer Deck")
    assert "tasmota" in haus.vorspann
