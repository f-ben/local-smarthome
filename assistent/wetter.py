"""Wetterdienste: Open-Meteo, Deutscher Wetterdienst (über Bright Sky), yr.no (MET Norway) und OpenWeatherMap.

Jeder Dienst antwortet anders. `holen()` bringt alle auf dieselbe Form, damit das Werkzeug `wetter` in werkzeuge.py nichts
davon wissen muss: {"heute": date, "jetzt": {…}, "stunden": [{…}], "tage": [{…}]}, dazu "kuerzer", wenn es keine 7 Tage sind. Wetterlagen sind
überall WMO-Codes (Tabelle `WMO` dort).
Fällt der gewählte Dienst aus, springt Open-Meteo ein; der Grund steht im Log.
"""
from __future__ import annotations

import logging
import math
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

STANDARDDIENST = "open-meteo"
TAGE = 7
EINZELN = 6                # der Verlauf bis morgen 24 Uhr nennt so viele Stunden einzeln, danach je drei zusammen
ERSATZ_NACH_S = 6          # antwortet der gewählte Dienst so lange nicht, fragt der Assistent Open-Meteo
KENNUNG = {"User-Agent": "local-smarthome/2"}     # yr.no lehnt Anfragen ohne eigene Kennung ab
NASS_AB_MM = 0.2           # weniger Niederschlag am Tag macht aus „bedeckt“ keinen Regentag


class WetterFehler(RuntimeError):
    """Der gewählte Dienst kann gerade nicht antworten."""


def holen(http, dienst: str, breite: float, laenge: float, zeitzone: str, schluessel: str = "",
          jetzt: datetime | None = None) -> dict:
    """Wetter vom gewählten Dienst, notfalls von Open-Meteo."""
    dienst = str(dienst or STANDARDDIENST).strip().lower()
    zone = ZoneInfo(zeitzone)
    jetzt = (jetzt or datetime.now(zone)).astimezone(zone)
    if dienst != STANDARDDIENST:
        try:
            if dienst not in DIENSTE:
                raise WetterFehler("unbekannter Dienst")
            d = DIENSTE[dienst](http, breite, laenge, jetzt, schluessel)
            log.info("Wetterdienst: %s", dienst)
            return dict(d, kuerzer=len(d["tage"]) < TAGE)
        except Exception as e:  # noqa: BLE001 – egal woran es liegt: Open-Meteo kann noch antworten
            # Ohne die Adresse: Bei OpenWeatherMap steht der Schlüssel darin
            grund = str(e) if isinstance(e, WetterFehler) else type(e).__name__
            log.warning("Wetterdienst %s: %s – nehme Open-Meteo", dienst, grund)
    return open_meteo(http, breite, laenge, zeitzone, jetzt)


def _json(http, adresse: str, params: dict) -> dict:
    r = http.get(adresse, params=params, headers=KENNUNG, timeout=ERSATZ_NACH_S)
    if r.status_code != 200:
        raise WetterFehler(f"Antwort {r.status_code}")
    return r.json()


# ---------------------------------------------------------------- Open-Meteo

def open_meteo(http, breite: float, laenge: float, zeitzone: str, jetzt: datetime) -> dict:
    r = http.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": breite,
        "longitude": laenge,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation,relative_humidity_2m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                 "precipitation_sum,sunrise,sunset",
        "hourly": "temperature_2m,weather_code,precipitation,precipitation_probability",
        "forecast_hours": 50,           # bis morgen 24 Uhr
        "timezone": zeitzone,
        # Immer die ganze Woche, das Modell wählt die Zahl der Tage nicht: Bei „morgen“ schickten die Modelle tage=1
        # (Log 21.12.2026, 20:23), bei „am Samstag“ Nemotron E4B an einem Dienstag oft nur 3 (22.12.2026).
        "forecast_days": TAGE,
    })
    r.raise_for_status()
    d = r.json()
    c, t = d["current"], d["daily"]
    tage = [{
        "datum": date.fromisoformat(datum),
        "code": t["weather_code"][i],
        "max": t["temperature_2m_max"][i],
        "min": t["temperature_2m_min"][i],
        "prozent": t["precipitation_probability_max"][i],
        "mm": t["precipitation_sum"][i],
        "aufgang": t["sunrise"][i][-5:],
        "untergang": t["sunset"][i][-5:],
    } for i, datum in enumerate(t["time"])]
    h = d.get("hourly") or {}
    zeiten = [datetime.fromisoformat(z).replace(tzinfo=jetzt.tzinfo) for z in h.get("time", [])]
    # Niederschlag und Wahrscheinlichkeit gelten für die Stunde davor
    abschnitte = [(z - timedelta(hours=1), *werte) for z, *werte in zip(
        zeiten, h.get("weather_code", []), h.get("precipitation", []), h.get("precipitation_probability", []))]
    return {
        "heute": tage[0]["datum"],            # Open-Meteo beginnt mit heute
        "jetzt": {"temperatur": c["temperature_2m"], "gefuehlt": c["apparent_temperature"], "code": c["weather_code"],
                  "wind_kmh": c["wind_speed_10m"], "feuchte": c["relative_humidity_2m"]},
        "stunden": _verlauf(list(zip(zeiten, h.get("temperature_2m", []))), abschnitte, jetzt),
        "tage": tage,
    }


# ---------------------------------------------------------------- Deutscher Wetterdienst über brightsky.dev

def dwd(http, breite: float, laenge: float, jetzt: datetime, _schluessel: str = "") -> dict:
    heute = jetzt.date()
    stunden = _json(http, "https://api.brightsky.dev/weather", {
        "lat": round(breite, 4), "lon": round(laenge, 4), "date": heute.isoformat(),
        "last_date": (heute + timedelta(days=TAGE)).isoformat(), "tz": str(jetzt.tzinfo)})["weather"]
    temperaturen, abschnitte, einzeln, aktuell = [], [], [], None
    for s in stunden:
        zeit = datetime.fromisoformat(s["timestamp"]).astimezone(jetzt.tzinfo)
        code = _dwd_code(s)
        if s.get("temperature") is not None:
            temperaturen.append((zeit, s["temperature"]))
            if zeit <= jetzt or aktuell is None:
                aktuell = (s, code)
        prozente = [p for p in (s.get("precipitation_probability"), s.get("precipitation_probability_6h")) if p is not None]
        # Der Niederschlag gilt für die Stunde davor: 0 Uhr gehört noch zum Vortag
        abschnitte.append((zeit - timedelta(hours=1), code, s.get("precipitation"), max(prozente, default=None)))
        # Die Wahrscheinlichkeit für sechs Stunden steht nur bei jeder sechsten, für diese eine Stunde wäre sie viel zu hoch
        einzeln.append((*abschnitte[-1][:3], s.get("precipitation_probability")))
    if aktuell is None:
        raise WetterFehler("keine Werte für diesen Ort")
    s, code = aktuell
    temperatur, wind, feuchte = s["temperature"], s.get("wind_speed"), s.get("relative_humidity")
    if feuchte is None and s.get("dew_point") is not None:
        feuchte = round(100 * _dampfdruck(s["dew_point"]) / _dampfdruck(temperatur))
    return {
        "heute": heute,
        "jetzt": {"temperatur": temperatur, "gefuehlt": _gefuehlt(temperatur, feuchte, wind), "code": code,
                  "wind_kmh": wind, "feuchte": feuchte},
        "stunden": _verlauf(temperaturen, einzeln, jetzt),
        "tage": _tage(temperaturen, abschnitte, heute, breite, laenge, jetzt.tzinfo),
    }


def _dwd_code(s: dict) -> int | None:
    """Bright Sky nennt „rain“ auch bei 0 mm – als Regen zählt nur, was messbar fällt."""
    lage, mm, wolken = s.get("condition"), s.get("precipitation") or 0, s.get("cloud_cover")
    if lage == "thunderstorm":
        return 95
    if lage == "hail":
        return 96
    if mm > 0:
        if lage == "snow":
            return _stufe(mm, 1, 4, (71, 73, 75))
        if lage == "sleet":
            return 68 if mm < 1 else 69
        return _stufe(mm, 2.5, 10, (61, 63, 65))
    if lage == "fog":
        return 45
    if wolken is None:
        return None
    return 0 if wolken < 12.5 else 1 if wolken < 37.5 else 2 if wolken < 80 else 3


# ---------------------------------------------------------------- yr.no (MET Norway)

def yr(http, breite: float, laenge: float, jetzt: datetime, _schluessel: str = "") -> dict:
    # Höchstens 4 Nachkommastellen, sonst lehnt der Dienst die Anfrage ab
    reihe = _json(http, "https://api.met.no/weatherapi/locationforecast/2.0/complete",
                  {"lat": round(breite, 4), "lon": round(laenge, 4)})["properties"]["timeseries"]
    temperaturen, abschnitte, aktuell = [], [], None
    for eintrag in reihe:
        zeit = datetime.fromisoformat(eintrag["time"].replace("Z", "+00:00")).astimezone(jetzt.tzinfo)
        d = eintrag["data"]
        werte = d["instant"]["details"]
        temperaturen.append((zeit, werte["air_temperature"]))
        # Zuerst kommt jede Stunde, nach etwa drei Tagen nur noch jede sechste
        block = d.get("next_1_hours") or d.get("next_6_hours")
        code = _yr_code(block["summary"]["symbol_code"]) if block else None
        if block:
            angaben = block.get("details") or {}
            abschnitte.append((zeit, code, angaben.get("precipitation_amount"), angaben.get("probability_of_precipitation")))
            if "next_1_hours" not in d:
                temperaturen += [(zeit, angaben[k]) for k in ("air_temperature_max", "air_temperature_min") if k in angaben]
        if aktuell is None or zeit <= jetzt:
            aktuell = (werte, code)
    if aktuell is None:
        raise WetterFehler("keine Werte für diesen Ort")
    w, code = aktuell
    wind = w["wind_speed"] * 3.6
    gefuehlt = w.get("apparent_air_temperature")
    if gefuehlt is None:
        gefuehlt = _gefuehlt(w["air_temperature"], w.get("relative_humidity"), wind)
    return {
        "heute": jetzt.date(),
        "jetzt": {"temperatur": w["air_temperature"], "gefuehlt": gefuehlt, "code": code, "wind_kmh": wind,
                  "feuchte": round(w["relative_humidity"])},
        "stunden": _verlauf(temperaturen, abschnitte, jetzt),
        "tage": _tage(temperaturen, abschnitte, jetzt.date(), breite, laenge, jetzt.tzinfo),
    }


def _yr_code(symbol: str) -> int | None:
    """„lightrainshowers_day“ → 80. Liste: api.met.no/weatherapi/weathericon"""
    s = symbol.split("_")[0]
    if "thunder" in s:
        return 95
    stufe = 0 if s.startswith("light") else 2 if s.startswith("heavy") else 1
    if "sleet" in s:
        return 68 if stufe == 0 else 69
    if "snow" in s:
        return (85, 85, 86)[stufe] if "showers" in s else (71, 73, 75)[stufe]
    if "rain" in s:
        return (80, 81, 82)[stufe] if "showers" in s else (61, 63, 65)[stufe]
    return {"clearsky": 0, "fair": 1, "partlycloudy": 2, "cloudy": 3, "fog": 45}.get(s)


# ---------------------------------------------------------------- OpenWeatherMap (kostenloser Schlüssel, 5 Tage)

def openweathermap(http, breite: float, laenge: float, jetzt: datetime, schluessel: str = "") -> dict:
    if not schluessel:
        raise WetterFehler("OPENWEATHERMAP_API_KEY fehlt")
    params = {"lat": round(breite, 4), "lon": round(laenge, 4), "units": "metric", "appid": schluessel}
    c = _json(http, "https://api.openweathermap.org/data/2.5/weather", params)
    reihe = _json(http, "https://api.openweathermap.org/data/2.5/forecast", params)["list"]
    werte, wind = c["main"], (c.get("wind") or {}).get("speed")
    temperaturen, abschnitte = [(jetzt, werte["temp"])], []
    for e in reihe:
        zeit = datetime.fromtimestamp(e["dt"], jetzt.tzinfo)
        temperaturen.append((zeit, e["main"]["temp"]))
        mm = sum((e.get(art) or {}).get("3h", 0) for art in ("rain", "snow"))
        prozent = None if e.get("pop") is None else round(e["pop"] * 100)
        # Regenmenge und Wahrscheinlichkeit gelten für die drei Stunden davor
        abschnitte.append((max(zeit - timedelta(hours=3), jetzt), _owm_code(e["weather"][0]["id"]), mm, prozent))
    return {
        "heute": jetzt.date(),
        "jetzt": {"temperatur": werte["temp"], "gefuehlt": werte.get("feels_like"), "code": _owm_code(c["weather"][0]["id"]),
                  "wind_kmh": None if wind is None else wind * 3.6, "feuchte": werte.get("humidity")},
        "stunden": _verlauf(temperaturen, abschnitte, jetzt),
        "tage": _tage(temperaturen, abschnitte, jetzt.date(), breite, laenge, jetzt.tzinfo),
    }


def _owm_code(nummer: int) -> int | None:
    """Wetternummer von OpenWeatherMap (openweathermap.org/weather-conditions) → WMO."""
    genau = {500: 61, 501: 63, 511: 66, 520: 80, 521: 81, 531: 81, 600: 71, 601: 73, 602: 75, 611: 69, 616: 69, 620: 85,
             621: 85, 622: 86, 800: 0, 801: 1, 802: 2, 803: 3, 804: 3}
    if nummer in genau:
        return genau[nummer]
    return {2: 95, 3: 51, 5: 65 if nummer < 510 else 82, 6: 68, 7: 45}.get(nummer // 100)


DIENSTE = {"dwd": dwd, "yr": yr, "openweathermap": openweathermap}


# ---------------------------------------------------------------- Gemeinsames

def _stufe(wert: float, ab_zwei: float, ab_drei: float, codes: tuple):
    return codes[0] if wert < ab_zwei else codes[1] if wert < ab_drei else codes[2]


def _tage(temperaturen: list, abschnitte: list, heute: date, breite: float, laenge: float, zone) -> list[dict]:
    """Einzelne Stunden zu Tagen zusammenfassen. temperaturen: (Zeit, Grad), abschnitte: (Beginn, Code, mm, Prozent)."""
    tage = []
    for n in range(TAGE):
        datum = heute + timedelta(days=n)
        grad = [(z, t) for z, t in temperaturen if z.date() == datum]
        # Ein angebrochener letzter Tag hätte falsche Höchstwerte (heute darf angebrochen sein)
        if not grad or (n and max(z for z, _ in grad).hour < 15):
            continue
        teile = [a for a in abschnitte if a[0].date() == datum]
        mm = round(sum(a[2] or 0 for a in teile), 1)
        aufgang, untergang = sonnenzeiten(datum, breite, laenge, zone)
        tage.append({
            "datum": datum,
            "code": _tagescode(teile, mm),
            "max": max(t for _, t in grad),
            "min": min(t for _, t in grad),
            "prozent": max((a[3] for a in teile if a[3] is not None), default=None),
            "mm": mm,
            "aufgang": aufgang,
            "untergang": untergang,
        })
    if not tage:
        raise WetterFehler("keine Vorhersage für diesen Ort")
    return tage


def _verlauf(temperaturen: list, abschnitte: list, jetzt: datetime) -> list[dict]:
    """Von jetzt bis morgen 24 Uhr, zuerst einzeln, dann je drei zusammen. OpenWeatherMap kennt nur Schritte von drei Stunden.
    temperaturen und abschnitte wie bei _tage."""
    enden = [a[0] for a in abschnitte[1:]]
    if len(enden) > 1:
        enden.append(abschnitte[-1][0] + (enden[-1] - enden[-2]))
    gruppen: list[list] = []          # [Beginn, Ende, Abschnitte]
    for a, ende in zip(abschnitte, enden):
        if ende <= jetzt or a[0].date() > jetzt.date() + timedelta(days=1):
            continue
        if gruppen and gruppen[-1][0] >= jetzt + timedelta(hours=EINZELN - 1) and ende - gruppen[-1][0] <= timedelta(hours=3):
            gruppen[-1][1] = ende
            gruppen[-1][2].append(a)
        else:
            gruppen.append([a[0], ende, [a]])
    stunden = []
    for beginn, ende, teile in gruppen:
        grad = [t for z, t in temperaturen if beginn <= z <= ende and t is not None]
        if grad:
            mm = round(sum(a[2] or 0 for a in teile), 1)
            stunden.append({"von": beginn, "bis": ende, "code": _tagescode(teile, mm), "min": min(grad), "max": max(grad), "mm": mm,
                            "prozent": max((a[3] for a in teile if a[3] is not None), default=None)})
    return stunden


def _tagescode(teile: list, mm: float) -> int | None:
    """Ein nasser Tag heißt nach seinem stärksten Niederschlag, ein trockener nach dem, was tagsüber überwiegt."""
    codes = [(z.hour, c) for z, c, _, _ in teile if c is not None]
    nass = [c for _, c in codes if c >= 50]
    if nass and (mm >= NASS_AB_MM or max(nass) >= 95):
        return max(nass)
    trocken = [c for h, c in codes if c < 50 and 7 <= h < 20] or [c for _, c in codes if c < 50]
    if trocken:
        return Counter(trocken).most_common(1)[0][0]
    return max(nass, default=None)


def _dampfdruck(grad: float) -> float:
    """Sättigungsdampfdruck in hPa (Magnus-Formel)."""
    return 6.112 * math.exp(17.62 * grad / (243.12 + grad))


def _gefuehlt(grad: float, feuchte: float | None, wind_kmh: float | None) -> float | None:
    """Gefühlte Temperatur nach Steadman, für Dienste, die keine nennen."""
    if feuchte is None or wind_kmh is None:
        return None
    return grad + 0.33 * feuchte / 100 * _dampfdruck(grad) - 0.7 * wind_kmh / 3.6 - 4


def sonnenzeiten(datum: date, breite: float, laenge: float, zone) -> tuple[str | None, str | None]:
    """Sonnenauf- und -untergang als „08:23“, auf etwa eine Minute genau. None, wenn die Sonne nicht auf- oder untergeht."""
    n = (datum - date(2000, 1, 1)).days - laenge / 360        # Tage seit 1.1.2000, 12 Uhr Weltzeit, bis zum Mittag am Ort
    anomalie = math.radians((357.5291 + 0.98560028 * n) % 360)
    mitte = 1.9148 * math.sin(anomalie) + 0.02 * math.sin(2 * anomalie) + 0.0003 * math.sin(3 * anomalie)
    bahn = math.radians((math.degrees(anomalie) + mitte + 180 + 102.9372) % 360)
    mittag = n + 0.0053 * math.sin(anomalie) - 0.0069 * math.sin(2 * bahn)
    neigung = math.asin(math.sin(bahn) * math.sin(math.radians(23.4397)))
    b = math.radians(breite)
    kosinus = (math.sin(math.radians(-0.833)) - math.sin(b) * math.sin(neigung)) / (math.cos(b) * math.cos(neigung))
    if not -1 <= kosinus <= 1:
        return None, None
    halb = math.degrees(math.acos(kosinus)) / 360
    beginn = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)
    return tuple((beginn + timedelta(days=mittag + s, seconds=30)).astimezone(zone).strftime("%H:%M")
                 for s in (-halb, halb))
