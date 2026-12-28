"""Angaben in Werkzeugaufrufen ergänzen und berichtigen: Links, Videos, Platzhalter, Ort beim Wetter, Uhrzeit beim Timer."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import urlsplit

from .gehirn_saetze import _RUECKBEZUG, VIDEO_WUNSCH, video_suchbegriff
from .hilfen import json_dict

log = logging.getLogger("assistent.gehirn")   # derselbe Name in allen gehirn_*.py

_WORT_VIDEO = re.compile(r"[a-zäöüß0-9]{3,}", re.IGNORECASE)      # ab drei Buchstaben: „ISS“


def videos_im_verlauf(nachrichten: list[dict]) -> list[tuple[str, str]]:
    """Video-Adressen aus Suchtreffern und gelesenen Seiten im Verlauf, die neuesten zuerst: [(url, titel)]."""
    from .videos import ist_video

    gefunden, gesehen = [], set()
    for m in reversed(nachrichten):
        inhalt = m.get("content")
        if m.get("role") not in ("tool", "user") or not isinstance(inhalt, (str, list)):
            continue
        teile = [inhalt] if isinstance(inhalt, str) else [b.get("content") for b in inhalt if isinstance(b, dict)]
        for teil in teile:
            d = json_dict(teil)
            if d is None:
                continue
            kandidaten = [(t.get("url"), t.get("titel")) for t in d.get("treffer") or [] if isinstance(t, dict)]
            kandidaten.append((d.get("url"), d.get("titel")))
            for url, titel in kandidaten:
                if isinstance(url, str) and url not in gesehen and ist_video(url):
                    gesehen.add(url)
                    gefunden.append((url, str(titel or "")))
    return gefunden


# Sagt nichts über das gesuchte Video. Die kurzen Füllwörter stehen auch in vielen Titeln („Katzen und Hunde“)
_KEIN_VIDEOTHEMA = {"video", "videos", "doku", "das", "dem", "den", "die", "der", "von", "vom", "zum", "und", "ein", "eine",
                    "mit", "für", "auf", "hier", "rein", "mir", "mal", "noch", "zeig", "bitte", "chat", "kannst", "www", "com"}


def video_aus_verlauf(frage: str, nachrichten: list[dict]) -> str:
    """„Poste das Video vom Airbus A350 hier rein“: die Video-Adresse aus dem Verlauf, deren Titel am besten zur Frage
    passt; sonst bei Rückbezug („das Video“, „hier rein“, „vorhin“) die neueste. Leer: nichts Passendes."""
    videos = videos_im_verlauf(nachrichten)
    if not videos:
        return ""
    woerter = {w.lower() for w in _WORT_VIDEO.findall(frage)} - _KEIN_VIDEOTHEMA
    punkte = [len(woerter & {w.lower() for w in _WORT_VIDEO.findall(titel + " " + url)}) for url, titel in videos]
    beste = max(range(len(videos)), key=lambda i: (punkte[i], -i))
    if punkte[beste] > 0:
        return videos[beste][0]
    return videos[0][0] if _RUECKBEZUG.search(frage) else ""


def video_adresse_pruefen(argumente: dict, text: str, verlauf: list[dict]) -> dict:
    """Video-Adressen vom Modell gelten nur, wenn sie aus der Unterhaltung stammen (Suchtreffer, gelesene Seite, vom
    Nutzer) und zum Wunsch passen – sonst wird gesucht. Qwen3.5-4B erfand zu „wie man Brot backt“ eine Adresse, unter
    der „lofi hip hop radio“ läuft, und nahm für The Offspring das Apfelkuchen-Video der Rezeptsuche (22.12.2026)."""
    from .videos import deckung, gehoert_zum_anderen_wunsch, suche_aus_adresse, video_aus_adresse

    url, anfrage = str(argumente.get("url") or "").strip(), str(argumente.get("anfrage") or "").strip()
    wunsch = VIDEO_WUNSCH.search(text)
    if wunsch and gehoert_zum_anderen_wunsch(text, wunsch.end(), anfrage or suche_aus_adresse(url)) \
            and (begriff := video_suchbegriff(text[wunsch.end():])):
        # Qwen3.5-2B: „Rezept für Apfelkuchen … und danach ein Video von The Offspring“ → suchte Apfelkuchen-Videos
        log.info("Video: %r gehört zum anderen Teil der Frage – suche nach %r", anfrage or url, begriff)
        return dict({k: v for k, v in argumente.items() if k not in ("url", "titel")}, anfrage=begriff)
    if not url.startswith("http") or suche_aus_adresse(url) or url in text:
        return argumente
    karte = video_aus_adresse(url)
    gleich = lambda u: u == url or (karte and (video_aus_adresse(u) or {}).get("url") == karte["url"])   # noqa: E731
    titel = next((t for u, t in videos_im_verlauf(verlauf) if gleich(u)), None)
    bekannt = titel is not None or any(m.get("role") in ("tool", "user") and url in str(m.get("content")) for m in verlauf)
    fremd = bool(wunsch and titel and gehoert_zum_anderen_wunsch(text, wunsch.end(), titel))
    if bekannt and not fremd and not (anfrage and titel and deckung(anfrage, titel) == 0):
        return argumente
    begriff = anfrage or video_suchbegriff(text[wunsch.end():] if fremd else text)
    if not begriff:                 # „Zeig mir das Video“: gemeint ist eins aus der Unterhaltung
        aus_verlauf = video_aus_verlauf(text, verlauf)
        return dict(argumente, url=aus_verlauf) if aus_verlauf else argumente
    log.info("Video: Adresse %s %s – suche nach %r", url, "passt nicht zum Wunsch" if bekannt else "ist erfunden", begriff)
    return dict({k: v for k, v in argumente.items() if k not in ("url", "titel")}, anfrage=begriff)


_NUR_MENGE = re.compile(r"[\d.,/½¼¾\s-]*\s*(g|kg|mg|ml|l|el|tl|stück|stk|prise\w*|päckchen|pck|pkg|tasse\w*|ecke|"
                       r"becher|bund|dose\w*|messerspitze|msp|liter|gramm)?\.?", re.IGNORECASE)


_MENGE_VORNE = re.compile(r"^[\d.,/½¼¾-]+\s*(g|kg|mg|ml|l|el|tl|stück|stk|prise|päckchen|pck|pkg|tassen?|becher|"
                          r"bund|dosen?|liter|gramm)?\.?\s+(?=\D)", re.IGNORECASE)
# „setz den Link/die URL/die Adresse auch auf die Einkaufsliste“
_LINK_GEWUENSCHT = re.compile(r"\b(links?|urls?|(internet|web)?adressen?)\b", re.IGNORECASE)
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"'\]]+")


def ist_link(text: str) -> bool:
    return bool(_URL.match(str(text).strip()))


def letzter_link(nachrichten: list[dict], treffer: bool = False) -> str | None:
    """Der zuletzt genannte Link im Gespräch (neueste Nachricht zuerst): aus Text des Nutzers oder des Modells, aus
    Werkzeugergebnissen nur das Feld "url" (webseite_lesen) – die Treffer einer Websuche sind nur Kandidaten.
    treffer: gibt es keinen solchen, den ersten Treffer der letzten Websuche (das Modell hat keine Seite gelesen)."""
    link = _letzter_link(nachrichten)
    if link or not treffer:
        return link
    for m in reversed(nachrichten):
        daten = json_dict(m.get("content")) if m.get("role") == "tool" else None
        liste = daten.get("treffer") if daten else None
        if isinstance(liste, list):
            for t in liste:
                if isinstance(t, dict) and isinstance(t.get("url"), str) and ist_link(t["url"]):
                    return t["url"]
    return None


# Ein Eintrag, der einen Link nur benennt: „Link zum Rezept“, „[Link zum Rezept]“, „Rezeptlink“, „URL“
_LINK_PLATZHALTER = re.compile(r"(link|url)\b|\b(adresse|webseite|internetseite)\b", re.IGNORECASE)


def links_einsetzen(argumente: dict, verlauf: list[dict]) -> tuple[dict, str | None]:
    """einkaufsliste_hinzufuegen: Platzhalter statt Link (SmolLM3 setzte „Link zum Rezept“ auf die Liste) durch den
    zuletzt genannten echten Link ersetzen. Ist keiner bekannt, fällt der Platzhalter weg; bleibt dann nichts übrig,
    bekommt das Modell einen Fehler statt eines erfundenen Eintrags. Rückgabe: (Argumente, Fehler oder None)."""
    roh = argumente.get("artikel")
    liste = [roh] if isinstance(roh, str) else list(roh) if isinstance(roh, list) else []
    platzhalter = [a for a in liste if isinstance(a, str) and _LINK_PLATZHALTER.search(a) and not _URL.search(a)]
    if not platzhalter:
        return argumente, None
    rest = [a for a in liste if a not in platzhalter]
    link = letzter_link(verlauf, treffer=True)
    if link:
        log.info("Einkaufsliste: %s durch den Link %s ersetzt", platzhalter, link)
        if link not in rest:
            rest.append(link)
    else:
        log.warning("Einkaufsliste: %s ist kein Link, und im Gespräch steht keiner – weggelassen", platzhalter)
        if not rest:
            return argumente, json.dumps({"fehler": f"Nichts eingetragen: „{platzhalter[0]}“ ist kein echter Link, "
                                                    "und es ist keiner bekannt. Lies zuerst die Seite oder frag nach "
                                                    "der Adresse."}, ensure_ascii=False)
    return dict(argumente, artikel=rest), None


# „[verlinke die URL]“, „[Link zum Rezept]“, „[auszug vom Rezept]“ – kein Markdown-Link „[Titel](https://…)“
_KLAMMER = re.compile(r"\[([^\[\]\n]{2,60})\](?!\()")
_AUSZUG_PLATZHALTER = re.compile(r"auszug|zusammenfassung|beschreibung|zutaten|text", re.IGNORECASE)
_WORT = re.compile(r"\w{4,}")


def _treffer_aus(nachrichten: list[dict]) -> list[dict]:
    """Treffer der Websuchen (titel, url, auszug) und gelesene Seiten (url) dieser Runde, in der Reihenfolge."""
    liste = []
    for m in nachrichten:
        if m.get("role") != "tool":
            continue
        daten = json_dict(m.get("content"))
        if daten is None:
            continue
        for t in daten.get("treffer") or ([daten] if daten.get("url") else []):
            if isinstance(t, dict) and isinstance(t.get("url"), str) and ist_link(t["url"]):
                liste.append({"titel": str(t.get("titel") or ""), "url": t["url"], "auszug": str(t.get("auszug") or "")})
    return liste


def _server(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def seite_genannt(text: str, treffer: list[dict], mit_link: bool) -> bool:
    """Nennt die Antwort eine gefundene Seite? mit_link (App, Web-Chat): Nur eine Adresse zählt, die lässt sich antippen. Am Lautsprecher
    reicht der Name („BikeX“ für bike-x.de)."""
    if mit_link:
        return bool(_URL.search(text)) or any(t["url"] in text for t in treffer)
    glatt = lambda s: re.sub(r"[^a-z0-9äöüß]", "", s.lower())   # noqa: E731
    gesagt = glatt(re.sub(r"https?://\S+", "", text))          # Adressen liest der Lautsprecher nicht vor
    return any(len(n) > 2 and n in gesagt for t in treffer if (n := glatt(_server(t["url"]).rsplit(".", 1)[0].rsplit(".", 1)[-1])))


def seiten_satz(treffer: list[dict], mit_link: bool) -> str:
    """Die ersten 3 gefundenen Seiten, jede nur einmal: in der App als Liste mit Adresse, am Lautsprecher beim Namen."""
    je_server: dict[str, dict] = {}
    for t in treffer:
        je_server.setdefault(_server(t["url"]), t)
    erste = list(je_server.items())[:3]
    if mit_link:
        return "Passende Seiten:\n" + "\n".join(f"- {t.get('titel') or server}: {t['url']}" for server, t in erste)
    namen = [server for server, _ in erste]
    return "Gefunden habe ich zum Beispiel " + (", ".join(namen[:-1]) + " und " if namen[1:] else "") + namen[-1] + "."


def platzhalter_fuellen(text: str, nachrichten: list[dict]) -> str:
    """Kleine Modelle schreiben Platzhalter statt der Adresse aus den Suchtreffern („Ein Rezept findest du hier:
    [verlinke die URL]“, SmolLM3 19.12.2026). Link-Platzhalter bekommen die Adresse des Treffers, dessen Titel am
    besten zum Satz davor passt (sonst den nächsten noch nicht genannten), Auszug-Platzhalter dessen Auszug. Ohne
    passenden Treffer fällt der Platzhalter weg."""
    if "[" not in text:
        return text
    treffer = _treffer_aus(nachrichten)
    benutzt: set[str] = {t["url"] for t in treffer if t["url"] in text}

    def passender(satz: str) -> dict | None:
        woerter = {w.lower() for w in _WORT.findall(satz)}
        wertung = [(len(woerter & {w.lower() for w in _WORT.findall(t["titel"] + " " + t["auszug"][:200])}),
                    t["url"] not in benutzt, -i, t) for i, t in enumerate(treffer)]
        return max(wertung, key=lambda x: x[:3])[3] if wertung else None

    def ersetzen(m: re.Match) -> str:
        inhalt = m.group(1)
        link = bool(_LINK_PLATZHALTER.search(inhalt) or re.search(r"verlink", inhalt, re.IGNORECASE))
        auszug = not link and bool(_AUSZUG_PLATZHALTER.search(inhalt))
        if (not link and not auszug) or _URL.search(inhalt):
            return m.group(0)                      # etwas anderes in Klammern – so lassen
        satz = re.split(r"(?<=[.!?])\s", text[:m.start()])[-1]
        t = passender(satz)
        if t is None:
            return ""
        if link:
            benutzt.add(t["url"])
            return t["url"]
        a = t["auszug"].strip()
        return a.rstrip(".!?…") if text[m.end():m.end() + 1] in (".", "!", "?") else a   # kein „Zucker..“

    neu = _KLAMMER.sub(ersetzen, text)
    if neu != text:
        neu = re.sub(r"\s*:\s*(?=[.!?]|$)", "", neu)     # „findest du hier: .“ nach weggefallenem Platzhalter
        neu = re.sub(r"[ \t]{2,}", " ", neu)
        log.info("Platzhalter in der Antwort ersetzt: %r", neu[:300])
    return neu


def _letzter_link(nachrichten: list[dict]) -> str | None:
    for m in reversed(nachrichten):
        inhalt = str(m.get("content") or "")
        if m.get("role") == "tool":
            daten = json_dict(inhalt)
            if daten and isinstance(daten.get("url"), str) and ist_link(daten["url"]):
                return daten["url"]
            continue
        treffer = _URL.findall(inhalt)
        if treffer:
            return treffer[-1].rstrip(".,;:!?)")
    return None


def artikel_aus_text(text: str) -> list:
    """Eine JSON-Liste im Text finden (auch mit einfachen Anführungszeichen); sonst Spiegelstriche/Nummern."""
    for kandidat in re.findall(r"\[[^\[\]]*\]", text):
        for versuch in (kandidat, kandidat.replace("'", '"')):
            try:
                liste = json.loads(versuch)
            except json.JSONDecodeError:
                continue
            if isinstance(liste, list) and liste and all(isinstance(x, str) for x in liste):
                return liste
    zeilen = re.findall(r"^\s*(?:[-*•]|\d+[.)])\s+(.+?)\s*$", text, re.MULTILINE)
    return [re.sub(r"\*\*|`", "", z).strip() for z in zeilen]


# Nach „in/für/auf …“ oder „Wetter …“ keine Orte: „Wetter für morgen“, „in der Nacht“, „grillen im Garten“
_KEIN_ORT = re.compile(
    r"(heute|morgen|übermorgen|gestern|jetzt|gerade|aktuell|bald|später|hier|uns|mir|mich|dich|draußen|drinnen|zu ?hause|hause|haus"
    r"|\w*(tag|tage|tagen|woche|wochen|wochenende|monat|monaten|nacht|abend|mittag|früh|stunden?|minuten)|mittwoch|zukunft|kürze"
    r"|garten|balkon|terrasse|büro|wohnzimmer|küche|keller|wald|see|park|freien|moment|schnitt|grad|prozent|celsius"
    r"|ein|eine|einen|einem|einer|zwei|drei|vier|fünf|sechs|sieben|paar|nächste\w*|kommende\w*|diese\w*|mein\w*|unser\w*"
    r"|wird|wie|was|ist|so|denn|es|und|in|im|für|fuer|auf|bei|am|an|um|nach|der|die|das|den|dem|sein|werden|aus|vor\w*"
    r"|januar|februar|märz|april|mai|juni|juli|august|\w+ember|oktober|ostern|weihnachten|silvester)", re.IGNORECASE)
_ORT_STELLE = re.compile(r"\b(?:in|im|für|fuer|auf|bei|nach|an|am|wetter|vorhersage)\s+(?=(?:(?:der|die|das|den|dem)\s+)?([a-zäöüß][\w-]+))"
                         r"|^\W*und\s+([a-zäöüß][\w-]+)\s*\??$", re.IGNORECASE)


def ort_genannt(text: str) -> bool:
    """Nennt die Frage einen Ort („Wetter in Berlin“, „regnet es auf Sylt“, „und Hamburg?“)? Im Zweifel ja."""
    return any(not _KEIN_ORT.fullmatch(a or b) for a, b in _ORT_STELLE.findall(text or ""))


def wetter_ort_pruefen(argumente: dict, text: str, verlauf: list[dict]) -> dict:
    """Koordinaten vom Modell gelten nur, wenn die Frage oder das bisherige Gespräch einen Ort nennt, sonst gilt der
    Wohnort. Ornith 9B schickte bei „wie wird das Wetter morgen“ selbst 50.25/8.97 mit (Log 21.12.2026, 20:23)."""
    if argumente.get("breitengrad") is None and argumente.get("laengengrad") is None:
        return argumente
    fragen = [text] + [m["content"].split("\n\n[")[0] for m in verlauf
                       if m.get("role") == "user" and isinstance(m.get("content"), str)]
    if any(ort_genannt(f) for f in fragen):
        return argumente
    log.info("Wetter: Koordinaten vom Modell verworfen (%s/%s) – kein Ort genannt, nehme den Wohnort",
             argumente.get("breitengrad"), argumente.get("laengengrad"))
    return {k: v for k, v in argumente.items() if k not in ("breitengrad", "laengengrad")}


_UHR_IM_SATZ = re.compile(r"\b(\d{1,2})[:.](\d{2})\b|\b(\d{1,2})\s*uhr(?:\s+(\d{2})\b)?|\bum\s+(\d{1,2})\b(?!\s*(?:%|prozent|grad))",
                          re.IGNORECASE)
_DAUER_IM_SATZ = re.compile(r"\b(sekunden?|minuten?|\w*stunden?)\b", re.IGNORECASE)
_NAECHSTER_TAG = re.compile(r"\bübermorgen\b|(?<!guten )(?<!heute )(?<!am )(?<!jeden )(?<!diesen )\bmorgen\b", re.IGNORECASE)


# „Viertelstunde“: Nemotron E4B stellte 15 statt 900 Sekunden (22.12.2026)
_STUNDENTEILE = ((re.compile(r"\bdrei ?viertel ?stunde\b", re.IGNORECASE), 2700),
                 (re.compile(r"(?<!drei )\bviertel ?stunde\b", re.IGNORECASE), 900),
                 (re.compile(r"\bhalben? stunde\b", re.IGNORECASE), 1800),
                 (re.compile(r"\b(anderthalb|eineinhalb) stunden\b", re.IGNORECASE), 5400))


def timer_zeit_pruefen(argumente: dict, text: str) -> dict:
    """timer_stellen mit dem Satz des Nutzers abgleichen: Bei einer Uhrzeit zählt die Uhrzeit, bei einer Dauer zählen die
    Sekunden (auch wenn das Modell beides schickt), und „morgen“ kommt aus dem Satz."""
    aus, text = dict(argumente), text or ""
    uhren = _UHR_IM_SATZ.findall(text)
    if len(uhren) > 1:              # „um 7 und um 8 Uhr“: das Modell stellt mehrere Timer, hier nichts vorgeben
        return aus
    dauer = bool(_DAUER_IM_SATZ.search(text))
    if uhren and not dauer:
        if not aus.get("uhrzeit"):  # selbst gerechnete Sekunden sind bei kleinen Modellen falsch
            h, m = int(uhren[0][0] or uhren[0][2] or uhren[0][4]), int(uhren[0][1] or uhren[0][3] or 0)
            if h < 12 and re.search(r"\babends?\b|nachmittag", text, re.IGNORECASE):
                h += 12
            aus["uhrzeit"] = f"{h:02d}:{m:02d}"
        aus.pop("sekunden", None)
    elif dauer and not uhren and aus.get("sekunden"):
        aus.pop("uhrzeit", None)
        aus.pop("tag", None)
        teile = [s for muster, s in _STUNDENTEILE for _ in muster.finditer(text)]
        if len(teile) == 1 and len(_DAUER_IM_SATZ.findall(text)) == 1 and not re.search(r"\bund\b.*stunde", text, re.IGNORECASE):
            aus["sekunden"] = teile[0]
    if aus.get("uhrzeit") and (t := _NAECHSTER_TAG.search(text)):
        aus["tag"] = t[0].lower()
    if aus != argumente:
        log.info("Timer: Zeit nach dem Satz angepasst: %s → %s", argumente, aus)
    return aus
