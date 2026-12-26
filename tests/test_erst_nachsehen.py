"""Erst nachsehen, dann handeln: Aktionen warten auf die Ergebnisse, gefundene Bilder bekommt das Modell zu sehen, verteilte Farben
bleiben. Anlass: „Such ein Bild von einem Papagei und stelle das Badlicht auf die Farben ein“ (Log vom 24.12.2026)."""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace as N

import httpx
import pytest

from assistent import schalten
from assistent.config import STANDARD, _mischen
from assistent.gehirn import Gehirn, GehirnLokal
from assistent.gehirn_saetze import bedingt
from assistent.werkzeuge import Werkzeuge

from .haus_nachbau import Haus
from .test_schalten_ablauf import L, _ki
from .test_lokal import Attrappe, _aufrufe, _text

JPG = b"\xff\xd8\xff\xe0" + b"x" * 500
PAPAGEI = "Such im Netz ein Bild von einem Papagei und stelle das Badlicht auf die Farben ein"


def _bauen(tmp_path, antworten, bild=JPG, **lokal):
    haus, api = Haus(), Attrappe(antworten)
    c = _mischen(STANDARD, {"gehirn": "lokal", "lokal": {"modell": "Qwen4-35B-NVFP4", "url": api.url, "werkzeuge": "nativ", **lokal}})
    c["daten_ordner"] = tmp_path
    c["websuche"].update(anbieter="searxng", searxng_url="http://searx.test")
    c["homeassistant"].update(url="http://ha.invalid", token="t", trockenmodus=False)
    w = Werkzeuge(c, ansage=lambda t: None)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(haus.http))

    def netz(req):
        if req.url.path == "/search":
            return httpx.Response(200, json={"results": [{"img_src": "http://searx.test/p.jpg", "title": "Ara", "url": "https://a.test/"}]})
        return httpx.Response(200, content=bild) if bild else httpx.Response(404)

    w.http = httpx.Client(transport=httpx.MockTransport(netz))
    wetter = []
    w._w_wetter = lambda **k: wetter.append(k) or {"regen": "nein"}
    g = GehirnLokal(c, w)
    return g, haus, api, wetter


def _sag(g, satz, app=False):
    g.app, gesagt = app, []
    g.fragen(satz, gesagt.append)
    return "".join(gesagt).strip()


def _schalten(satz):
    return ("smarthome_schalten", {"satz": satz})


def _alles(anfrage):
    return json.dumps(anfrage["messages"], ensure_ascii=False)


def test_aktion_wartet_auf_das_ergebnis(tmp_path):
    g, haus, api, wetter = _bauen(tmp_path, [
        _aufrufe(("wetter", {}), _schalten("Rollo im Büro zu")),
        _aufrufe(_schalten("Licht im Büro aus")), _ki(L("turn_off", "Büro")), _text("Erledigt, es bleibt trocken.")])
    assert "trocken" in _sag(g, "Wie wird das Wetter und mach danach passend dazu das Licht im Büro aus")
    assert len(wetter) == 1 and len(haus.gesendet) == 1        # nur der zweite, neu formulierte Aufruf schaltet
    assert "zurueckgestellt" in _alles(api.anfragen[1]) and '\\"regen\\"' in _alles(api.anfragen[1])


def test_zwei_aktionen_ohne_nachsehen_laufen_sofort(tmp_path):
    g, *_ = _bauen(tmp_path, [])
    assert g._zurueckstellen(["smarthome_schalten", "timer_stellen"]) == set()
    assert g._zurueckstellen(["wetter", "websuche"]) == set()
    assert g._zurueckstellen(["timer_stellen", "websuche"]) == {0}


KUCHEN = "Wenn in der Küche das Licht eingeschaltet ist, dann suche im Internet nach einem Kuchenrezept"


@pytest.mark.parametrize("an", [True, False])
def test_wenn_dann_eins_nach_dem_anderen(tmp_path, an):
    """Auch eine Suche wartet auf die Bedingung und wird nicht erzwungen, wenn sie nicht erfüllt ist."""
    zustand = ("smarthome_geraete", {"suche": "Küche"})
    suche = ("websuche", {"anfrage": "Kuchenrezept"})
    folge = [_aufrufe(suche, zustand)] + ([_aufrufe(suche), _text("Hier ein Rezept.")] if an else
                                          [_text("Das Licht ist aus."), _text("Das Licht ist aus, ich suche nichts.")])
    g, haus, api, _ = _bauen(tmp_path, folge)
    gesucht, alt = [], g.werkzeuge.ausfuehren
    g.werkzeuge.ausfuehren = lambda n, e: gesucht.append(n) or ("{}" if n == "websuche" else alt(n, e))
    assert _sag(g, KUCHEN) == ("Hier ein Rezept." if an else "Das Licht ist aus, ich suche nichts.")
    assert gesucht == ["smarthome_geraete"] + ["websuche"] * an and haus.gesendet == []


def test_die_ki_bekommt_die_reihenfolge_auch_gesagt(tmp_path):
    g, *_ = _bauen(tmp_path, [])
    assert "Erst nachsehen, dann handeln" in g._system_texte()[0]


def _assist_kennt_nichts(haus):
    """So antwortete Bens Home Assistant am 24.12.2026 um 11:25 Uhr."""
    haus.assist = lambda satz: {"response": {"response_type": "error", "data": {"code": "no_valid_targets"},
                                             "speech": {"plain": {"speech": "Licht existiert nicht"}}}}


@pytest.mark.parametrize("satz, stand, suchen", [
    ("wenn im Büro gerade das Licht an ist dann such mir bitte im Internet einen Rezept für Apfelkuchen", "on", True),
    ("wenn im Büro in das Licht gerade an ist dann such mir bitte ein Rezept jetzt für mandarinenkuchen", "off", False),
    ("wenn im Büro das Licht aus ist dann such mir doch bitte ein Rezept für melonenkuchen", "off", True)])
def test_buerolicht_kommt_aus_der_eigenen_liste(tmp_path, satz, stand, suchen):
    frage, suche = ("smarthome_frage", {"satz": "Ist das Licht im Büro an?"}), ("websuche", {"anfrage": "Kuchen"})
    g, haus, api, _ = _bauen(tmp_path, [_aufrufe(frage, suche)] + ([_aufrufe(suche), _text("Rezept.")] if suchen else
                                                                   [_text("Es ist aus."), _text("Es ist aus.")]))
    _assist_kennt_nichts(haus)
    haus.stand.update({"light.buro_deckenlampe": stand, "light.schreibtisch": "off"})
    gesucht, alt = [], g.werkzeuge.ausfuehren
    g.werkzeuge.ausfuehren = lambda n, e: gesucht.append(n) or ("{}" if n == "websuche" else alt(n, e))
    _sag(g, satz)
    assert gesucht == ["smarthome_frage"] + ["websuche"] * suchen and haus.gefragt == []
    assert f'\\"zustand\\": \\"{"an" if stand == "on" else "aus"}\\"' in _alles(api.anfragen[1])


def test_unbekannter_zustand_fragt_nach_statt_loszulegen(tmp_path):
    frage = "Das kann ich nicht abfragen. Willst du trotzdem das Rezept? Dann sag einfach „Ja“ und ich suche es sofort."
    satz = "Wenn im Gartenhaus das Licht an ist, dann such im Internet ein Rezept"
    g, haus, api, _ = _bauen(tmp_path, [_aufrufe(("smarthome_frage", {"satz": "Ist das Licht im Gartenhaus an?"})),
                                        _aufrufe(("websuche", {"anfrage": "Rezept"})), _text(frage)])
    _assist_kennt_nichts(haus)
    g.werkzeuge._w_websuche = lambda **k: pytest.fail("Bedingung unbekannt")
    assert _sag(g, satz) == frage and len(api.anfragen) == 3


@pytest.mark.parametrize("satz, zustand", [
    ("Ist das Licht im Büro an?", "an"), ("Ist das Bürolicht an?", "an"), ("Ist die Schreibtischlampe an?", "aus"),
    ("Brennt im Büro noch Licht?", "an"), ("Ist das Licht im Bad eingeschaltet?", "an"), ("Wie warm ist es im Büro?", None),
    ("Ist das Licht im Gartenhaus an?", None), ("Ist die Gartenlampe an?", None), ("Ist das Licht an?", None),
    ("Welche Lichter sind an?", "an"), ("Sind die Rollos im Büro zu?", "offen"),
    ("Welche Türen sind offen?", None), ("Ist die Haustür zu?", None), ("Ist die Bürotür offen?", None),
    ("Ist die Alarmanlage an?", None), ("Läuft der Staubsauger?", None)])
def test_zustand_aus_der_geraeteliste(satz, zustand):
    h = Haus()
    h.stand["light.schreibtisch"] = "off"
    h.stand.update({e: "open" for e in h.stand if e.startswith("cover.")})
    erg = schalten.zustand(satz, h.geraete())
    assert (erg or {}).get("zustand") == zustand


def test_wenn_dann_ohne_nachsehen_wird_erinnert(tmp_path):
    g, _, api, _ = _bauen(tmp_path, [_text("Hier ist ein Rezept: Mehl …"), _text("Welche Lampe meinst du?")])
    assert _sag(g, KUCHEN) == "Welche Lampe meinst du?"
    assert "Prüf zuerst die Bedingung" in api.anfragen[1]["messages"][-1]["content"]


@pytest.mark.parametrize("satz, ja", [
    (KUCHEN, True), ("Mach die Rollos zu, falls es regnet", True), ("Schau ob es regnet und dann mach die Rollos zu", True),
    ("Such im Netz, was passiert, wenn man Cola mit Milch mischt", False), ("Licht aus und wie wird das Wetter?", False)])
def test_bedingung_erkennen(satz, ja):
    assert bedingt(satz) is ja


def test_vergessene_aktion_geht_nicht_verloren(tmp_path):
    """Das Modell behauptet nach dem Wetter „ist aus“, ohne noch einmal zu schalten: erinnern, dann selbst ausführen."""
    g, haus, api, _ = _bauen(tmp_path, [
        _aufrufe(("wetter", {}), _schalten("Licht im Büro aus")), _text("Das Licht ist aus."), _text("Ist schon aus."),
        _ki(L("turn_off", "Büro")), _text("Licht ist aus, es bleibt trocken.")])
    assert _sag(g, "Licht im Büro aus und wie wird das Wetter?") == "Licht ist aus, es bleibt trocken."
    assert len(haus.gesendet) == 1
    assert "noch NICHT ausgeführt" in api.anfragen[2]["messages"][-1]["content"]


def test_bedingte_aktion_wird_nicht_erzwungen(tmp_path):
    g, haus, *_ = _bauen(tmp_path, [
        _aufrufe(("wetter", {}), _schalten("Licht im Büro aus")), _text("Es regnet nicht."), _text("Es regnet nicht, ich lasse es an.")])
    assert _sag(g, "Schau nach dem Wetter und falls es regnet, Licht im Büro aus") == "Es regnet nicht, ich lasse es an."
    assert haus.gesendet == []


def test_modell_sieht_das_gefundene_bild_und_schaltet_danach(tmp_path):
    g, haus, api, _ = _bauen(tmp_path, [
        _aufrufe(("bild_suchen", {"anfrage": "Papagei"}), _schalten("Badlicht auf Farben")),
        _aufrufe(_schalten("Licht im Bad auf rot, gelb und blau")), _ki(L("turn_on", "Badezimmer", werte={"color_name": "rot"})),
        _text("Rot, gelb und blau."), _text("Gern.")])
    _sag(g, PAPAGEI, app=True)
    assert [d["color_name"] for _, d in haus.gesendet] == ["red", "yellow", "blue"]
    bild = api.anfragen[1]["messages"][-1]
    assert bild["role"] == "user" and bild["content"][1]["image_url"]["url"].endswith(base64.b64encode(JPG).decode())
    _sag(g, "Danke dir", app=True)
    assert "base64" not in _alles(api.anfragen[-1])             # nicht im Verlauf mitschleppen


def test_zweiter_versuch_behaelt_die_farben_aus_dem_bild(tmp_path):
    """Der zweite Versuch nahm den gesprochenen Satz, in dem die Farben aus dem Bild gar nicht stehen."""
    g, haus, api, _ = _bauen(tmp_path, [
        _aufrufe(("bild_suchen", {"anfrage": "Papagei"})), _aufrufe(_schalten("Licht im Bad auf rot, gelb und blau")),
        _ki({"domain": "light", "dienst": "turn_on", "bereiche": ["Badezimmer"], "werte": {"color_name": "rot"}}),
        _ki(L("turn_on", "Badezimmer", werte={"color_name": "rot"})), _text("Fertig.")])
    _sag(g, PAPAGEI, app=True)
    assert [d["color_name"] for _, d in haus.gesendet] == ["red", "yellow", "blue"]


def test_nur_bilder_zeigen_laedt_nichts_und_endet(tmp_path):
    g, _, api, _ = _bauen(tmp_path, [_aufrufe(("bild_suchen", {"anfrage": "Hund"}))])
    g.werkzeuge.bild_laden = lambda b: pytest.fail("nicht nötig")
    assert _sag(g, "Zeig mir ein Bild von einem Hund und einer Katze", app=True) == "" and len(api.anfragen) == 1


def test_ohne_ladbares_bild_weiss_das_modell_es(tmp_path):
    g, _, api, _ = _bauen(tmp_path, [_aufrufe(("bild_suchen", {"anfrage": "Papagei"})), _text("Welche Farben denn?")], bild=b"")
    _sag(g, PAPAGEI, app=True)
    assert "Du siehst die Bilder nicht" in _alles(api.anfragen[1]) and "image_url" not in _alles(api.anfragen[1])


def test_server_ohne_bildverstaendnis(tmp_path):
    g, _, api, _ = _bauen(tmp_path, [_aufrufe(("bild_suchen", {"anfrage": "Papagei"})), _text("Welche Farben denn?")])
    echt, versuche = g._anfragen, []

    def anfragen(nachrichten, *a, **k):
        versuche.append(json.dumps(nachrichten))
        if "image_url" in versuche[-1]:
            r = httpx.Response(500, request=httpx.Request("POST", "http://x"))
            raise httpx.HTTPStatusError("image input is not supported", request=r.request, response=r)
        return echt(nachrichten, *a, **k)
    g._anfragen = anfragen
    assert _sag(g, PAPAGEI, app=True) == "Welche Farben denn?"
    assert g._blind and "image_url" in versuche[1] and "image_url" not in versuche[2]


def test_bild_laden_nicht_aus_dem_heimnetz(tmp_path):
    g, *_ = _bauen(tmp_path, [])
    lade = lambda u: g.werkzeuge.bild_laden([{"bild": u, "vorschau": u}])   # noqa: E731
    assert lade("http://searx.test/p.jpg")["typ"] == "image/jpeg"           # eigener Bild-Proxy
    assert lade("http://192.168.1.1/p.jpg") is None and lade("http://127.0.0.1/p.jpg") is None
    assert lade("http://searx.test.evil.invalid/p.jpg") is None


def test_verteilte_farben_werden_nicht_ueberschrieben(tmp_path):
    """Ornith stellte die Lampen für die übrige Farbe noch einmal um, am Ende fehlte Grün."""
    vier = "Licht im Bad auf grün, weiß, gelb und blau"
    g, haus, api, _ = _bauen(tmp_path, [
        _aufrufe(_schalten(vier)), _ki(L("turn_on", "Badezimmer", werte={"color_name": "grün"})),
        _aufrufe(_schalten("Badstrip1 blau")), _ki(L("turn_on", geraete=["Badstrip1"], werte={"color_name": "blau"})), _text("Fertig.")])
    _sag(g, "Stell die Farben im Bad auf dieses Bild und erzähl mir einen Witz", app=True)
    assert [d["color_name"] for _, d in haus.gesendet] == ["green", "white", "yellow"]
    assert "schon_fertig" in _alles(api.anfragen[-1])


def test_uebrige_farbe_beendet_die_antwort(tmp_path):
    g, haus, api, _ = _bauen(tmp_path, [_aufrufe(_schalten("Licht im Bad auf grün, weiß, gelb und blau")),
                                        _ki(L("turn_on", "Badezimmer", werte={"color_name": "grün"}))])
    assert _sag(g, "Stell die Farben im Bad auf dieses Bild", app=True) == "Erledigt. Für Blau ist keine Lampe übrig."
    assert len(haus.gesendet) == 3 and len(api.anfragen) == 2


@pytest.mark.parametrize("farbe", ["Weiss", "weiß", "Weiß"])
def test_weiss_mit_ss(tmp_path, farbe):
    g, haus, *_ = _bauen(tmp_path, [_ki(L("turn_on", "Badezimmer", werte={"color_name": farbe}))])
    _sag(g, "Licht im Bad auf weiss")
    assert haus.gesendet[0][1]["color_name"] == "white"


def test_unbekannte_farbe_bekommt_einen_zweiten_versuch(tmp_path):
    g, haus, api, _ = _bauen(tmp_path, [_ki(L("turn_on", "Badezimmer", werte={"color_name": "mint"})),
                                        _ki(L("turn_on", "Badezimmer", werte={"color_name": "grün"}))])
    _sag(g, "Licht im Bad auf mint")
    assert haus.gesendet[0][1]["color_name"] == "green" and "Möglich sind rot" in _alles(api.anfragen[1])
    g, haus, *_ = _bauen(tmp_path, [_ki(L("turn_on", "Badezimmer", werte={"color_name": "mint"})), _ki()])
    assert _sag(g, "Licht im Bad auf mint") == "Die Farbe mint kenne ich nicht." and haus.gesendet == []
    assert "in einem einzigen Aufruf" in json.dumps(g.runden, ensure_ascii=False)      # sonst kommt jede Farbe einzeln


def test_claude_wartet_auch_und_sieht_das_bild(tmp_path):
    g0, haus, *_ = _bauen(tmp_path, [])
    gesendet = []

    class Strom:
        def __init__(self, n): self.n = n
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def __iter__(self): return iter(())
        def get_final_message(self): return self.n

    def block(i, name, **e):
        return N(type="tool_use", id=str(i), name=name, input=e)
    folge = [("tool_use", [block(1, "bild_suchen", anfrage="Papagei"), block(2, "smarthome_schalten", satz="Bad auf Farben")]),
             ("end_turn", [N(type="text", text="Welche?")])]

    def stream(**k):
        gesendet.append(json.dumps(k["messages"], default=str, ensure_ascii=False))
        grund, inhalt = folge.pop(0)
        return Strom(N(content=inhalt, stop_reason=grund, usage=N(input_tokens=1, output_tokens=1)))
    g = Gehirn(g0.cfg, g0.werkzeuge, client=N(messages=N(stream=stream)))
    _sag(g, PAPAGEI, app=True)
    assert haus.gesendet == [] and "zurueckgestellt" in gesendet[1] and '"type": "image"' in gesendet[1]
    assert "base64" not in json.dumps(g.runden, default=str)
