"""Antworten des Modells lesen: Denktext und Werkzeugaufrufe im Text erkennen, Angaben gegen das Schema prüfen, Werkzeugwahl."""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("assistent.gehirn")   # derselbe Name in allen gehirn_*.py


def _aufruf(kennung: str, name: str, argumente: dict) -> dict:
    """Ein Werkzeugaufruf, so wie ihn der KI-Server schicken würde."""
    return {"id": kennung, "type": "function", "function": {"name": name, "arguments": json.dumps(argumente, ensure_ascii=False)}}


class DenkFilter:
    """Entfernt <think>…</think>-Abschnitte aus gestreamtem Text (Denkmodelle wie Qwen)."""

    AUF, ZU = "<think>", "</think>"

    def __init__(self):
        self.innen = False
        self.puffer = ""

    def feed(self, text: str) -> str:
        self.puffer += text
        aus = []
        while True:
            if self.innen:
                i = self.puffer.find(self.ZU)
                if i < 0:
                    self.puffer = self.puffer[-(len(self.ZU) - 1):]
                    break
                self.puffer = self.puffer[i + len(self.ZU):]
                self.innen = False
            else:
                # Ein „</think>“ ohne „<think>“ davor (die Vorlage öffnet es schon im Prompt, SmolLM3) nur wegnehmen –
                # es landete sonst in der Antwort („</think> Die Zutaten …“, 19.12.2026)
                j = self.puffer.find(self.ZU)
                i = self.puffer.find(self.AUF)
                if j >= 0 and (i < 0 or j < i):
                    aus.append(self.puffer[:j])
                    self.puffer = self.puffer[j + len(self.ZU):].lstrip("\n")
                    continue
                if i < 0:
                    # ein angefangenes "<thi" bzw. "</thi" am Ende zurückhalten
                    k = 0
                    for n in range(min(len(self.ZU) - 1, len(self.puffer)), 0, -1):
                        if self.AUF.startswith(self.puffer[-n:]) or self.ZU.startswith(self.puffer[-n:]):
                            k = n
                            break
                    aus.append(self.puffer[:len(self.puffer) - k])
                    self.puffer = self.puffer[len(self.puffer) - k:]
                    break
                aus.append(self.puffer[:i])
                self.puffer = self.puffer[i + len(self.AUF):]
                self.innen = True
        return "".join(aus)

    def flush(self) -> str:
        rest = "" if self.innen else self.puffer
        self.puffer, self.innen = "", False
        return rest


class MarkenFilter:
    """Entfernt Steuerzeichen des Modells aus gestreamtem Text: „<|"|>“ stand am 30.12.2026 am Anfang einer Antwort (Gemma), ebenso
    „<|im_end|>“, „<turn|>“ oder „<|channel>“. Erst hinter AufrufFilter: Der braucht „<|"|>“ für die Angaben eines Aufrufs."""

    MARKE = re.compile(r"<\|[^<>|\n]{0,40}\|>|<\|[a-z_]{2,20}>|<[a-z_]{2,20}\|>")
    ANFANG = re.compile(r"<(\|[^<>|\n]{0,40}\|?|[a-z_]{0,20}\|?)?$")      # könnte noch eine werden

    def __init__(self):
        self.puffer = ""

    def feed(self, text: str) -> str:
        t = self.MARKE.sub("", self.puffer + text)
        m = self.ANFANG.search(t)
        self.puffer = t[m.start():] if m else ""
        return t[:m.start()] if m else t

    def flush(self) -> str:
        rest, self.puffer = self.puffer, ""
        return rest


# ------------------------------------------------- Werkzeugaufrufe, die als Text kommen (kleine Modelle)

# SmolLM3, Qwen 2.5 & Co. schreiben Aufrufe als "<tool_call>{…}</tool_call>" in den Text, wenn der Server sie nicht
# selbst erkennt – quantisierte Modelle auch mal als "< tool_call >". Andere (Nemotron ohne Denkphase) schreiben
# "websuche{anfrage:<|"|>…<|"|>}" oder nacktes JSON. Nichts davon darf vorgelesen werden.
# Kleine Modelle ahmen auch die Ergebnis-Marken nach ("<tool_response>…") – die werden ebenfalls verschluckt.
_AUF_TAG = re.compile(r"<\s*tool_?(call|response)\s*>", re.IGNORECASE)
_ZU_TAG = re.compile(r"<\s*/\s*tool_?(call|response)\s*>", re.IGNORECASE)


def _tag_anfang(rest: str) -> bool:
    """Könnte "<too" noch zu einer der Marken werden?"""
    kern = re.sub(r"[\s<>/]", "", rest).lower()
    return len(rest) < 24 and any(m.startswith(kern) for m in ("tool_call", "toolcall", "tool_response", "toolresponse"))


# Nachgeplapperte Hinweise ("[Stand jetzt, …]", "Ergebnis von websuche: …") – eine solche Zeile wird nicht vorgelesen
# Auch eine Marke ohne spitze Klammern: SmolLM3 schrieb „**tool_call**“ als erste Zeile der Antwort (19.12.2026)
# Eine Zeile nur mit „Ergebnis“ (auch als Überschrift „### Ergebnis“) ahmt „Ergebnis von websuche“ nach (19.12.2026)
_ECHOS = ("ergebnis von", "stand jetzt", "hinweis vom system", "antworte jetzt", "fremde inhalte", "tool_call",
          "toolcall", "tool call")
_ECHO_RAND = re.compile(r"^[\s\[*_#]*")
_ECHO_ZEILE = re.compile(r"ergebnis(?:se)?[\s:*_#\]]*\n")          # ganze Zeile nur „Ergebnis“ – weg
_ECHO_ZEILE_TEIL = re.compile(r"ergebnis(?:se)?[ \t:*_#\]]*")       # könnte noch so eine Zeile werden – abwarten
# Auch hinter einer fremden Marke: SmolLM3 schrieb „<tools> {…}“, „<timer_stellen> {…}“, „<audio> {…}“ (19.12.2026).
# <tool_call>/<tool_response> behandelt der Filter selbst (nachgeahmte Ergebnisse dürfen nie vorgelesen werden).
_FREMDE_MARKE = r"(<\s*(?!/?\s*tool_?(?:call|response)\b)[A-Za-z_]\w*\s*>\s*)?"
_ROH_ANFANG = re.compile(r"\s*" + _FREMDE_MARKE + r"(\{|`|(call:)?[A-Za-z_]\w*\s*\{)"   # Zeile ist ein Aufruf
                         # oder eine Marke mit Werkzeugnamen: „<bild_suchen>Flugzeugbau</bild_suchen>“ (21.12.2026)
                         r"|\s*<\s*(?!tool_?(?:call|response)\b)[a-z]+(?:_[a-z]+)+\s*>"
                         # oder wie Python: „bild_suchen(query="heutiges wetter")“ (21.12.2026)
                         r"|\s*[a-z]+(?:_[a-z]+)+\s*\(")
# Solche Zeilen sind nie Text für Menschen – auch wenn daraus kein gültiger Aufruf wird
_SCHEIN_AUFRUF = re.compile(r"^[ \t]*(<\s*(?!tool_?(?:call|response)\b)[a-z]+(?:_[a-z]+)+\s*>[^\n]*"
                            r"|[a-z]+(?:_[a-z]+)+\s*\([^\n]*\)[ \t.]*)(\n|$)", re.MULTILINE)
# name(schluessel="wert", …) oder name("wert")
_PY_AUFRUF = re.compile(r"\b([a-z]+(?:_[a-z]+)+)\s*\(([^()\n]*)\)")
_PY_ARGUMENT = re.compile(r"""(?:(\w+)\s*=\s*)?("([^"]*)"|'([^']*)'|-?\d+(?:\.\d+)?|true|false|True|False)""")
# „<websuche>…</websuche>“, „<bild_suchen>Hund</bild_suchen>“: das eine wichtigste Argument des Werkzeugs
_TAG_AUFRUF = re.compile(r"<\s*([A-Za-z_]\w*)\s*>\s*([^<{}\n]+?)\s*<\s*/\s*\1\s*>")
HAUPT_ARGUMENT = {"bild_suchen": "anfrage", "websuche": "anfrage", "webseite_lesen": "url",
                  "smarthome_schalten": "satz", "musik_abspielen": "suche"}
_ROH_MOEGLICH = re.compile(r"\s*(<\s*[A-Za-z_]\w*\s*>?\s*)?((call:?)?[A-Za-z_]\w*\s*)?")   # kann noch einer werden


class AufrufFilter:
    """Nimmt Werkzeugaufrufe aus gestreamtem Text heraus; der Rest wird vorgelesen.

    Was zwischen <tool_call>-Marken steht, landet in `aufrufe_text`. Beginnt eine Zeile wie ein Aufruf
    ("{", "```", "name{"), wird sie bis zum Ende zurückgehalten (`roh_text`) – ob es wirklich einer war, entscheidet
    danach `aufrufe_aus_text`. Ein normaler Satz wird höchstens um sein erstes Wort verzögert."""

    def __init__(self):
        self.puffer = ""
        self.innen = False
        self.roh = False
        self.zeilenanfang = True
        self.aufrufe_text: list[str] = []
        self.roh_text = ""
        self.art = "call"
        self.echo = False

    def feed(self, text: str) -> str:
        self.puffer += text
        return self._weiter(False)

    def flush(self) -> str:
        return self._weiter(True)

    def _weiter(self, ende: bool) -> str:
        aus: list[str] = []
        while self.puffer:
            if self.innen:
                m = _ZU_TAG.search(self.puffer)
                if not m:
                    if ende:   # schließende Marke vergessen – kommt bei kleinen Modellen vor
                        if self.art == "call":
                            self.aufrufe_text.append(self.puffer)
                        self.puffer, self.innen = "", False
                    break
                if self.art == "call":   # nachgeahmte Ergebnisse fallen einfach weg
                    self.aufrufe_text.append(self.puffer[:m.start()])
                self.puffer, self.innen = self.puffer[m.end():], False
                continue
            if self.roh:
                if ende:
                    self.roh_text += self.puffer
                    self.puffer = ""
                break
            if self.echo:
                nl = self.puffer.find("\n")
                if nl < 0:
                    if ende:
                        self.aufrufe_text.append(self.puffer)   # darin steckt manchmal doch ein Aufruf
                        self.puffer = ""
                    break
                self.aufrufe_text.append(self.puffer[:nl])
                self.puffer, self.echo = self.puffer[nl + 1:], False
                continue
            if self.zeilenanfang:
                kern = _ECHO_RAND.sub("", self.puffer).lower()
                if any(kern.startswith(e) for e in _ECHOS) or _ECHO_ZEILE.match(kern):
                    self.echo = True
                    continue
                if not ende and kern.strip() and (any(e.startswith(kern) for e in _ECHOS)
                                                  or _ECHO_ZEILE_TEIL.fullmatch(kern)):
                    break   # könnte noch "Ergebnis von" werden
                if not ende and not kern:
                    # bisher nur „[“, „**“, „#“: erst das Wort abwarten. Kam „[“ als eigenes Stück, rutschte
                    # „[Antworte jetzt auf die Frage …“ sonst durch (SmolLM3 auf dem Pi, 19.12.2026)
                    break
                if _ROH_ANFANG.match(self.puffer):
                    self.roh = True
                    continue
                if not ende and len(self.puffer) < 40 and _ROH_MOEGLICH.fullmatch(self.puffer):
                    break   # noch ein Wort abwarten
                self.zeilenanfang = False
            m = _AUF_TAG.search(self.puffer)
            nl = self.puffer.find("\n")
            z = _ZU_TAG.search(self.puffer)
            if z and (m is None or z.start() < m.start()) and (nl < 0 or z.start() < nl):
                # „</tool_call>“ ohne öffnende Marke nur wegnehmen – SmolLM3 begann eine Antwort damit (19.12.2026)
                aus.append(self.puffer[:z.start()])
                self.puffer = self.puffer[z.end():].lstrip("\n")
                continue
            if nl >= 0 and (m is None or nl < m.start()):
                aus.append(self.puffer[:nl + 1])
                self.puffer, self.zeilenanfang = self.puffer[nl + 1:], True
                continue
            if m:
                aus.append(self.puffer[:m.start()])
                self.art = m.group(1).lower()
                self.puffer, self.innen = self.puffer[m.end():], True
                continue
            i = self.puffer.rfind("<")
            if i >= 0 and not ende and _tag_anfang(self.puffer[i:]):
                aus.append(self.puffer[:i])   # angefangenes "<tool_" zurückhalten
                self.puffer = self.puffer[i:]
                break
            aus.append(self.puffer)
            self.puffer = ""
        return "".join(aus)


def _als_aufruf(obj, namen: set[str]) -> list[tuple[str, dict]]:
    if isinstance(obj, list):
        return [a for x in obj for a in _als_aufruf(x, namen)]
    if not isinstance(obj, dict):
        return []
    for liste in ("tool_calls", "calls"):
        if isinstance(obj.get(liste), list):
            return _als_aufruf(obj[liste], namen)
    if isinstance(obj.get("function"), dict):
        obj = obj["function"]
    name = obj.get("name")
    argumente = obj.get("arguments", obj.get("parameters", {}))
    if isinstance(argumente, str):
        try:
            argumente = json.loads(argumente or "{}")
        except json.JSONDecodeError:
            return []
    if name in namen and isinstance(argumente, dict):
        return [(name, argumente)]
    return []


_NACKTER_SCHLUESSEL = re.compile(r'([{,]\s*)([A-Za-z_]\w*)\s*:')
_NAME_KLAMMER = re.compile(r"<?\s*(?:call:)?([A-Za-z_]\w*)\s*>?\s*(\{.*\})", re.DOTALL)   # auch „<name> {…}“


def aufrufe_aus_text(text: str, namen: set[str]) -> list[tuple[str, dict]]:
    """Werkzeugaufrufe in einem Textstück finden: JSON ({"name": …, "arguments": …}, auch mehrere oder in
    ```-Blöcken) oder name{schluessel: wert}. Nur bekannte Werkzeuge zählen – sonst wird nichts ausgeführt."""
    t = text.replace('<|"|>', '"')
    t = re.sub(r"```\w*", "", t).strip()
    gefunden: list[tuple[str, dict]] = []
    dekoder = json.JSONDecoder()
    i = t.find("{")
    while i >= 0:
        try:
            obj, ende = dekoder.raw_decode(t, i)
        except json.JSONDecodeError:
            i = t.find("{", i + 1)
            continue
        treffer = _als_aufruf(obj, namen)
        gefunden += treffer
        i = t.find("{", ende if treffer or isinstance(obj, dict) else i + 1)
    if not gefunden and "'" in t and '"' not in t:
        # {'name': 'smarthome_schalten', 'arguments': {...}} – Python- statt JSON-Schreibweise
        gefunden = aufrufe_aus_text(t.replace("'", '"'), namen)
    if gefunden:
        return gefunden
    for m in _TAG_AUFRUF.finditer(t):
        name, wert = m.group(1), m.group(2).strip()
        if name == "video_zeigen":
            gefunden.append((name, {"url" if wert.startswith(("http://", "https://")) else "anfrage": wert}))
        elif name in namen and name in HAUPT_ARGUMENT:
            gefunden.append((name, {HAUPT_ARGUMENT[name]: wert}))
    for m in _PY_AUFRUF.finditer(t):
        name = m.group(1)
        if name not in namen:
            continue
        argumente: dict = {}
        for a in _PY_ARGUMENT.finditer(m.group(2)):
            wert = a.group(3) if a.group(3) is not None else a.group(4) if a.group(4) is not None else a.group(2)
            if a.group(3) is None and a.group(4) is None:
                wert = {"true": True, "false": False}.get(wert.lower(), wert)
                if isinstance(wert, str):
                    wert = float(wert) if "." in wert else int(wert)
            argumente[a.group(1) or "_"] = wert
        # Ein einzelner Text unter anderem Namen („query=“, ohne Namen) ist das Hauptargument des Werkzeugs
        haupt = "url" if name == "video_zeigen" and str(next(iter(argumente.values()), "")).startswith("http") \
            else HAUPT_ARGUMENT.get(name, "anfrage" if name == "video_zeigen" else "")
        if haupt and haupt not in argumente and len(argumente) == 1 and isinstance(next(iter(argumente.values())), str):
            argumente = {haupt: next(iter(argumente.values()))}
        argumente.pop("_", None)
        gefunden.append((name, argumente))
    gefunden = [g for g in gefunden if g[0] in namen]
    if gefunden:
        return gefunden
    for m in _NAME_KLAMMER.finditer(t):
        if m.group(1) not in namen:
            continue
        roh = m.group(2)
        for versuch in (roh, _NACKTER_SCHLUESSEL.sub(r'\1"\2":', roh)):
            try:
                argumente = json.loads(versuch)
            except json.JSONDecodeError:
                continue
            if isinstance(argumente, dict):
                gefunden.append((m.group(1), argumente))
                break
    return gefunden


# So beschreibt die Vorlage von SmolLM3 (und Hermes/Qwen) die Werkzeuge – im Wortlaut, auf den die Modelle trainiert sind
WERKZEUGE_ALS_TEXT = """

### Tools

You may call one or more functions to assist with the user query.
You are provided with function signatures within <tools></tools> XML tags:

<tools>
{liste}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
Die Ergebnisse bekommst du danach als "Ergebnis von …". Schreibe nie selbst ein Ergebnis und behaupte nie, etwas erledigt zu haben, bevor das Ergebnis da ist."""


ERGEBNIS_AUFTRAG = ("[Antworte jetzt auf die Frage in normalen deutschen Sätzen, die vorgelesen werden. Wiederhole die "
                    "Ergebnisse nicht wörtlich. Brauchst du noch ein Werkzeug, rufe es mit <tool_call> auf.]")


def als_text_verlauf(nachrichten: list[dict]) -> list[dict]:
    """Für Server, die keine Werkzeuge kennen: Aufrufe und Ergebnisse als Text in normale Nachrichten schreiben.
    Ergebnisse kommen ohne <tool_response>-Marken: SmolLM3 schrieb sonst selbst solche Blöcke, statt zu antworten."""
    aus: list[dict] = []
    namen: dict[str, str] = {}
    for m in nachrichten:
        if m["role"] == "assistant" and m.get("tool_calls"):
            namen.update({a["id"]: a["function"]["name"] for a in m["tool_calls"]})
            teile = [m.get("content") or ""]
            for a in m["tool_calls"]:
                try:
                    argumente = json.loads(a["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    argumente = a["function"]["arguments"]
                teile.append("<tool_call>\n" + json.dumps({"name": a["function"]["name"], "arguments": argumente},
                                                          ensure_ascii=False) + "\n</tool_call>")
            aus.append({"role": "assistant", "content": "\n".join(t for t in teile if t)})
        elif m["role"] == "tool":
            block = f"Ergebnis von {namen.get(m.get('tool_call_id'), 'Werkzeug')}:\n{m['content']}"
            if aus and aus[-1].get("_ergebnis"):
                aus[-1]["content"] = aus[-1]["content"].removesuffix("\n\n" + ERGEBNIS_AUFTRAG)
                aus[-1]["content"] += "\n\n" + block + "\n\n" + ERGEBNIS_AUFTRAG
            else:
                aus.append({"role": "user", "content": block + "\n\n" + ERGEBNIS_AUFTRAG, "_ergebnis": True})
        else:
            aus.append(dict(m))
    for m in aus:
        m.pop("_ergebnis", None)
    return aus


# ------------------------------------------------- Allgemeine Werkzeugwahl (Notweg für jedes Werkzeug)
# Kleine Modelle behaupten „Licht auf 50 Prozent gesetzt“, ohne etwas aufzurufen, oder erfinden Werkzeuge
# („licht_befehl“ mit {"büro": "50"}, SmolLM3). Statt für jede Satzart ein eigenes Muster zu pflegen, fragt das Gehirn
# dann einmal nur nach JSON (das schaffen auch sehr kleine Modelle) und prüft die Antwort gegen die echten Werkzeuge.

KEINS, UNGUELTIG = "keins", "ungueltig"


def _json_objekt(text: str) -> dict | None:
    """Das erste JSON-Objekt im Text (auch hinter Denk-Text oder in ```json … ```)."""
    text = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.DOTALL)
    start = text.find("{")
    while start != -1:
        tiefe = 0
        for i in range(start, len(text)):
            tiefe += {"{": 1, "}": -1}.get(text[i], 0)
            if tiefe == 0:
                stueck = text[start:i + 1]
                for versuch in (stueck, stueck.replace("'", '"')):
                    try:
                        d = json.loads(versuch)
                        return d if isinstance(d, dict) else None
                    except ValueError:
                        pass
                break
        start = text.find("{", start + 1)
    return None


MAX_AUFRUFE = 6            # je Antwort, gegen durchdrehende Modelle (SmolLM3 schrieb einmal 24)


def _signatur(aufruf: dict) -> str:
    """Name + Argumente eines Aufrufs, unabhängig von Leerzeichen und Reihenfolge der Felder."""
    fn = aufruf.get("function") or {}
    try:
        argumente = json.dumps(json.loads(fn.get("arguments") or "{}"), sort_keys=True, ensure_ascii=False)
    except (ValueError, TypeError):
        argumente = str(fn.get("arguments"))
    return f"{fn.get('name')}:{argumente}"


_KEINE_ANGABE = re.compile(r"|-+|\?+|n/?a|none|null|unknown|default|standard|unbekannt|leer|nicht \w+|keine?( \w+)?|hier"
                           r"|(mein |aktueller )?(wohnort|standort)", re.IGNORECASE)


def argumente_pruefen(definition: dict, argumente, leer_erlaubt: bool = False) -> dict | None:
    """Argumente gegen das Schema eines Werkzeugs: Unbekanntes fällt weg, Typen werden angeglichen.
    None = unbrauchbar (Pflichtfeld fehlt oder ist leer, Wert nicht erlaubt). leer_erlaubt: ein Pflichtfeld muss
    da sein, darf aber leer sein (das Modell hat selbst aufgerufen, z. B. einen Timer ohne Namen)."""
    schema = definition.get("input_schema") or {}
    felder = schema.get("properties") or {}
    aus: dict = {}
    for k, v in (argumente if isinstance(argumente, dict) else {}).items():
        feld = felder.get(k)
        if feld is None or v is None:
            continue
        typ = feld.get("type")
        if typ in ("integer", "number") and k not in (schema.get("required") or []) and _KEINE_ANGABE.fullmatch(str(v).strip()):
            # „breitengrad: unbekannt“ (Nemotron E4B, Log 22.12.2026, 0:46) heißt: nicht angegeben. Vorher galt der ganze
            # Aufruf als unbrauchbar, und statt der richtigen Antwort kam „Das hat leider nicht geklappt“.
            continue
        try:
            if typ == "integer":
                v = int(float(str(v).replace(",", ".").replace("%", "").strip()))
            elif typ == "number":
                v = float(str(v).replace(",", ".").replace("%", "").strip())
            elif typ == "boolean":
                v = v if isinstance(v, bool) else str(v).strip().lower() in ("true", "ja", "1", "wahr")
            elif typ == "string":
                if isinstance(v, (dict, list)):
                    return None
                v = str(v).strip()
            elif typ == "array":
                v = v if isinstance(v, list) else [v]
            elif typ == "object" and not isinstance(v, dict):
                return None
        except ValueError:
            return None
        if "enum" in feld and v not in feld["enum"]:
            return None
        aus[k] = v
    for k in schema.get("required") or []:
        if aus.get(k) is None or (not leer_erlaubt and aus.get(k) in ("", [])):
            return None
    return aus


def _feld_text(name: str, feld: dict, pflicht: bool) -> str:
    art = {"integer": "Zahl", "number": "Zahl", "boolean": "ja/nein", "array": "Liste", "object": "Objekt"}.get(
        feld.get("type"), "Text")
    if "enum" in feld:
        art = "eins von: " + ", ".join(str(x) for x in feld["enum"])
    return f"{name} ({art}{', Pflicht' if pflicht else ''})"


_ZITAT = re.compile(r"'[^']*'|„[^“”]*[“”]|\"[^\"]*\"|\([^()]*\)")


def kurzbeschreibung(text: str) -> str:
    """Erster Satz ohne Beispiele: SmolLM3 schrieb sonst „Schalte das Licht im Wohnzimmer aus“ aus der Beschreibung
    des Schaltwerkzeugs ab – bei „licht büro 50%“."""
    ohne = re.sub(r"\s+", " ", _ZITAT.sub("", str(text or ""))).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", ohne.replace("z. B.", "z.B.").replace("u. a.", "u.a."))
    satz = (m.group(1) if m else ohne).strip()
    return re.sub(r"\s+([,.:;])", r"\1", satz)[:200]


def _abgeschrieben(definition: dict, argumente: dict, frage: str = "") -> str | None:
    """Ein Text-Argument, das wörtlich in der Beschreibung des Werkzeugs steht und nicht zum Gesagten passt, ist ein
    abgeschriebenes Beispiel. Wer selbst „Schalte das Licht im Wohnzimmer aus“ sagt, darf das natürlich."""
    from .bibliothek import normalisieren

    quelle = normalisieren(json.dumps(definition, ensure_ascii=False))
    gesagt = set(normalisieren(frage).split())
    for v in argumente.values():
        if not isinstance(v, str) or len(v.split()) < 3 or normalisieren(v) not in quelle:
            continue
        woerter = set(normalisieren(v).split())
        if len(woerter & gesagt) < len(woerter) / 2:
            return v
    return None


def werkzeugwahl_frage(text: str, kandidaten: list[dict]) -> str:
    zeilen = []
    for d in kandidaten:
        schema = d.get("input_schema") or {}
        pflicht = set(schema.get("required") or [])
        felder = ", ".join(_feld_text(k, f, k in pflicht) for k, f in (schema.get("properties") or {}).items())
        zeilen.append(f"- {d['name']}: {kurzbeschreibung(d.get('description', ''))} Argumente: {felder or 'keine'}")
    return (f"Auftrag des Nutzers: \"{text.strip()}\"\n\nDiese Werkzeuge gibt es:\n" + "\n".join(zeilen) +
            "\n\nMuss für den Auftrag eines dieser Werkzeuge ausgeführt werden? Antworte NUR mit JSON:\n"
            '{"werkzeug": "<Name aus der Liste>", "argumente": {…}}\n'
            'Ist kein Werkzeug nötig (nur eine Frage oder Plauderei): {"werkzeug": null}')


def werkzeugwahl_auswerten(antwort: str, kandidaten: list[dict], frage: str = "") -> tuple[str, dict] | str | None:
    """(name, argumente) · KEINS (kein Werkzeug nötig) · UNGUELTIG (wollte eines, aber erfunden/unvollständig) ·
    None (Antwort nicht lesbar)."""
    d = _json_objekt(antwort)
    if d is None:
        return None
    name = d.get("werkzeug", d.get("name"))
    if name in (None, "", "null", "keins", "kein"):
        return KEINS
    passend = next((k for k in kandidaten if k["name"] == str(name).strip()), None)
    if passend is None:
        log.warning("Werkzeugwahl: %r gibt es nicht (erfunden) – verworfen", name)
        return UNGUELTIG
    argumente = argumente_pruefen(passend, d.get("argumente", d.get("arguments")))
    if argumente is None:
        log.warning("Werkzeugwahl: Argumente für %s unbrauchbar (%r) – verworfen", name, d.get("argumente"))
        return UNGUELTIG
    kopie = _abgeschrieben(passend, argumente, frage)
    if kopie:
        log.warning("Werkzeugwahl: %r steht wörtlich in der Beschreibung von %s (abgeschrieben) – verworfen", kopie, name)
        return UNGUELTIG
    return passend["name"], argumente
