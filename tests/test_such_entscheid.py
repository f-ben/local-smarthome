"""Das Modell entscheidet vorab, ob gesucht wird, und eine angekündigte Suche wird eingefordert. Anlass: Log vom 30.12.2026, Gemma 26B
schrieb viermal „Moment, ich schau nach.“, suchte nicht und riet („4 Stunden 30 von Köln nach Fleckenberg“)."""
from __future__ import annotations

import json

import httpx
import pytest

from assistent.gehirn import gehirn_erstellen
from assistent.gehirn_aufrufe import MarkenFilter
from assistent.gehirn_saetze import suche_angekuendigt
from assistent.werkzeuge import Werkzeuge

from .test_lokal import Attrappe, _aufrufe, _text

CFG = {"gehirn": "lokal", "lokal": {"modell": "gemma-4-26b-a4b"}}
FAHRT = "und wie lange von köln nach fleckenberg"
TREFFER = [{"titel": "Route", "url": "https://route.example/1", "auszug": "Köln – Fleckenberg: 104 km, 1 Stunde 17 Minuten"}]


def _json(d) -> bytes:
    return json.dumps({"choices": [{"message": {"content": d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)}}]}).encode()


def _bauen(cfg, monkeypatch, antworten, treffer=TREFFER):
    api = Attrappe(antworten)
    cfg["lokal"]["url"] = api.url
    w = Werkzeuge(cfg, ansage=lambda t: None)
    gesucht = []
    monkeypatch.setattr(w, "_w_websuche", lambda anfrage, zeitraum=None: (gesucht.append(anfrage), {"treffer": treffer})[1])
    return gehirn_erstellen(cfg, w), api, gesucht


def _fragen(g, text):
    stuecke = []
    return g.fragen(text, stuecke.append), "".join(stuecke)


# ---------------------------------------------------------------- Vorentscheidung

@pytest.mark.such_entscheid
def test_modell_entscheidet_mit_dem_gespraech_und_die_treffer_gehen_mit(cfg, monkeypatch):
    g, api, gesucht = _bauen(cfg, monkeypatch, [
        _json({"suche": "Entfernung Nürnberg Schmallenberg"}), _text("Etwa 290 Kilometer.")])
    g.runden = [[{"role": "user", "content": "plz gebiet 90x ist welcher teil?"}, {"role": "assistant", "content": "Das ist Nürnberg."}]]
    g.letzte_aktivitaet = __import__("time").monotonic()
    antwort, _ = _fragen(g, "wie weit ist das von 57392 weg")
    assert gesucht == ["Entfernung Nürnberg Schmallenberg"] and antwort == "Etwa 290 Kilometer."
    vorab, haupt = api.anfragen
    assert "tools" not in vorab and "Das ist Nürnberg." in vorab["messages"][-1]["content"]
    assert vorab["messages"][-1]["content"].endswith("Neue Frage: wie weit ist das von 57392 weg")
    assert "Der Nutzer wohnt in" in vorab["messages"][-1]["content"] and "Deutschland." in vorab["messages"][-1]["content"]
    assert "1 Stunde 17 Minuten" in haupt["messages"][-1]["content"]
    assert g.runden[-1][0]["content"] == "wie weit ist das von 57392 weg"      # Treffer nicht im Verlauf


@pytest.mark.such_entscheid
@pytest.mark.parametrize("frage", ["Wie lange läuft der Timer noch?", "Wie viele Minuten hat ein Tag?"])
def test_ohne_noetige_suche_wird_nicht_gesucht(cfg, monkeypatch, frage):
    # „Wie viele“ steht in der Wortliste – das Modell weiß es besser
    g, api, gesucht = _bauen(cfg, monkeypatch, [_json({"suche": None}), _text("1440.")])
    _fragen(g, frage)
    assert gesucht == [] and "Suchtreffer" not in api.anfragen[1]["messages"][-1]["content"]


@pytest.mark.such_entscheid
@pytest.mark.parametrize("auskunft", ["keine Ahnung", {"suche": 5}, {"anfrage": "x"}, ""])
def test_ohne_brauchbare_auskunft_gilt_die_wortliste(cfg, monkeypatch, auskunft):
    antworten = [_json(auskunft)] + ([_json("")] if auskunft == "" else []) + [_text("Olaf.")]
    g, _, gesucht = _bauen(cfg, monkeypatch, antworten)
    assert _fragen(g, "Wer ist der Bundeskanzler?")[0] == "Olaf." and gesucht == ["Wer ist der Bundeskanzler"]


@pytest.mark.such_entscheid
@pytest.mark.parametrize("satz", ["Setz Milch auf die Einkaufsliste", "Such mir ein Rezept für Gulasch", "wie wird das wetter und mach das bürolicht aus"])
def test_bei_auftraegen_keine_vorentscheidung(cfg, monkeypatch, satz):
    g, _, _ = _bauen(cfg, monkeypatch, [])
    monkeypatch.setattr(g, "_such_entscheid", lambda text: pytest.fail("unnötige Anfrage"))
    monkeypatch.setattr(g, "_ein_aufruf", lambda *a, **k: None)
    g.fragen(satz, lambda t: None)


@pytest.mark.such_entscheid
@pytest.mark.parametrize("thema, erwartet", [("wetter", []), ("Waehrung", []), ("anderes", ["Wetter Frankfurt"]), (None, ["Wetter Frankfurt"])])
def test_wetter_und_waehrung_nie_im_netz(cfg, monkeypatch, thema, erwartet):
    """„wie wird das wetter morgen“ suchte erst bei Google, bevor es den Wetterdienst fragte (30.12.2026)."""
    g, _, gesucht = _bauen(cfg, monkeypatch, [_json({"thema": thema, "suche": "Wetter Frankfurt"}), _text("Es regnet.")])
    _fragen(g, "wie wird das wetter morgen")
    assert gesucht == erwartet


@pytest.mark.such_entscheid
def test_abgeschaltet_keine_vorentscheidung(cfg, monkeypatch):
    cfg["websuche"]["vorab"] = False
    g, api, gesucht = _bauen(cfg, monkeypatch, [_text("Hallo!")])
    assert _fragen(g, "Wer ist der Bundeskanzler?")[0] == "Hallo!" and gesucht == [] and len(api.anfragen) == 1


@pytest.mark.such_entscheid
def test_kaputte_suche_wird_gesagt(cfg, monkeypatch):
    g, api, _ = _bauen(cfg, monkeypatch, [_json({"suche": "Bundeskanzler"}), _text("Ich konnte nicht nachschauen.")])
    monkeypatch.setattr(g.werkzeuge, "_w_websuche", lambda **k: (_ for _ in ()).throw(httpx.ConnectError("kein Netz")))
    _fragen(g, "Wer regiert?")
    assert "nicht live nachschauen" in api.anfragen[1]["messages"][-1]["content"]


@pytest.mark.such_entscheid
def test_gesperrte_suche_sagt_warum_und_sucht_nicht_noch_einmal(cfg, monkeypatch):
    g, api, _ = _bauen(cfg, monkeypatch, [_json({"suche": "Rezept Erdbeerboden"}), _text("Google sperrt gerade.")])
    monkeypatch.setattr(g.werkzeuge, "_w_websuche", lambda **k: {"fehler": "nichts", "grund": "Google sperrt gerade wegen zu vieler Anfragen"})
    _fragen(g, "Rezept für Erdbeerboden?")
    inhalt = api.anfragen[1]["messages"][-1]["content"]
    assert "Google sperrt gerade wegen zu vieler Anfragen. Such nicht noch einmal" in inhalt and "kein Internet" not in inhalt


# ---------------------------------------------------------------- „Ich schau nach“ einfordern

@pytest.mark.parametrize("text, ja", [
    ("Moment, ich schau nach.", True), ("Ich schau nach, wie lang die Fahrt ist. Etwa 5 Stunden.", True), ("Ich schaue kurz nach.\n5 Stunden", True),
    ("Tut mir leid. Moment, ich schau nach.\n\nEs sind 260 km.", True), ("Ich schau mal für dich nach, wie lange ein Ei kocht.", True),
    ("ich suche den genauen Zeitraum.", True), ("Ich werde das nachschauen.", True), ("websuche anfrage=ersatzteile autos", True),
    ("Moment, ich rechne das kurz aus und schau nach.", True), ("Moment, ich schau nach", True),
    ("Soll ich nachschauen?", False), ("Schau ich danach?", False), ("Das konnte ich nicht nachschauen.", False),
    ("Schau am besten im Handbuch nach.", False), ("Nach dem Kochen schau ich dir gern zu.", False), ("Ich sehe, dass das Licht an ist.", False),
    ("Ich kann das leider nicht nachsehen.", False), ("Das sind 1440 Minuten.", False), ("Ich habe nach der Fahrzeit gesucht.", False),
])
def test_ankuendigung_erkannt(text, ja):
    assert (suche_angekuendigt(text) is not None) is ja


def test_wachsender_text_zaehlt_erst_mit_satzende():
    assert suche_angekuendigt("Moment, ich schau nach", fertig=False) is None
    satz = "Moment, ich schau nach."
    assert suche_angekuendigt(satz + " Es", fertig=False) == len(satz)


def test_angekuendigte_suche_wird_eingefordert_und_geratenes_nie_gesagt(cfg, monkeypatch):
    g, api, gesucht = _bauen(cfg, monkeypatch, [
        _text("Moment, ich ", "schau nach.", "\nDas dauert etwa ", "5 Stunden."),
        _aufrufe(("websuche", {"anfrage": "Fahrzeit Köln Fleckenberg"})), _text("1 Stunde und 17 Minuten.")])
    monkeypatch.setattr(g, "_ki_json", lambda *a: {"seite": False})
    antwort, gesagt = _fragen(g, FAHRT)
    assert gesucht == ["Fahrzeit Köln Fleckenberg"]
    assert gesagt.startswith("Moment, ich schau nach.\n") and "5 Stunden" not in gesagt and "5 Stunden" not in antwort
    assert "1 Stunde und 17 Minuten." in antwort and gesagt.count("schau nach") == 1
    hinweis = api.anfragen[1]["messages"]
    assert hinweis[-2] == {"role": "assistant", "content": "Moment, ich schau nach."} and "kein Werkzeug aufgerufen" in hinweis[-1]["content"]


def test_ankuendigung_nicht_doppelt(cfg, monkeypatch):
    ruf = _aufrufe(("websuche", {"anfrage": "Fahrzeit Köln Fleckenberg"}))
    nochmal = _text("Moment, ich schau nach.").replace(b"data: [DONE]\n\n", b"") + ruf
    g, _, _ = _bauen(cfg, monkeypatch, [_text("Moment, ich schau nach. 5 Stunden."), nochmal, _text("1 Stunde und 17 Minuten.")])
    monkeypatch.setattr(g, "_ki_json", lambda *a: {"seite": False})
    assert _fragen(g, FAHRT)[1].count("schau nach") == 1


def test_mit_aufruf_bleibt_alles_wie_es_war(cfg, monkeypatch):
    ruf = _aufrufe(("websuche", {"anfrage": "Köln Fleckenberg"}))
    g, api, _ = _bauen(cfg, monkeypatch, [_text("Moment, ich schau nach. Gleich hab ich es.").replace(b"data: [DONE]\n\n", b"") + ruf, _text("77 Minuten.")])
    monkeypatch.setattr(g, "_ki_json", lambda *a: {"seite": False})
    gesagt = _fragen(g, FAHRT)[1]
    assert gesagt.startswith("Moment, ich schau nach. Gleich hab ich es.") and "77 Minuten." in gesagt and len(api.anfragen) == 2


@pytest.mark.such_entscheid
def test_sucht_auch_nach_dem_hinweis_nicht_dann_sucht_das_programm(cfg, monkeypatch):
    g, _, gesucht = _bauen(cfg, monkeypatch, [
        _json({"suche": None}), _text("Moment, ich schau nach. 5 Stunden."), _text("Es sind 5 Stunden."),
        _json({"suche": "Fahrzeit Köln Fleckenberg"}), _text("1 Stunde und 17 Minuten."), _json({"seite": False})])
    antwort, gesagt = _fragen(g, FAHRT)
    assert gesucht == ["Fahrzeit Köln Fleckenberg"] and "5 Stunden" not in gesagt and "17 Minuten" in antwort


@pytest.mark.such_entscheid
def test_zweimal_unnoetig_dann_gilt_die_antwort(cfg, monkeypatch):
    g, _, gesucht = _bauen(cfg, monkeypatch, [
        _json({"suche": None}), _text("Ich schau mal nach, wie lange ein Ei kocht."), _text("Etwa 8 Minuten."), _json({"suche": None})])
    antwort, _ = _fragen(g, "Wie lange kocht ein Ei?")
    assert gesucht == [] and antwort.endswith("Etwa 8 Minuten.") and "nicht geklappt" not in antwort


@pytest.mark.such_entscheid
def test_nach_der_vorab_suche_wird_nichts_eingefordert(cfg, monkeypatch):
    g, api, _ = _bauen(cfg, monkeypatch, [_json({"suche": "Köln Fleckenberg"}), _text("Moment, ich schau nach. 1 Stunde und 17 Minuten.")])
    assert "17 Minuten" in _fragen(g, FAHRT)[0] and len(api.anfragen) == 2


def test_ankuendigung_eines_hausgeraets_reicht_mit_dem_hauswerkzeug(cfg, monkeypatch):
    cfg["homeassistant"].update(url="http://ha.invalid", token="x")
    g, _, gesucht = _bauen(cfg, monkeypatch, [
        _text("Ich schau nach."), _aufrufe(("smarthome_frage", {"satz": "Ist das Fenster offen?"})), _text("Es ist zu.")])
    monkeypatch.setattr(g.werkzeuge, "_w_smarthome_frage", lambda **k: {"typ": "query_answer", "antwort_von_home_assistant": "zu"})
    assert _fragen(g, "Ist das Fenster offen?")[0].endswith("Es ist zu.") and gesucht == []


def test_ohne_websuche_wird_nichts_eingefordert(cfg, monkeypatch):
    cfg["websuche"]["anbieter"] = "aus"
    g, api, _ = _bauen(cfg, monkeypatch, [_text("Ich schau nach. 5 Stunden.")])
    assert _fragen(g, FAHRT)[0] == "Ich schau nach. 5 Stunden." and len(api.anfragen) == 1


# ---------------------------------------------------------------- Zeichensalat

@pytest.mark.parametrize("roh, sauber", [
    ('<|"|>Nürnberg ist 292 km weg.', "Nürnberg ist 292 km weg."), ("Fertig.<|im_end|>", "Fertig."), ("Ja<turn|> nein<|channel>.", "Ja nein."),
    ("3 < 5 und 7 > 2", "3 < 5 und 7 > 2"), ("a <b> c", "a <b> c"), ("Ende <", "Ende <"), ("a || b <| c", "a || b <| c"),
])
def test_marken_verschwinden_egal_wie_der_text_zerschnitten_ist(roh, sauber):
    for n in range(1, len(roh) + 1):
        f = MarkenFilter()
        assert "".join(f.feed(roh[i:i + n]) for i in range(0, len(roh), n)) + f.flush() == sauber


def test_antwort_ohne_marken_auch_im_verlauf(cfg, monkeypatch):
    # Log 30.12.2026, 12:57: Die Antwort begann mit <|"|>
    g, _, _ = _bauen(cfg, monkeypatch, [_text('<|"', '|>', "Etwa 290", " Kilometer.")])
    antwort, gesagt = _fragen(g, "Hallo")
    assert antwort == gesagt == "Etwa 290 Kilometer." and g.runden[-1][-1]["content"] == "Etwa 290 Kilometer."


@pytest.mark.such_entscheid
@pytest.mark.parametrize("satz", ["Wie viele Tage sind es vom 19.10.26 bis zum 31.12.26", "Was gibt es Neues von der ESA?"])
def test_keine_suche_noetig_heisst_auch_keine_denkphase(cfg, monkeypatch, satz):
    """Log 31.12.2026: „Suche nötig? nein“, trotzdem Denkphase wegen der Wortliste – 20 s, dann leere Antwort."""
    cfg["lokal"]["denken"] = "websuche"
    g, api, gesucht = _bauen(cfg, monkeypatch, [_json({"thema": "anderes", "suche": None}), _text("Das sind 73 Tage.")])
    _fragen(g, satz)
    assert gesucht == [] and not g._jetzt_denken
    assert api.anfragen[1]["reasoning_effort"] == "none"
