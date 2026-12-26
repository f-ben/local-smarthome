"""Schalten in Version 2 vom gesprochenen Satz bis zu Home Assistant: kurzer Weg, Rückfrage, Trockenmodus, geplante Aktionen.
Das Modell ist eine Attrappe (die Antworten stehen im Test), das Haus ist nachgebaut."""
from __future__ import annotations

import json
import time

import httpx
import pytest

from assistent.config import STANDARD, _mischen
from assistent.gehirn import Gehirn, GehirnLokal
from assistent.werkzeuge import Trockenmodus, Werkzeuge

from .haus_nachbau import Haus
from .test_kleine_modelle import _antwort
from .test_lokal import Attrappe, _aufrufe, _text


@pytest.fixture
def cfg(tmp_path):
    c = _mischen(STANDARD, {"gehirn": "lokal", "lokal": {"modell": "Qwen4-35B-NVFP4"}})
    c["daten_ordner"] = tmp_path
    c["websuche"]["anbieter"] = "aus"
    c["homeassistant"].update(url="http://ha.invalid", token="t")
    return c


def _ki(*aktionen):
    return _antwort(json.dumps({"aktionen": list(aktionen)}, ensure_ascii=False))


def L(dienst, *raeume, **mehr):
    return {"domain": "light", "dienst": dienst, "bereiche": list(raeume), **({} if "geraete" in mehr else {"alle": True}), **mehr}


ALLE_ROLLOS_ZU = {"domain": "cover", "dienst": "close_cover", "alle": True}


def _bauen(cfg, antworten):
    haus, api = Haus(), Attrappe(antworten)
    cfg["lokal"]["url"] = api.url
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(haus.http))
    w._warten = lambda s: None
    return GehirnLokal(cfg, w), haus, api


def _sag(g, satz):
    gesagt = []
    g.fragen(satz, gesagt.append)
    return "".join(gesagt).strip()


# ---------------------------------------------------------------- kurzer Weg

def test_kurzer_weg_eine_kleine_anfrage_ein_aufruf_ein_ton(cfg):
    g, haus, api = _bauen(cfg, [_ki(L("turn_off", "Badezimmer", ausser=["Spiegellampe"])), _text("Gern.")])
    assert _sag(g, "Licht im Bad aus, außer der Spiegellampe") == "" and g.quittung
    assert haus.gesendet == [("light.turn_off", {"entity_id": ["light.badstrip1", "light.badstrip2"]})]
    a = api.anfragen[0]
    assert "tools" not in a and a["messages"][-1]["content"] == "Licht im Bad aus, außer der Spiegellampe"
    assert "Badezimmer" in a["messages"][0]["content"] and a["stream"] is False      # Raumliste steht im Prompt
    # Der Verlauf ist vollständig, die nächste Frage läuft wie immer
    assert _sag(g, "Danke dir") == "Gern."
    assert [m["role"] for m in api.anfragen[1]["messages"]] == ["system", "user", "assistant", "tool", "assistant", "user"]


@pytest.mark.parametrize("satz", ["Mach das Licht im Büro in 10 Minuten aus", "Licht im Büro aus und spiel Musik",
                                  "Ist das Licht im Büro an?", "Wie spät ist es?"])
def test_anderes_geht_den_normalen_weg(cfg, satz):
    g, haus, api = _bauen(cfg, [_text("Welches meinst du?")])
    _sag(g, satz)
    assert "tools" in api.anfragen[0] and not haus.gesendet


def test_kein_auftrag_erkannt_dann_antwortet_das_modell_ohne_zwang(cfg):
    g, haus, api = _bauen(cfg, [_ki(), _text("Okay, es bleibt an.")])
    assert _sag(g, "Mach das Licht im Bad lieber nicht aus") == "Okay, es bleibt an."
    assert not haus.gesendet and len(api.anfragen) == 2


def test_falsche_absicht_bekommt_genau_einen_zweiten_versuch_mit_grund(cfg):
    g, haus, api = _bauen(cfg, [_ki(L("turn_off", "Wohnzimmer")), _ki(L("turn_off", "Wohnzimmer", ausser=["Stehlampe"]))])
    _sag(g, "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe")
    assert "light.wozi_stehpampe" not in haus.beruehrt and haus.gesendet
    assert [m["role"] for m in api.anfragen[1]["messages"]] == ["system", "user", "assistant", "user"]
    assert "Ausnahme" in api.anfragen[1]["messages"][-1]["content"]


def test_vergessener_teil_wird_im_zweiten_versuch_nachgeholt(cfg):
    kaffee = {"domain": "switch", "dienst": "turn_off", "geraete": ["Kaffeemaschine"]}
    g, haus, api = _bauen(cfg, [_ki(kaffee), _ki(kaffee, L("turn_off", "Küche"))])
    assert _sag(g, "Kaffeemaschine und Küchenlicht aus") == "" and g.quittung
    assert "Küchenlicht" in api.anfragen[1]["messages"][-1]["content"]
    assert sorted(d for d, _ in haus.gesendet) == ["light.turn_off", "switch.turn_off"]


def test_zweimal_falsch_schaltet_nichts_und_sagt_es(cfg):
    falsch = _ki(L("turn_off", "Wohnzimmer"))
    g, haus, api = _bauen(cfg, [falsch, falsch])
    assert "nichts geschaltet" in _sag(g, "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe")
    assert not haus.gesendet and not g.quittung


def test_umformulierter_satz_wird_gegen_das_gesagte_geprueft(cfg):
    """Das Modell ließ beim Umformulieren die Ausnahme weg (Nemotron E4B, 24.12.2026): Dann ging die Stehlampe mit aus."""
    g, haus, _ = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Schalte im Wohnzimmer alle Lichter aus"})),
                              _ki(L("turn_off", "Wohnzimmer")), _ki(L("turn_off", "Wohnzimmer", ausser=["Stehlampe"]))])
    g._direkt_schalten = lambda text: []
    _sag(g, "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe")
    assert haus.gesendet and "light.wozi_stehpampe" not in haus.beruehrt


def test_auf_eine_frage_wird_nie_geschaltet(cfg):
    """Ornith schaltete auf „Ist das Licht im Büro noch an?“ das Licht aus (24.12.2026)."""
    g, haus, _ = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Schalte das Licht im Büro aus"})), _text("Ja, es ist an.")])
    assert _sag(g, "Ist das Licht im Büro noch an?") == "Ja, es ist an."
    assert not haus.gesendet


NICHTS = "Das Schalten hat nicht geklappt, es wurde nichts geschaltet."


def test_verhoerter_auftrag_endet_mit_nichts_geschaltet(cfg):
    """„haben im Bad auf weiß“: sieben gesperrte Versuche, am Ende „Ich setze sie alle auf weiß.“ (24.12.2026)"""
    versuch = _aufrufe(("smarthome_schalten", {"satz": "Stelle die Lichter im Bad auf weiß"}))
    g, haus, api = _bauen(cfg, [versuch, versuch, _text("Ich setze sie alle auf weiß.")])
    assert _sag(g, "haben im Bad auf weiß") == "Das klang für mich wie eine Frage, deshalb habe ich nichts geschaltet."
    assert not haus.gesendet and len(api.anfragen) == 2 and not g.quittung


@pytest.mark.parametrize("antwort, erwartet", [
    ("Erledigt, das Licht ist blau.", "Erledigt, das Licht ist blau. " + NICHTS),
    ("Das Licht konnte ich nicht einschalten.", "Das Licht konnte ich nicht einschalten."),
    ("Welche Farbe möchtest du?", "Welche Farbe möchtest du?"),
])
def test_gescheitertes_schalten_wird_zugegeben(cfg, antwort, erwartet):
    g, haus, _ = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Mach es schön"})), _ki(), _text(antwort)])
    assert _sag(g, "Mach es mir hier mal schön") == erwartet and not haus.gesendet
    assert g.runden[-1][-1]["content"].strip() == erwartet


def test_nach_zu_vielen_versuchen_wird_es_auch_gesagt(cfg):
    g, haus, _ = _bauen(cfg, [x for i in range(8) for x in (_aufrufe(("smarthome_schalten", {"satz": f"Mach es schön {i}"})), _ki())])
    assert _sag(g, "Mach es mir hier mal schön") == NICHTS and not haus.gesendet
    assert g.runden[-1][-1] == {"role": "assistant", "content": NICHTS}


def test_entspannung_schaltet_die_szene(cfg):
    g, haus, _ = _bauen(cfg, [_ki({"domain": "light", "dienst": "turn_on", "bereiche": ["Badezimmer"], "werte": {"color_name": "entspannt"}})])
    assert _sag(g, "stell die Farben im Bad auf etwas entspanntes ein") == "" and g.quittung
    assert haus.gesendet == [("scene.turn_on", {"entity_id": ["scene.bad_entspannen"]})]


def test_unbekannter_name_ki_waehlt_aus_echten_geraeten(cfg):
    g, haus, api = _bauen(cfg, [_ki(L("turn_on", "Küche", geraete=["Funzel"])), _antwort('{"nummern": [1]}')])
    _sag(g, "Mach die Funzel in der Küche an")
    assert "Funzel" in api.anfragen[1]["messages"][-1]["content"] and len(haus.gesendet) == 1


def test_home_assistant_weg_wird_gesagt(cfg):
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])

    def weg(req):
        raise httpx.ConnectError("weg")
    g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(weg))
    assert _sag(g, "Licht im Büro aus") == "Ich erreiche Home Assistant gerade nicht." and not g.quittung


def test_fehler_beim_schalten_wird_gesagt(cfg):
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    http = haus.http
    g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(500) if "/services/" in r.url.path else http(r)))
    assert "nicht geklappt" in _sag(g, "Licht im Büro aus") and not g.quittung


# ---------------------------------------------------------------- Rückfrage

def _gefragt(cfg, *weitere):
    g, haus, api = _bauen(cfg, [_ki(ALLE_ROLLOS_ZU), *weitere])
    frage = _sag(g, "Mach alle Rollos zu")
    assert frage.startswith("Soll ich wirklich") and frage.endswith("Rollos schließen?")
    assert not haus.gesendet and g.rueckfrage_offen and not g.quittung
    return g, haus, api


def test_ja_schaltet_ohne_ki_und_nur_einmal(cfg):
    g, haus, api = _gefragt(cfg, _text("Gern."))
    assert _sag(g, "Ja, bitte.") == "" and g.quittung and g.werkzeuge.aktion_ausgefuehrt
    assert len(api.anfragen) == 1 and [d for d, _ in haus.gesendet] == ["cover.close_cover"]
    assert "cover.garage" not in haus.beruehrt and not g.rueckfrage_offen
    _sag(g, "Ja")                                       # ein zweites Ja ist nur noch Gerede
    assert len(haus.gesendet) == 1


def test_nein_schaltet_nichts(cfg):
    g, haus, api = _gefragt(cfg)
    assert _sag(g, "Nein, danke") == "Okay, ich lasse es."
    assert not haus.gesendet and not g.rueckfrage_offen and len(api.anfragen) == 1


def test_etwas_anderes_verwirft_den_plan(cfg):
    g, haus, _ = _gefragt(cfg, _text("Es ist 8 Uhr."), _text("Was denn?"))
    assert _sag(g, "Wie spät ist es?") == "Es ist 8 Uhr."
    _sag(g, "Ja")
    assert not haus.gesendet


@pytest.mark.parametrize("wie", ["zeit", "stopp", "vergessen"])
def test_spaetes_ja_schaltet_nichts(cfg, wie):
    g, haus, _ = _gefragt(cfg, _text("Was denn?"))
    if wie == "zeit":
        g._offen = (time.monotonic() - g.RUECKFRAGE_S - 1, g._offen[1])
    elif wie == "stopp":
        g.rueckfrage_verwerfen()
    else:
        g.vergessen()
    assert not g.rueckfrage_offen
    _sag(g, "Ja")
    assert not haus.gesendet


def test_ja_aber_ist_ein_neuer_auftrag(cfg):
    g, haus, _ = _gefragt(cfg, _text("Okay, welche?"))
    _sag(g, "Ja, aber nicht im Bad")
    assert not haus.gesendet


def test_app_zeigt_die_geraete_zur_rueckfrage(cfg):
    g, _, _ = _bauen(cfg, [_ki(ALLE_ROLLOS_ZU)])
    g.app = True
    antwort = _sag(g, "Mach alle Rollos zu")
    assert "\n\n" in antwort and antwort.count(",") > 5


# ---------------------------------------------------------------- Trockenmodus

@pytest.fixture
def trocken(cfg):
    cfg["homeassistant"]["trockenmodus"] = True
    return cfg


def test_trockenmodus_sagt_was_er_taete_und_sendet_nichts(trocken):
    g, haus, _ = _bauen(trocken, [_ki(L("turn_off", "Büro"))])
    assert _sag(g, "Licht im Büro aus").startswith("Trockenmodus: Ich würde jetzt")
    assert not haus.gesendet and not g.quittung and not g.werkzeuge.aktion_ausgefuehrt


@pytest.mark.parametrize("gefragt", ["Kannst du mein Badezimmer passend zum Bild gestalten?", None])
def test_trockenmodus_wird_nicht_umformuliert(trocken, gefragt):
    """App, Log vom 24.12.2026, 02:51 Uhr: Aus „Ich würde …“ machte Ornith „Es sind nur die zwei Badstreifen eingeschaltet worden“."""
    frage = "Licht im Badezimmer auf gelb und grün einstellen, passend zum Bild"
    satz = {"satz": frage}
    g, haus, api = _bauen(trocken, [_aufrufe(("smarthome_schalten", satz)), _ki(L("turn_on", "Badezimmer", werte={"color_name": "gelb"}))])
    antwort = _sag(g, gefragt or frage)
    assert antwort.startswith("Trockenmodus: Ich würde jetzt Badstrip1") and "auf Gelb" in antwort and "auf Grün" in antwort
    assert not haus.gesendet and len(api.anfragen) == 2


def test_trockenmodus_wird_auch_neben_einer_anderen_frage_woertlich_gesagt(trocken):
    g, haus, api = _bauen(trocken, [_aufrufe(("smarthome_schalten", {"satz": "Licht im Büro aus"})), _ki(L("turn_off", "Büro")),
                                    _text("Es ist 8 Uhr.")])
    antwort = _sag(g, "Licht im Büro aus und wie spät ist es?")
    assert antwort.startswith("Trockenmodus: Ich würde jetzt") and antwort.endswith("Es ist 8 Uhr.") and not haus.gesendet
    assert "Offen ist nur noch: „wie spät ist es“" in json.dumps(api.anfragen[-1], ensure_ascii=False)


def test_uebrige_farbe_wird_gesagt_statt_nur_ein_ton(cfg):
    g, haus, _ = _bauen(cfg, [_ki(L("turn_on", "Büro", werte={"color_name": "rot"}))])
    lampen = len({e for e, r in haus.RAUM.items() if r == "Büro" and e.startswith("light.") and e not in haus.MITGLIEDER} - haus.WEG)
    farben = ["rot", "blau", "grün", "gelb", "lila", "orange", "türkis"][:lampen + 1]
    antwort = _sag(g, f"Mach das Licht im Büro {', '.join(farben)}")
    assert antwort == f"Erledigt. Für {farben[-1].capitalize()} ist keine Lampe übrig." and not g.quittung and haus.gesendet


def test_trockenmodus_gilt_auch_nach_dem_ja(trocken):
    g, haus, _ = _gefragt(trocken)
    assert _sag(g, "Ja").startswith("Trockenmodus:")
    assert not haus.gesendet


@pytest.mark.parametrize("pfad, daten", [
    ("/api/services/light/turn_on", {"entity_id": "light.x"}), ("/api/services/todo/add_item", {"item": "Mehl"}),
    ("/api/services/homeassistant/restart", {}), ("/api/states/light.x", {"state": "on"}),
    ("/api/conversation/process", {"text": "Licht im Büro aus"}), ("/api/template/../services/light/turn_on", {}),
    ("/api/conversation/process", {"text": "Ist es warm und schließ die Haustür auf"}),
])
def test_trockenmodus_sperrt_jeden_schreibenden_aufruf(trocken, pfad, daten):
    w = Werkzeuge(trocken, ansage=print)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail(f"gesendet: {r.url}")))
    for methode in ("POST", "post", "DELETE"):
        with pytest.raises(Trockenmodus):
            w._ha(methode, pfad, json=daten)


def test_trockenmodus_fehlt_in_der_config_heisst_an(trocken):
    del trocken["homeassistant"]["trockenmodus"]
    w = Werkzeuge(trocken, ansage=print)
    with pytest.raises(Trockenmodus):
        w._ha("POST", "/api/services/light/turn_on", json={})


def test_ausgeliefert_ist_der_trockenmodus_an():
    """conftest.py schaltet ihn für die Tests aus – hier zählt, was wirklich in der Datei steht."""
    import ast
    from pathlib import Path

    from assistent import config

    baum = ast.parse(Path(config.__file__).read_text(encoding="utf-8"))
    werte = [v.value for n in ast.walk(baum) if isinstance(n, ast.Dict) for k, v in zip(n.keys, n.values)
             if isinstance(k, ast.Constant) and k.value == "trockenmodus"]
    assert werte == [True]


# ---------------------------------------------------------------- Trockenmodus, nur ein Raum frei

@pytest.fixture
def buero(trocken):
    trocken["homeassistant"]["trockenmodus_ausser"] = ["Büro"]
    return trocken


def test_im_freigegebenen_raum_wird_geschaltet(buero):
    g, haus, _ = _bauen(buero, [_ki(L("turn_off", "Büro"))])
    assert _sag(g, "Licht im Büro aus") == "" and g.quittung
    assert [d for d, _ in haus.gesendet] == ["light.turn_off"]
    raum = {x["entity_id"]: x["bereich"] for x in haus.geraete()}
    assert {raum[e] for e in haus.beruehrt} == {"Büro"}


@pytest.mark.parametrize("satz, aktion", [
    ("Licht im Flur aus", L("turn_off", "Flur")),
    ("Licht im Büro und im Flur aus", L("turn_off", "Büro", "Flur")),          # ganz oder gar nicht
    ("Aktiviere die Szene Entspannen im Wohnzimmer", {"domain": "scene", "dienst": "turn_on", "bereiche": ["Wohnzimmer"],
                                                      "geraete": ["Entspannen"]}),
])
def test_ausserhalb_bleibt_es_beim_trockenmodus(buero, satz, aktion):
    g, haus, _ = _bauen(buero, [_ki(aktion)])
    assert _sag(g, satz).startswith("Trockenmodus:") and not haus.gesendet


@pytest.mark.parametrize("satz, aktion", [("Alles Licht aus", L("turn_off")), ("Mach alle Rollos zu", ALLE_ROLLOS_ZU)])
def test_ja_zum_ganzen_haus_schaltet_auch_das_buero_nicht(buero, satz, aktion):
    g, haus, _ = _bauen(buero, [_ki(aktion)])
    assert _sag(g, satz).startswith("Soll ich wirklich")
    assert _sag(g, "Ja").startswith("Trockenmodus:") and not haus.gesendet


GERAETE = [{"entity_id": e, "name": e, "zustand": "on", "bereich": b, "etage": "", "klasse": "", "mitglieder": m} for e, b, m in (
    ("light.b", "Büro", []), ("light.gruppe", "Büro", ["light.b"]), ("light.flur", "Flur", []), ("light.ohne", "", []),
    ("light.gemischt", "Büro", ["light.b", "light.flur"]), ("light.fremd", "Büro", ["light.unbekannt"]),
    ("light.kreis", "Büro", ["light.kreis"]), ("switch.b", "Büro", []), ("scene.b", "Büro", []))]


@pytest.mark.parametrize("pfad, daten, frei", [
    ("light/turn_on", {"entity_id": ["light.b"], "brightness_pct": 30}, True), ("light/turn_off", {"entity_id": "light.gruppe"}, True),
    ("switch/turn_off", {"entity_id": ["switch.b"]}, True),
    ("light/turn_off", {"entity_id": ["light.b", "light.flur"]}, False), ("light/turn_off", {"entity_id": ["light.ohne"]}, False),
    ("light/turn_off", {"entity_id": ["light.gemischt"]}, False), ("light/turn_off", {"entity_id": ["light.fremd"]}, False),
    ("light/turn_off", {"entity_id": ["light.kreis"]}, False), ("light/turn_off", {"entity_id": "all"}, False),
    ("light/turn_off", {"entity_id": []}, False), ("light/turn_off", {}, False),
    ("light/turn_off", {"entity_id": ["light.b"], "area_id": "flur"}, False), ("scene/turn_on", {"entity_id": ["scene.b"]}, False),
    ("homeassistant/turn_off", {"entity_id": ["light.b"]}, False), ("switch/turn_off", {"entity_id": ["light.b"]}, False),
    ("light/../lock/unlock", {"entity_id": ["light.b"]}, False), ("todo/add_item", {"entity_id": "todo.x", "item": "Mehl"}, False),
])
def test_sperre_laesst_nur_den_freigegebenen_raum_durch(buero, pfad, daten, frei):
    gesendet = []

    def http(req):
        if req.url.path == "/api/template":
            return httpx.Response(200, text=json.dumps(GERAETE))
        gesendet.append(req.url.path)
        return httpx.Response(200, json=[])
    w = Werkzeuge(buero, ansage=print)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(http))
    if frei:
        w._ha("POST", f"/api/services/{pfad}", json=daten)
    else:
        with pytest.raises(Trockenmodus):
            w._ha("POST", f"/api/services/{pfad}", json=daten)
    assert bool(gesendet) is frei


def test_ohne_geraeteliste_bleibt_alles_gesperrt(buero):
    w = Werkzeuge(buero, ansage=print)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(Trockenmodus):
        w._ha("POST", "/api/services/light/turn_off", json={"entity_id": ["light.b"]})


def test_pc_erst_nach_einem_ja(buero):
    """Am PC im Büro hängt eine Steckdose: Ausschalten nimmt ihm sofort den Strom."""
    pc = {"domain": "switch", "dienst": "turn_off", "bereiche": ["Büro"], "geraete": ["PC"]}
    g, haus, _ = _bauen(buero, [_ki(pc)])
    assert _sag(g, "Schalt den PC im Büro aus").startswith("Soll ich wirklich") and not haus.gesendet
    _sag(g, "Ja")
    assert [d for d, _ in haus.gesendet] == ["switch.turn_off"]


@pytest.mark.parametrize("name, heikel", [("Tasmota_PC", True), ("Gefrierschrank Keller", True), ("Kühlschrank", True), ("NAS", True),
                                          ("Nasszelle", False), ("Stehlampe", False), ("Spülmaschine", False)])
def test_woran_ein_heikler_schalter_erkannt_wird(name, heikel):
    from assistent.schalten import _heikler_name

    assert _heikler_name(name, STANDARD["homeassistant"]["rueckfrage_namen"]) is heikel


# ---------------------------------------------------------------- geplant und mit Claude

def test_geplantes_schalten_wird_sofort_geprueft(cfg):
    plan = ("aktion_planen", {"name": "Licht", "sekunden": 1, "aktionen": [
        {"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Schalte das Licht im Büro aus"}}]})
    g, haus, _ = _bauen(cfg, [_aufrufe(plan), _ki(L("turn_off", "Büro")), _text("Mach ich.")])
    _sag(g, "Mach das Licht im Büro in 1 Sekunde aus")
    assert not haus.gesendet and "Licht" in g.werkzeuge.timer
    time.sleep(1.5)
    assert [d for d, _ in haus.gesendet] == ["light.turn_off"]


@pytest.mark.parametrize("absicht, grund", [([], "Nicht geplant"), ([L("turn_off", "Ballsaal")], "Nicht geplant")])
def test_unmoegliches_wird_nicht_geplant(cfg, absicht, grund):
    g, _, api = _bauen(cfg, [_aufrufe(("aktion_planen", {"name": "Licht", "sekunden": 60, "aktionen": [
        {"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Schalte das Licht im Ballsaal aus"}}]})),
        _ki(*absicht), _text("Den Raum kenne ich nicht.")])
    _sag(g, "Mach das Licht im Ballsaal in 1 Minute aus")
    assert not g.werkzeuge.timer and grund in json.dumps(api.anfragen[-1], ensure_ascii=False)


def test_claude_geht_denselben_weg(cfg):
    import anthropic

    from .test_logik import AttrappenAPI, _nachricht
    from .test_logik import _text as _claude_text

    aufruf = _nachricht([({"type": "tool_use", "id": "toolu_1", "name": "smarthome_schalten", "input": {}},
                          [{"type": "input_json_delta", "partial_json": json.dumps({"satz": "Alle Rollos zu"})}])], "tool_use")
    api = AttrappenAPI([aufruf])
    haus = Haus()
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(haus.http))
    g = Gehirn(cfg, w, client=anthropic.Anthropic(api_key="test", base_url=api.url, max_retries=0))
    g._ki_json = lambda system, *verlauf: {"aktionen": [ALLE_ROLLOS_ZU]}
    assert _sag(g, "Mach alle Rollos zu").startswith("Soll ich wirklich") and len(api.anfragen) == 1
    _sag(g, "Ja")
    assert [d for d, _ in haus.gesendet] == ["cover.close_cover"] and _claude_text


def test_claude_json_anfrage(cfg):
    class Client:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                Client.gesendet = kw
                block = type("B", (), {"type": "text", "text": '```json\n{"aktionen": []}\n```'})
                return type("A", (), {"content": [block]})

    g = Gehirn(cfg, Werkzeuge(cfg, ansage=print), client=Client())
    assert g._ki_json("System", "eins", "zwei", "drei") == {"aktionen": []}
    assert [m["role"] for m in Client.gesendet["messages"]] == ["user", "assistant", "user"]


# ---------------------------------------------------------------- Mikrofon nach der Rückfrage

@pytest.mark.parametrize("offen", [True, False])
def test_mikrofon_bleibt_fuer_die_antwort_offen_auch_wenn_nachfragen_aus_sind(offen):
    import numpy as np

    from .test_ablauf import FakeGehirn, _frames, _vokal, baue, laufen_lassen

    class RueckfrageGehirn(FakeGehirn):
        rueckfrage_offen = offen

        def fragen(self, text, bei_text, abbruch=None):
            self.fragen_liste.append(text)
            bei_text("Soll ich wirklich 14 Rollos schließen?")
            return "Soll ich wirklich 14 Rollos schließen?"

    stille = np.zeros(1280 * 10, dtype=np.int16)
    a = baue(_frames(np.concatenate([stille, _vokal(1.6), stille, stille])), wake_bei=[3], stt_texte=["Mach alle Rollos zu"],
             nachfrage_s=0)
    a.cfg["aufnahme"]["nachfrage_modus"] = "aus"
    a.gehirn = RueckfrageGehirn()
    nachfragen = []
    zuhoeren = a._zuhoeren
    a._zuhoeren = lambda nachfrage, vorlauf=None: (nachfragen.append(nachfrage), zuhoeren(nachfrage, vorlauf))[1]
    laufen_lassen(a, 3)
    assert a.gehirn.fragen_liste == ["Mach alle Rollos zu"]
    assert (True in nachfragen) is offen


# ---------------------------------------------------------------- Umschalten (26.12.2026)

BUERO = {"light.buro_deckenlampe", "light.schreibtisch"}


def test_umschalten_zweimal_gesagt_ist_aus_und_wieder_an(cfg):
    g, haus, api = _bauen(cfg, [_ki(L("turn_on", "Büro")), _ki(L("turn_on", "Büro"))])
    for dienst in ("turn_off", "turn_on"):
        haus.gesendet.clear()
        assert _sag(g, "Licht im Büro umschalten") == "" and g.quittung
        assert [d for d, _ in haus.gesendet] == [f"light.{dienst}"] and haus.beruehrt == BUERO
    assert "tools" not in api.anfragen[0]       # kurzer Weg


def test_umschalten_in_einer_antwort_nur_einmal(cfg):
    """Ruft das Modell das Werkzeug zweimal auf, wäre sonst alles wieder wie vorher, und es klänge nach „erledigt“."""
    auf = _aufrufe(("smarthome_schalten", {"satz": "Schalte das Licht im Büro um"}))
    g, haus, api = _bauen(cfg, [auf, _ki(L("turn_on", "Büro")), auf, _ki(L("turn_on", "Büro")), _text("Das Licht ist aus.")])
    g._direkt_schalten = lambda text: []
    g._quittung_pruefen = lambda aufrufe: False
    assert _sag(g, "Schalte das Licht im Büro um") == "Das Licht ist aus."
    assert [d for d, _ in haus.gesendet] == ["light.turn_off"]
    assert "schon_fertig" in json.dumps(api.anfragen[-1], ensure_ascii=False)


def test_umschalten_beim_umformulieren_verloren(cfg):
    g, haus, api = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Schalte das Licht im Büro ein"})),
                                _ki(L("turn_on", "Büro")), _ki(L("turn_on", "Büro")), _text("Erledigt.")])
    g._direkt_schalten = lambda text: []
    _sag(g, "Schalte das Licht im Büro um")
    assert [d for d, _ in haus.gesendet] == ["light.turn_off"]
    assert "umschalten" in api.anfragen[2]["messages"][-1]["content"]
