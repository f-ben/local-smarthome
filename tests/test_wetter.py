"""Auswahl des Wetterdienstes: Alle Dienste liefern dieselbe Form, bei Ausfall springt Open-Meteo ein."""
import json
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest

from assistent import wetter
from assistent.config import laden
from assistent.web import regler
from assistent.werkzeuge import WMO, Werkzeuge

ZONE = ZoneInfo("Europe/Berlin")
JETZT = datetime(2026, 12, 27, 14, 20, tzinfo=ZONE)       # Sonntag
MITTERNACHT = JETZT.replace(hour=0, minute=0)
SCHLUESSEL = "geheimer-schluessel"


def _open_meteo():
    tage = [(MITTERNACHT + timedelta(days=n)).date().isoformat() for n in range(7)]
    return {"current": {"temperature_2m": 1.0, "apparent_temperature": 0.0, "weather_code": 3, "wind_speed_10m": 5,
                        "relative_humidity_2m": 80},
            "daily": {"time": tage, "weather_code": [3] * 7, "temperature_2m_max": [2.0] * 7,
                      "temperature_2m_min": [0.0] * 7, "precipitation_probability_max": [10] * 7,
                      "precipitation_sum": [0] * 7, "sunrise": [t + "T08:23" for t in tage],
                      "sunset": [t + "T16:28" for t in tage]}}


def _open_meteo_mit_stunden():
    zeiten = [JETZT.replace(minute=0) + timedelta(hours=n) for n in range(50)]
    return {**_open_meteo(), "hourly": {"time": [z.strftime("%Y-%m-%dT%H:%M") for z in zeiten], "temperature_2m": [5.0] * 50,
                                        "weather_code": [63 if n == 2 else 3 for n in range(50)],
                                        "precipitation": [1.5 if n == 2 else 0 for n in range(50)],
                                        "precipitation_probability": [80 if n == 2 else 10 for n in range(50)]}}


def _dwd(aendern=None):
    """169 Stunden: nachts 2, mittags 8 Grad, trocken und bedeckt."""
    stunden = []
    for n in range(169):
        zeit = MITTERNACHT + timedelta(hours=n)
        stunden.append({"timestamp": zeit.isoformat(), "temperature": 8.0 if zeit.hour == 13 else 2.0, "precipitation": 0.0,
                        "condition": "dry", "cloud_cover": 95, "wind_speed": 18.0, "relative_humidity": None,
                        "dew_point": 0.0, "precipitation_probability": 5, "precipitation_probability_6h": None})
    if aendern:
        aendern(stunden)
    return {"weather": stunden}


def _yr():
    reihe = []
    for n in range(0, 60):              # erst stündlich …
        zeit = datetime(2026, 12, 27, 13, tzinfo=timezone.utc) + timedelta(hours=n)
        reihe.append({"time": zeit.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {
            "instant": {"details": {"air_temperature": 5.0, "apparent_air_temperature": 2.4, "wind_speed": 5.0,
                                    "relative_humidity": 81.6}},
            "next_1_hours": {"summary": {"symbol_code": "lightrain" if n == 20 else "cloudy"},
                             "details": {"precipitation_amount": 1.5 if n == 20 else 0.0}}}})
    for n in range(0, 28):              # … dann alle sechs Stunden
        zeit = datetime(2026, 12, 30, 1, tzinfo=timezone.utc) + timedelta(hours=6 * n)
        reihe.append({"time": zeit.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {
            "instant": {"details": {"air_temperature": 1.0, "wind_speed": 2.0, "relative_humidity": 70.0}},
            "next_6_hours": {"summary": {"symbol_code": "snow"},
                             "details": {"precipitation_amount": 2.0, "air_temperature_max": 3.0, "air_temperature_min": -2.0}}}})
    return {"properties": {"timeseries": reihe}}


def _owm(req):
    assert req.url.params["appid"] == SCHLUESSEL and req.url.params["units"] == "metric"
    if req.url.path.endswith("/weather"):
        return {"main": {"temp": 6.4, "feels_like": 3.6, "humidity": 81}, "wind": {"speed": 4.0}, "weather": [{"id": 802}]}
    liste = []
    for n in range(40):                 # 5 Tage in Schritten von 3 Stunden, ab 16 Uhr
        zeit = MITTERNACHT + timedelta(hours=16 + 3 * n)
        e = {"dt": int(zeit.timestamp()), "main": {"temp": 4.0 + (zeit.hour == 13)}, "pop": 0.1, "weather": [{"id": 804}]}
        if n == 7:                      # Montag 13 Uhr
            e.update(pop=0.85, rain={"3h": 2.6}, weather=[{"id": 501}])
        liste.append(e)
    return {"list": liste}


def _werkzeuge(cfg, dienst, antworten, monkeypatch, schluessel=SCHLUESSEL):
    """antworten: Rechnername → Funktion(Anfrage), Wert oder Statuscode. → (Werkzeuge, angefragte Rechner)"""
    cfg["wetter"].update(dienst=dienst, openweathermap_key=schluessel)
    cfg["assistent"].update(breitengrad=51.152468, laengengrad=8.291357)
    gefragt = []

    def antwort(req):
        gefragt.append(req.url.host)
        a = antworten[req.url.host]
        a = a(req) if callable(a) else a
        return httpx.Response(a, text="kaputt") if isinstance(a, int) else httpx.Response(200, json=a)

    class Uhr(datetime):
        @classmethod
        def now(cls, tz=None):
            return JETZT.astimezone(tz)

    monkeypatch.setattr(wetter, "datetime", Uhr)
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w.http = httpx.Client(transport=httpx.MockTransport(antwort))
    return w, gefragt


OM, DWD, YR, OWM = "api.open-meteo.com", "api.brightsky.dev", "api.met.no", "api.openweathermap.org"


def test_standard_ist_open_meteo(cfg, monkeypatch):
    assert cfg["wetter"]["dienst"] == "open-meteo"
    w, gefragt = _werkzeuge(cfg, "open-meteo", {OM: _open_meteo()}, monkeypatch)
    d = w._w_wetter()
    assert gefragt == [OM] and "hinweis" not in d
    assert d["vorhersage"][0]["regen_wahrscheinlichkeit_prozent"] == 10


@pytest.mark.parametrize("dienst, rechner, antwort", [("dwd", DWD, _dwd()), ("yr", YR, _yr()), ("openweathermap", OWM, _owm)])
def test_alle_dienste_liefern_dieselbe_form(cfg, monkeypatch, dienst, rechner, antwort):
    w, gefragt = _werkzeuge(cfg, dienst, {rechner: antwort}, monkeypatch)
    d = json.loads(w.ausfuehren("wetter", {}))
    assert set(gefragt) == {rechner}
    assert set(d["jetzt"]) == {"temperatur_grad", "gefuehlt_grad", "wetter", "wind_kmh", "luftfeuchte_prozent"}
    assert None not in d["jetzt"].values() and d["jetzt"]["wetter"] in WMO.values()
    assert [t["tag"] for t in d["vorhersage"]][:4] == [
        "heute, Sonntag 27.12.", "morgen, Montag 28.12.", "übermorgen, Dienstag 29.12.", "Mittwoch 30.12."]
    for t in d["vorhersage"]:
        assert isinstance(t["max_grad"], int) and isinstance(t["min_grad"], int) and t["wetter"] in WMO.values()
        assert t["sonnenaufgang"].startswith("08:") and t["sonnenuntergang"].startswith("16:")


@pytest.mark.parametrize("dienst, rechner, antwort, erste, letzte, regen", [
    ("open-meteo", OM, _open_meteo_mit_stunden(), "heute 14 bis 15 Uhr: bedeckt, 5 Grad, Regen 10 %", "morgen 23 bis 24 Uhr: ",
     "heute 15 bis 16 Uhr: Regen, 5 Grad, Regen 80 %"),
    ("dwd", DWD, _dwd(), "heute 14 bis 15 Uhr: bedeckt, 2 Grad, Regen 5 %", "morgen 23 bis 24 Uhr: ", "morgen 11 bis 14 Uhr: bedeckt, 2 bis 8 Grad, Regen 5 %"),
    ("yr", YR, _yr(), "heute 14 bis 15 Uhr: bedeckt, 5 Grad, Regen 0 mm", "morgen 23 bis 24 Uhr: ", "morgen 8 bis 11 Uhr: leichter Regen, 5 Grad, Regen 1,5 mm"),
    ("openweathermap", OWM, _owm, "heute 14:20 bis 16 Uhr: bedeckt, 4 bis 6 Grad, Regen 10 %", "morgen 22 bis 1 Uhr: ",
     "morgen 10 bis 13 Uhr: Regen, 4 bis 5 Grad, Regen 85 %")])
def test_naechste_stunden_von_jedem_dienst(cfg, monkeypatch, dienst, rechner, antwort, erste, letzte, regen):
    """„Wie wird das Wetter die nächsten Stunden?“ beantwortete die Websuche, das Werkzeug kannte nur ganze Tage (30.12.2026)."""
    w, gefragt = _werkzeuge(cfg, dienst, {rechner: antwort}, monkeypatch)
    stunden = w._w_wetter()["naechste_stunden"]
    assert set(gefragt) == {rechner} and stunden[0] == erste and stunden[-1].startswith(letzte) and regen in stunden
    assert len(stunden) <= 20 and not any("None" in s or "unbekannt" in s for s in stunden)


def test_dwd_sechs_stunden_wahrscheinlichkeit_gilt_nicht_fuer_eine_stunde(cfg, monkeypatch):
    def aendern(stunden):
        stunden[18].update(precipitation_probability=20, precipitation_probability_6h=90)
    w, _ = _werkzeuge(cfg, "dwd", {DWD: _dwd(aendern)}, monkeypatch)
    d = w._w_wetter()
    assert "heute 17 bis 18 Uhr: bedeckt, 2 Grad, Regen 20 %" in d["naechste_stunden"]
    assert d["vorhersage"][0]["regen_wahrscheinlichkeit_prozent"] == 90


def test_ohne_stundenwerte_bleibt_die_tagesvorhersage(cfg, monkeypatch):
    w, _ = _werkzeuge(cfg, "open-meteo", {OM: _open_meteo()}, monkeypatch)
    assert "naechste_stunden" not in w._w_wetter()


def test_dwd_rechnet_fehlende_werte_aus(cfg, monkeypatch):
    """Der DWD nennt weder gefühlte Temperatur noch (in der Vorhersage) die Luftfeuchte."""
    w, _ = _werkzeuge(cfg, "dwd", {DWD: _dwd()}, monkeypatch)
    d = w._w_wetter()
    assert d["jetzt"] == {"temperatur_grad": 2, "gefuehlt_grad": -3, "wetter": "bedeckt", "wind_kmh": 18,
                          "luftfeuchte_prozent": 87}
    assert len(d["vorhersage"]) == 7
    assert (d["vorhersage"][1]["max_grad"], d["vorhersage"][1]["min_grad"]) == (8, 2)


def test_dwd_regen_um_mitternacht_gehoert_zum_vortag(cfg, monkeypatch):
    def aendern(stunden):
        stunden[48].update(precipitation=3.0, condition="rain", precipitation_probability=90)     # Dienstag 0 Uhr
    w, _ = _werkzeuge(cfg, "dwd", {DWD: _dwd(aendern)}, monkeypatch)
    _, montag, dienstag = w._w_wetter()["vorhersage"][:3]
    assert (montag["niederschlag_mm"], montag["wetter"], montag["regen_wahrscheinlichkeit_prozent"]) == (3, "Regen", 90)
    assert (dienstag["niederschlag_mm"], dienstag["wetter"]) == (0, "bedeckt")


@pytest.mark.parametrize("stunde, code", [
    ({"condition": "rain", "precipitation": 0.0, "cloud_cover": 90}, 3),       # Bright Sky sagt „rain“ auch bei 0 mm
    ({"condition": "rain", "precipitation": 0.4}, 61), ({"condition": "rain", "precipitation": 12}, 65),
    ({"condition": "snow", "precipitation": 2.0}, 73), ({"condition": "sleet", "precipitation": 0.3}, 68),
    ({"condition": "fog", "precipitation": 0, "cloud_cover": 100}, 45), ({"condition": "thunderstorm"}, 95),
    ({"condition": "dry", "cloud_cover": 0}, 0), ({"condition": "dry", "cloud_cover": 30}, 1),
    ({"condition": "dry", "cloud_cover": 60}, 2), ({"condition": None, "cloud_cover": None}, None)])
def test_dwd_wetterlage(stunde, code):
    assert wetter._dwd_code(stunde) == code


def test_yr_ohne_regenwahrscheinlichkeit(cfg, monkeypatch, caplog):
    caplog.set_level("INFO")
    w, _ = _werkzeuge(cfg, "yr", {YR: _yr()}, monkeypatch)
    d = w._w_wetter()
    assert d["jetzt"] == {"temperatur_grad": 5, "gefuehlt_grad": 2, "wetter": "bedeckt", "wind_kmh": 18, "luftfeuchte_prozent": 82}
    assert len(d["vorhersage"]) == 7
    assert not any("regen_wahrscheinlichkeit_prozent" in t for t in d["vorhersage"])       # kein „null“ fürs Modell
    montag, donnerstag = d["vorhersage"][1], d["vorhersage"][4]
    assert (montag["wetter"], montag["niederschlag_mm"]) == ("leichter Regen", 2)
    assert (donnerstag["max_grad"], donnerstag["min_grad"], donnerstag["wetter"]) == (3, -2, "Schneefall")
    assert "leichter Regen 5.0 bis 5.0 Grad, Regen 1.5 mm" in caplog.text


def test_yr_anfrage_nach_den_regeln_des_dienstes(cfg, monkeypatch):
    """yr.no lehnt Anfragen ohne eigene Kennung und mit mehr als 4 Nachkommastellen ab."""
    anfragen = []
    w, _ = _werkzeuge(cfg, "yr", {YR: lambda req: anfragen.append(req) or _yr()}, monkeypatch)
    w._w_wetter()
    assert anfragen[0].headers["user-agent"].startswith("local-smarthome")
    assert (anfragen[0].url.params["lat"], anfragen[0].url.params["lon"]) == ("51.1525", "8.2914")


@pytest.mark.parametrize("symbol, code", [("clearsky_day", 0), ("fair_night", 1), ("partlycloudy_day", 2), ("cloudy", 3),
                                          ("fog", 45), ("lightrain", 61), ("heavyrain", 65), ("rainshowers_day", 81),
                                          ("lightsnow", 71), ("heavysnowshowers_night", 86), ("sleet", 69),
                                          ("lightssleetshowersandthunder_day", 95), ("unbekanntes", None)])
def test_yr_wetterlage(symbol, code):
    assert wetter._yr_code(symbol) == code


def test_openweathermap_reicht_nur_fuenf_tage(cfg, monkeypatch):
    """Ohne Hinweis würde das Modell für den Samstag etwas erfinden."""
    w, _ = _werkzeuge(cfg, "openweathermap", {OWM: _owm}, monkeypatch)
    d = w._w_wetter()
    assert d["jetzt"] == {"temperatur_grad": 6, "gefuehlt_grad": 4, "wetter": "teils bewölkt", "wind_kmh": 14, "luftfeuchte_prozent": 81}
    assert [t["tag"].split(", ")[-1] for t in d["vorhersage"]] == [
        "Sonntag 27.12.", "Montag 28.12.", "Dienstag 29.12.", "Mittwoch 30.12.", "Donnerstag 31.12."]     # Freitag nur bis 13 Uhr
    assert d["hinweis"] == "Die Vorhersage reicht nur bis Donnerstag 31.12. Für spätere Tage gibt es keine Werte."
    montag = d["vorhersage"][1]
    assert (montag["wetter"], montag["niederschlag_mm"], montag["regen_wahrscheinlichkeit_prozent"]) == ("Regen", 3, 85)


@pytest.mark.parametrize("nummer, code", [(211, 95), (301, 51), (500, 61), (501, 63), (503, 65), (511, 66), (521, 81), (522, 82),
                                          (601, 73), (612, 68), (616, 69), (622, 86), (741, 45), (800, 0), (804, 3), (999, None)])
def test_openweathermap_wetterlage(nummer, code):
    assert wetter._owm_code(nummer) == code and (code is None or code in WMO)


def _keine_verbindung(req):
    raise httpx.ConnectTimeout("zu langsam", request=req)


@pytest.mark.parametrize("dienst, rechner, antwort, grund", [
    ("dwd", DWD, 404, "Antwort 404"), ("yr", YR, 403, "Antwort 403"), ("openweathermap", OWM, 401, "Antwort 401"),
    ("dwd", DWD, {"weather": []}, "keine Werte"), ("yr", YR, {"unerwartet": 1}, "KeyError"),
    ("openweathermap", OWM, _keine_verbindung, "ConnectTimeout"), ("wetter.com", "", 0, "unbekannter Dienst")])
def test_faellt_der_dienst_aus_antwortet_open_meteo(cfg, monkeypatch, caplog, dienst, rechner, antwort, grund):
    caplog.set_level("INFO")
    w, gefragt = _werkzeuge(cfg, dienst, {rechner: antwort, OM: _open_meteo()}, monkeypatch)
    d = w._w_wetter()
    assert gefragt[-1] == OM and d["jetzt"]["temperatur_grad"] == 1 and len(d["vorhersage"]) == 7 and "hinweis" not in d
    warnung = next(r.getMessage() for r in caplog.records if r.name == "assistent.wetter" and r.levelname == "WARNING")
    assert grund in warnung and "Open-Meteo" in warnung
    assert not any(SCHLUESSEL in r.getMessage() for r in caplog.records if r.name.startswith("assistent"))


def test_openweathermap_ohne_schluessel_fragt_gar_nicht_erst(cfg, monkeypatch, caplog):
    w, gefragt = _werkzeuge(cfg, "openweathermap", {OM: _open_meteo()}, monkeypatch, schluessel="")
    assert w._w_wetter()["vorhersage"] and gefragt == [OM]
    assert "OPENWEATHERMAP_API_KEY fehlt" in caplog.text


@pytest.mark.parametrize("datum, breite, laenge, zone, zeiten", [
    (date(2026, 12, 20), 50.11, 8.68, "Europe/Berlin", ("08:21", "16:24")),
    (date(2026, 6, 20), 50.11, 8.68, "Europe/Berlin", ("05:15", "21:38")),
    (date(2026, 12, 20), 78.0, 15.0, "Europe/Oslo", (None, None))])          # Polarnacht
def test_sonnenzeiten(datum, breite, laenge, zone, zeiten):
    assert wetter.sonnenzeiten(datum, breite, laenge, ZoneInfo(zone)) == zeiten


# ---------------------------------------------------------------- Auswahl im Webinterface

def test_auswahl_bietet_genau_die_vorhandenen_dienste():
    r = regler.ALLE["wetter.dienst"]
    assert r["art"] == "auswahl"
    assert {o[0] for o in r["optionen"]} == {wetter.STANDARDDIENST, *wetter.DIENSTE}
    assert regler.pruefen("wetter.dienst", "dwd") == ("dwd", "")
    assert regler.pruefen("wetter.dienst", "wetter.com")[1]


def test_auswahl_speichern_legt_den_abschnitt_an(tmp_path):
    """Bens config.yaml hat noch keinen Abschnitt „wetter“."""
    from tests.test_protokoll import _modelle

    m, neustarts = _modelle(tmp_path, text="audio:\n  lautstaerke: 70   # Start\n")
    r = next(r for g in m.regler()["gruppen"] for r in g["regler"] if r["schluessel"] == "wetter.dienst")
    assert r["wert"] == "open-meteo"
    e = m.regler_speichern({"wetter.dienst": "dwd"})
    assert e["ok"] and "OPENWEATHERMAP" not in e["hinweis"] and not neustarts
    assert laden(tmp_path / "config.yaml")["wetter"]["dienst"] == "dwd"
    assert "lautstaerke: 70   # Start" in (tmp_path / "config.yaml").read_text(encoding="utf-8")


def test_openweathermap_waehlen_erinnert_an_den_schluessel(tmp_path, monkeypatch):
    from tests.test_protokoll import _modelle

    monkeypatch.delenv("OPENWEATHERMAP_API_KEY", raising=False)
    m, _ = _modelle(tmp_path, text="wetter:\n  dienst: dwd\n")
    assert "OPENWEATHERMAP_API_KEY" in m.regler_speichern({"wetter.dienst": "openweathermap"})["warnung"]
    m._env = lambda: {"OPENWEATHERMAP_API_KEY": "x"}
    assert "warnung" not in m.regler_speichern({"wetter.dienst": "openweathermap"})


def test_schluessel_kommt_aus_der_env(tmp_path, monkeypatch):
    from assistent.web.server import ENV_BEKANNT

    monkeypatch.setenv("OPENWEATHERMAP_API_KEY", "abc")
    (tmp_path / "config.yaml").write_text("wetter:\n  dienst: openweathermap\n", encoding="utf-8")
    assert laden(tmp_path / "config.yaml")["wetter"] == {"dienst": "openweathermap", "openweathermap_key": "abc"}
    assert "OPENWEATHERMAP_API_KEY" in ENV_BEKANNT
