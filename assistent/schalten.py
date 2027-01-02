"""Schalten über Home Assistant: Die KI liefert nur die Absicht, dieses Modul sucht und prüft die Geräte.

    gesprochener Satz → KI (SCHALT_PROMPT) → {"aktionen": [...]} → planen() → Plan mit echten entity_ids → Werkzeuge

Hier steckt keine KI und kein Netz: planen() bekommt die Geräteliste und gibt zurück, was genau geschaltet würde. Passt
etwas nicht, gibt es einen SchaltFehler und es wird gar nichts geschaltet. Siehe docs/PLAN_SCHALTEN.md."""
from __future__ import annotations

import difflib
import functools
import logging
import re
import uuid
from dataclasses import dataclass, field, replace
from typing import Callable

from .freigaben import KEIN_ZUGRIFF

log = logging.getLogger("schalten")

# Geräteart → Dienst → erlaubte Werte. Was hier nicht steht, wird nie geschaltet (Schlösser, Alarmanlagen …).
DIENSTE: dict[str, dict[str, tuple[str, ...]]] = {
    "light": {"turn_on": ("brightness_pct", "brightness_step_pct", "color_name", "color_temp_kelvin"), "turn_off": ()},
    "switch": {"turn_on": (), "turn_off": ()},
    "fan": {"turn_on": ("percentage",), "turn_off": ()},
    "cover": {"open_cover": (), "close_cover": (), "stop_cover": (), "set_cover_position": ("position",)},
    "climate": {"set_temperature": ("temperature",), "turn_on": (), "turn_off": ()},
    "media_player": {"turn_on": (), "turn_off": ()},
    "scene": {"turn_on": ()},
    "script": {"turn_on": ()},
}
GRENZEN = {"brightness_pct": (0, 100), "brightness_step_pct": (-100, 100), "percentage": (0, 100), "position": (0, 100),
           "temperature": (5, 30), "color_temp_kelvin": (1500, 7000)}
FARBEN = {"rot": "red", "grün": "green", "blau": "blue", "gelb": "yellow", "orange": "orange", "lila": "purple",
          "violett": "violet", "rosa": "pink", "pink": "pink", "türkis": "turquoise", "weiß": "white", "gold": "gold"}
WEISS = {"warmweiß": 2700, "warm": 2700, "neutralweiß": 4000, "kaltweiß": 5500, "kalt": 5500, "tageslicht": 5500}
_FARBWORT = r"\b(?<!ich )(?<!wer )(" + "|".join(sorted([*FARBEN, "warmweiß", "neutralweiß", "kaltweiß"], key=len, reverse=True)).replace("weiß", "wei(?:ß|ss)") + r")(?:e[nmrs]?|n)?\b"
# „gelb, grün und weiß“: eine Aufzählung, also mehrere Farben zugleich gewünscht
_FARBREIHE = re.compile(rf"{_FARBWORT}(?:\s*(?:,\s*und|,|und|sowie|&|/)\s*{_FARBWORT})+", re.IGNORECASE)
# An/aus gibt es bei mehreren Arten: Der Weihnachtsbaum ist ein Schalter, die Modelle halten ihn für eine Lampe
AN_AUS = ("light", "switch", "fan", "media_player")

ARTEN = {"light": ("Lampe", "Lampen"), "switch": ("Schalter", "Schalter"), "fan": ("Ventilator", "Ventilatoren"),
         "cover": ("Rollo", "Rollos"), "climate": ("Heizung", "Heizungen"), "media_player": ("Gerät", "Geräte"),
         "scene": ("Szene", "Szenen"), "script": ("Skript", "Skripte")}
VERBEN = {"turn_on": "einschalten", "turn_off": "ausschalten", "open_cover": "öffnen", "close_cover": "schließen",
          "stop_cover": "anhalten"}


# ---------------------------------------------------------------- Was die KI zu sehen bekommt

# Gemessen am 24.12.2026 mit Nemotron E4B, 15 Übungssätze je zweimal: ohne Beispiele 29/30, mit Beispielen und allen leeren
# Feldern 27/30, mit Beispielen und ohne leere Felder 30/30 und am schnellsten. Ein Muster mit "alle": false schrieb das
# Modell ab (12/15). Die Räume der Beispiele gibt es in keinem Haus hier: Schreibt ein Modell sie ab, wird nichts geschaltet.
SCHALT_PROMPT = """Du wandelst einen gesprochenen Satz in Schaltaktionen für ein Haus um. Du schreibst nur JSON in dieser Form, leere Felder lässt du weg:
{"aktionen": [{"domain": "…", "dienst": "…", "bereiche": ["…"], "geraete": ["…"], "alle": true oder false, "ausser": ["…"], "werte": {…}}]}

domain und dienst, nur diese:
{dienste}

Felder:
- "bereiche": die genannten Räume, so wie sie in der Raumliste stehen. Kein Raum genannt oder das ganze Haus gemeint: [].
- "geraete" und "alle": Entweder sind bestimmte Geräte gemeint, dann stehen sie in "geraete", so wie sie gesagt wurden, und "alle" ist false. Oder es ist alles dieser Art im Raum oder Haus gemeint („das Licht“, „die Rollos“, „die Heizung“), dann ist "geraete" leer und "alle" ist true.
- "ausser": Geräte oder Räume, die ausgenommen sind oder so bleiben sollen, wie sie sind. Sie stehen nie zugleich in "geraete".

Regeln:
- Meist reicht eine Aktion, auch für mehrere Räume oder Geräte. Eine zweite nur, wenn der Satz wirklich zwei verschiedene Dinge verlangt.
- Was nur so bleiben soll, wie es ist, steht in "ausser" und bekommt keine eigene Aktion.
- Nimm nur, was gesagt wurde. Erfinde keine Räume, Geräte oder Werte dazu.
- Wird nur etwas gefragt oder erzählt oder soll nichts geschaltet werden: {"aktionen": []}
Beispiele aus einem anderen Haus:
„Mach das Licht in der Werkstatt aus“
{"aktionen": [{"domain": "light", "dienst": "turn_off", "bereiche": ["Werkstatt"], "alle": true}]}
„Alle Lampen im Atelier an, nur die Vitrinenlampe nicht“
{"aktionen": [{"domain": "light", "dienst": "turn_on", "bereiche": ["Atelier"], "alle": true, "ausser": ["Vitrinenlampe"]}]}
„Mach die große Leselampe im Atelier aus“
{"aktionen": [{"domain": "light", "dienst": "turn_off", "bereiche": ["Atelier"], "geraete": ["große Leselampe"]}]}
„Teichpumpe und Hoflicht an“
{"aktionen": [{"domain": "switch", "dienst": "turn_on", "geraete": ["Teichpumpe"]}, {"domain": "light", "dienst": "turn_on", "geraete": ["Hoflicht"]}]}
{raeume}"""

DIENST_TEXTE = {
    "light": 'light = Licht, Lampen: turn_on, turn_off. Dimmen und Farben sind turn_on mit "werte": brightness_pct 0 bis '
             '100, heller brightness_step_pct 20, dunkler brightness_step_pct -20, color_name auf Deutsch',
    "switch": "switch = Steckdosen und Geräte, die man nur an- und ausschaltet: turn_on, turn_off",
    "fan": 'fan = Ventilator: turn_on, turn_off, "werte": percentage',
    "cover": 'cover = Rollos, Rollläden, Tore: open_cover (auf, hoch), close_cover (zu, runter), stop_cover (anhalten), '
             'set_cover_position mit "werte": position (0 = zu, 50 = halb, 100 = offen)',
    "climate": 'climate = Heizung: set_temperature mit "werte": temperature in Grad, turn_on, turn_off',
    "media_player": "media_player = Fernseher, Lautsprecher: turn_on, turn_off",
    "scene": "scene = Szene, Lichtstimmung: turn_on, der Name der Szene in geraete",
    "script": "script = Skript: turn_on, der Name in geraete",
}

AUSWAHL_PROMPT = """Du ordnest einen gesprochenen Gerätenamen den echten Geräten eines Hauses zu und schreibst nur JSON: {"nummern": [1]}
Die Namen in der Liste sind oft abgekürzt, zusammengeschrieben oder falsch geschrieben. Nimm nur Geräte, die wirklich gemeint sein können, meist genau eines. Passt keines, schreib {"nummern": []}. Rate nicht."""


def raumliste(geraete: list[dict]) -> list[str]:
    """Räume und Etagen für den Prompt. Ohne „Obergeschoss“ in der Liste nahm die KI stattdessen „Flur oben“."""
    raeume = {g["bereich"] for g in geraete if g.get("bereich")}
    etagen = {g["etage"] for g in geraete if g.get("etage")}
    aliase = {a for g in geraete for feld in ("bereich_aliase", "etage_aliase") for a in g.get(feld) or ()}
    for kurz, lang in (("OG", "Obergeschoss"), ("EG", "Erdgeschoss"), ("UG", "Untergeschoss")):
        if any(re.search(rf"\b{kurz}\b", g["name"]) for g in geraete):
            etagen |= {lang}
    return sorted(raeume) + sorted((etagen | aliase) - raeume)


ABLAEUFE_HOECHSTENS = 40       # so viele Namen stehen höchstens im Prompt


def ablaeufe(geraete: list[dict]) -> list[tuple[str, str]]:
    """Freigegebene Skripte und Schalter aus Vorlagen als (Name, Geräteart), für die Prompts. Ihr Name verrät nicht, dass man sie
    schalten kann: Aus „Staubsauger wischen“ machte gemma-4 „Staubsaugerroboter starten“ und traf die Kindersicherung (01.01.2027)."""
    aus = {(" ".join(g["name"].split()), _art(g["entity_id"])) for g in geraete if g.get("darf") and g["name"].strip() and (
        _art(g["entity_id"]) == "script" or _art(g["entity_id"]) == "switch" and g.get("integration") == "template")}
    if len(aus) > ABLAEUFE_HOECHSTENS:
        log.info("%d Skripte und Vorlagen freigegeben, die KI bekommt nur %d davon genannt", len(aus), ABLAEUFE_HOECHSTENS)
    return sorted(aus)[:ABLAEUFE_HOECHSTENS]


def schalt_prompt(raeume=(), ablaeufe=()) -> str:
    dienste = "\n".join(f"- {DIENST_TEXTE[d]}" for d in DIENSTE)
    liste = f"\nRaumliste: {', '.join(raeume)}" if raeume else ""
    if ablaeufe:
        liste += ("\nDiese Abläufe startet man über ihren Namen, auch wenn nur der Name gesagt wird: dienst turn_on, der Name genau so in "
                  "geraete, domain in Klammern: " + ", ".join(f"{name} ({domain})" for name, domain in ablaeufe))
    return SCHALT_PROMPT.replace("{dienste}", dienste).replace("{raeume}", liste).rstrip()


def auswahl_frage(satz: str, wunsch: str, kandidaten: list[dict]) -> str:
    zeilen = "\n".join(f"{i}: {g['name'].strip()}" + (f" (Raum {g['bereich']})" if g.get("bereich") else "")
                       for i, g in enumerate(kandidaten, 1))
    return f"Gesagt: „{satz or wunsch}“\nGesucht: „{wunsch}“\nGeräte:\n{zeilen}"


def auswahl_lesen(antwort, kandidaten: list[dict]) -> list[str]:
    """Nummern → entity_ids. Eine einzige fremde Nummer macht die ganze Antwort ungültig."""
    nummern = antwort.get("nummern") if isinstance(antwort, dict) else None
    if not isinstance(nummern, list):
        return []
    try:
        nummern = [int(n) for n in nummern]
    except (TypeError, ValueError):
        return []
    if any(not 1 <= n <= len(kandidaten) for n in nummern):
        return []
    return [kandidaten[n - 1]["entity_id"] for n in dict.fromkeys(nummern)]


# ---------------------------------------------------------------- Ist es ein reiner Schaltsatz?

_DING = (r"\w*(licht(er|es)?|lampen?|leuchten?|beleuchtung|rollos?|roll?l(aden|äden)|jalousien?|markisen?|steckdosen?|heizung(en)?"
         r"|ventilator(en)?|fernseher|garagentor)\b")
_TUN = (r"\b(schalt\w*|mach\w*|dimm\w*|stell\w*|fahr\w*|öffne\w*|schlie(ß|ss)\w*|dreh\w*|aktivier\w*|lass\w*|regel\w*|knips\w*)\b")
_WOHIN = (r"\b(an|aus|ein|auf|zu|hoch|runter|rauf|raus|rein|ausfahren|einfahren|heller|dunkler|hell|dunkel|einschalten|ausschalten|anschalten|abschalten|anmachen"
          r"|ausmachen|zumachen|aufmachen|hochfahren|runterfahren|schließen|öffnen|dimmen|prozent|grad)\b|%|°")
# „Badstrip1 gelb und Badstrip2 grün“: ohne Verb und ohne „Licht“. Über den langen Weg sprach Nemotron den Werkzeugnamen aus (24.12.2026)
_NUR_FARBE = rf"^(?!.*\b(ist|sind|war\w*|bin|mag|finde|habe?|hat|heißt)\b)[\w\s,.-]{{3,80}}{_FARBWORT}\W*$"
# „Licht im Büro umschalten“, „schalte die Lampe um“. Nicht: „schalte um 8 Uhr das Licht an“
_UMSCHALTEN = (r"\b(umschalte[nt]?|umzuschalten|umgeschaltet|umknipsen)\b"
               r"|\b(schalt|knips)\w*\b[^.!?]*\bum(?=\W*$|\s*[.!?,]|\s+(?:und|bitte|mal|danke)\b)")
# „Schalte auf SWR3 um“ und „schalte auf Rot um“ heißt: etwas anderes nehmen, nicht an gegen aus tauschen
_UM_AUF = r"\bauf\b(?!\s+de[rmn]\b)"
_SCHALTSATZ = re.compile(rf"{_NUR_FARBE}|^(?!.*{_UM_AUF})(?=.*({_UMSCHALTEN}))|(?=.*{_DING})(?=.*({_TUN}|{_WOHIN}|{_FARBWORT}))|(?=.*{_TUN})(?=.*({_WOHIN})\W*$)|\bszene\b"
                         rf"|^[\w\s-]{{3,40}}\b(an|aus)\W*$", re.IGNORECASE | re.DOTALL)
# „Licht Büro 50“, „Licht Büro volle Helligkeit“: Stärke ohne Verb und ohne Prozent. Nicht „Licht Kinderzimmer 10“ und „Licht um 22“.
# Qwen antwortete darauf „ist auf 50%“, ohne etwas zu schalten (28.12.2026)
_ZAHL_AM_ENDE = r"(?<!zimmer )(?<!raum )(?<!\bum )(?<!\bin )(?<![,.:])\b(100|\d\d)\W*$"
STUFENSATZ = re.compile(rf"^(?!.*\b(ist|sind|war\w*|kostet\w*)\b)(?=.*{_DING}).*({_ZAHL_AM_ENDE}|\bvoll\W*$"
                        r"|\b(volle|halbe|maximale)[rn]? helligkeit\b)", re.IGNORECASE)
_KURZ_MIT_ZAHL = re.compile(r"^[^\W\d][\w\s-]{2,30}\s(100|\d\d)\s*(%|prozent)?\W*$", re.IGNORECASE)        # „Büro 10“
# Anderes Thema im selben Satz oder ein Zeitpunkt: Dann soll das Modell mit allen Werkzeugen entscheiden
_ANDERES = re.compile(
    r"\b(timer|weck\w*|erinner\w*|musik\w*|lied\w*|song\w*|album\w*|playlist\w*|radio\w*|spiel\w*|einkauf\w*|\w*liste\w*|notiz\w*"
    r"|merk\w*|wetter\w*|regen\w*|regnet|such\w*|video\w*|bild(er)?|fotos?|lauter|leiser|lautstärke|bluetooth|koppl\w*"
    r"|kopfhörer|ausgabe|nachricht\w*|strom\w*|überschuss|später|nachher|gleich|morgen|heute|übermorgen|sobald|wenn|falls"
    r"|bevor|uhr|stunden?|minuten?|sekunden?|sag|erzähl\w*|erklär\w*|zeig\w*|dann|danach)\b"
    r"|(\bund|,)\s*(wie|was|wer|wann|wo|warum|wieso|welche\w*)\b", re.IGNORECASE)      # „Licht aus und wie spät ist es?“
_FRAGT = re.compile(r"^\W*(ist|sind|war\w*|wie|was|welche\w*|wo|wann|wer|warum|wieso|weshalb|steht|stehen|hat|haben|läuft|laufen|brennt"
                    r"|brennen|geht|gehen|gibt|soll\w*|darf|muss)\b", re.IGNORECASE)


def schaltsatz(satz: str) -> bool:
    """Klingt der Satz nach Schalten (Licht, Rollos, Geräte …) und ist keine Frage?"""
    return bool(_SCHALTSATZ.search(satz) or STUFENSATZ.search(satz)) and not _FRAGT.search(satz)


def auftrag_im_satz(satz: str) -> bool:
    """Steckt irgendwo im Satz ein Schaltauftrag, auch hinter einer Frage („Wie wird das Wetter und schalte das Bürolicht aus“)?"""
    if _LIEBER_NICHT.search(satz) or _BLEIBT_SO.search(satz) or (satz.rstrip().endswith("?") and not re.search(_TUN, satz, re.IGNORECASE)):
        return False
    teile = [satz, *re.split(r"[,;.!?]|\b(?:und|dann|danach|anschließend|außerdem|sowie)\b", satz, flags=re.IGNORECASE)]
    return any((schaltsatz(t.strip()) or _KURZ_MIT_ZAHL.search(t.strip()) and not _FRAGT.search(t)) and not re.search(r"\bob\b", t, re.IGNORECASE) for t in teile)


_GETAN = re.compile(r"\b(hab|habe|wurden?|worden)\b.*\b\w*(geschaltet|gestellt|gedimmt|gebracht|gesetzt|gemacht|geöffnet|geschlossen|gefahren)\b"
                    r"|\bich\s+(schalte?|stelle?|setze?|mache?|dimme?|fahre?|öffne|schließe)\b"
                    r"|^\W*((okay|ok|gut|gerne?|klar)\W+)?(schalte|stelle|dimme|mache|fahre|öffne|schließe)\b", re.IGNORECASE)
_STEHT = re.compile(rf"\b(ist|sind|leuchte[nt]|brenn(t|en)|steh(t|en))\b.*(\b(an|aus|auf|zu|offen|geschlossen|hell|dunkel|heller|dunkler|oben|unten|prozent"
                    rf"|grad|\w*geschaltet|\w*gestellt|gedimmt)\b|%|{_FARBWORT})"
                    r"|\b\w*(geschaltet|gestellt|gedimmt|gebracht|gesetzt|gemacht|geöffnet|geschlossen|gefahren)\W*$", re.IGNORECASE)
_NUR_ERLEDIGT = re.compile(r"^\W*((okay|ok|gut|gerne?|klar|alles|ist|schon)\W+)*(erledigt|fertig|gemacht|passiert)\W*$", re.IGNORECASE)
_KEINE_BEHAUPTUNG = re.compile(r"\b(nichts|nicht|kein\w*|kann|könnte\w*|soll\w*|würde\w*|möchte\w*|wenn|falls)\b|\?\W*$", re.IGNORECASE)


def behauptungen(antwort: str, frage: str, nachgesehen: bool = False, anderes_getan: bool = False) -> list[str]:
    """Sätze der Antwort, die sagen, es sei gerade geschaltet worden. Ob das stimmt, weiß der Aufrufer. nachgesehen: „Das Licht ist aus“
    kann dann eine Auskunft sein. anderes_getan: „Die Lautstärke ist auf 50“ gehört dann zu etwas anderem."""
    gesagt = {w for w in re.findall(r"[^\W\d_]{4,}", frage.lower()) if not re.search(_TUN, w)} - {"bitte", "jetzt", "dann", "mach", "alle", "alles"}
    aus = []
    for satz in saetze(antwort):
        if _KEINE_BEHAUPTUNG.search(satz):
            continue
        if _NUR_ERLEDIGT.search(satz):
            if nur_schalten(frage) and not anderes_getan:
                aus.append(satz)
            continue
        gemeint = re.search(_DING, satz, re.IGNORECASE) or (
            not anderes_getan and not _ANDERES.search(satz)     # „Bürolicht aus“ → „Das Büro ist jetzt dunkel“
            and any(g.startswith(w) or g.endswith(w) for w in re.findall(r"[^\W\d_]{4,}", satz.lower()) for g in gesagt))
        if gemeint and (_GETAN.search(satz) or not nachgesehen and _STEHT.search(satz)):
            aus.append(satz)
    return aus


def saetze(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


_UM = re.compile(_UMSCHALTEN, re.IGNORECASE)
_UM_UND_RICHTUNG = re.compile(r"\b(an|aus|ein|auf|zu|hoch|runter)(?=\W*$|\s*[.!?,]|\s+und\b)|\b(an|aus|ein|ab)(schalten|machen)\b", re.IGNORECASE)


def umschalten(satz: str) -> bool:
    """„Umschalten“: Was an ist, soll aus, was aus ist, an. Die Modelle kennen nur an und aus und nahmen immer „an“ (26.12.2026)."""
    return bool(_UM.search(satz or ""))


def noch_offen(frage: str, saetze: list[str]) -> str:
    """Welcher Teil der Frage kommt in den Schaltaufträgen nicht vor? „Licht aus und wie spät ist es“ → „wie spät ist es“. Eine
    Aufzählung („gelb, grün und weiß“) ist kein zweiter Wunsch. Einzelne Wörter („danke“) zählen nicht."""
    def woerter(t):
        return set(re.findall(r"\w+", t.lower()))
    bekannt = set().union(*(woerter(s) for s in saetze)) - _FUELL
    teile = re.split(r"[,;.!?]|\b(?:und|außerdem|sowie|dann|danach)\b", frage, flags=re.IGNORECASE)
    return " ".join(t.strip() for t in teile if len(woerter(t)) > 1 and not woerter(t) & bekannt) if len(teile) > 1 else ""


def nur_nachgefragt(satz: str) -> bool:
    """„Ist das Licht noch an?“ – reine Frage nach dem Zustand. Ornith schaltete darauf das Licht aus (24.12.2026)."""
    return bool(re.match(r"\W*(ist|sind|war|waren|steht|stehen|brennt|brennen|läuft|laufen|welche\w*|hat|haben|wie (viele|warm|hell|weit))\b",
                         satz, re.IGNORECASE)) and not re.search(_TUN, satz, re.IGNORECASE)


def nur_schalten(satz: str) -> bool:
    """Es geht nur ums sofortige Schalten – kein Zeitpunkt, kein Timer, keine Musik, keine Auskunft."""
    return schaltsatz(satz) and not _ANDERES.search(satz)


JA = re.compile(r"^\W*(ja\w*|jep|jo|jawohl|klar|genau|gerne?|ok(ay)?|sicher|natürlich|mach( es| das| mal| ruhig)?|bitte|alle|richtig"
                r"|auf jeden fall|unbedingt|tu( es| das)|nur zu)\b(?!.*\b(nicht|nein|kein\w*|außer|aber|nur|ohne|bis auf|doch)\b)",
                re.IGNORECASE)
NEIN = re.compile(r"^\W*(nein|nee?|nö|nicht|lass( es| das| mal)?|abbrechen|abbruch|stopp?|vergiss( es| das)?|doch nicht"
                  r"|auf keinen fall|lieber nicht)\W*(danke|bitte|sein|lieber nicht|doch nicht|nicht)?\W*$", re.IGNORECASE)


def ist_ja(text: str) -> bool:
    """Ein klares Ja und sonst nichts. „Ja, aber nicht im Bad“ ist keins – das ist ein neuer Auftrag."""
    return bool(JA.search(text)) and len(text.split()) <= 6


def ist_nein(text: str) -> bool:
    return bool(NEIN.search(text))


# ---------------------------------------------------------------- Namen vergleichen

# Nur allgemeines Deutsch. Was zu einem bestimmten Haus gehört (Räume, Abkürzungen, Hersteller), liest _Haus aus den echten Namen.
_SYNONYME = {"bad": "badezimmer", "badzimmer": "badezimmer", "tv": "fernseh",
             "fernseher": "fernseh", "fernsehen": "fernseh", "toilette": "wc", "klo": "wc", "obergeschoss": "og",
             "oben": "og", "erdgeschoss": "eg", "unten": "eg", "keller": "ug", "untergeschoss": "ug",
             "eins": "1", "zwei": "2", "drei": "3", "vier": "4", "computer": "pc", "rechner": "pc"}
# Oberbegriffe, auch am Wortende („Deckenlampe“ = decke + licht). Lampe, Licht und Leuchte sind dasselbe.
_GATTUNG = {"licht": "licht", "lichter": "licht", "lichtes": "licht", "lampe": "licht", "lampen": "licht", "leuchte": "licht",
            "leuchten": "licht", "beleuchtung": "licht", "rollo": "rollo", "rollos": "rollo", "rollladen": "rollo",
            "rolladen": "rollo", "rollladens": "rollo", "jalousie": "rollo", "jalousien": "rollo", "heizung": "heizung",
            "heizungen": "heizung", "thermostat": "heizung", "ventilator": "ventilator", "ventilatoren": "ventilator",
            "steckdose": "steckdose", "steckdosen": "steckdose", "schalter": "schalter", "gerat": "gerat", "gerate": "gerat",
            "szene": "szene", "lichtstimmung": "szene", "wc": "wc", "klo": "wc"}
_ALLGEMEIN = {"licht", "rollo", "heizung", "steckdose", "schalter", "gerat", "szene"}
_ETAGEN = {"og", "eg", "ug"}
_FUELL = {"der", "die", "das", "den", "dem", "des", "im", "in", "ins", "am", "an", "auf", "aus", "bei", "beim", "vom", "von", "zum",
          "zur", "und", "mit", "ein", "eine", "einen", "einer", "mein", "meine", "unser", "unsere", "bitte", "raum", "zimmer",
          "all", "alle", "allen", "alles", "beide", "beiden", "samtliche", "nicht", "ganze", "ganzen", "komplett"}
_MEHRZAHL = re.compile(r"\b(alle[ns]?|beiden?|sämtliche\w*|mehrere)\b|\w*(lampen|lichter|leuchten|rollos|rollläden|rolläden|jalousien"
                       r"|steckdosen|schalter|geräte|heizungen|ventilatoren)\b", re.IGNORECASE)
GANZES_HAUS = {"", "all", "alle", "alles", "haus", "ganzes haus", "das ganze haus", "im ganzen haus", "ganzen haus", "gesamtes haus",
               "im haus", "überall", "null", "none", "wohnung", "ganze wohnung"}


def _falten(text: str) -> str:
    t = text.lower().translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss", "é": "e"}))
    return t.replace("ae", "a").replace("oe", "o").replace("ue", "u")


def _stamm(wort: str) -> str:
    """hinteres, hintere, hinten → hint"""
    while len(wort) >= 5 and not wort.isdigit():
        kurz = re.sub(r"(en|er|es|em|e|n|s)$", "", wort)
        if kurz == wort or len(kurz) < 3:
            break
        wort = kurz
    return {"mittl": "mitt"}.get(wort, wort)


_RAUM_ENDEN = ("zimmer", "raum", "bereich", "kuche", "stube", "kammer")


def _steht_fuer(kurz: str, lang: str) -> bool:
    """Ist kurz eine übliche Abkürzung des Raums lang? Zwei Wortanfänge („Wo|Zi“), zwei Anfangsbuchstaben („AZ“) oder nur
    Mitlaute in der richtigen Reihenfolge („HWR“)."""
    if len(kurz) < 2 or len(lang) < 6 or len(kurz) >= len(lang) or kurz[0] != lang[0]:
        return False
    for ende in _RAUM_ENDEN:
        kopf = lang[:-len(ende)]
        if lang.endswith(ende) and kopf and (kurz == kopf[0] + ende[0] or any(
                kopf.startswith(kurz[:i]) and ende.startswith(kurz[i:]) for i in range(2, len(kurz) - 1))):
            return True
    rest = iter(lang)
    return 3 <= len(kurz) <= 4 and not re.search(r"[aeiouy]", kurz) and all(b in rest for b in kurz)


def _ausgeschrieben(wort: str, raumworte: frozenset) -> str:
    """Abkürzung → Raumname dieses Hauses, in beide Richtungen. Passen mehrere Räume, bleibt das Wort, wie es ist."""
    if wort in raumworte or wort in _GATTUNG or wort in _SYNONYME or wort in _SYNONYME.values():
        return wort
    passt = {r for r in raumworte if _steht_fuer(wort, r) or _steht_fuer(r, wort)}
    return passt.pop() if len(passt) == 1 else wort


@functools.lru_cache(maxsize=4096)
def _worte(text: str, raumworte: frozenset) -> frozenset:
    return frozenset(worte(text, raumworte))


def worte(text: str, raumworte: frozenset = frozenset()) -> set[str]:
    """Vergleichbare Wortstämme: „Schreibtischlampe“ = {schreibtisch, licht}, „DeckeKueche“ = {deck, kuch}. raumworte: die
    Räume des Hauses, damit „WoZi“ zu „Wohnzimmer“ wird, wenn es dort eins gibt."""
    aus: set[str] = set()
    for roh in re.findall(r"[^\W_]+", str(text or "")):
        ganz = _ausgeschrieben(_falten(roh), raumworte)
        if ganz != _falten(roh) or ganz in raumworte or ganz in _SYNONYME or ganz in _GATTUNG:
            stuecke = [ganz]
        else:   # DeckeWohn → Decke Wohn, Sofa1 → Sofa 1
            stuecke = [_falten(s) for s in re.findall(r"\d+|[A-ZÄÖÜ]+(?![a-zäöüß])|[A-ZÄÖÜ]?[a-zäöüß]+", roh) or [roh]]
        for s in stuecke:
            if s in _FUELL:
                continue
            s = _SYNONYME.get(s, _ausgeschrieben(s, raumworte))
            if s in _GATTUNG:
                aus.add(_GATTUNG[s])
                continue
            ende = next((e for e in sorted(_GATTUNG, key=len, reverse=True) if s.endswith(e) and len(s) - len(e) >= 3), None)
            if ende:
                aus.add(_GATTUNG[ende])
                s = s[:-len(ende)]
                s = _SYNONYME.get(s, s)
                s = re.sub(r"s$", "", s) if len(s) > 4 else s   # Fugen-s
            aus.add(_stamm(s))
    return aus


def _basis(stamm: str) -> str:
    """„Wohnzimmer“, „Wohnbereich“ und „Wohnen“ meinen in Gerätenamen dasselbe."""
    b = re.sub(r"(zimm|bereich|raum|diel)$", "", stamm)
    return _stamm(b) if len(b) >= 3 else stamm      # Kinderzimmer → kind


def _basen(w: set[str]) -> set[str]:
    return {_basis(x) for x in w}


def _aehnlich(wunsch: str, name: str) -> bool:
    """Tippfehler im Gerätenamen: „Stehlampe“ = „Stehpampe“. Ganze Wörter, und nur längere."""
    def ganze(text):
        return [w for w in (_falten(x) for x in re.findall(r"[^\W_]+", text)) if w not in _FUELL and w not in _GATTUNG]

    def passt(a):
        return any(a == b or (min(len(a), len(b)) >= 6 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8) for b in ganze(name))
    return bool(ganze(wunsch)) and all(passt(a) for a in ganze(wunsch))


# ---------------------------------------------------------------- Planen

class SchaltFehler(ValueError):
    """Es wird nichts geschaltet. endgueltig: der Satz kann so vorgelesen werden; sonst soll es die KI neu versuchen."""

    def __init__(self, text: str, endgueltig: bool = True, sagen: str = ""):
        super().__init__(text)
        self.endgueltig = endgueltig
        self.sagen = sagen          # nicht endgültig: Das hört der Nutzer, wenn auch der zweite Versuch nicht passt


class Gesperrt(SchaltFehler):
    """Verstanden, aber nichts davon ist freigegeben (freigaben.py)."""


class _KeineDort(SchaltFehler):
    """Diese Geräteart gibt es im genannten Raum nicht (oder sie ist nicht erreichbar)."""


@dataclass
class Schritt:
    domain: str
    dienst: str
    ids: list[str]
    werte: dict = field(default_factory=dict)
    einzeln: list[str] = field(default_factory=list)        # dieselben Geräte ohne Gruppen, zum Nachprüfen


@dataclass
class Plan:
    schritte: list[Schritt]
    namen: dict[str, str]
    frage: str = ""                     # nicht leer: erst nachfragen
    betroffen: list[str] = field(default_factory=list)     # einzelne Geräte (ohne Gruppen), für Anzeige und Zählung
    hinweis: str = ""                   # was nicht ganz so geht wie gewünscht, wird mit angesagt
    abgelehnt: str = ""                 # genannt, aber nicht freigegeben: wird mit angesagt
    uebersprungen: list[str] = field(default_factory=list)     # nicht genannt und nicht freigegeben: nur Log und App
    auftrag: tuple = ()                 # (aktionen, satz, auswahl): Nach „Ja“ wird damit neu geplant
    umgeschaltet: bool = False          # an gegen aus getauscht: ein zweites Mal ausgeführt, wäre alles wie vorher
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:6])

    def text(self) -> str:
        return " und ".join(_schritt_text(s, self) for s in self.schritte)

    def wirkung(self) -> set[tuple]:
        """Was mit welchem Gerät geschieht. Damit lassen sich zwei Pläne vergleichen."""
        return {(e, s.dienst, str(sorted(s.werte.items()))) for s in self.schritte for e in s.einzeln or s.ids}

    @property
    def dazu(self) -> str:
        """Was zum Ergebnis noch gesagt werden muss."""
        return " ".join(x for x in (self.hinweis, self.abgelehnt) if x)


Auswahl = Callable[[str, list[dict]], list[str]]


def _art(e: str) -> str:
    return e.split(".", 1)[0]


def _weg(g: dict) -> bool:
    return g.get("zustand") == "unavailable"


def _verboten(g: dict) -> bool:
    return g.get("stufe") == "verboten"


class _Haus:
    def __init__(self, geraete: list[dict]):
        self.alle = {g["entity_id"]: g for g in geraete}
        raeume = {n for g in geraete for n in (g.get("bereich"), *(g.get("bereich_aliase") or ())) if n}
        self.raumworte = frozenset(_falten(w) for n in raeume for w in re.findall(r"[^\W\d_]+", n)) - _FUELL
        self.namen = {e: [g["name"], *(g.get("aliase") or ())] for e, g in self.alle.items()}
        self.varianten = {e: [self.w(n) for n in namen] for e, namen in self.namen.items()}
        self.worte = {e: set().union(*v) for e, v in self.varianten.items()}
        self.raum = {e: self.w(g.get("bereich") or "") for e, g in self.alle.items()}
        self.raum_aliase = {n: g.get("bereich_aliase") or [] for g in geraete if (n := g.get("bereich"))}
        self.raum_weit = {e: self.raum[e].union(*(self.w(a) for a in g.get("bereich_aliase") or ())) for e, g in self.alle.items()}
        self.etage = {e: set().union(*(self.w(n) for n in (g.get("etage") or "", *(g.get("etage_aliase") or ()))))
                      for e, g in self.alle.items()}
        self.raumwoerter = _basen(set().union(*self.raum_weit.values(), *self.etage.values()))
        self.vorspann = self._vorspann()
        self.mitglieder = {e: self._blaetter(e, set()) for e, g in self.alle.items() if g.get("mitglieder")}

    def w(self, text: str) -> set[str]:
        return set(_worte(str(text or ""), self.raumworte))

    def _vorspann(self) -> set[str]:
        """Wörter, mit denen viele Namen quer durchs Haus anfangen, meist Hersteller („Shelly …“, „Tasmota_…“). Sie zählen
        nicht mit, wenn es darum geht, ob ein Gerät genau so heißt wie gesagt."""
        wo: dict[str, list] = {}
        for g in self.alle.values():
            teile = re.findall(r"[^\W_]+", g["name"])
            if len(teile) > 1:
                wo.setdefault(teile[0], []).append(g.get("bereich"))
        haeufig = {a for a, raeume in wo.items() if len(raeume) >= 3 and len(set(raeume)) >= 2 and _falten(a) not in self.raumworte}
        return set().union(*(self.w(a) for a in haeufig)) - _ALLGEMEIN

    def heisst(self, e: str, gesagt: set[str]) -> bool:
        """Heißt das Gerät (oder ein Alias) genau so?"""
        return bool(gesagt) and any(gesagt in (v - _ALLGEMEIN, v - _ALLGEMEIN - (self.vorspann - gesagt)) for v in self.varianten[e])

    def raumname(self, w: set[str]) -> set[str]:
        """Alias eines Bereichs → der Bereich („Stube“ → „Wohnzimmer“), sonst unverändert."""
        if w not in self.raum.values():
            for raum, aliase in self.raum_aliase.items():
                if any(self.w(a) == w for a in aliase):
                    return self.w(raum)
        return w

    def _blaetter(self, e: str, gesehen: set) -> set[str]:
        """Alle Einzelgeräte einer Gruppe, auch über Untergruppen."""
        if e in gesehen:
            return set()
        gesehen.add(e)
        unter = (self.alle.get(e) or {}).get("mitglieder") or []
        return {e} if not unter else set().union(*(self._blaetter(m, gesehen) for m in unter))

    def art(self, *arten: str) -> list[str]:
        return [e for e in self.alle if _art(e) in arten]

    def trennen(self, text: str) -> str:
        """„Bürotür“ → „Büro Tür“, wenn vorn ein Raum steht und der Rest in einem Gerätenamen vorkommt. Sonst schloss
        „das Rollo an der Bürotür“ beide Rollos im Büro (24.12.2026)."""
        raeume = {w for w in self.raumworte if len(w) >= 3}
        bekannt = set().union(*self.worte.values()) - _ALLGEMEIN if self.worte else set()

        def teilen(m: re.Match) -> str:
            wort = m.group(0)
            if _falten(wort) in raeume:
                return wort
            for i in range(len(wort) - 3, 2, -1):
                if _falten(wort[:i]) in raeume and self.w(wort[i:]) & bekannt:
                    return f"{wort[:i]} {wort[i:].capitalize()}"
            return wort
        return re.sub(r"[^\W\d_]{6,}", teilen, text)

    # ------------------------------------------------ Räume

    def raeume(self, wunsch: str, weit: bool = False) -> list[set[str]]:
        """Geräte im genannten Raum, vom genauesten Treffer bis zum weitesten. weit: alle Stufen, die den Raumnamen
        enthalten, zusammen (für Ausnahmen: lieber ein Gerät zu viel verschonen)."""
        w = self.raumname(self.w(wunsch))
        if not w:
            return []
        genau = {e for e, r in self.raum.items() if r and r == w}
        darin = {e for e, r in self.raum.items() if r and w <= r}
        etage = {e for e, r in self.etage.items() if r and w <= r}
        # „Küche“ gegen „Wohnküche“ nicht, aber Ess-/Wohn-: Esszimmer = Essbereich
        verwandt = {e for e, r in self.raum.items() if r and _basen(w) <= _basen(r)}
        name = {e for e, n in self.worte.items() if _basen(w) <= _basen(n | self.etage[e])}
        if w <= _ETAGEN:     # Etage: nicht nur der „OG Flur“, sondern alles, was dazugehört
            return [darin | etage | name]
        if weit:
            return [genau | darin | etage] if genau | darin | etage else [verwandt or name]
        return [genau, darin, etage, verwandt, name]

    def im_raum(self, wunsch: str, arten: tuple[str, ...]) -> set[str]:
        for stufe in self.raeume(wunsch):
            treffer = {e for e in stufe if _art(e) in arten}
            if treffer:
                return treffer
        return set()

    def kennt_raum(self, wunsch: str) -> bool:
        return any(self.raeume(wunsch))

    # ------------------------------------------------ Geräte

    def finden(self, wunsch: str, pool: list[str]) -> list[str]:
        """Geräte aus pool, die zum gesprochenen Namen passen – die genaueste Stufe, die etwas findet."""
        voll = self.w(wunsch)
        w = voll - _ALLGEMEIN
        if not w:       # „das Licht“, „die Rollos“: nur der Oberbegriff
            return [e for e in pool if voll & self.worte[e]] if len(pool) == 1 else []
        eigen = {e: self.worte[e] - _ALLGEMEIN for e in pool}
        raum = {e: self.raum_weit[e] | self.etage[e] for e in pool}
        stufen = (
            lambda e: self.heisst(e, w),
            lambda e: w <= eigen[e],
            # Raum darf mit im Namen stecken („Stehlampe Wohnzimmer“), aber nicht allein den Treffer ausmachen
            lambda e: w <= eigen[e] | raum[e] and bool(w & eigen[e]),
            lambda e: bool(eigen[e]) and _basen(w) <= _basen(eigen[e] | raum[e]) and bool(
                _basen(w) & _basen(eigen[e])),
            lambda e: self.aehnlich(wunsch, e),
        )
        for passt in stufen:
            treffer = [e for e in pool if passt(e)]
            if treffer:
                return [e for e in treffer if not _weg(self.alle[e])] or treffer
        return []

    def aehnlich(self, wunsch: str, e: str) -> bool:
        return any(_aehnlich(wunsch, n) for n in self.namen[e])

    def eindeutig(self, wunsch: str, treffer: list[str]) -> bool:
        if len(treffer) < 2 or _MEHRZAHL.search(wunsch):
            return True
        # Gruppe samt ihren Mitgliedern, oder gleicher Name bis auf die Nummer („Badstrip1“, „Badstrip2“)
        if any(set(treffer) - {e} <= self.mitglieder.get(e, set()) for e in treffer):
            return True
        return len({frozenset(x for x in self.worte[e] if not x.isdigit()) for e in treffer}) == 1

    def einzeln(self, ids) -> set[str]:
        """Gruppen durch ihre Mitglieder ersetzt (Mitglieder, die HA nicht kennt, zählen nicht)."""
        aus: set[str] = set()
        for e in ids:
            blaetter = {m for m in self.mitglieder.get(e, ()) if m in self.alle}
            aus |= blaetter or {e}
        return aus

    def ohne(self, ids: set[str], verschont: set[str]) -> set[str]:
        """Zieht Ausnahmen ab. Enthält eine Gruppe ein verschontes Gerät, werden stattdessen ihre übrigen Mitglieder
        geschaltet: Hue-Räume sind Gruppen, „alles aus außer der Stehlampe“ ginge sonst über „Wohnzimmer“ doch aus."""
        verschont = verschont | self.einzeln(verschont)
        aus: set[str] = set()
        for e in ids - verschont:
            blaetter = self.mitglieder.get(e)
            if blaetter and blaetter & verschont:
                aus |= {m for m in blaetter - verschont if m in self.alle}
            else:
                aus.add(e)
        return aus

    def frei(self, ids) -> set[str]:
        """Nur, was geschaltet werden darf (g["darf"], siehe freigaben.einordnen). Von einer Gruppe mit gesperrten Mitgliedern
        bleiben die erlaubten einzeln übrig, eine Szene lässt sich nicht teilen."""
        aus: set[str] = set()
        for e in ids:
            if self.alle[e].get("darf", True):
                aus.add(e)
            elif _art(e) != "scene":
                aus |= {m for m in self.mitglieder.get(e, ()) if m in self.alle and self.alle[m].get("darf", True)}
        return aus

    def knapp(self, ids: set[str]) -> list[str]:
        """Was eine andere gewählte Gruppe schon mitschaltet, fällt weg."""
        def drin(e):
            b = self.mitglieder.get(e) or {e}
            return any(g != e and b <= m and (b != m or g < e) for g, m in self.mitglieder.items() if g in ids)
        return sorted(e for e in ids if not drin(e))


def _liste(wert) -> list[str]:
    if wert in (None, "", [], {}):
        return []
    if isinstance(wert, str):
        wert = [wert]
    if not isinstance(wert, list) or not all(isinstance(x, (str, int)) for x in wert):
        raise SchaltFehler("bereiche, geraete und ausser müssen Listen aus Texten sein.", endgueltig=False)
    return [str(x).strip() for x in wert if str(x).strip()]


def _werte(domain: str, dienst: str, roh) -> dict:
    if roh in (None, "", [], {}):
        roh = {}
    if not isinstance(roh, dict):
        raise SchaltFehler("werte muss ein JSON-Objekt sein.", endgueltig=False)
    aus = {}
    for k, v in roh.items():
        if v in (None, "", [], {}):
            continue
        if k not in DIENSTE[domain][dienst]:
            erlaubt = ", ".join(DIENSTE[domain][dienst]) or "keine Werte"
            raise SchaltFehler(f"{domain}.{dienst} kennt {k} nicht, erlaubt: {erlaubt}.", endgueltig=False)
        if k == "color_name":
            farbe = str(v).strip().lower().replace("weiss", "weiß")      # Ornith schreibt beides (24.12.2026)
            mehrere = re.findall(_FARBWORT, farbe)
            if len(mehrere) > 1:        # „gelb, grün, weiß“ in einem Feld: _farben_verteilen macht den Rest
                farbe = mehrere[0]
            if farbe in WEISS:
                aus["color_temp_kelvin"] = WEISS[farbe]
            elif farbe in FARBEN or farbe in FARBEN.values():
                aus[k] = FARBEN.get(farbe, farbe)
            else:
                raise SchaltFehler(f"Die Farbe {v} kenne ich nicht. Möglich sind {', '.join([*FARBEN, 'warmweiß', 'kaltweiß'])}. "
                                   "Ist im Satz keine bestimmte Farbe genannt, bleibt aktionen leer.", endgueltig=False,
                                   sagen=f"Die Farbe {v} kenne ich nicht.")
            continue
        try:
            zahl = float(str(v).replace(",", ".").replace("%", "").replace("°", "").strip())
        except ValueError:
            raise SchaltFehler(f"{k} muss eine Zahl sein, nicht {v!r}.", endgueltig=False) from None
        unten, oben = GRENZEN[k]
        if not unten <= zahl <= oben:
            einheit = {"temperature": "Grad", "color_temp_kelvin": "Kelvin"}.get(k, "Prozent")
            raise SchaltFehler(f"{zahl:g} {einheit} geht nicht, erlaubt sind {unten} bis {oben}.")
        aus[k] = int(zahl) if zahl == int(zahl) else zahl
    if dienst == "set_temperature" and "temperature" not in aus:
        raise SchaltFehler("Auf wie viel Grad?")
    if dienst == "set_cover_position" and "position" not in aus:
        raise SchaltFehler("set_cover_position braucht werte.position.", endgueltig=False)
    return aus


_RICHTUNG = {
    "an": re.compile(r"\b(an|ein|einschalten|anschalten|anmachen|anknipsen)\b", re.IGNORECASE),
    "aus": re.compile(r"\b(aus|ausschalten|ausmachen|abschalten)\b(?!\s+(dem|der|den)\b)", re.IGNORECASE),
    "auf": re.compile(r"\b(hoch|rauf|öffnen?|aufmachen|hochfahren|hochziehen|auf(?=\s*([.!,]|$|\bund\b)))(?!\w)", re.IGNORECASE),
    "zu": re.compile(r"\b(runter|herunter|schlie(ß|ss)\w*|zumachen|runterfahren|runterlassen|zu(?=\s*([.!,]|$|\bund\b)))(?!\w)",
                     re.IGNORECASE),
}
_DIENST_RICHTUNG = {"turn_on": "an", "turn_off": "aus", "open_cover": "auf", "close_cover": "zu"}
_GEGEN = {"an": "aus", "aus": "an", "auf": "zu", "zu": "auf"}
_UNKLARE_RICHTUNG = re.compile(r"\b(nicht|lass\w*|ohne|kein\w*|außer|ausser|bis auf|statt|bleib\w*)\b", re.IGNORECASE)


def richtung_pruefen(satz: str, dienst: str) -> None:
    """„Rollos zu“ wurde bei kleinen Modellen zu „öffnen“. Sagt der Satz eindeutig das Gegenteil, wird nicht geschaltet."""
    r = _DIENST_RICHTUNG.get(dienst)
    if not satz or not r or _UNKLARE_RICHTUNG.search(satz):
        return
    if _RICHTUNG[_GEGEN[r]].search(satz) and not _RICHTUNG[r].search(satz):
        raise SchaltFehler(f"Falsche Richtung: Gesagt wurde „{satz.strip()}“, {dienst} ist das Gegenteil davon.", endgueltig=False)


_ZAHL = re.compile(r"(\d+(?:[.,]\d+)?)\s*(prozent|%|grad|°)", re.IGNORECASE)


def zahl_pruefen(satz: str, werte: dict) -> None:
    """Genau eine Zahl gesagt: Dann muss sie es auch sein (kleine Modelle übernehmen Zahlen aus Beispielen)."""
    gesagt = {float(z.replace(",", ".")) for z, _ in _ZAHL.findall(satz or "")}
    if not gesagt and STUFENSATZ.search(satz or "") and (m := re.search(_ZAHL_AM_ENDE, satz, re.IGNORECASE)):
        gesagt = {float(m.group(1))}
    zahlen = {abs(float(v)) for k, v in werte.items() if k in GRENZEN and k != "color_temp_kelvin"}
    if satz and zahlen and not _WERT_WORT.search(satz):
        raise SchaltFehler(f"In „{satz.strip()}“ wurde kein Wert genannt, werte muss leer sein.", endgueltig=False)
    if len(gesagt) == 1 and zahlen and not zahlen & (gesagt | {100 - next(iter(gesagt))}):
        raise SchaltFehler(f"Falscher Wert: Gesagt wurde „{satz.strip()}“.", endgueltig=False)


_AUSNAHME = re.compile(r"\b(außer|ausser|bis auf|ausgenommen|mit ausnahme)\b|\b(aber|nur|bloß|doch)\b.{0,40}\bnicht\b(?!\s+(zu|so|ganz|auf|mehr|gleich)\s+\w)"
                       r"|\bbleib\w*\b|\b(aber|doch|nur)\b.{0,20}\blass\w*\b", re.IGNORECASE)
_WERT_WORT = re.compile(r"\d|%|\b(halb\w*|viertel|drittel|hälfte|dreiviertel|voll\w*|ganz|maxim\w*|minim\w*|hell\w*|dunkel|dunkler|dimm\w*"
                        r"|gedimmt\w*|schwach\w*|stark|stärker|wärmer|kälter|lauwarm|spalt\w*|bisschen|wenig|etwas|mittel\w*|zwan?zig"
                        r"|\w*(zehn|ßig|zig|hundert|zwölf|elf|acht|neun|sieben|sechs|fünf))\b", re.IGNORECASE)


_LIEBER_NICHT = re.compile(r"\bnicht\s+(mehr\s+|wieder\s+)?(an|aus|ein|auf|zu|hoch|runter|\w*(schalten|machen|schließen|öffnen|fahren|dimmen))\b"
                           r"(?=\s*([.!,]|$|\bund\b))", re.IGNORECASE)     # nicht: „aber nicht zu hell“
# „Lass das Licht an“ heißt: nichts tun. „Lass die Rollos runter“ ist dagegen ein Auftrag.
_BLEIBT_SO = re.compile(r"^\W*(bitte\s+)?lass(t|en)?\b(?!.*(,|\bund\b)).*\b(an|aus|offen|so|wie es ist)\W*$", re.IGNORECASE)
_KLINGT_NACH_AUSNAHME = re.compile(r"\b(außer\w*|ausser\w*|bis auf|ausgenommen|\w*ausnahme|nicht|nur|bloß|ohne|kein\w*|bleib\w*"
                                   r"|(da)?lass\w*|rest\w*|übrig\w*|ander\w*|abgesehen|statt|sonst)\b", re.IGNORECASE)


_FELDNAMEN = {"bereich": "bereiche", "bereiche": "bereiche", "raum": "bereiche", "raume": "bereiche", "zimmer": "bereiche",     # nach _falten
              "gerat": "geraete", "gerate": "geraete", "ausser": "ausser", "ausnahme": "ausser", "ausnahmen": "ausser"}


def felder_angleichen(aktionen) -> list:
    """Fast richtig geschriebene Felder zurechtrücken. Nemotron schrieb bei „Licht im Büro aus“ "bereich" statt "bereiche": Der Raum
    fiel weg, und es wären 12 Lampen im ganzen Haus ausgegangen (28.12.2026)."""
    def angleichen(a: dict) -> dict:
        falsch = {k: feld for k in a if (feld := _FELDNAMEN.get(_falten(str(k)))) and k != feld}
        neu = {k: v for k, v in a.items() if k not in falsch}
        for k, feld in falsch.items():
            log.info("Feld %r als %r gelesen", k, feld)
            neu[feld] = list(dict.fromkeys(_liste(neu.get(feld)) + _liste(a[k])))
        return neu
    aktionen = [aktionen] if isinstance(aktionen, dict) else aktionen if isinstance(aktionen, list) else []
    return [angleichen(a) if isinstance(a, dict) else a for a in aktionen]


def _genannte_namen(aktionen: list[dict]) -> list[str]:
    """Alles, was die KI an Geräten, Ausnahmen und Räumen hingeschrieben hat."""
    return [x for a in aktionen for k in ("geraete", "ausser", "bereiche") for x in _liste(a.get(k))]


def _namen_pruefen(satz: str, aktionen: list, haus: "_Haus") -> None:
    """Nennt der Satz ein Wort, an dem man ein Gerät erkennt („Deckenlampe“, „linkes Rollo“), muss es in geraete oder ausser
    stehen. Ornith ließ den Namen weg und schaltete dafür den ganzen Raum (24.12.2026)."""
    gesagt = {w for w in haus.w(satz) if not w.isdigit()} - _ALLGEMEIN - haus.vorspann - _ETAGEN
    gesagt = {w for w in gesagt if _basis(w) not in haus.raumwoerter}
    uebernommen = set().union(*(haus.w(_wie_gesagt(x, satz)) for x in _genannte_namen(aktionen)))
    if any(_ohne_namen(a, satz) for a in aktionen):     # setzt _aktion_lesen selbst ein
        uebernommen |= haus.w(_genanntes_geraet(satz, haus))
    erkennbar = set().union(*(haus.worte[e] for e in haus.art("light", "switch", "fan", "cover", "climate", "media_player")))
    for wort in re.findall(r"[^\W\d_]{7,}", satz):      # „Stehlampe“, das Gerät ist aber als „Stehpampe“ eingetragen
        if haus.w(wort) <= gesagt | _ALLGEMEIN and any(haus.aehnlich(wort, e) for e in haus.alle):
            erkennbar |= haus.w(wort) - _ALLGEMEIN
    # Eine Etage gilt auch als übernommen, wenn sie im Namen des Raums steckt („Flur oben“)
    etagen = haus.w(satz) & _ETAGEN & set().union(*haus.raum.values(), *haus.etage.values(), *haus.worte.values())
    fehlt = ((gesagt & erkennbar) | etagen) - uebernommen
    if etagen & fehlt and len(etagen) == 1 and any(_liste(a.get("bereiche")) for a in aktionen):
        fehlt -= etagen if not any(_raum_gesagt(b, satz, haus) for a in aktionen for b in _liste(a.get("bereiche"))) else set()
    if fehlt & etagen:
        raise SchaltFehler(f"In „{satz.strip()}“ ist eine Etage genannt, sie fehlt in bereiche.", endgueltig=False)
    if fehlt:
        wort = next((r for r in re.findall(r"[^\W\d_]+", satz) if haus.w(r) & fehlt), "")
        wohin = "geraete (oder in ausser, wenn es ausgenommen ist)" if _KLINGT_NACH_AUSNAHME.search(satz) else "geraete, und alle ist dann false"
        raise SchaltFehler(f"Im Satz steht „{wort}“. Das gehört in {wohin}.", endgueltig=False)


_ART_WORT = {"licht": "light", "rollo": "cover", "heizung": "climate", "ventilator": "fan", "steckdose": "switch", "szene": "scene"}


def _farbe(werte: dict) -> tuple:
    return tuple((k, werte[k]) for k in ("color_name", "color_temp_kelvin") if k in werte)


def _farben_verteilen(satz: str, fertig: list["_Aktion"], haus: "_Haus") -> str:
    """„Licht im Bad auf gelb, grün und weiß“: Die KI nahm nur eine Farbe für alle Lampen, und niemand merkte es (24.12.2026).
    Jetzt bekommt jede Lampe eine Farbe, in der gesagten Reihenfolge. → Hinweis, wenn Farben übrig bleiben."""
    lichter = [a for a in fertig if a.domain == "light" and a.dienst == "turn_on" and a.ids]
    if not lichter:
        return ""
    gesetzt = {_farbe(a.werte) for a in lichter} - {()}
    reihe = _FARBREIHE.search(satz)
    if not reihe:
        in_namen = set().union(*haus.worte.values())        # „Rote Lampe“ kann auch der Name sein
        gesagt = [f.lower() for f in re.findall(_FARBWORT, satz, re.IGNORECASE) if not haus.w(f) & in_namen]
        if gesagt and not _UNKLARE_RICHTUNG.search(satz) and not gesetzt & {_farbe(_werte("light", "turn_on", {"color_name": f})) for f in gesagt}:
            raise SchaltFehler(f"Im Satz steht die Farbe „{gesagt[0]}“, sie fehlt in werte als color_name.", endgueltig=False)
        return ""
    farben = list(dict.fromkeys(f.lower().replace("weiss", "weiß") for f in re.findall(_FARBWORT, reihe[0], re.IGNORECASE)))
    werte = {f: _werte("light", "turn_on", {"color_name": f}) for f in farben}
    einzeln = [haus.einzeln(a.ids) for a in lichter]
    getrennt = sum(map(len, einzeln)) == len(set().union(*einzeln))
    if len(farben) < 2 or (getrennt and {_farbe(w) for w in werte.values()} <= gesetzt):
        return ""       # „im Bad gelb und grün im Flur“: Jede Farbe hat schon ihren Platz
    lampen = set().union(*einzeln) - set().union(*(a.verschont for a in lichter))
    lampen = sorted({e for e in lampen if not _weg(haus.alle[e])} or lampen, key=lambda e: (haus.alle[e]["name"], e))
    rest = {k: v for k, v in lichter[0].werte.items() if not k.startswith("color_")}
    vorlage = lichter[0]
    fertig[:] = [a for a in fertig if a not in lichter]
    for i, f in enumerate(farben[:len(lampen)]):
        fertig.append(_Aktion("light", "turn_on", {**rest, **werte[f]}, set(lampen[i::len(farben)]), set(vorlage.verschont), vorlage.alle))
    uebrig = [f.capitalize() for f in farben[len(lampen):]]
    return f"Für {' und '.join(uebrig)} ist keine Lampe übrig." if uebrig else ""


def _nichts_vergessen(satz: str, aktionen: list, fertig: list["_Aktion"], haus: "_Haus") -> None:
    """Kommt jeder genannte Raum und bei mehreren Wünschen jede genannte Geräteart in den Aktionen vor? Nemotron ließ bei
    „Kaffeemaschine und Küchenlicht aus“ das Licht weg, und es klang trotzdem nach „erledigt“ (24.12.2026)."""
    ids = set().union(*(a.ids | haus.einzeln(a.ids) | a.verschont for a in fertig))
    felder = [haus.w(_wie_gesagt(x, satz)) for x in _genannte_namen(aktionen)]
    genannt = set().union(*felder, *(haus.raumname(f) for f in felder))
    # Eine Aktion fürs ganze Haus trifft jeden Raum. Sie zählt nicht: „Licht im Büro aus“ ohne Raum wären alle Lampen (28.12.2026)
    gezielt = set().union(*((set() if a.ueberall else a.ids | haus.einzeln(a.ids)) | a.verschont for a in fertig))
    da = _basen(genannt.union(*(haus.raum_weit[e] | haus.etage[e] | haus.worte[e] for e in gezielt)))
    raeume = _basen(set().union(*haus.raum_weit.values())) - _basen(_ALLGEMEIN | _ETAGEN)
    mehrere = re.search(r"\bund\b|\bsowie\b|,", satz, re.IGNORECASE)
    for wort in re.findall(r"[^\W\d_]+", satz):
        w = haus.w(wort)
        if _basen(w) & raeume - da:
            raise SchaltFehler(f"Im Satz steht „{wort}“, dafür fehlt der Raum in bereiche oder eine eigene Aktion.", endgueltig=False)
        for art in w & set(_ART_WORT) if mehrere else ():
            if not any(a.domain == _ART_WORT[art] for a in fertig) and art not in genannt.union(*(haus.worte[e] for e in ids)):
                raise SchaltFehler(f"Im Satz steht „{wort}“, dafür fehlt eine eigene Aktion.", endgueltig=False)


def gesagt_pruefen(gesagt: str, aktionen, satz: str | None = None) -> None:
    """Gegen den wirklich gesprochenen Satz (satz: was das Modell daraus gemacht hat, None: dasselbe): Fehlt eine gesagte Ausnahme, wird nichts geschaltet. Nemotron überhörte „außer
    der Stehlampe“ in 1 von 30 Versuchen und schaltete dann alles aus (24.12.2026)."""
    if not gesagt or not schaltsatz(gesagt):
        return
    if satz is not None and umschalten(gesagt) and not umschalten(satz) and not _UM_UND_RICHTUNG.search(gesagt):
        raise SchaltFehler("Gesagt wurde „umschalten“, das fehlt im Satz.", endgueltig=False)
    aktionen = [a for a in felder_angleichen(aktionen) if isinstance(a, dict)]
    # „Licht“ ist keine Ausnahme: Damit umging Nemotron bei „Licht im Bad lieber nicht aus“ die Sperre (24.12.2026)
    echte_ausnahme = any(worte(str(x)) - _ALLGEMEIN for a in aktionen for x in _liste(a.get("ausser")))
    if _BLEIBT_SO.search(gesagt) or (_LIEBER_NICHT.search(gesagt) and not echte_ausnahme):
        raise SchaltFehler("Okay, ich schalte nichts.")
    if _AUSNAHME.search(gesagt) and not any(a.get("ausser") for a in aktionen):
        raise SchaltFehler(f"Im Satz „{gesagt.strip()}“ steht eine Ausnahme, sie fehlt in ausser.", endgueltig=False)
    if any(a.get("ausser") for a in aktionen) and not _KLINGT_NACH_AUSNAHME.search(gesagt):
        raise SchaltFehler(f"In „{gesagt.strip()}“ ist nichts ausgenommen. Was geschaltet werden soll, gehört in geraete.",
                           endgueltig=False)
    for a in aktionen:
        if not a.get("werte"):
            richtung_pruefen(gesagt, str(a.get("dienst") or ""))


@dataclass
class _Aktion:
    domain: str
    dienst: str
    werte: dict
    ids: set[str]
    verschont: set[str]
    alle: bool
    genannt: dict[str, set[str]] = field(default_factory=dict)      # gesprochener Name → gefundene Geräte
    ueberall: bool = False      # ganzes Haus: weder Raum noch Gerät genannt


def _genanntes_geraet(satz: str, haus: _Haus) -> str:
    """Der Gerätename aus dem Satz, wenn die KI ihn vergessen hat: die Wörter, an denen man hier ein Gerät erkennt. Leer: keins
    oder nicht eindeutig."""
    pool = [e for e in haus.art(*AN_AUS) if _art(e) != "light"]
    kennt = set().union(*(haus.worte[e] for e in pool)) - _ALLGEMEIN - haus.vorspann

    def gehoert_dazu(wort: str) -> bool:
        w = haus.w(wort) - _ALLGEMEIN
        return bool(w) and not _basen(w) <= haus.raumwoerter and (w <= kennt or any(haus.aehnlich(wort, e) for e in pool if len(wort) >= 7))
    name = " ".join(x for x in re.findall(r"[^\W_]+", satz) if gehoert_dazu(x))
    return name if name and haus.finden(name, pool) else ""


def _ohne_namen(a: dict, satz: str) -> bool:
    """„Fernseher aus“ kam als „alle media_player aus“: Das träfe jeden Lautsprecher. Ein Ding gesagt, ein Ding gemeint."""
    return a.get("domain") in AN_AUS and a["domain"] != "light" and bool(satz) and not a.get("geraete") and not _MEHRZAHL.search(satz)


def _wie_gesagt(name: str, satz: str) -> str:
    """Verschriebene Namen zurückholen: Aus „Sofalampen“ machte Nemotron „Sopalampen“ (24.12.2026)."""
    gesagt = re.findall(r"[^\W\d_]{4,}", satz)
    klein = {w.lower() for w in gesagt}

    def ersetzen(m: re.Match) -> str:
        wort = m.group(0)
        if wort.lower() in klein:
            return wort
        nah = max(gesagt, key=lambda g: difflib.SequenceMatcher(None, g.lower(), wort.lower()).ratio(), default="")
        return nah if nah and difflib.SequenceMatcher(None, nah.lower(), wort.lower()).ratio() >= 0.85 else wort
    return re.sub(r"[^\W\d_]{5,}", ersetzen, name)


def _raum_gesagt(raum: str, satz: str, haus: _Haus) -> bool:
    """Kommt der Raum im Satz vor, unter seinem Namen oder einem Alias aus Home Assistant?"""
    ziel = haus.raumname(haus.w(raum))
    namen = [raum, *(n for r, aliase in haus.raum_aliase.items() if haus.w(r) == ziel for n in (r, *aliase))]
    return any(_name_gesagt(haus.w(n), haus.w(satz)) for n in namen)


def _name_gesagt(name: set[str], gesagt: set[str]) -> bool:
    eigen = {_basis(w) for w in name if not w.isdigit()}
    eigen = eigen - _ETAGEN or eigen        # „Flur oben“ ist nicht gemeint, nur weil „Obergeschoss“ fällt
    return any(g.startswith(w) or difflib.SequenceMatcher(None, _basis(g), w).ratio() >= 0.8 for g in gesagt for w in eigen)


def _aktion_lesen(roh, haus: _Haus, satz: str, auswahl: Auswahl | None) -> _Aktion:
    if not isinstance(roh, dict):
        raise SchaltFehler("Jede Aktion muss ein JSON-Objekt sein.", endgueltig=False)
    domain, dienst = str(roh.get("domain") or "").strip(), str(roh.get("dienst") or "").strip().split(".")[-1]
    if domain not in DIENSTE:
        raise SchaltFehler(f"Die Geräteart {domain or '(leer)'} gibt es hier nicht.", endgueltig=False)
    if dienst not in DIENSTE[domain]:
        raise SchaltFehler(f"{domain} kennt den Dienst {dienst or '(leer)'} nicht, erlaubt: {', '.join(DIENSTE[domain])}.",
                           endgueltig=False)
    # „50 Grad geht nicht“ gilt nur, wenn die Heizung überhaupt geschaltet werden darf. Sonst scheiterte „Licht, Rollos und Heizung
    # auf 50 Prozent“ ganz, obwohl die Heizung gar nicht dabei wäre (26.12.2026)
    werte, wertfehler = {}, None
    try:
        werte = _werte(domain, dienst, roh.get("werte"))
        zahl_pruefen(satz, werte)
    except SchaltFehler as e:
        wertfehler = e
    if not werte and not wertfehler and not umschalten(satz):       # „… und stell es im Flur auf 20 Prozent“ ist turn_on, auch wenn vorher „aus“ gesagt wurde
        richtung_pruefen(satz, dienst)
    alle = roh.get("alle") is True or str(roh.get("alle")).strip().lower() in ("true", "ja")
    geraete = [_wie_gesagt(g, satz) for g in _liste(roh.get("geraete"))]
    if _ohne_namen({"domain": domain, "geraete": geraete}, satz):
        ding = _genanntes_geraet(satz, haus)
        einzige = [e for e in haus.art(domain) if not _weg(haus.alle[e])]
        if not ding and len(einzige) == 1 and haus.w(ARTEN[domain][0]) & haus.w(satz):      # der einzige Ventilator im Haus
            ding = haus.alle[einzige[0]]["name"]
        if not ding:
            raise SchaltFehler("Es ist ein bestimmtes Gerät gemeint, es fehlt in geraete.", endgueltig=False)
        geraete, alle = [ding], False
    # „geraete": ["alle"]“ oder nur der Oberbegriff („die Lampen“): gemeint ist die ganze Art
    nur_art = [g for g in geraete if not haus.w(g) - _ALLGEMEIN]
    if nur_art:
        geraete = [g for g in geraete if g not in nur_art]
        alle = alle or not geraete
    bereiche = [b for b in _liste(roh.get("bereiche")) if b.strip().lower() not in GANZES_HAUS]
    if satz and bereiche:       # Nemotron zählte bei „Obergeschoss“ fünf Räume auf, auch falsche (24.12.2026)
        ausgenommen = [haus.raumname(haus.w(a)) for a in _liste(roh.get("ausser"))]
        genannt = [b for b in bereiche if _raum_gesagt(b, satz, haus) and haus.raumname(haus.w(b)) not in ausgenommen]
        etage = haus.w(satz) & _ETAGEN
        if not genannt and len(etage) == 1:
            genannt = sorted(etage)
        if not genannt and not geraete:
            raise SchaltFehler(f"{', '.join(bereiche)} kommt in „{satz.strip()}“ nicht vor.", endgueltig=False)
        bereiche = genannt
    if not alle and not geraete:
        # Eine leere Aktion hieß früher „alle“ und schaltete dadurch ganze Räume (Messung 23.12.2026)
        raise SchaltFehler("Weder geraete noch alle angegeben. Bei allen Geräten einer Art alle auf true setzen.", endgueltig=False)
    if alle and domain in ("scene", "script"):
        raise SchaltFehler(f"Welche {ARTEN[domain][0]} meinst du?")

    # Wo suchen? Genannte Räume; für bestimmte Geräte auch die ohne Raum, sonst wären sie nie zu finden.
    arten = (domain,)
    im_raum: set[str] = set()
    for b in bereiche:
        treffer = haus.im_raum(b, arten)
        if not treffer and not geraete:
            if not haus.kennt_raum(b):
                raise SchaltFehler(f"Den Raum {b} kenne ich nicht.")
            raise _KeineDort(f"Im Bereich {b} finde ich keine {ARTEN[domain][1]}.")
        im_raum |= treffer
    pool = [e for e in haus.art(domain) if e in im_raum] if bereiche else haus.art(domain)

    ids: set[str] = set()
    genannt: dict[str, set[str]] = {}
    if geraete:
        for g in geraete:
            try:
                genannt[g] = _geraet(g, bereiche, pool, domain, dienst, werte or wertfehler, haus, auswahl)
            except SchaltFehler as e:       # der unpassende Wert zuerst: Darauf bekommt die KI einen zweiten Versuch (27.12.2026)
                raise wertfehler or e
            ids |= genannt[g]
    else:
        ids = {e for e in pool if not _weg(haus.alle[e])}
        if domain == "cover" and not re.search(r"\w*(tor|tore|garage)\b", satz, re.IGNORECASE):
            ids = {e for e in ids if not _tor(haus.alle[e])} or ids     # „alle Rollos“ meint nicht das Garagentor
        if not ids:
            raise _KeineDort(f"{'Im Bereich ' + ' und '.join(bereiche) if bereiche else 'Im Haus'} sind gerade keine "
                             f"{ARTEN[domain][1]} erreichbar.")
    verschont: set[str] = set()
    for a in _liste(roh.get("ausser")):
        verschont |= _ausnahme(_wie_gesagt(a, satz), ids, haus, auswahl)
    rest = haus.ohne(ids, verschont)
    if wertfehler and (haus.frei(rest) or not rest):
        raise wertfehler
    return _Aktion(domain, dienst, werte, rest, verschont, alle and not geraete, genannt, ueberall=not geraete and not bereiche)


def _namensgleich(wunsch: str, bereiche, domain: str, haus: _Haus) -> list[str]:
    """Skripte, die genau so heißen wie gesagt, und umgekehrt: „Staubsauger wischen“ kann ein Skript sein oder ein Schalter aus einer
    Vorlage, das hört niemand heraus. Nur der ganze Name zählt, denn was ein Skript tut, ist nicht zu sehen."""
    arten = AN_AUS if domain == "script" else ("script",) if domain in AN_AUS else ()
    name = haus.w(wunsch) - _ALLGEMEIN
    dort = set().union(*(haus.im_raum(b, arten) for b in bereiche)) if bereiche and arten else set()
    return [e for e in haus.art(*arten) if haus.heisst(e, name) and (not bereiche or e in dort or not haus.raum[e])]


def _geraet(wunsch, bereiche, pool, domain, dienst, werte, haus: _Haus, auswahl) -> set[str]:
    if domain == "script":      # „Starte das Skript Staubsauger wischen“
        wunsch = re.sub(r"^\s*(das\s+)?skript\s+", "", wunsch, flags=re.IGNORECASE)
    ohne_raum = [e for e in haus.art(domain) if not haus.raum[e]] if bereiche else []
    andere = [d for d in AN_AUS if d != domain] if domain in AN_AUS and not werte else []
    # dieselben Räume, aber die anderen Gerätearten
    dort = set().union(*(haus.im_raum(b, tuple(andere)) for b in bereiche)) if bereiche else set(haus.art(*andere))

    def suche(arten_pool):
        # Der Name kann der Raum selbst sein: geraete ["Rollo Büro"] – dann alles dieser Art dort
        treffer = haus.finden(wunsch, arten_pool)
        if not treffer:
            w = haus.raumname(haus.w(wunsch) - _ALLGEMEIN)
            treffer = [e for e in arten_pool if w and haus.raum[e] == w and not _weg(haus.alle[e])]
            return treffer, True
        return treffer, haus.eindeutig(wunsch, treffer)

    treffer, klar = suche(pool)
    if not treffer and ohne_raum:
        treffer, klar = suche(ohne_raum)
    # Heißt in einer anderen Geräteart etwas genau so, gilt das: „Fernseher“ ist die Steckdose Fernseher, nicht „Fire TV“
    eigen = haus.w(wunsch) - _ALLGEMEIN
    if treffer and andere and eigen and not any(haus.heisst(e, eigen) for e in treffer):
        genau = [e for e in haus.art(*andere) if e in dort and haus.heisst(e, eigen) and not _weg(haus.alle[e])]
        if genau:
            treffer, klar = genau, haus.eindeutig(wunsch, genau)
    # Ein gleichnamiges Gerät geht vor, das Skript kommt erst danach
    if dienst == "turn_on" and not werte and not any(haus.heisst(e, eigen) for e in (*treffer, *(x for x in haus.art(*andere) if x in dort))):
        genau = _namensgleich(wunsch, bereiche, domain, haus)
        if genau:
            treffer, klar = genau, haus.eindeutig(wunsch, genau)
    if not treffer and andere:      # andere Geräteart, aber nur wenn der ganze Name passt („Lampe“ ist kein Ventilator)
        voll = haus.w(wunsch)
        raum = dort | {e for e in haus.art(*andere) if not haus.raum[e]}
        treffer = haus.finden(wunsch, [e for e in haus.art(*andere) if e in raum and (
            voll <= haus.worte[e] | haus.raum_weit[e] or haus.aehnlich(wunsch, e))])
        klar = haus.eindeutig(wunsch, treffer)
    if treffer and klar:
        erreichbar = {e for e in treffer if not _weg(haus.alle[e])}
        if not haus.frei(erreichbar or treffer):    # „nicht freigegeben“ ist die wichtigere Auskunft als „nicht erreichbar“
            return set(treffer)
        if not erreichbar:
            raise SchaltFehler(f"{haus.alle[treffer[0]]['name'].strip()} ist gerade nicht erreichbar.")
        return erreichbar

    if treffer and not haus.frei(treffer):      # welches davon gemeint ist, ist egal
        return set(treffer)
    # Unklar: Jetzt – und nur jetzt – darf die KI aus den echten Geräten auswählen. Verbotenes sieht sie auch hier nicht; was nur
    # gelesen werden darf, schon: Fehlte es, nähme sie ein ähnlich heißendes anderes Gerät
    treffer = [e for e in treffer if not _verboten(haus.alle[e])]
    kandidaten = treffer or list(dict.fromkeys(pool + ohne_raum))
    if not treffer:
        for d in andere:
            for b in bereiche:
                kandidaten += sorted(haus.im_raum(b, (d,)))
            if not bereiche:
                kandidaten += haus.art(d)
    kandidaten = [e for e in dict.fromkeys(kandidaten) if not _weg(haus.alle[e]) and not _verboten(haus.alle[e])][:60]
    gewaehlt = auswahl(wunsch, [haus.alle[e] for e in kandidaten]) if auswahl and kandidaten else []
    if len(gewaehlt) > 1 and set(gewaehlt) <= set(kandidaten) and not haus.eindeutig(wunsch, gewaehlt):
        treffer, gewaehlt = gewaehlt, []        # eines gesagt, mehrere gewählt: lieber nachfragen
    if gewaehlt and set(gewaehlt) <= set(kandidaten):
        log.info("Auswahl für %r: %s", wunsch, ", ".join(gewaehlt))
        return set(gewaehlt)
    if treffer:
        namen = [haus.alle[e]["name"].strip() for e in treffer[:4]]
        raise SchaltFehler(f"Meinst du {' oder '.join([', '.join(namen[:-1]), namen[-1]])}?")
    raise SchaltFehler(f"{wunsch[:1].upper() + wunsch[1:]} finde ich nicht" + (f" im Bereich {' und '.join(bereiche)}." if bereiche else "."))


def _ausnahme(wunsch: str, ids: set[str], haus: _Haus, auswahl: Auswahl | None) -> set[str]:
    """Was verschont bleibt. Lieber zu viel verschonen; ist gar nicht klar, was gemeint ist, wird nichts geschaltet."""
    raum = set().union(*haus.raeume(wunsch, weit=True)) if haus.w(wunsch) else set()
    genauer_raum = {e for e, r in haus.raum.items() if r and r == haus.raumname(haus.w(wunsch))}
    betroffen = sorted(haus.einzeln(ids) | ids)
    treffer = set(haus.finden(wunsch, betroffen))
    if genauer_raum or (raum and not treffer):
        return treffer | raum
    if treffer:
        return treffer
    if haus.finden(wunsch, list(haus.alle)):    # gibt es, ist aber ohnehin nicht dabei
        return set()
    kandidaten = [haus.alle[e] for e in betroffen if e in haus.alle and not haus.mitglieder.get(e) and not _verboten(haus.alle[e])][:60]
    gewaehlt = auswahl(wunsch, kandidaten) if auswahl and kandidaten else []
    if gewaehlt and set(gewaehlt) <= {g["entity_id"] for g in kandidaten}:
        return set(gewaehlt)
    raise SchaltFehler(f"Ich weiß nicht, was mit {wunsch} gemeint ist, deshalb habe ich nichts geschaltet.")


def _heikler_name(name: str, heikel) -> bool:
    """Steht eines der Wörter im Namen? Ab 4 Buchstaben reicht der Wortanfang: „gefrier“ trifft „Tasmota_Gefrierschrank“."""
    teile = [_falten(t) for t in re.findall(r"[^\W_]+", name)]
    return any(t == h or (len(h) >= 4 and t.startswith(h)) for t in teile for h in (_falten(str(x)) for x in heikel or []) if h)


def aufruf_ids(domain: str, dienst: str, daten) -> list[str]:
    """Die Geräte eines Aufrufs, wenn er genau so aussieht, wie dieses Programm ihn baut: bekannter Dienst, bekannte Felder und
    entity_ids der passenden Art. Sonst leer. area_id etwa träfe mehr als die geprüfte Liste."""
    ids = daten.get("entity_id") if isinstance(daten, dict) else None
    ids = [ids] if isinstance(ids, str) else ids
    if not isinstance(ids, list) or dienst not in DIENSTE.get(domain, {}) or set(daten) - {"entity_id"} - set(DIENSTE[domain][dienst]):
        return []
    return ids if all(isinstance(e, str) and _art(e) == domain for e in ids) else []


def im_freien_raum(domain: str, dienst: str, daten: dict, geraete: list[dict], raeume) -> bool:
    """Trockenmodus mit Ausnahme (trockenmodus_ausser): Darf dieser eine Aufruf wirklich hinaus? Jedes Gerät muss selbst in einem
    der Räume liegen, bei Gruppen auch jedes Mitglied. Szenen und Skripte nie: Was sie schalten, liegt womöglich woanders."""
    raeume = {str(r).strip().casefold() for r in ([raeume] if isinstance(raeume, str) else raeume or [])} - {""}
    ids = aufruf_ids(domain, dienst, daten)
    if not raeume or not ids or domain in ("scene", "script"):
        return False
    alle = {g["entity_id"]: g for g in geraete}

    def drin(e, gesehen=()) -> bool:
        g = alle.get(e)
        return bool(g) and e not in gesehen and (g.get("bereich") or "").strip().casefold() in raeume \
            and all(drin(m, (*gesehen, e)) for m in g.get("mitglieder") or [])
    return all(drin(e) for e in ids)


def _tor(g: dict) -> bool:
    return g.get("klasse") in ("garage", "gate", "door") or bool(re.search(r"garage|\btor\b|hoftor|gartentor", g["name"], re.IGNORECASE))


def _farbname(werte: dict) -> str:
    """Zum Vorlesen auf Deutsch: yellow → Gelb, 2700 → Warmweiß."""
    if "color_name" in werte:
        return next((d for d, e in FARBEN.items() if e == werte["color_name"]), werte["color_name"]).capitalize()
    kelvin = werte["color_temp_kelvin"]
    return next((d for d, k in WEISS.items() if k == kelvin), f"{kelvin} Kelvin").capitalize()


def _und(namen: list[str]) -> str:
    return f"{', '.join(namen[:-1])} und {namen[-1]}" if len(namen) > 1 else "".join(namen)


def _schritt_text(s: Schritt, plan: Plan) -> str:
    einzeln = [e for e in plan.betroffen if _art(e) == s.domain] if len(plan.schritte) == 1 else s.ids
    namen = [plan.namen[e] for e in einzeln]
    # bei Schaltern zählt, was dranhängt
    was = _und(namen) if len(namen) <= (8 if s.domain == "switch" else 3) else f"{len(namen)} {ARTEN[s.domain][1]}"
    if s.dienst == "set_temperature":
        return f"{was} auf {s.werte['temperature']:g} Grad stellen".replace(".", ",")
    if s.dienst == "set_cover_position":
        return f"{was} auf {s.werte['position']} Prozent fahren"
    if s.domain in ("scene", "script"):
        return f"{was} starten"
    # Ohne die Farbe im Text hielt Ornith sie für nicht gesetzt: „die Farbe kann ich so nicht steuern“ (24.12.2026)
    auf = [_farbname(s.werte)] if _farbe(s.werte) else []
    if "brightness_pct" in s.werte:
        auf.append(f"{s.werte['brightness_pct']} Prozent")
    if auf:
        return f"{was} auf {' und '.join(auf)} stellen"
    if "brightness_step_pct" in s.werte:
        return f"{was} {'heller' if s.werte['brightness_step_pct'] > 0 else 'dunkler'} stellen"
    return f"{was} {VERBEN[s.dienst]}"


_ZUSTANDSFRAGE = re.compile(r"\b(an|aus|auf|zu|offen|geschlossen|brennt|brennen|läuft|laufen|\w*geschaltet|eingeschalten)\b", re.IGNORECASE)
_MESSWERT = re.compile(r"\b(warm|kalt|heiß|hell|laut|grad|temperatur\w*|feucht\w*|prozent|viel|verbrauch\w*|uhr|spät|wann|seit|wer|warum)\b", re.IGNORECASE)
_FRAGE_FUELL = re.compile(r"\b(ist|sind|war|steht|stehen|brennt|brennen|läuft|laufen|hat|haben|welche[rsnm]?|was|wie|der|die|das|den|dem|ein|eine[rsnm]?|im|in|am"
                          r"|an|aus|auf|zu|offen|geschlossen|\w*geschaltet|eingeschalten|gerade|noch|schon|jetzt|aktuell|momentan|derzeit|denn|da|es|und|oder|alle"
                          r"|irgendwo|irgendwelche|irgendein\w*|überhaupt|haus|zustand)\b", re.IGNORECASE)
_ZUSTAND_DEUTSCH = {"on": "an", "off": "aus", "open": "offen", "opening": "offen", "closed": "zu", "closing": "zu", "playing": "an",
                    "paused": "an", "idle": "an", "standby": "aus"}


def zustandsfrage(satz: str) -> bool:
    return bool(_ZUSTANDSFRAGE.search(satz)) and not _MESSWERT.search(satz)


def zustand(satz: str, geraete: list[dict]) -> dict | None:
    """„Ist das Licht im Büro an?“ aus der eigenen Geräteliste. Assist kannte Bens Bürolicht nicht („Licht existiert nicht“),
    geschaltet werden konnte es aber (24.12.2026). None: nicht sicher zuzuordnen oder nach einem Messwert gefragt."""
    if not zustandsfrage(satz):
        return None
    haus = _Haus([g for g in geraete if _art(g["entity_id"]) in ("light", "switch", "fan", "media_player", "cover") and not _verboten(g)])
    satz = haus.trennen(satz)
    gesagt = haus.w(satz)
    arten = {_ART_WORT[w] for w in gesagt & set(_ART_WORT)}
    if len(arten) > 1 or not arten <= {"light", "switch", "fan", "cover"}:
        return None
    # „Welche Türen sind offen?“ meint nicht den Rollladen „Büro Tür“: Rollos zählen nur, wenn sie so genannt werden
    pool = [e for e in haus.alle if (_art(e) in arten if arten else _art(e) != "cover")]
    if arten != {"cover"} and re.search(r"\b(offen|geschlossen|zu|auf)\b", satz, re.IGNORECASE):
        return None
    raeume = sorted({g.get("bereich") for g in haus.alle.values() if g.get("bereich") and _raum_gesagt(g["bereich"], satz, haus)})
    genau = [r for r in raeume if haus.w(r) <= gesagt]
    raeume = genau or raeume
    raumworte = set().union(*(haus.w(n) for r in raeume for n in (r, *haus.raum_aliase.get(r, ()))))
    if raeume:
        pool = [e for e in pool if haus.alle[e].get("bereich") in raeume]
    rest = " ".join(re.findall(r"[^\W_]+", _FRAGE_FUELL.sub(" ", satz)))
    if haus.w(rest) - raumworte - _ALLGEMEIN - set(_ART_WORT):       # ein bestimmtes Gerät ist genannt
        pool = haus.finden(rest, pool)
    elif not arten or not (raeume or re.search(r"\b(welche\w*|alle|irgend\w*|noch)\b", satz, re.IGNORECASE)):
        return None
    einzeln = sorted({x for x in haus.einzeln(set(pool)) if x in haus.alle}, key=lambda e: haus.alle[e]["name"])
    staende: dict[str, list[str]] = {}
    for e in einzeln:
        z = haus.alle[e].get("zustand")
        name = "nicht erreichbar" if _weg(haus.alle[e]) else _ZUSTAND_DEUTSCH.get(z, "")
        if name:
            staende.setdefault(name, []).append(haus.alle[e]["name"].strip())
    if not set(staende) - {"nicht erreichbar"}:
        return None
    if weg := staende.pop("nicht erreichbar", []):
        staende["nicht erreichbar"] = weg if len(weg) <= 3 else [f"{len(weg)} Geräte"]
    staende = {z: staende[z] for z in ("an", "offen", "aus", "zu", "nicht erreichbar") if z in staende}
    gesamt = next(iter(staende))      # eine Lampe an heißt: Es ist Licht an
    return {"typ": "query_answer", "zustand": gesamt, "geraete": staende}


def _szene_statt_farbe(a: dict, haus: _Haus) -> dict:
    """„Stell die Farben im Bad auf Entspannung“: Die KI hielt „entspannt“ für eine Farbe, gemeint ist die Szene „Badezimmer
    Entspannen“ (24.12.2026). Oder sie nannte es ein Gerät und wählte dann irgendeine Lampe. Nur für unbekannte Farben und
    Geräte, und nur, wenn es dort eine Szene mit diesem Namen gibt."""
    if a.get("domain") != "light" or str(a.get("dienst")).split(".")[-1] != "turn_on":
        return a
    werte = a.get("werte") if isinstance(a.get("werte"), dict) else {}
    geraete = _liste(a.get("geraete"))

    def nur_raum(text: str) -> bool:        # „Wohnzimmerlampen“. „Nordlichter“ dagegen steckt nur in Szenennamen (24.12.2026)
        return _basen(haus.w(text) - _ALLGEMEIN) <= haus.raumwoerter
    farbe = werte.get("color_name")
    if geraete:
        if len(geraete) > 1 or haus.finden(geraete[0], haus.art(*AN_AUS)) or nur_raum(geraete[0]):
            return a
        farbe = geraete[0]
    if not isinstance(farbe, str) or not farbe.strip():
        return a
    klein = farbe.strip().lower().replace("weiss", "weiß")
    if klein in WEISS or klein in FARBEN.values() or re.search(_FARBWORT, klein):
        return a
    bereiche = [b for b in _liste(a.get("bereiche")) if b.lower() not in GANZES_HAUS]
    pool = sorted(set().union(*(haus.im_raum(b, ("scene",)) for b in bereiche))) if bereiche else haus.art("scene")
    for wort in re.findall(r"[^\W\d_]{4,}", farbe):
        if not nur_raum(wort) and haus.finden(wort, pool):
            log.info("%r ist keine Farbe und keine Lampe, aber eine Szene", farbe)
            return {"domain": "scene", "dienst": "turn_on", "bereiche": bereiche, "geraete": [wort]}
    return a


def _an(g: dict) -> bool | None:
    """None: nicht erreichbar oder unbekannt."""
    z = g.get("zustand")
    return None if z in (None, "", "unavailable", "unknown") else z not in ("off", "standby")


def _einzeln_umschalten(aktionen: list[dict]) -> list[dict]:
    """„Stehlampe und Kaffeemaschine umschalten“: jedes genannte Gerät für sich, also je eine Aktion."""
    aus = []
    for a in aktionen:
        a = {**a, "dienst": "turn_on"} if str(a.get("dienst")).split(".")[-1] == "toggle" else a
        namen = _liste(a.get("geraete"))
        aus += [{**a, "geraete": [n]} for n in namen] if len(namen) > 1 else [a]
    return aus


def _richtung_waehlen(a: _Aktion, haus: _Haus) -> None:
    """Umschalten: Ist davon noch etwas an, geht alles aus, sonst alles an. So machen es auch die Gruppen in Home Assistant."""
    if a.werte or a.domain in ("scene", "script"):
        return
    if a.dienst not in ("turn_on", "turn_off"):
        raise SchaltFehler(f"{ARTEN[a.domain][1]} kann ich nicht umschalten. Sag mir bitte, was sie tun sollen.")
    ids = haus.einzeln(a.ids)
    staende = {_an(haus.alle[e]) for e in ids} - {None}
    if ids and not staende:
        namen = sorted(haus.alle[e]["name"].strip() for e in ids)
        raise SchaltFehler(f"{namen[0]} ist gerade nicht erreichbar." if len(namen) == 1 else "Die Geräte sind gerade nicht erreichbar.")
    a.dienst = "turn_off" if True in staende else "turn_on"


def _art_gesagt(domain: str, satz: str, haus: _Haus) -> bool:
    return bool((haus.w(ARTEN[domain][0]) | haus.w(ARTEN[domain][1])) & haus.w(satz))


def _sperren(satz: str, fertig: list[_Aktion], haus: _Haus) -> tuple[str, list[str]]:
    """Nimmt heraus, was nicht freigegeben ist. → (was dazu gesagt wird, still übersprungene Namen). Angesagt wird nur, was
    genannt war: „Wohnzimmer auf 50 %“ stellt Licht und Rollos und sagt nichts über die Heizung."""
    saetze, still, verboten, gesperrt = [], set(), False, False
    for a in fertig:
        vorher, a.ids = a.ids, haus.frei(a.ids)
        weg = haus.einzeln(vorher) - haus.einzeln(a.ids)
        if not weg and a.ids == vorher:
            continue
        gesperrt = True
        gesagt = set()
        for name, ids in a.genannt.items():
            ids = ids & vorher
            if not ids or haus.frei(ids) or (satz and not (haus.w(name) & haus.w(satz))):
                continue
            gesagt |= haus.einzeln(ids) | ids
            if any(_verboten(haus.alle[e]) for e in ids):
                verboten = True
            elif all(_art(e) == "scene" and haus.alle[e].get("stufe") == "erlaubt" for e in ids):
                saetze.append(f"{_mit_artikel(name, satz)} enthält ein Gerät, das nicht freigegeben ist.")
            else:
                saetze.append(f"{_mit_artikel(name, satz)} {'sind' if _MEHRZAHL.search(name) else 'ist'} nicht freigegeben.")
        if a.alle and not a.ids and _art_gesagt(a.domain, satz, haus):
            gesagt |= weg
            if all(_verboten(haus.alle[e]) for e in vorher):
                verboten = True
            else:
                saetze.append(f"{ARTEN[a.domain][1]} sind dort nicht freigegeben." if any(haus.frei(haus.art(a.domain))) else
                              f"{ARTEN[a.domain][1]} sind nicht freigegeben.")
        still |= {haus.alle[e]["name"].strip() for e in weg - gesagt if not _verboten(haus.alle[e])}
    ohne = [haus.alle[e]["name"].strip() for a in fertig for e in haus.einzeln(a.ids)]
    text = " ".join(dict.fromkeys(saetze))
    if not ohne:
        if not text and not verboten and not gesperrt:      # „Licht aus, aber der Spiegel bleibt an“, und mehr als der Spiegel war nicht gemeint
            raise SchaltFehler("Da bleibt nichts zu schalten übrig.")
        raise Gesperrt(" ".join(x for x in (text, KEIN_ZUGRIFF if verboten else "") if x) or "Da ist nichts freigegeben.")
    if verboten:
        text = f"{text} Auf einen Teil davon habe ich keinen Zugriff.".strip()
    return text, sorted(still - set(ohne))


def _mit_artikel(name: str, satz: str) -> str:
    """„Mach den Fernseher aus“ → „Der Fernseher“. Ohne Artikel im Satz bleibt es beim Namen, das Geschlecht wäre geraten."""
    name = name.strip()
    m = re.search(rf"\b(den|die|das)\s+{re.escape(name)}\b", satz, re.IGNORECASE)
    return f"{'Der' if m[1].lower() == 'den' else m[1].capitalize()} {name}" if m else name[:1].upper() + name[1:]


def planen(aktionen, geraete: list[dict], satz: str = "", auswahl: Auswahl | None = None,
           rueckfrage_ab: int = 8, rueckfrage_arten=("climate",), rueckfrage_namen=()) -> Plan:
    """Absicht der KI → geprüfter Plan. geraete: [{"entity_id", "name", "zustand", "bereich", "etage", "klasse", "mitglieder"}].
    Wirft SchaltFehler, wenn irgendetwas nicht passt; dann darf nichts geschaltet werden, auch nicht der Rest."""
    aktionen = felder_angleichen(aktionen)
    if not aktionen:
        raise SchaltFehler("Keine Aktion angegeben.", endgueltig=False)
    haus = _Haus([g for g in geraete if _art(g["entity_id"]) in DIENSTE])
    satz = haus.trennen(satz)
    aktionen = [{k: [haus.trennen(x) if isinstance(x, str) else x for x in v] if k in ("geraete", "ausser") and isinstance(v, list)
                 else v for k, v in a.items()} if isinstance(a, dict) else a for a in aktionen]
    aktionen = [_szene_statt_farbe(a, haus) if isinstance(a, dict) else a for a in aktionen]
    um = umschalten(satz)
    if um and _UM_UND_RICHTUNG.search(satz):
        raise SchaltFehler("Umschalten und An- oder Ausschalten sag mir bitte einzeln.")
    if satz and all(isinstance(a, dict) for a in aktionen):
        aktionen = _einzeln_umschalten(aktionen) if um else aktionen
        _namen_pruefen(satz, aktionen, haus)
    fertig, fehlt = [], None
    for a in aktionen:
        try:
            fertig.append(_aktion_lesen(a, haus, satz, auswahl))
        except _KeineDort as e:     # „Mach im Wohnzimmer alles aus“: Die KI zählte auch Ventilatoren auf, es gibt dort keine (26.12.2026)
            if not satz or _art_gesagt(a["domain"], satz, haus):
                raise
            fehlt = fehlt or e
    if not fertig:
        raise fehlt
    gemeint = [replace(a) for a in fertig]      # ob nichts vergessen wurde, zählt auch bei Gesperrtem
    abgelehnt, uebersprungen = _sperren(satz, fertig, haus)
    if um:
        if re.search(_UM_AUF, satz, re.IGNORECASE) and any(a.domain != "light" and not a.werte for a in fertig):
            raise SchaltFehler("Auf etwas anderes umschalten kann ich das nicht, nur ein- und ausschalten.")
        for a in fertig:
            _richtung_waehlen(a, haus)
    if satz:
        _nichts_vergessen(satz, aktionen, gemeint, haus)

    # Was eine andere Aktion ausdrücklich verschont, wird nicht nebenbei doch geschaltet („lass die Spiegellampe an“ kam
    # manchmal zusätzlich als eigenes turn_on), und eine genaue Aktion geht vor „alle“ („alles aus, nur Flur an“).
    for a in fertig:
        for b in fertig:
            if a is b:
                continue
            if b.verschont and not a.alle and haus.einzeln(a.ids) <= haus.einzeln(b.verschont) | b.verschont \
                    and _DIENST_RICHTUNG.get(a.dienst) == _GEGEN.get(_DIENST_RICHTUNG.get(b.dienst, ""), "-"):
                a.ids = set()
            elif a.alle and not b.alle and a.dienst != b.dienst and b.ids:
                a.ids = haus.ohne(a.ids, b.ids)

    hinweis = _farben_verteilen(satz, fertig, haus) if satz else ""

    zusammen: dict[tuple, set[str]] = {}
    for a in fertig:
        for e in a.ids:
            if a.werte and _art(e) != a.domain:
                raise SchaltFehler(f"{haus.alle[e]['name'].strip()} lässt sich nur ein- und ausschalten.")
            zusammen.setdefault((_art(e), a.dienst, tuple(sorted(a.werte.items()))), set()).add(e)
    if not zusammen:
        raise SchaltFehler("Da bleibt nichts zu schalten übrig.")
    schritte = [Schritt(d, dienst, haus.knapp(ids), dict(w), sorted(haus.einzeln(haus.knapp(ids)))) for (d, dienst, w), ids in zusammen.items()]
    gegen: dict[str, tuple] = {}
    for s in schritte:
        was = (s.dienst, tuple(s.werte.items()))
        for e in haus.einzeln(s.ids):
            if gegen.setdefault(e, was) != was:
                raise SchaltFehler(f"{haus.alle[e]['name'].strip()} soll zwei verschiedene Dinge gleichzeitig tun.", endgueltig=False)

    betroffen = sorted(e for e in haus.einzeln(e for s in schritte for e in s.ids) if not _weg(haus.alle[e])) \
        or sorted(e for s in schritte for e in s.ids)
    plan = Plan(schritte, {e: g["name"].strip() for e, g in haus.alle.items()}, betroffen=betroffen, hinweis=hinweis, umgeschaltet=um,
                abgelehnt=abgelehnt, uebersprungen=uebersprungen)
    schalter_alle = any(a.alle and a.domain == "switch" for a in fertig)     # da hängt auch der Gefrierschrank dran
    tore = any(_tor(haus.alle[e]) for s in schritte if s.domain == "cover" and s.dienst != "stop_cover" for e in s.ids)
    strom_weg = any(_heikler_name(haus.alle[e]["name"], rueckfrage_namen) for s in schritte
                    if s.domain == "switch" and s.dienst == "turn_off" for e in haus.einzeln(s.ids))
    if (rueckfrage_ab and len(betroffen) >= rueckfrage_ab) or schalter_alle or tore or strom_weg \
            or any(s.domain in rueckfrage_arten for s in schritte):
        plan.frage = f"{plan.dazu} Soll ich wirklich {plan.text()}?".strip()
    return plan
