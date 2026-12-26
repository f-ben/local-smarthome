"""Kleine gemeinsame Bausteine von Gehirn und Werkzeugen: Einheiten, Ja/Nein in den Einstellungen, Platzhalter, Anzahl."""
from __future__ import annotations

import json
import types

import pytest

from assistent import steuerung
from assistent.config import STANDARD, _mischen
from assistent.gehirn import GehirnLokal
from assistent.gehirn_lokal import kompakt_fuer
from assistent.gehirn_saetze import notweg_name
from assistent.gehirn_texte import kleiner_prompt, vorlage_fuellen
from assistent.werkzeuge import Werkzeuge


@pytest.mark.parametrize("einheit, watt", [("kW", 1500.0), ("KW", 1500.0), ("W", 1.5), ("", 1.5), (None, 1.5), ("fehlt", 1.5)])
def test_leistung_in_watt_und_kilowatt(tmp_path, einheit, watt):
    cfg = _mischen(STANDARD, {"strom": {"zaehler_sensor": "sensor.z"}})
    cfg["daten_ordner"] = tmp_path
    w = Werkzeuge(cfg, ansage=lambda t: None)
    attribute = {} if einheit == "fehlt" else {"unit_of_measurement": einheit}
    w._ha = lambda methode, pfad, **k: [] if "history" in pfad else {"state": "1.5", "attributes": attribute}
    assert w._netz_w() == w._ha_leistung_mittel("sensor.z", 5) == watt
    w.ha_aktiv = True
    assert steuerung.strom_kw(w) == round(watt / 1000, 2)


@pytest.mark.parametrize("wahl, kompakt, aus, an", [
    ("ja", True, False, True), ("true", True, False, True), (" AN ", True, False, True), ("1", True, False, True),
    ("nein", False, True, False), ("false", False, True, False), ("Aus", False, True, False), ("0", False, True, False),
    ("on", True, False, True), ("off", False, True, False),         # "on" in Anführungszeichen bleibt in YAML ein Text
    ("auto", True, True, False), ("websuche", True, True, False)])
def test_ja_und_nein_in_den_einstellungen(wahl, kompakt, aus, an):
    klein = {"modell": "Qwen3.5-2B"}
    assert kompakt_fuer({**klein, "kompakt": wahl}) is kompakt
    g = GehirnLokal.__new__(GehirnLokal)
    g.c = {**klein, "denken": wahl}
    assert (g.denken_aus(), g.denken_an()) == (aus, an)


def test_notweg_nur_fuer_auftraege_aus_denen_sich_der_aufruf_ablesen_laesst():
    for name in ("smarthome_schalten", "websuche", "bild_suchen", "video_zeigen"):
        assert notweg_name((name, "x")) == name
    assert notweg_name(("musik_abspielen", "websuche")) == notweg_name(("timer_stellen",)) == ""


def test_platzhalter_im_grossen_und_im_kleinen_prompt(tmp_path):
    (tmp_path / "klein.txt").write_text("# Kopf\n{name} aus {ort_text}: {persoenlichkeit} {notizen} {x}\n", encoding="utf-8")
    cfg = _mischen(STANDARD, {"assistent": {"name": "Jarvis", "ort": "Köln", "region": "", "persoenlichkeit": " nett ",
                                            "systemprompt_klein_datei": str(tmp_path / "klein.txt")}})
    # {notizen} kennt nur der große Prompt, im kleinen bleibt es stehen
    assert kleiner_prompt(cfg) == "Jarvis aus Köln: nett {notizen} {x}"
    assert vorlage_fuellen("{name} {notizen}{x}", {"name": "A"}) == "A {x}"


@pytest.mark.parametrize("anzahl, bilder, videos", [(None, 8, 3), (0, 8, 3), ("5", 5, 5), ("viele", 8, 3), ([1], 8, 3), (2.7, 2, 2)])
def test_anzahl_vom_modell(cfg_gehirn, anzahl, bilder, videos):
    g, gefragt = cfg_gehirn
    g._bilder_zeigen({"anfrage": "Pudel", "anzahl": anzahl})
    g._videos_zeigen({"anfrage": "Pudel", "anzahl": anzahl})
    assert gefragt == [bilder, videos]


@pytest.fixture
def cfg_gehirn(tmp_path):
    cfg = _mischen(STANDARD, {"gehirn": "lokal", "lokal": {"url": "http://x.invalid/v1", "modell": "Qwen4-35B"}})
    cfg["daten_ordner"] = tmp_path
    g, gefragt = GehirnLokal(cfg, Werkzeuge(cfg, ansage=lambda t: None)), []
    g.werkzeuge.bilder_suchen = g.werkzeuge.videos_suchen = lambda anfrage, anzahl: gefragt.append(anzahl)
    return g, gefragt


def test_ergebnis_als_text_und_aktionsflag(tmp_path):
    cfg = _mischen(STANDARD, {})
    cfg["daten_ordner"] = tmp_path
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w._w_wetter = lambda **k: {"ä": 1}
    w._w_notiz_merken = lambda **k: "ok"
    w._w_smarthome_schalten = lambda typ: {"typ": typ}
    w.aktion_ausgefuehrt = False
    assert w.ausfuehren("wetter", {}) == w._aufrufen("wetter", None) == '{"ä": 1}'
    assert w._aufrufen("notiz_merken", {}) == "ok" and json.loads(w._aufrufen("smarthome_schalten", {"typ": "action_done"}))
    w.ausfuehren("smarthome_schalten", {"typ": "trocken"})
    assert not w.aktion_ausgefuehrt             # geplante Aktionen und ein Trockenlauf zählen nicht
    w.ausfuehren("smarthome_schalten", {"typ": "action_done"})
    assert w.aktion_ausgefuehrt
    assert w.ausfuehren("gibtsnicht", {}) == "Unbekanntes Werkzeug: gibtsnicht"
    assert w.ausfuehren("wetter", {}) and w.ausfuehren("notiz_merken", {}) == "ok"


def test_ein_artikel_oder_mehrere(tmp_path):
    cfg = _mischen(STANDARD, {"einkaufsliste": {"quelle": "lokal"}})
    cfg["daten_ordner"] = tmp_path
    w = Werkzeuge(cfg, ansage=lambda t: None)
    gesehen = []
    w.einkaufsliste = lambda: types.SimpleNamespace(hinzufuegen=lambda a: gesehen.append(a) or {}, entfernen=lambda a: gesehen.append(a) or "")
    for a in ("Mehl", ["Mehl", "Eier"]):
        w.ausfuehren("einkaufsliste_hinzufuegen", {"artikel": a})
        w.ausfuehren("einkaufsliste_entfernen", {"artikel": a})
    assert gesehen == [["Mehl"], ["Mehl"], ["Mehl", "Eier"], ["Mehl", "Eier"]]
