"""Hat das Gerät wirklich geschaltet? Home Assistant nahm „fire TV ausschalten“ an, der Fernseher lief weiter (24.12.2026)."""
from __future__ import annotations

import json
import logging

import httpx
import pytest

from assistent.nachpruefen import bericht, fehlt, schon_so_hell, stand, vorlage

from .test_lokal import _aufrufe, _text
from .test_schalten_ablauf import ALLE_ROLLOS_ZU, CFG, L, _bauen, _ki, _sag  # noqa: F401 (CFG liest conftest.py)

BUNT = {"supported_color_modes": ["color_temp", "xy"]}
WARM = {"supported_color_modes": ["color_temp"], "color_mode": "color_temp", "color_temp_kelvin": 2732, "hs_color": [28.3, 64.7],
        "min_color_temp_kelvin": 2202, "max_color_temp_kelvin": 6535}


def _an(**mehr):
    return {"zustand": "on", **mehr}


@pytest.mark.parametrize("e, dienst, werte, vorher, jetzt, grund", [
    ("light.a", "turn_on", {}, {}, _an(), ""),
    ("light.a", "turn_on", {}, _an(), _an(), ""),                           # war schon an: Ziel erreicht
    ("light.a", "turn_on", {}, {}, {"zustand": "off"}, "zustand"),
    ("light.a", "turn_off", {}, _an(), {"zustand": "off"}, ""),
    ("light.a", "turn_off", {}, _an(), _an(), "zustand"),
    ("light.a", "turn_on", {}, {}, {"zustand": "unavailable"}, "weg"),
    ("light.a", "turn_on", {}, {}, None, "weg"),
    ("light.a", "turn_on", {"brightness_pct": 30}, {}, _an(brightness=76), ""),         # gemeldet von „DeckeKüche“
    ("light.a", "turn_on", {"brightness_pct": 30}, {}, _an(brightness=255), "wert"),
    ("light.a", "turn_on", {"brightness_pct": 0}, _an(), {"zustand": "off"}, ""),
    ("light.a", "turn_on", {"brightness_step_pct": 20}, _an(brightness=100), _an(brightness=151), ""),
    ("light.a", "turn_on", {"brightness_step_pct": 20}, _an(brightness=100), _an(brightness=100), "wert"),
    ("light.a", "turn_on", {"brightness_step_pct": 20}, _an(brightness=255), _an(brightness=255), ""),     # heller geht nicht
    ("light.a", "turn_on", {"brightness_step_pct": -20}, _an(brightness=40), {"zustand": "off"}, ""),
    ("light.a", "turn_on", {"color_name": "yellow"}, {}, _an(**BUNT, color_mode="xy", hs_color=[54, 82]), ""),
    ("light.a", "turn_on", {"color_name": "red"}, {}, _an(**BUNT, color_mode="xy", hs_color=[352, 96]), ""),
    ("light.a", "turn_on", {"color_name": "green"}, {}, _an(**BUNT, color_mode="xy", hs_color=[54, 82]), "wert"),
    ("light.a", "turn_on", {"color_name": "green"}, {}, _an(**{**WARM, **BUNT}), "wert"),
    ("light.a", "turn_on", {"color_name": "green"}, {}, _an(**WARM), "farbe"),
    ("light.a", "turn_on", {"color_name": "white"}, {}, _an(**BUNT, color_mode="xy", hs_color=[30, 4]), ""),
    ("light.a", "turn_on", {"color_temp_kelvin": 2700}, {}, _an(**WARM), ""),
    ("light.a", "turn_on", {"color_temp_kelvin": 5500}, {}, _an(**WARM), "wert"),
    ("light.a", "turn_on", {"color_temp_kelvin": 2700}, {}, _an(supported_color_modes=["brightness"]), "farbe"),
    ("switch.a", "turn_off", {}, {}, {"zustand": "off"}, ""),
    ("switch.a", "turn_off", {}, {}, _an(), "zustand"),
    ("media_player.fire", "turn_off", {}, {}, {"zustand": "idle"}, "zustand"),          # Fire TV über die Alexa-Integration
    ("media_player.tv", "turn_off", {}, {}, {"zustand": "standby"}, ""),
    ("media_player.tv", "turn_off", {}, {}, {"zustand": "unavailable"}, ""),
    ("media_player.tv", "turn_on", {}, {}, {"zustand": "idle"}, ""),
    ("cover.a", "close_cover", {}, {"current_position": 100}, {"zustand": "closing", "current_position": 100}, ""),
    ("cover.a", "close_cover", {}, {"current_position": 100}, {"zustand": "open", "current_position": 80}, ""),
    ("cover.a", "close_cover", {}, {"current_position": 100}, {"zustand": "open", "current_position": 100}, "zustand"),
    ("cover.a", "open_cover", {}, {"current_position": 50}, {"zustand": "open", "current_position": 50}, "zustand"),
    ("cover.a", "open_cover", {}, {"current_position": 100}, {"zustand": "open", "current_position": 100}, ""),
    ("cover.a", "set_cover_position", {"position": 30}, {"current_position": 100}, {"zustand": "open", "current_position": 90}, ""),
    ("cover.a", "set_cover_position", {"position": 30}, {"current_position": 100}, {"zustand": "open", "current_position": 100}, "zustand"),
    ("cover.a", "stop_cover", {}, {}, {"zustand": "closing"}, "zustand"),
    ("climate.a", "set_temperature", {"temperature": 21}, {}, {"zustand": "heat", "temperature": 21.0}, ""),
    ("climate.a", "set_temperature", {"temperature": 21}, {}, {"zustand": "heat", "temperature": 18.0}, "wert"),
    ("fan.a", "turn_on", {"percentage": 50}, {}, _an(percentage=0), "wert"),
    ("scene.a", "turn_on", {}, {}, None, ""),
])
def test_ziel_erreicht_oder_nicht(e, dienst, werte, vorher, jetzt, grund):
    assert fehlt(e, dienst, werte, vorher, jetzt) == grund


def test_bericht():
    n = {f"light.{x}": x.upper() for x in "abcde"} | {"cover.r": "Rollo"}
    assert bericht({"light.a": "zustand"}, n, 1) == "A hat nicht reagiert."
    assert bericht({"light.a": "zustand", "light.b": "zustand"}, n, 5) == "A und B haben nicht reagiert. Der Rest ist erledigt."
    assert bericht({f"light.{x}": "weg" for x in "abcde"}, n, 5) == "A, B und 3 weitere sind nicht erreichbar."
    assert bericht({"cover.r": "zustand"}, n, 1) == "Rollo hat den Befehl noch nicht bestätigt."
    assert bericht({"light.a": "farbe", "light.b": "wert"}, n, 2) == \
        "B hat die neue Einstellung nicht übernommen. A kann die Farbe nicht ändern."


def test_vorlage_fragt_nur_die_genannten_geraete():
    v = vorlage(["light.b", "light.a"])
    assert '["light.a", "light.b"]' in v and "'hs_color'" in v and "s in states" not in v


# ---------------------------------------------------------------- im Ablauf

def test_erledigt_erst_wenn_das_geraet_es_meldet(cfg):  # noqa: F811
    """Die Lampe meldet sich erst beim dritten Blick: Bis dahin wird gewartet, dann kommt der Ton."""
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    echt, pausen = haus.zustaende, []
    haus.zustaende = lambda ids: echt(ids) if len(pausen) >= 2 else [{"entity_id": e, "zustand": "on"} for e in ids]
    g.werkzeuge._warten = pausen.append
    assert _sag(g, "Licht im Büro aus") == "" and g.quittung
    assert len(pausen) == 2 and len(haus.gesendet) == 1


def test_geraet_reagiert_nicht(cfg):  # noqa: F811
    g, haus, api = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    haus.taub = set(haus.stand)
    pausen = []
    g.werkzeuge._warten = pausen.append
    antwort = _sag(g, "Licht im Büro aus")
    assert "nicht reagiert" in antwort and "Rest" not in antwort and not g.quittung
    assert 4 <= sum(pausen) < 5 and len(haus.gesendet) == 1 and len(api.anfragen) == 1


def test_ein_geraet_von_mehreren_reagiert_nicht(cfg):  # noqa: F811
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Badezimmer"))])
    haus.taub = {"light.badstrip2"}
    assert _sag(g, "Licht im Bad aus") == "Badstrip2 hat nicht reagiert. Der Rest ist erledigt." and not g.quittung


def test_modell_kann_es_nicht_als_erledigt_ausgeben(cfg):  # noqa: F811
    """„fire TV ausschalten“ ging über das große Modell, und das sagte „Der Fire TV ist aus.“"""
    g, haus, api = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Licht im Büro aus"})), _ki(L("turn_off", "Büro")),
                                _text("Das Licht ist aus.")])
    haus.taub = set(haus.stand)
    antwort = _sag(g, "Büro bitte dunkel")
    assert "nicht reagiert" in antwort and "ist aus" not in antwort and len(api.anfragen) == 2


def test_neben_einer_anderen_frage_wird_es_zuerst_gesagt(cfg):  # noqa: F811
    g, haus, api = _bauen(cfg, [_aufrufe(("smarthome_schalten", {"satz": "Licht im Bad aus"})), _ki(L("turn_off", "Badezimmer")),
                                _text("Es ist 8 Uhr.")])
    haus.taub = {"light.badstrip2"}
    antwort = _sag(g, "Licht im Bad aus und wie spät ist es?")
    assert antwort == "Badstrip2 hat nicht reagiert. Der Rest ist erledigt. Es ist 8 Uhr."
    assert "nicht nachgewiesen" in json.dumps(api.anfragen[-1], ensure_ascii=False)


def test_zustand_nicht_lesbar_wird_gesagt(cfg):  # noqa: F811
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(500) if b"current_position" in r.content else haus.http(r)))
    assert _sag(g, "Licht im Büro aus") == "Der Befehl ist raus, aber ich konnte nicht prüfen, ob es geklappt hat." and not g.quittung


def test_abschaltbar(cfg):  # noqa: F811
    cfg["homeassistant"]["nachpruefen_s"] = 0
    g, haus, _ = _bauen(cfg, [_ki(L("turn_off", "Büro"))])
    haus.taub = set(haus.stand)
    assert _sag(g, "Licht im Büro aus") == "" and g.quittung and not haus.blicke


def test_auch_nach_dem_ja_wird_nachgeprueft(cfg):  # noqa: F811
    g, haus, _ = _bauen(cfg, [_ki(ALLE_ROLLOS_ZU)])
    assert _sag(g, "Mach alle Rollos zu").startswith("Soll ich wirklich")
    haus.taub = {"cover.eg_kuche"}
    assert _sag(g, "Ja") == "IP Rollladen EG Küche hat den Befehl noch nicht bestätigt. Der Rest ist erledigt." and not g.quittung


def test_gruppe_an_aber_lampe_stromlos(cfg):  # noqa: F811
    """Die Gruppe „Büro“ stand auf „an“, ihre einzige Lampe war nicht erreichbar (24.12.2026)."""
    g, haus, _ = _bauen(cfg, [_ki(L("turn_on", "Büro"))])
    haus.WEG = haus.WEG | {e for e in haus.stand if haus.RAUM[e] == "Büro" and e.startswith("light.")}
    antwort = _sag(g, "Licht im Büro an")
    assert "erreichbar" in antwort and not g.quittung


# ---------------------------------------------------------------- Stand vorher: „Wohnbereich Lichter 50%“ änderte nichts (26.12.2026)

H50 = {"brightness_pct": 50}


@pytest.mark.parametrize("ziele, vorher, satz", [
    ([("light.a", "turn_on", H50)], {"light.a": _an(brightness=128)}, "Das Licht war schon auf 50 Prozent."),
    ([("light.a", "turn_on", H50), ("light.b", "turn_on", H50)], {"light.a": _an(brightness=128), "light.b": _an(brightness=127)},
     "Die Lichter waren schon auf 50 Prozent."),
    ([("light.a", "turn_on", H50), ("light.b", "turn_on", H50)], {"light.a": _an(brightness=128), "light.b": _an(brightness=255)}, ""),
    ([("light.a", "turn_on", H50)], {"light.a": _an(brightness=115)}, ""),          # 45 → 50 ist eine Änderung
    ([("light.a", "turn_on", H50)], {"light.a": {"zustand": "off"}}, ""),
    ([("light.a", "turn_on", H50)], {}, ""),                                         # Stand unbekannt: nichts behaupten
    ([("light.a", "turn_on", {**H50, "color_name": "red"})], {"light.a": _an(brightness=128)}, ""),
    ([("light.a", "turn_on", {})], {"light.a": _an(brightness=128)}, ""),
    ([("light.a", "turn_on", {"brightness_pct": 0})], {"light.a": {"zustand": "off"}}, ""),
    ([("light.a", "turn_on", H50), ("cover.r", "close_cover", {})], {"light.a": _an(brightness=128)}, ""),
    ([], {}, ""),
])
def test_schon_so_hell(ziele, vorher, satz):
    assert schon_so_hell(ziele, vorher) == satz


def test_stand_fuers_log():
    assert stand(_an(brightness=128, temperature=None)) == "an 50 %"
    assert stand({"zustand": "off"}) == "aus" and stand({"zustand": "unavailable"}) == "nicht erreichbar"
    assert stand({"zustand": "open", "current_position": 40}) == "offen 40 %"
    assert stand({"zustand": "heat", "temperature": 21.5}) == "heat 21.5 Grad"


def _prozent(raum, wert):
    return _ki(L("turn_on", raum, werte={"brightness_pct": wert}))


def test_war_schon_so_hell_wird_gesagt_und_trotzdem_gesendet(cfg, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    g, haus, api = _bauen(cfg, [_prozent("Wohnbereich", 50)])
    assert _sag(g, "Wohnbereich Lichter 50%") == "Die Lichter waren schon auf 50 Prozent." and not g.quittung
    assert haus.gesendet == [("light.turn_on", {"brightness_pct": 50, "entity_id": ["light.wohnbereich"]})] and len(api.anfragen) == 1
    assert "Stand vorher: " in caplog.text and "DeckeWohn an 50 %" in caplog.text


def test_andere_helligkeit_bleibt_beim_ton(cfg, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    g, haus, _ = _bauen(cfg, [_prozent("Wohnbereich", 50)])
    haus.merkmale["light.deckewohn"] = {"brightness": 255}
    assert _sag(g, "Wohnbereich Lichter 50%") == "" and g.quittung and len(haus.gesendet) == 1
    assert "DeckeWohn an 100 %" in caplog.text


def test_stand_wird_bei_jedem_befehl_frisch_und_vor_dem_senden_gelesen(cfg):  # noqa: F811
    g, haus, _ = _bauen(cfg, [_prozent("Büro", 30), _prozent("Büro", 30)])
    echt, gesendet_beim_blick = haus.zustaende, []
    haus.zustaende = lambda ids: gesendet_beim_blick.append(len(haus.gesendet)) or echt(ids)
    assert _sag(g, "Licht im Büro auf 30 Prozent") == "" and g.quittung
    assert _sag(g, "Licht im Büro auf 30 Prozent") == "Die Lichter waren schon auf 30 Prozent."
    assert gesendet_beim_blick == [0, 1, 1, 2]


def test_stand_vorher_nicht_lesbar_schaltet_trotzdem(cfg, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    g, haus, _ = _bauen(cfg, [_prozent("Büro", 50)])
    g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(500) if b"current_position" in r.content and not haus.gesendet else haus.http(r)))
    assert _sag(g, "Licht im Büro auf 50 Prozent") == "" and g.quittung and len(haus.gesendet) == 1
    assert "Stand vorher nicht lesbar" in caplog.text


def test_zwei_auftraege_einer_war_schon_so(cfg):  # noqa: F811
    """Der Satz darf nicht klingen, als wäre der andere Auftrag vergessen."""
    g, _, _ = _bauen(cfg, [])
    g._frage_jetzt = "Licht im Büro auf 50 Prozent und Licht im Bad aus"
    schon = json.dumps({"typ": "action_done", "sagen": "Die Lichter waren schon auf 50 Prozent.", "unveraendert": True})
    fertig = json.dumps({"typ": "action_done"})
    assert g._schalt_antwort([("smarthome_schalten", schon), ("smarthome_schalten", fertig)]) == \
        "Die Lichter waren schon auf 50 Prozent. Der Rest ist erledigt."
    assert g._schalt_antwort([("smarthome_schalten", schon)]) == "Die Lichter waren schon auf 50 Prozent."
