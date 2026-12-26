"""Hat das Gerät wirklich geschaltet?

Home Assistant bestätigt mit seiner Antwort nur, dass der Befehl angekommen ist. Der Fire TV lief nach „ausschalten“ weiter,
und der Assistent sagte „ist aus“ (24.12.2026). Deshalb liest `Werkzeuge.schalt_ausfuehren` danach den Zustand und vergleicht ihn
hier mit dem Ziel. Es zählt der Zielzustand, nicht die Änderung: War das Licht schon an, ist „Licht an“ erfüllt.

Geprüft werden die einzelnen Geräte, nie die Gruppe: „Büro“ stand auf „an“, während die einzige Lampe darin nicht erreichbar war.
"""
from __future__ import annotations

import json

# Nur, was zum Vergleichen gebraucht wird: Alle Zustände des Hauses wären bei jedem Schalten einige hundert Kilobyte
_FELDER = ("brightness", "color_mode", "hs_color", "color_temp_kelvin", "min_color_temp_kelvin", "max_color_temp_kelvin",
           "supported_color_modes", "current_position", "temperature", "percentage")
OHNE_NACHWEIS = ("scene", "script")         # Home Assistant meldet nur, dass sie gestartet wurden
LANGSAM = ("cover", "climate")              # Funk mit Batterie, Motoren: melden sich später

# Farbton und Sättigung der Farbnamen aus schalten.FARBEN
_FARBTON = {"red": 0, "green": 120, "blue": 240, "yellow": 60, "orange": 39, "purple": 300, "violet": 300, "pink": 350,
            "turquoise": 174, "gold": 51}
_BUNT = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def vorlage(ids: list[str]) -> str:
    """Template für Home Assistant: {entity_id: {"zustand": …, …}}. Fehlt ein Gerät, kennt Home Assistant es nicht."""
    return ("{%- set ns = namespace(l=[]) -%}{%- for e in " + json.dumps(sorted(ids)) + " if states[e] is not none -%}"
            "{%- set a = states[e].attributes -%}{%- set ns.l = ns.l + [{'entity_id': e, 'zustand': states[e].state, "
            + ", ".join(f"'{f}': a.get('{f}')" for f in _FELDER) + "}] -%}{%- endfor -%}{{ ns.l | to_json }}")


def lesen(daten) -> dict[str, dict]:
    daten = json.loads(daten) if isinstance(daten, str) else daten
    if not isinstance(daten, list):
        raise ValueError("keine Liste von Zuständen")
    return {d["entity_id"]: d for d in daten if isinstance(d, dict) and d.get("entity_id")}


def _farbe(werte: dict, j: dict) -> str:
    modi = set(j.get("supported_color_modes") or ())
    farbe, kelvin = werte.get("color_name"), werte.get("color_temp_kelvin")
    if kelvin:
        if not modi & (_BUNT | {"color_temp"}):
            return "farbe"
        if j.get("color_temp_kelvin") is None:      # bunte Lampe ohne eigenes Weiß: Sie mischt es
            return "" if "color_temp" not in modi else "wert"
        ziel = min(max(kelvin, j.get("min_color_temp_kelvin") or 0), j.get("max_color_temp_kelvin") or 99999)
        return "" if abs(j["color_temp_kelvin"] - ziel) <= 0.12 * ziel else "wert"
    if not farbe:
        return ""
    weiss = farbe == "white"
    if not modi & _BUNT:
        return "" if weiss and "color_temp" in modi else "farbe"
    if not j.get("hs_color"):
        return "wert"
    ton, satt = j["hs_color"]
    if weiss:
        return "" if satt <= 25 or j.get("color_mode") == "color_temp" else "wert"
    if farbe not in _FARBTON:
        return ""
    abstand = abs(ton - _FARBTON[farbe]) % 360
    return "" if j.get("color_mode") != "color_temp" and satt >= 15 and min(abstand, 360 - abstand) <= 45 else "wert"


def _licht(werte: dict, v: dict, j: dict) -> str:
    an, hell = j["zustand"] == "on", (j.get("brightness") or 0) / 2.55
    prozent, stufe = werte.get("brightness_pct"), werte.get("brightness_step_pct")
    if prozent == 0 or (stufe or 0) < 0 and not an:
        return "zustand" if an else ""
    if not an:
        return "zustand"
    if prozent is not None and abs(hell - prozent) > 6:
        return "wert"
    if stufe:
        davor = (v.get("brightness") or 0) / 2.55
        if not (hell > davor + 0.5 or hell >= 98 if stufe > 0 else hell < davor - 0.5 or hell <= 5):
            return "wert"
    return _farbe(werte, j)


def _rollo(dienst: str, werte: dict, v: dict, j: dict) -> str:
    """Losfahren reicht: Bis ein Rollo unten ist, vergeht eine halbe Minute."""
    z, pos, davor = j["zustand"], j.get("current_position"), v.get("current_position")
    bewegt = None not in (pos, davor) and pos - davor
    if dienst == "stop_cover":
        ok = z not in ("opening", "closing")
    elif dienst == "open_cover":
        ok = z == "opening" or (z == "open" if pos is None else pos >= 95 or bewegt > 0)
    elif dienst == "close_cover":
        ok = z in ("closing", "closed") or bewegt < 0
    else:
        ziel = werte.get("position", 0)
        ok = z in ("opening", "closing") or pos is None or abs(pos - ziel) <= 5 or davor is not None and abs(pos - ziel) < abs(davor - ziel)
    return "" if ok else "zustand"


def fehlt(e: str, dienst: str, werte: dict, vorher: dict | None, jetzt: dict | None) -> str:
    """"" = das Ziel ist erreicht. Sonst der Grund: weg (nicht erreichbar), zustand, wert oder farbe (kann sie keine)."""
    art, v, j = e.split(".", 1)[0], vorher or {}, jetzt or {}
    z = j.get("zustand")
    if art in OHNE_NACHWEIS:
        return ""
    if art == "media_player" and dienst == "turn_off" and z == "unavailable":       # viele Fernseher sind dann ganz weg
        return ""
    if z in (None, "unavailable", "unknown"):
        return "weg"
    if art == "light" and dienst == "turn_on":
        return _licht(werte, v, j)
    if art == "cover":
        return _rollo(dienst, werte, v, j)
    if dienst == "set_temperature":
        ist = j.get("temperature")
        return "" if ist is not None and abs(float(ist) - werte["temperature"]) <= 0.3 else "wert"
    aus = z in ("off", "standby") if art == "media_player" else z == "off"
    if dienst == "turn_off":
        return "" if aus else "zustand"
    if aus or art in ("light", "switch", "fan") and z != "on":
        return "zustand"
    prozent = werte.get("percentage")
    return "wert" if prozent is not None and abs((j.get("percentage") or 0) - prozent) > 17 else ""


def stand(d: dict) -> str:
    """Zustand eines Geräts fürs Log: „an 50 %“, „aus“, „offen 40 %“, „heat 21 Grad“."""
    z = d.get("zustand")
    teile = [{"on": "an", "off": "aus", "open": "offen", "closed": "zu", "unavailable": "nicht erreichbar"}.get(z, str(z))]
    if z == "on" and d.get("brightness") is not None:
        teile.append(f"{d['brightness'] / 2.55:.0f} %")
    for feld, einheit in (("current_position", "%"), ("percentage", "%"), ("temperature", "Grad")):
        if d.get(feld) is not None:
            teile.append(f"{d[feld]} {einheit}")
    return " ".join(teile)


def schon_so_hell(ziele: list[tuple[str, str, dict]], vorher: dict[str, dict]) -> str:
    """„Licht auf 50 Prozent“, und jede Lampe stand vor dem Schalten schon so: der Satz dafür. Sonst leer. Ohne ihn klang „Erledigt“
    so, als hätte sich etwas geändert (26.12.2026). Enger als _licht: Von 45 auf 50 Prozent ist eine Änderung.
    ziele: (entity_id, Dienst, Werte) für jedes einzelne Gerät."""
    prozente = {w.get("brightness_pct") for _, _, w in ziele}
    if len(prozente) != 1 or not (prozent := prozente.pop()):
        return ""
    for e, dienst, werte in ziele:
        v = vorher.get(e) or {}
        if not e.startswith("light.") or dienst != "turn_on" or set(werte) != {"brightness_pct"} or v.get("zustand") != "on" \
                or abs((v.get("brightness") or 0) / 2.55 - prozent) > 2:
            return ""
    return f"{'Das Licht war' if len(ziele) == 1 else 'Die Lichter waren'} schon auf {prozent:g} Prozent."


def _aufzaehlen(namen: list[str]) -> str:
    if len(namen) > 3:
        return f"{', '.join(namen[:2])} und {len(namen) - 2} weitere"
    return namen[0] if len(namen) == 1 else f"{', '.join(namen[:-1])} und {namen[-1]}"


def bericht(offen: dict[str, str], namen: dict[str, str], alle: int) -> str:
    """Was nicht nachgewiesen ist, als Satz für den Nutzer. offen: entity_id → Grund, alle: so viele Geräte waren gemeint."""
    texte = {"weg": ("ist", "sind", "nicht erreichbar"), "zustand": ("hat", "haben", "nicht reagiert"),
             "langsam": ("hat", "haben", "den Befehl noch nicht bestätigt"),
             "wert": ("hat", "haben", "die neue Einstellung nicht übernommen"), "farbe": ("kann", "können", "die Farbe nicht ändern")}
    saetze = []
    for grund, (einer, mehrere, rest) in texte.items():
        dabei = [namen.get(e, e) for e, g in sorted(offen.items())
                 if ("langsam" if e.split(".")[0] in LANGSAM and g in ("zustand", "wert") else g) == grund]
        if dabei:
            saetze.append(f"{_aufzaehlen(dabei)} {einer if len(dabei) == 1 else mehrere} {rest}.")
    if len(offen) < alle:
        saetze.append("Der Rest ist erledigt.")
    return " ".join(saetze)
