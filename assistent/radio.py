"""Radiostationen: die Senderliste (Name und Adresse) für Internetradio, gespeichert in daten/radio.json.

Geschrieben wird sie nur vom Webinterface (auch die Handy-App geht darüber), der Assistent liest sie und merkt an der
Änderungszeit, wenn es etwas Neues gibt – ohne Neustart. Abgespielt wird in musik.py. Nur Standardbibliothek, weil das
Webinterface dieses Modul mitbenutzt.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

HOECHSTENS = 50
MAX_NAME = 40
MAX_URL = 500
_ID = re.compile(r"^[0-9a-f]{8}$")


def namensschluessel(name: str) -> str:
    """Zum Vergleichen: „SWR 3“ und „swr3“ sind derselbe Sender."""
    return "".join(z for z in str(name).casefold() if z.isalnum())


# Gesprochen kommt „SWR drei“ oder „Eins Live“ an, eingetragen ist „SWR3“ oder „1LIVE“
_ZAHLWORT = {"null": "0", "eins": "1", "zwei": "2", "zwo": "2", "drei": "3", "vier": "4", "fünf": "5", "sechs": "6",
             "sieben": "7", "acht": "8", "neun": "9", "zehn": "10", "elf": "11", "zwölf": "12"}
_ZAHLWORTE = re.compile("|".join(_ZAHLWORT))
# Sagt man dazu oder lässt es weg: „Radio Bob“ = „Bob“, „den Sender Antenne Bayern“
_FUELL = {"radio", "radios", "sender", "radiosender", "radiostation", "station", "internetradio", "webradio", "fm", "der",
          "die", "das", "den", "dem", "vom", "von", "bitte", "mal", "im", "auf", "irgendein", "irgendeinen", "ein", "einen"}


def sprechschluessel(text: str, kurz: bool = False) -> str:
    """Wie namensschluessel, dazu Zahlwörter als Ziffern. kurz: ohne Füllwörter; „“, wenn sonst nichts dasteht."""
    worte = re.findall(r"\w+", str(text).casefold())
    if kurz:
        worte = [w for w in worte if w not in _FUELL]
    return _ZAHLWORTE.sub(lambda m: _ZAHLWORT[m.group()], namensschluessel("".join(worte)))


def genau_finden(wunsch: str, sender: list[dict]) -> dict | None:
    """Der Sender, der so heißt – ohne Raten, damit Künstler und Alben Vorrang behalten."""
    voll, kurz = sprechschluessel(wunsch), sprechschluessel(wunsch, True)
    return next((s for s in sender if voll and sprechschluessel(s["name"]) == voll), None) \
        or next((s for s in sender if kurz and sprechschluessel(s["name"], True) == kurz), None)


def finden(wunsch: str, sender: list[dict]) -> list[dict]:
    """Welcher Sender ist gemeint? Mehrere, wenn es nicht eindeutig ist („SWR“ bei SWR1 und SWR3)."""
    if s := genau_finden(wunsch, sender):
        return [s]
    w = sprechschluessel(wunsch, True)
    if len(w) < 2:
        return []
    ziffern = re.findall(r"\d+", w)

    def passt(name: str) -> bool:       # SWR1 ist nie SWR3: Nennt jemand eine Zahl, muss sie stimmen
        return not ziffern or re.findall(r"\d+", name) == ziffern

    namen = [(s, sprechschluessel(s["name"], True)) for s in sender]
    if teil := [s for s, n in namen if passt(n) and (w in n or (len(n) >= 3 and n in w))]:
        return teil
    werte = [(difflib.SequenceMatcher(None, w, n).ratio(), i) for i, (s, n) in enumerate(namen) if n and passt(n)]
    bester = max(werte, default=(0, 0))[0]
    return [sender[i] for wert, i in werte if wert >= 0.75 and wert > bester - 0.05]


_BEFEHL = re.compile(r"\b(spiel\w*|mach\w*|schalt\w*|stell\w*|starte?|lass|laufen|hören|an|aus|ein|um|einschalten|anschalten"
                     r"|anmachen|ausschalten|ausmachen|abspielen|ich|will|möchte|kannst|du|uns|mir|wieder|jetzt)\b", re.IGNORECASE)


def nur_sender(satz: str, sender: list[dict]) -> dict | None:
    """Der Satz nennt außer Befehlswörtern nur einen Sender: „Spiel SWR3“, „Mach Bob an“."""
    return genau_finden(_BEFEHL.sub(" ", satz), sender)


def nur_radio(satz: str) -> bool:
    """„Radio an“, „Ich will Radio hören“ – ohne Sender und ohne etwas, das ein anderes Gerät oder ein Lied sein kann („das
    Radio im Bad an“, „Spiel Radio Gaga“)."""
    return bool(re.search(r"\bradio\b", satz, re.IGNORECASE)) and not sprechschluessel(_BEFEHL.sub(" ", satz), True)


def im_satz(satz: str, sender: list[dict]) -> dict | None:
    """Welcher eingetragene Sender kommt mit seinem ganzen Namen im Satz vor? Der längste gewinnt. Für „Radio Bob“ reicht
    „Bob“ nur, wenn der Satz sonst nichts nennt („Mach Bob an“) – „Spiel Bob Marley“ meint keinen Sender."""
    worte = re.findall(r"\w+", satz)
    stellen = {sprechschluessel(" ".join(worte[i:j])) for i in range(len(worte)) for j in range(i + 1, min(i + 6, len(worte)) + 1)}
    treffer = [(len(n), s) for s in sender if len(n := sprechschluessel(s["name"])) > 1 and n in stellen]
    return max(treffer, key=lambda t: t[0])[1] if treffer else nur_sender(satz, sender)


def url_fehler(url: str) -> str:
    """Leer, wenn die Adresse geht. Nur http(s): mpv öffnete sonst auch lokale Dateien und Geräte."""
    if not url:
        return "Adresse fehlt."
    if len(url) > MAX_URL:
        return f"Adresse höchstens {MAX_URL} Zeichen."
    if not re.match(r"^https?://", url, re.IGNORECASE):
        return "Adresse muss mit http:// oder https:// beginnen."
    if any(z.isspace() or not z.isprintable() for z in url):
        return "Adresse darf keine Leerzeichen enthalten."
    try:
        teile = urlsplit(url)
        teile.port                       # ungültiger Port → ValueError
    except ValueError:
        return "Adresse ist ungültig."
    return "" if teile.hostname else "Adresse ist unvollständig."


def pruefen(liste) -> tuple[list[dict], list[str]]:
    """→ (bereinigte Sender, Fehler). Fehlende, ungültige oder doppelte Kennungen (id) werden neu vergeben."""
    if not isinstance(liste, list):
        return [], ["Liste der Sender erwartet."]
    if len(liste) > HOECHSTENS:
        return [], [f"Höchstens {HOECHSTENS} Sender."]
    aus, fehler, namen, kennungen = [], [], set(), set()
    for i, s in enumerate(liste, 1):
        if not isinstance(s, dict):
            fehler.append(f"Sender {i}: ungültig.")
            continue
        name = " ".join(str(s.get("name") or "").split())
        url = str(s.get("url") or "").strip()
        wer = f"Sender {i}" + (f" („{name[:MAX_NAME]}“)" if name else "")
        schluessel = namensschluessel(name)
        if not name:
            fehler.append(f"{wer}: Name fehlt.")
        elif len(name) > MAX_NAME:
            fehler.append(f"{wer}: Name höchstens {MAX_NAME} Zeichen.")
        elif not schluessel or not name.isprintable():
            fehler.append(f"{wer}: Name braucht Buchstaben oder Ziffern.")
        elif schluessel in namen:
            fehler.append(f"{wer}: Den Namen gibt es schon.")
        namen.add(schluessel)
        if f := url_fehler(url):
            fehler.append(f"{wer}: {f}")
        kennung = str(s.get("id") or "")
        while not _ID.match(kennung) or kennung in kennungen:
            kennung = secrets.token_hex(4)
        kennungen.add(kennung)
        aus.append({"id": kennung, "name": name, "url": url})
    return (aus, []) if not fehler else ([], fehler)


class Senderliste:
    def __init__(self, datei: str | Path):
        self.datei = Path(datei)
        self._lock = threading.RLock()
        self._stempel: tuple | None = None
        self._sender: list[dict] = []

    # ------------------------------------------------------------ Lesen

    def liste(self) -> list[dict]:
        """Alle Sender in der eingetragenen Reihenfolge; liest die Datei nur, wenn sie sich geändert hat."""
        with self._lock:
            try:
                st = self.datei.stat()
                stempel = (st.st_mtime_ns, st.st_size)
                if stempel != self._stempel:
                    self._sender = self._laden()
                    self._stempel = stempel
            except FileNotFoundError:
                self._sender, self._stempel = [], None
            except OSError as e:
                log.warning("%s nicht lesbar: %s", self.datei, e)
            return [dict(s) for s in self._sender]

    def _laden(self) -> list[dict]:
        try:
            daten = json.loads(self.datei.read_text(encoding="utf-8"))
        except ValueError as e:
            log.warning("%s ist beschädigt (%s) – keine Radiosender", self.datei, e)
            return []
        # Auch eine von Hand geänderte Datei darf keine anderen Adressen als http(s) an mpv geben
        return [{"id": str(s["id"]), "name": str(s["name"]), "url": str(s["url"])}
                for s in (daten if isinstance(daten, list) else [])
                if isinstance(s, dict) and s.get("id") and s.get("name") and not url_fehler(str(s.get("url") or ""))]

    def nach_id(self, kennung: str) -> dict | None:
        return next((s for s in self.liste() if s["id"] == kennung), None)

    def uebersicht(self) -> dict:
        """Für Webinterface und App. stand: ändert sich mit jeder Änderung der Liste."""
        sender = self.liste()
        stand = hashlib.sha256(json.dumps(sender, sort_keys=True).encode()).hexdigest()[:12]
        return {"sender": sender, "stand": stand}

    # ------------------------------------------------------------ Ändern

    def speichern(self, liste, stand: str = "") -> dict:
        """Die ganze Liste ersetzen (Webinterface). Mit `stand` nur, wenn sie seit dem Laden niemand geändert hat –
        sonst löschte der Browser still, was inzwischen am Handy dazugekommen ist."""
        with self._lock:
            if stand and stand != self.uebersicht()["stand"]:
                return {"fehler": "Die Senderliste wurde inzwischen woanders geändert. Bitte neu laden.", "veraltet": True}
            neu, fehler = pruefen(liste)
            if fehler:
                return {"fehler": "\n".join(fehler)}
            return self._schreiben(neu)

    def setzen(self, name: str, url: str, kennung: str = "") -> dict:
        """Einen Sender anlegen oder (mit kennung) ändern."""
        with self._lock:
            liste = self.liste()
            eintrag = {"id": kennung, "name": name, "url": url}
            if kennung:
                stelle = next((i for i, s in enumerate(liste) if s["id"] == kennung), None)
                if stelle is None:
                    return {"fehler": "Den Sender gibt es nicht mehr."}
                liste[stelle] = eintrag
            else:
                liste.append(eintrag)
            return self.speichern(liste)

    def loeschen(self, kennung: str) -> dict:
        with self._lock:
            liste = self.liste()
            rest = [s for s in liste if s["id"] != kennung]
            if len(rest) == len(liste):
                return {"fehler": "Den Sender gibt es nicht mehr."}
            return self.speichern(rest)

    def _schreiben(self, liste: list[dict]) -> dict:
        tmp = self.datei.with_name(self.datei.name + ".neu")
        try:
            self.datei.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(liste, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.datei)      # in einem Zug: der Assistent liest nie eine halbe Datei
        except OSError as e:
            log.warning("%s nicht schreibbar: %s", self.datei, e)
            return {"fehler": f"Senderliste nicht gespeichert: {e}"}
        self._stempel = None
        return {"ok": True, **self.uebersicht()}
