"""Freigaben im ganzen Ablauf: Satz → KI (nachgebaut) → planen → senden, gegen ein nachgebautes Haus mit Integrationen und Geräten.
Jede Zeile der Beispieltabellen aus docs/PLAN_SPERRLISTE.md hat hier einen Test."""
from __future__ import annotations

import json
import re
import types
import urllib.error
import urllib.request

import httpx
import pytest

from assistent import freigaben, schalten, steuerung
from assistent.freigaben import NichtFreigegeben
from assistent.werkzeuge import Trockenmodus

from .haus_nachbau import GERAETE, Haus
from .test_lokal import _aufrufe, _text
from .test_schalten_ablauf import CFG as _CFG
from .test_schalten_ablauf import _bauen, _ki, _sag

CFG = _CFG
MEHR = [{"entity_id": e, "name": n, "zustand": "", "bereich": b, "etage": "", "mitglieder": m, "klasse": ""} for e, n, b, m in (
    ("switch.klingel_stumm", "Klingeltaste stumm", "Flur", []), ("switch.kamera", "Kamera Aufzeichnung", "Garten", []),
    ("light.alle_buero", "Bürogruppe", "Büro", ["light.schreibtisch", "light.buro_deckenlampe"]),
    ("switch.sauger", "Staubsauger saugen", "Flur", []), ("script.waesche", "Wäsche-Check", "", []), ("scene.ohne", "Marisa", "", []))]
INTEGRATION = {"light": "hue", "scene": "hue", "cover": "homematicip_local", "climate": "nibe_heatpump", "switch": "tasmota"}
SONST = {"switch.klingel_stumm": "reolink", "switch.kamera": "reolink", "light.alle_buero": "group", "switch.sauger": "template",
         "script.waesche": "script", "switch.weihnachtsbaum": "hue"}
# Hue-Raum und seine Szenen hängen am selben Gerät
ZIMMER = {"scene.wz_entspannen": "light.wohnzimmer", "scene.wz_hell": "light.wohnzimmer", "scene.bad_entspannen": "light.badezimmer",
          "scene.bad_nachtlicht": "light.badezimmer", "scene.flur_entspannen": "light.flur", "scene.flur_nachtlicht": "light.flur"}


class HausMitRegister(Haus):
    GERAETE = GERAETE + MEHR
    NAMEN = {g["entity_id"]: g["name"] for g in GERAETE}
    RAUM = {g["entity_id"]: g["bereich"] for g in GERAETE}
    MITGLIEDER = {g["entity_id"]: g["mitglieder"] for g in GERAETE if g["mitglieder"]}
    geraet: dict = {}

    def http(self, req):
        body = json.loads(req.content or b"{}")
        if req.url.path == "/api/template" and "'name': s.name}]" in body["template"]:      # nur Namen, alle Arten
            return httpx.Response(200, text=json.dumps([{"entity_id": "lock.tuer", "name": "Haustür"}] + [
                {"entity_id": g["entity_id"], "name": g["name"]} for g in self.geraete()]))
        return super().http(req)

    def register(self, ids):
        return {"eintraege": {e: {"kennung": "k_" + e, "geraet": self.geraet.get(e, "g_" + ZIMMER.get(e, e)),
                                  "integration": SONST.get(e) or INTEGRATION.get(e.split(".")[0], "sonst")} for e in ids}}


def erlauben(w, **ebenen):
    alles = {"integration": {"hue": "erlaubt", "homematicip_local": "erlaubt", "reolink": "verboten"}, "geraet": {"g_switch.tasmota_1": "erlaubt"},
             "entitaet": {}}
    for ebene, d in ebenen.items():
        alles[ebene].update(d)
    e = w.freigaben.speichern({ebene: {k: {"stufe": s} for k, s in d.items() if s} for ebene, d in alles.items()})
    assert e.get("ok"), e


@pytest.fixture
def bauen(cfg, monkeypatch):
    monkeypatch.setattr(freigaben, "GRUND", "lesen")

    def los(*antworten, eingestellt=True, **ebenen):
        g, _, api = _bauen(cfg, list(antworten))
        haus = HausMitRegister()
        g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(haus.http))
        g.werkzeuge._registrierung = haus.register
        if eingestellt:
            erlauben(g.werkzeuge, **ebenen)
        return g, haus, api
    return los


def A(domain, dienst, *geraete, **mehr):
    return {"domain": domain, "dienst": dienst, "bereiche": [], **({"geraete": list(geraete)} if geraete else {"alle": True}), **mehr}


def geschaltet(haus):
    return sorted({e for _, d in haus.gesendet for e in d["entity_id"]})


TV, PUMPE = A("switch", "turn_off", "Fernseher"), A("switch", "turn_off", "Umwälzpumpe")
TV_NAME = A("switch", "turn_off", "Tasmota TV")
PUMPE_ZU = "Umwälzpumpe ist nicht freigegeben."


# ---------------------------------------------------------------- einzelne Befehle

def test_freigegebenes_geraet_einer_gesperrten_integration(bauen):
    g, haus, _ = bauen(_ki(TV_NAME))
    assert _sag(g, "Tasmota TV aus") == "" and g.quittung and geschaltet(haus) == ["switch.tasmota_1"]


@pytest.mark.parametrize("satz, antwort", [("Umwälzpumpe aus", PUMPE_ZU), ("Schalte die Umwälzpumpe aus", "Die " + PUMPE_ZU)])
def test_gesperrtes_wird_genannt_und_nicht_geschaltet(bauen, satz, antwort):
    g, haus, api = bauen(_ki(PUMPE))
    assert _sag(g, satz) == antwort
    assert not haus.gesendet and not g.quittung and not g.rueckfrage_offen
    assert len(api.anfragen) == 1       # endgültig: kein zweiter Versuch der KI


def test_gesperrtes_darf_gelesen_werden(bauen):
    g, haus, _ = bauen()
    e = g.werkzeuge._w_smarthome_frage("Ist die Umwälzpumpe an?")
    assert e["typ"] != "error" and not haus.gesendet
    assert "Tasmota_Umwaelzpumpe" in str(g.werkzeuge._w_smarthome_geraete(suche="pumpe"))


def test_verbotenes_nicht_schalten(bauen):
    g, haus, _ = bauen(_ki(A("switch", "turn_on", "Klingeltaste stumm")))
    assert _sag(g, "Klingeltaste stumm an") == "Darauf habe ich keinen Zugriff." and not haus.gesendet


def test_verbotenes_fehlt_in_listen_und_fragen(bauen):
    g, haus, _ = bauen()
    w = g.werkzeuge
    assert {x["entity_id"] for x in w._w_smarthome_geraete(domain="switch", bereich="Flur")} == {"switch.sauger"}
    assert w._w_smarthome_geraete(suche="Klingel") == "Keine passenden Geräte gefunden."
    for satz in ("Ist die Klingeltaste stumm an?", "Ist die Kamera Aufzeichnung an?"):
        assert w._w_smarthome_frage(satz)["fehler"] == "Darauf habe ich keinen Zugriff."
    assert not haus.gefragt         # Assist wurde nicht einmal gefragt


@pytest.mark.parametrize("antwort", [
    {"response_type": "query_answer", "speech": {"plain": {"speech": "Ja, 1"}}, "data": {"success": [{"type": "entity", "id": "switch.kamera", "name": "x"}]}},
    {"response_type": "query_answer", "speech": {"plain": {"speech": "Kamera Aufzeichnung und Flur"}}, "data": {}}])
def test_antwort_von_assist_ueber_verbotenes_wird_verworfen(bauen, antwort):
    g, _, _ = bauen()
    ha = g.werkzeuge._ha
    g.werkzeuge._ha = lambda m, pfad, **k: {"response": antwort} if "conversation" in pfad else ha(m, pfad, **k)
    e = g.werkzeuge._w_smarthome_frage("Was zeichnet gerade auf?")
    assert e["fehler"] == "Darauf habe ich keinen Zugriff." and "Kamera" not in str(e) and "Ja, 1" not in str(e)


def test_ohne_verbotenes_keine_zusaetzliche_abfrage(bauen):
    g, _, _ = bauen(integration={"reolink": ""})
    g.werkzeuge._registrierung = lambda ids: pytest.fail("unnötig")
    assert g.werkzeuge._w_smarthome_geraete(suche="Klingel")


def test_ist_unklar_was_verboten_ist_gibt_es_keine_auskunft(bauen):
    g, haus, _ = bauen()

    def weg(ids):
        raise OSError("weg")
    g.werkzeuge._registrierung = weg
    for name, eingabe in (("smarthome_frage", {"satz": "Ist die Kamera an?"}), ("smarthome_geraete", {"suche": "Kamera"})):
        assert g.werkzeuge.ausfuehren(name, eingabe).startswith("Fehler")
    assert not haus.gefragt


# ---------------------------------------------------------------- verkettete Befehle

def test_rest_ausfuehren_und_gesperrtes_ansagen(bauen):
    g, haus, _ = bauen(_ki(A("switch", "turn_off", "Tasmota TV", "Umwälzpumpe")))
    assert _sag(g, "Tasmota TV und Umwälzpumpe aus") == "Erledigt. " + PUMPE_ZU
    assert geschaltet(haus) == ["switch.tasmota_1"] and not g.quittung


def test_zwei_aktionen_eine_davon_gesperrt(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", "Schreibtischlampe"), PUMPE))
    assert _sag(g, "Schreibtischlampe und die Umwälzpumpe aus") == "Erledigt. Die " + PUMPE_ZU
    assert geschaltet(haus) == ["light.schreibtisch"]


def test_gesperrtes_und_etwas_ganz_anderes(bauen):
    """„Umwälzpumpe aus und wie wird das Wetter?“: Der Sperrsatz kommt vom Programm, nur das Wetter vom Modell."""
    satz = "Mach die Umwälzpumpe aus und wie wird das Wetter?"
    g, haus, _ = bauen(_aufrufe(("smarthome_schalten", {"satz": "Umwälzpumpe aus"})), _ki(PUMPE), _text("Morgen wird es sonnig."))
    assert _sag(g, satz) == PUMPE_ZU + " Morgen wird es sonnig." and not haus.gesendet


def test_geplantes_ohne_das_gesperrte(bauen):
    g, haus, _ = bauen()
    w, gesagt = g.werkzeuge, []
    w.ansage = gesagt.append
    aktion = {"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Schreibtischlampe und Umwälzpumpe aus",
                                                            "aktionen": [A("light", "turn_off", "Schreibtischlampe"), PUMPE]}}
    e = w._w_aktion_planen("Nacht", [aktion], sekunden=3600)
    w.timer["Nacht"][1].cancel()
    assert e.startswith("Geplant") and PUMPE_ZU in e and not haus.gesendet
    w._timer_abgelaufen("Nacht")
    assert geschaltet(haus) == ["light.schreibtisch"] and gesagt == []      # nachts nicht noch einmal
    assert w._w_aktion_planen("Nacht", [{"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Umwälzpumpe aus", "aktionen": [PUMPE]}}],
                              sekunden=3600) == "Nicht geplant: " + PUMPE_ZU


# ---------------------------------------------------------------- ganze Räume

def test_gesperrtes_ungenannt_wird_still_uebersprungen(bauen, caplog):
    caplog.set_level("INFO")
    g, haus, _ = bauen(_ki(A("light", "turn_on", bereiche=["Wohnzimmer"], werte={"brightness_pct": 40}),
                           A("climate", "set_temperature", bereiche=["Wohnzimmer"], werte={"temperature": 40})))
    assert _sag(g, "Stell das Wohnzimmer auf 40 Prozent") == "" and g.quittung      # die Heizung scheitert nicht einmal an „40 Grad“
    assert {e.split(".")[0] for e in geschaltet(haus)} == {"light"} and "Thermostat Wohnzimmer" in caplog.text


def test_uebersprungenes_steht_im_ergebnis_fuer_die_app(bauen):
    g, _, _ = bauen()
    e, _ = g.werkzeuge.smarthome_schalten([A("switch", "turn_off", bereiche=["Wohnzimmer"])], "Im Wohnzimmer alles aus", bestaetigt=True)
    assert e["typ"] == "action_done" and e["uebersprungen"] == ["deckenventilator"] and "sagen" not in e


def test_app_zeigt_das_uebersprungene_unter_der_antwort(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", bereiche=["Wohnzimmer"])), entitaet={"k_light.sofa1": "lesen"})
    g.app = True
    assert _sag(g, "Licht im Wohnzimmer aus") == "Erledigt.\n\nNicht freigegeben und deshalb ausgelassen: Sofa1" and haus.gesendet


def test_alle_schalter_fragt_nur_nach_den_erlaubten(bauen):
    g, haus, _ = bauen(_ki(A("switch", "turn_off")))
    frage = _sag(g, "Mach alle Schalter aus")
    assert frage.startswith("Soll ich wirklich") and not re.search("Gefrier|Umwälz|Umwaelz", frage)
    _sag(g, "Ja")
    assert geschaltet(haus) == ["switch.tasmota_1", "switch.weihnachtsbaum"]


def test_raum_in_dem_nichts_frei_ist(bauen):
    g, haus, _ = bauen(_ki(A("switch", "turn_off", bereiche=["Hauswirtschaftsraum"])))
    assert _sag(g, "Im Hauswirtschaftsraum alles aus") == "Da ist nichts freigegeben." and not haus.gesendet
    g, haus, _ = bauen(_ki(A("switch", "turn_off", bereiche=["Hauswirtschaftsraum"])))
    assert _sag(g, "Im Hauswirtschaftsraum alle Schalter aus") == "Schalter sind dort nicht freigegeben." and not haus.gesendet


def test_art_die_es_im_raum_nicht_gibt_stoert_nicht(bauen):
    """„Mach im Wohnzimmer alles aus“: Die KI zählt alle Arten auf, im Wohnzimmer gibt es aber keinen Ventilator (26.12.2026)."""
    alles = [A(d, "turn_off", bereiche=["Wohnzimmer"]) for d in ("light", "switch", "fan", "media_player")]
    g, haus, _ = bauen(_ki(*alles))
    antwort = _sag(g, "Mach im Wohnzimmer alles aus")
    if g.rueckfrage_offen:
        antwort = _sag(g, "Ja")
    assert antwort == "" and {"light.wohnzimmer", "switch.tasmota_1"} <= set(geschaltet(haus))
    g, haus, _ = bauen(_ki(A("cover", "close_cover", bereiche=["Flur"])))
    assert _sag(g, "Mach alle Rollos im Flur zu") == "Im Bereich Flur finde ich keine Rollos." and not haus.gesendet


# ---------------------------------------------------------------- wenn …, dann …

def test_bedingung_mit_nur_lesbarem_geraet(bauen):
    g, haus, _ = bauen(_aufrufe(("smarthome_frage", {"satz": "Ist die Umwälzpumpe an?"})),
                       _aufrufe(("smarthome_schalten", {"satz": "Flurlicht an"})),
                       _ki(A("light", "turn_on", bereiche=["Flur"])), _text("Erledigt."))
    _sag(g, "Wenn die Umwälzpumpe läuft, mach das Flurlicht an")
    assert geschaltet(haus) == ["light.flur"]


def test_folge_mit_gesperrtem_geraet(bauen):
    g, haus, _ = bauen(_aufrufe(("smarthome_frage", {"satz": "Ist Tasmota TV an?"})),
                       _aufrufe(("smarthome_schalten", {"satz": "Umwälzpumpe aus"})), _ki(PUMPE), _text("Der Fernseher ist an."))
    assert PUMPE_ZU in _sag(g, "Wenn Tasmota TV aus ist, mach die Umwälzpumpe aus") and not haus.gesendet


def test_bedingung_mit_verbotenem_geraet_schaltet_nichts(bauen):
    g, haus, _ = bauen(_aufrufe(("smarthome_frage", {"satz": "Ist die Kamera Aufzeichnung an?"})),
                       _aufrufe(("smarthome_schalten", {"satz": "Flurlicht an"})), _text("Darauf habe ich keinen Zugriff."), _text("Darauf habe ich keinen Zugriff."))
    antwort = _sag(g, "Wenn die Kamera Aufzeichnung an ist, mach das Flurlicht an")
    assert "keinen Zugriff" in antwort and not haus.gesendet


# ---------------------------------------------------------------- es ändert sich etwas

ROLLOS = A("cover", "close_cover")


def test_sperre_waehrend_der_rueckfrage(bauen):
    g, haus, _ = bauen(_ki(ROLLOS, A("switch", "turn_off", "Tasmota TV")))
    assert _sag(g, "Alle Rollos zu und Tasmota TV aus").startswith("Soll ich wirklich")
    erlauben(g.werkzeuge, geraet={"g_switch.tasmota_1": "lesen"})
    assert _sag(g, "Ja").endswith("Tasmota TV ist nicht freigegeben.")
    assert "cover.eg_kuche" in geschaltet(haus) and "switch.tasmota_1" not in geschaltet(haus)


def test_alles_gesperrt_waehrend_der_rueckfrage(bauen):
    g, haus, _ = bauen(_ki(ROLLOS))
    _sag(g, "Alle Rollos zu")
    erlauben(g.werkzeuge, integration={"homematicip_local": "lesen"})
    assert _sag(g, "Ja") == "Rollos sind nicht freigegeben. Ich habe nichts geschaltet." and not haus.gesendet and not g.rueckfrage_offen


def test_mehr_geraete_als_angesagt_heisst_noch_einmal_fragen(bauen):
    g, haus, _ = bauen(_ki(ROLLOS), geraet={"g_cover.eg_kuche": "lesen"})
    _sag(g, "Alle Rollos zu")
    erlauben(g.werkzeuge)
    assert _sag(g, "Ja").startswith("Inzwischen hat sich etwas geändert. Soll ich wirklich") and not haus.gesendet and g.rueckfrage_offen
    _sag(g, "Ja")
    assert "cover.eg_kuche" in geschaltet(haus)


def test_ansage_in_der_rueckfrage_kommt_nach_dem_ja_nicht_noch_einmal(bauen):
    g, haus, _ = bauen(_ki(ROLLOS, PUMPE))
    assert _sag(g, "Alle Rollos zu und Umwälzpumpe aus").startswith(PUMPE_ZU + " Soll ich wirklich")
    assert _sag(g, "Ja") == "" and haus.gesendet


def test_home_assistant_weg_waehrend_der_rueckfrage(bauen):
    g, haus, _ = bauen(_ki(ROLLOS))
    _sag(g, "Alle Rollos zu")
    g.werkzeuge._registrierung = lambda ids: (_ for _ in ()).throw(OSError("weg"))
    assert _sag(g, "Ja") == "Ich erreiche Home Assistant gerade nicht." and not haus.gesendet


def test_geplantes_wird_vor_der_ausfuehrung_gesperrt(bauen):
    g, haus, _ = bauen()
    w, gesagt = g.werkzeuge, []
    w.ansage = gesagt.append
    w._w_aktion_planen("Nacht", [{"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Tasmota TV aus", "aktionen": [TV_NAME]}}], sekunden=3600)
    w.timer["Nacht"][1].cancel()
    erlauben(w, geraet={"g_switch.tasmota_1": "lesen"})
    w._timer_abgelaufen("Nacht")
    assert gesagt == ["Die geplante Aktion Nacht hat nicht geklappt. Tasmota TV ist nicht freigegeben."] and not haus.gesendet


def test_anderes_geraet_andere_stufe(bauen):
    g, haus, _ = bauen(_ki(TV_NAME), _ki(TV_NAME))
    haus.geraet = {"switch.tasmota_1": "neues_geraet"}
    assert _sag(g, "Tasmota TV aus") == "Tasmota TV ist nicht freigegeben." and not haus.gesendet


def test_zwischen_planen_und_senden_gesperrt(bauen):
    """Prüfstelle 2 allein: Der Plan ist fertig, dann wird gesperrt."""
    g, haus, _ = bauen()
    w = g.werkzeuge
    plan = w.schalt_plan([A("light", "turn_off", "Schreibtischlampe")], "Schreibtischlampe aus")
    erlauben(w, integration={"hue": "lesen"})
    assert w.schalt_ausfuehren(plan)["sagen"] == "Schreibtischlampe ist nicht freigegeben." and not haus.gesendet


# ---------------------------------------------------------------- Gruppen, Szenen, Vorlagen, Skripte

def test_raum_mit_gesperrter_lampe_schaltet_die_uebrigen_einzeln(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", bereiche=["Wohnzimmer"])), entitaet={"k_light.sofa1": "lesen"})
    assert _sag(g, "Licht im Wohnzimmer aus") == ""
    assert geschaltet(haus) == ["light.deckewohn", "light.sofa2", "light.wozi_stehpampe"]


def test_gesperrter_hue_raum_sperrt_nicht_seine_lampen(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", bereiche=["Büro"])), entitaet={"k_light.buro": "lesen"})
    assert _sag(g, "Licht im Büro aus") == "" and {"light.schreibtisch", "light.buro_deckenlampe"} == {
        x for e in geschaltet(haus) for x in haus.MITGLIEDER.get(e, [e])}


def test_reine_gruppe_richtet_sich_nach_den_mitgliedern(bauen):
    g, _, _ = bauen()
    w = g.werkzeuge
    darf = lambda: {x["entity_id"]: x["darf"] for x in w.schaltgeraete()}      # noqa: E731
    assert darf()["light.alle_buero"]
    erlauben(w, entitaet={"k_light.schreibtisch": "lesen"})
    assert not darf()["light.alle_buero"]


def test_szene_nur_wenn_alles_darin_frei_ist(bauen):
    szene = A("scene", "turn_on", "Badezimmer Entspannen")
    g, haus, _ = bauen(_ki(szene))
    assert _sag(g, "Szene Badezimmer Entspannen an") == "" and geschaltet(haus) == ["scene.bad_entspannen"]
    g, haus, _ = bauen(_ki(szene), entitaet={"k_light.spiegel": "lesen"})
    assert _sag(g, "Szene Badezimmer Entspannen an") == "Badezimmer Entspannen enthält ein Gerät, das nicht freigegeben ist."
    assert not haus.gesendet


@pytest.mark.parametrize("e, aktion, satz", [
    ("scene.ohne", A("scene", "turn_on", "Marisa"), "Szene Marisa an"), ("switch.sauger", A("switch", "turn_on", "Staubsauger"), "Staubsauger an"),
    ("script.waesche", A("script", "turn_on", "Wäsche-Check"), "Mach das Skript Wäsche-Check an")])
def test_unbekannter_inhalt_wird_einzeln_freigegeben(bauen, e, aktion, satz):
    alle = {"template": "erlaubt", "script": "erlaubt"}
    g, haus, _ = bauen(_ki(aktion), integration=alle)
    assert "nicht freigegeben" in _sag(g, satz) and not haus.gesendet
    g, haus, _ = bauen(_ki(aktion), integration=alle, entitaet={"k_" + e: "erlaubt"})
    assert "freigegeben" not in _sag(g, satz) and geschaltet(haus) == [e]


# ---------------------------------------------------------------- Skripte und Vorlagen am Namen erkennen

ABLAEUFE = {"k_switch.sauger": "erlaubt", "k_script.waesche": "erlaubt"}


def _geraet(e, name, **mehr):
    return {"entity_id": e, "name": name, "zustand": "off", "bereich": "", "etage": "", "klasse": "", "mitglieder": [], "darf": True, **mehr}


WISCHEN = _geraet("script.wischen", "Staubsauger wischen")
SPERRE = _geraet("switch.dock", "Roborock Dock Kindersicherung", bereich="Flur")


def _ziele(geraete, aktion, satz=""):
    return sorted(e for s in schalten.planen([aktion], geraete, satz).schritte for e in s.ids)


@pytest.mark.parametrize("domain", ["switch", "light", "media_player", "script"])
@pytest.mark.parametrize("ding", [WISCHEN, _geraet("switch.wischen", "Staubsauger wischen")])
def test_skript_und_schalter_werden_am_ganzen_namen_gefunden(domain, ding):
    """01.01.2027: „Staubsauger wischen“ kam als Schalter und hätte als Skript nie gefunden werden können (und umgekehrt)."""
    for name in ("Staubsauger wischen", "Skript Staubsauger wischen"):
        if domain == "script" or not name.startswith("Skript"):
            assert _ziele([SPERRE, ding], A(domain, "turn_on", name), name) == [ding["entity_id"]]


def test_skript_im_genannten_raum():
    assert _ziele([SPERRE, WISCHEN], A("switch", "turn_on", "Staubsauger wischen", bereiche=["Flur"]), "Staubsauger wischen im Flur") == ["script.wischen"]
    kueche = {**WISCHEN, "bereich": "Küche"}
    with pytest.raises(schalten.SchaltFehler, match="finde ich nicht"):
        _ziele([SPERRE, kueche], A("switch", "turn_on", "Staubsauger wischen", bereiche=["Flur"]), "Staubsauger wischen im Flur")


@pytest.mark.parametrize("aktion", [A("switch", "turn_on", "Staubsauger"), A("switch", "turn_on", "Staubsaugerroboter"),
                                    A("switch", "turn_off", "Staubsauger wischen")])
def test_skript_nur_mit_ganzem_namen_und_nur_zum_starten(aktion):
    with pytest.raises(schalten.SchaltFehler, match="finde ich nicht"):
        _ziele([SPERRE, WISCHEN], aktion)


@pytest.mark.parametrize("domain", ["switch", "light"])
def test_gleichnamiges_geraet_geht_vor(domain):
    assert _ziele([WISCHEN, _geraet("switch.wischen", "Staubsauger wischen")], A(domain, "turn_on", "Staubsauger wischen")) == ["switch.wischen"]


def test_gesperrtes_skript_bleibt_gesperrt():
    with pytest.raises(schalten.Gesperrt, match="Staubsauger wischen ist nicht freigegeben"):
        _ziele([{**WISCHEN, "darf": False}], A("switch", "turn_on", "Staubsauger wischen"), "Staubsauger wischen")


def test_ki_bekommt_die_namen_der_freigegebenen_ablaeufe(bauen):
    g, haus, api = bauen(_aufrufe(("smarthome_schalten", {"satz": "Wäsche-Check"})), _ki(A("switch", "turn_on", "Wäsche-Check")), _text("Läuft."),
                         entitaet=ABLAEUFE)
    _sag(g, "Wäsche-Check")
    assert geschaltet(haus) == ["script.waesche"]
    werkzeug = next(t for t in api.anfragen[0]["tools"] if t["function"]["name"] == "smarthome_schalten")["function"]["description"]
    assert "„Staubsauger saugen“, „Wäsche-Check“" in werkzeug       # schon bei der ersten Frage, ohne Schalten davor
    absicht = api.anfragen[1]["messages"][0]["content"]
    assert "Staubsauger saugen (switch), Wäsche-Check (script)" in absicht


def test_namen_folgen_den_freigaben(bauen):
    g, haus, _ = bauen(entitaet={"k_script.waesche": "erlaubt"})
    w = g.werkzeuge
    w.ablaeufe_auffrischen()
    assert w.ablaeufe == [("Wäsche-Check", "script")]
    w._ha = None        # unverändert: Home Assistant wird nicht noch einmal gefragt
    w.ablaeufe_auffrischen()
    del w._ha
    erlauben(w, entitaet={"k_script.waesche": "verboten"})
    w.ablaeufe_auffrischen()
    assert w.ablaeufe == [] and "Abläufe" not in w._schalt_definition()["description"]


def test_ohne_home_assistant_geht_die_frage_weiter(bauen):
    g, _, _ = bauen(entitaet=ABLAEUFE)
    w, versuche = g.werkzeuge, []

    def weg(*a, **k):
        versuche.append(a)
        raise httpx.ConnectError("weg")
    w._ha = weg
    w.ablaeufe_auffrischen()
    w.ablaeufe_auffrischen()
    assert len(versuche) == 1 and w.ablaeufe == []       # nicht bei jeder Frage wieder warten


def test_name_eines_ablaufs_ist_kein_abgeschriebenes_beispiel(bauen):
    """Bei freier Formulierung setzt das Modell den Namen aus der Beschreibung ein. Genau das soll es."""
    g, _, _ = bauen()
    g.werkzeuge.ablaeufe = [("Boden im Flur wischen", "script")]
    assert g._aufruf_pruefen("smarthome_schalten", {"satz": "Boden im Flur wischen"}, "Mach bitte sauber", [])[1] is None


# ---------------------------------------------------------------- Datei fehlt oder ist beschädigt

def test_am_anfang_ist_nichts_freigegeben(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", bereiche=["Büro"])), eingestellt=False)
    assert _sag(g, "Licht im Büro aus") == freigaben.NOCH_NICHTS and not haus.gesendet
    assert g.werkzeuge._w_smarthome_geraete(suche="Schreibtisch")      # lesen geht


def test_beschaedigte_datei(bauen):
    g, haus, _ = bauen(_ki(A("light", "turn_off", bereiche=["Büro"])))
    g.werkzeuge.freigaben.datei.write_text("{kaputt", encoding="utf-8")
    assert _sag(g, "Licht im Büro aus") == freigaben.BESCHAEDIGT and not haus.gesendet
    assert g.werkzeuge._w_smarthome_frage("Ist das Licht im Büro an?")["typ"] == "error"
    assert "beschädigt" in g.werkzeuge.ausfuehren("smarthome_geraete", {"suche": "Büro"}) and not haus.gefragt


# ---------------------------------------------------------------- Prüfstelle 2: Was darf überhaupt hinaus?

@pytest.mark.parametrize("pfad, daten, frei", [
    ("light/turn_off", {"entity_id": "light.schreibtisch"}, True), ("light/turn_off", {"entity_id": ["light.buro"]}, True),
    ("switch/turn_off", {"entity_id": ["switch.tasmota_1"]}, True), ("todo/add_item", {"entity_id": "todo.einkauf", "item": "Mehl"}, True),
    ("switch/turn_off", {"entity_id": ["switch.tasmota_5"]}, False), ("switch/turn_off", {"entity_id": ["switch.tasmota_1", "switch.tasmota_5"]}, False),
    ("light/turn_off", {"entity_id": "all"}, False), ("light/turn_off", {"area_id": "buro"}, False), ("light/turn_off", {}, False),
    ("light/turn_off", {"entity_id": ["light.schreibtisch"], "area_id": "flur"}, False), ("light/turn_off", {"entity_id": ["light.gibtsnicht"]}, False),
    ("lock/unlock", {"entity_id": ["lock.tuer"]}, False), ("homeassistant/turn_off", {"entity_id": ["light.schreibtisch"]}, False),
    ("todo/add_item", {"entity_id": "todo.andere", "item": "Mehl"}, False), ("light/toggle", {"entity_id": ["light.schreibtisch"]}, False)])
def test_letzte_kontrolle_vor_dem_senden(bauen, pfad, daten, frei):
    g, haus, _ = bauen()
    w = g.werkzeuge
    w.cfg["einkaufsliste"]["entity"] = "todo.einkauf"
    if frei:
        w._ha("POST", f"/api/services/{pfad}", json=daten)
    else:
        with pytest.raises(NichtFreigegeben):
            w._ha("POST", f"/api/services/{pfad}", json=daten)
    assert bool(haus.gesendet) is frei


@pytest.mark.parametrize("methode, pfad", [("POST", "/api/states/light.schreibtisch"), ("DELETE", "/api/states/light.schreibtisch"),
                                           ("POST", "/api/events/x"), ("POST", "/api/conversation/process"), ("PUT", "/api/services/light/turn_off")])
def test_andere_schreibende_aufrufe_gehen_nie_hinaus(bauen, methode, pfad):
    g, _, _ = bauen()
    g.werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail(f"gesendet: {r.url}")))
    with pytest.raises(NichtFreigegeben):
        g.werkzeuge._ha(methode, pfad, json={"text": "Licht aus", "entity_id": ["light.schreibtisch"]})


def test_trockenmodus_gilt_weiter_und_beruecksichtigt_die_freigaben(bauen):
    g, haus, _ = bauen(_ki(A("switch", "turn_off", "Tasmota TV", "Umwälzpumpe")))
    g.werkzeuge.cfg["homeassistant"]["trockenmodus"] = True
    antwort = _sag(g, "Tasmota TV und Umwälzpumpe aus")
    assert antwort.startswith("Trockenmodus: Ich würde jetzt") and antwort.endswith(PUMPE_ZU) and not haus.gesendet
    with pytest.raises(Trockenmodus):
        g.werkzeuge._ha("POST", "/api/services/light/turn_off", json={"entity_id": ["light.schreibtisch"]})


# ---------------------------------------------------------------- Kacheln der App

def test_kachel_haelt_sich_an_die_freigaben(bauen):
    g, haus, _ = bauen()
    w = g.werkzeuge
    assert steuerung.umschalten(w, "light.schreibtisch")["zustand"] == "off"
    with pytest.raises(ValueError, match="Tasmota_Umwaelzpumpe ist nicht freigegeben."):
        steuerung.umschalten(w, "switch.tasmota_5")
    with pytest.raises(ValueError, match="keinen Zugriff"):
        steuerung.umschalten(w, "switch.kamera")
    assert len(haus.gesendet) == 1
    zur_wahl = {x["entity"] for x in steuerung.schaltbare_geraete(w)}
    assert {"light.schreibtisch", "switch.tasmota_1"} <= zur_wahl and not zur_wahl & {"switch.tasmota_5", "switch.kamera", "switch.sauger"}


def test_app_erfaehrt_dass_die_kachel_nicht_darf(bauen):
    """Die App zeigt dann eine kurze Einblendung – nur für diese Antwort, nicht auch für die nächste."""
    g, haus, api = bauen(_aufrufe(("smarthome_schalten", {"satz": "Umwälzpumpe aus"})), _ki(PUMPE),
                       _aufrufe(("smarthome_schalten", {"satz": "Tasmota TV aus"})), _ki(TV_NAME), _text("Erledigt."))
    a = types.SimpleNamespace(cfg=g.cfg, werkzeuge=g.werkzeuge, _app_gehirn=g)
    g.app = True

    def fragen(text):
        ereignisse = []
        steuerung.fragen(a, text, False, lambda art, d: ereignisse.append((art, d)), kachel=True)
        return ereignisse[-1]
    art, d = fragen("Schalte die Umwälzpumpe aus")
    assert art == "fertig" and d["antwort"] == PUMPE_ZU and d["nicht_freigegeben"] is True and not haus.gesendet
    assert len(api.anfragen) == 2       # der Kachel-Hinweis ist kein zweiter Wunsch, das Modell schreibt nichts dazu
    art, d = fragen("Schalte Tasmota TV aus")
    assert art == "fertig" and "nicht_freigegeben" not in d and geschaltet(haus) == ["switch.tasmota_1"]


def test_geraete_kachel_meldet_die_sperre_an_die_app(bauen):
    g, haus, _ = bauen()
    s = steuerung.steuerung_starten(types.SimpleNamespace(cfg=g.cfg, werkzeuge=g.werkzeuge), 0)
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.server_port}/schalten", b'{"entity": "switch.tasmota_5"}'), timeout=5)
        assert e.value.code == 400
        assert json.loads(e.value.read()) == {"fehler": "Tasmota_Umwaelzpumpe ist nicht freigegeben.", "nicht_freigegeben": True}
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.server_port}/schalten", b'{"entity": "lock.tuer"}'), timeout=5)
        assert "nicht_freigegeben" not in json.loads(e.value.read())
    finally:
        s.shutdown()
    assert not haus.gesendet


def test_kachel_mit_verbotenem_geraet_zeigt_keinen_zustand(bauen):
    g, _, _ = bauen()
    assert g.werkzeuge.lesbar(["light.schreibtisch", "switch.kamera", "switch.tasmota_5"]) == ["light.schreibtisch", "switch.tasmota_5"]
