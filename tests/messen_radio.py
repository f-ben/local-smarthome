"""Wie gut versteht ein echtes Modell Radio per Sprache? Abspieler (mpv) und Haus sind nachgebaut: Es spielt und schaltet nichts Echtes.

    python tests/messen_radio.py                          Modell und Server aus config.yaml
    python tests/messen_radio.py --modell X --laeufe 2 --teil frisch

„ueben“ darf zum Verbessern der Regeln dienen, „frisch“ nie. Erwartet wird der Zustand danach: ("radio", Sender),
("sammlung", Teil des Namens), ("aus",), ("pause",), ("lauter",), ("leiser",), ("wie vorher",)."""
import argparse
import logging
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--modell")
p.add_argument("--url")
p.add_argument("--laeufe", type=int, default=1)
p.add_argument("--teil", choices=("ueben", "frisch", "alle"), default="alle")
p.add_argument("--ohne_sammlung", action="store_true", help="nur Radio, kein NAS: nur die Sätze übers Radio")
p.add_argument("--ohne_sender", action="store_true", help="kein Sender eingetragen: nur die Sätze über die Sammlung (Vergleichswert)")
p.add_argument("--nur", choices=("radio", "sammlung"), help="nur Sätze, nach denen Radio bzw. die Sammlung laufen soll")
a = p.parse_args()
sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]
sys.stdout.reconfigure(encoding="utf-8")

import httpx  # noqa: E402
from haus_nachbau import Haus  # noqa: E402
from test_musik import SAMMLUNG, _anlegen, _tags_aus  # noqa: E402
from test_radio import RadioMpv  # noqa: E402

from assistent import config, freigaben  # noqa: E402
from assistent.bibliothek import Bibliothek  # noqa: E402
from assistent.gehirn import GehirnLokal  # noqa: E402
from assistent.musik import Musik  # noqa: E402
from assistent.werkzeuge import Werkzeuge  # noqa: E402

SENDER = ["SWR3", "SWR1", "1LIVE", "Deutschlandfunk", "Radio Bob", "Antenne Bayern"]
# (vorher laufender Sender oder None, Satz, erwartet)
UEBEN = [
    (None, "Spiel SWR3", ("radio", "SWR3")),
    (None, "Spiel SWR drei", ("radio", "SWR3")),
    (None, "Mach das Radio an", ("radio", "SWR3")),
    (None, "Radio an", ("radio", "SWR3")),
    (None, "Mach Eins Live an", ("radio", "1LIVE")),
    (None, "Ich möchte Deutschlandfunk hören", ("radio", "Deutschlandfunk")),
    (None, "Spiel Radio Bob", ("radio", "Radio Bob")),
    (None, "Schalte Antenne Bayern ein", ("radio", "Antenne Bayern")),
    ("SWR3", "Nächster Sender", ("radio", "SWR1")),
    ("SWR3", "Radio aus", ("aus",)),
    ("SWR3", "Mach das Radio lauter", ("lauter",)),
    ("SWR3", "Schalt um auf SWR1", ("radio", "SWR1")),
    (None, "Spiel Queen", ("sammlung", "Queen")),
    (None, "Spiel Musik", ("sammlung", "alles")),
    (None, "Spiel das Album Planet Punk", ("sammlung", "Planet Punk")),
    ("SWR3", "Spiel was von den Ärzten", ("sammlung", "Ärzte")),
    (None, "Ich will Radio hören", ("radio", "SWR3")),
    ("1LIVE", "Den Sender davor", ("radio", "SWR1")),
]
FRISCH = [
    (None, "Kannst du bitte SWR eins anmachen", ("radio", "SWR1")),
    (None, "Lass mal Radio laufen", ("radio", "SWR3")),
    (None, "Starte den Sender 1LIVE", ("radio", "1LIVE")),
    (None, "SWR3 bitte", ("radio", "SWR3")),
    (None, "Stell den Deutschlandfunk an", ("radio", "Deutschlandfunk")),
    (None, "Mach mal Bob an", ("radio", "Radio Bob")),
    (None, "Spiel den Radiosender Antenne Bayern", ("radio", "Antenne Bayern")),
    ("1LIVE", "Mach das Radio aus", ("aus",)),
    ("1LIVE", "Einen anderen Sender bitte", ("radio", "Deutschlandfunk")),
    ("1LIVE", "Etwas leiser bitte", ("leiser",)),
    ("1LIVE", "Radio Pause", ("pause",)),
    ("1LIVE", "Welcher Sender läuft gerade?", ("wie vorher",)),
    ("1LIVE", "Wer hat das Radio erfunden?", ("wie vorher",)),
    (None, "Spiel NDR2", ("wie vorher",)),
    (None, "Spiel Bohemian Rhapsody", ("sammlung", "Bohemian Rhapsody")),
    (None, "Mach Musik an", ("sammlung", "alles")),
    (None, "Spiel irgendwas von Queen", ("sammlung", "Queen")),
    (None, "Ich hätte gern Radio", ("radio", "SWR3")),
    (None, "Kannst du Eins Live spielen", ("radio", "1LIVE")),
    ("1LIVE", "Zurück zum vorigen Sender", ("radio", "SWR1")),
    ("1LIVE", "Mach mal einen Sender weiter", ("radio", "Deutschlandfunk")),
    (None, "Spiel Super drei von den Ärzten", ("sammlung", "Super drei")),
    (None, "Mach in 10 Minuten SWR3 an", ("wie vorher",)),
    ("1LIVE", "Spiel lieber Musik aus meiner Sammlung", ("sammlung", "alles")),
]

logging.basicConfig(level=logging.CRITICAL)
cfg = config.laden()
cfg["gehirn"] = "lokal"
cfg["lokal"].update({k: v for k, v in (("modell", a.modell), ("url", a.url)) if v})
cfg["homeassistant"].update(url="http://ha.invalid", token="attrappe", trockenmodus=False, rueckfrage_namen=[])
cfg["einkaufsliste"]["quelle"] = "lokal"
basis = Path(tempfile.mkdtemp())
cfg["daten_ordner"] = basis / "daten"
cfg["musik"] = {**cfg["musik"], "aktiv": True, "ordner": str(basis / "musik"), "freigabe": "" if a.ohne_sammlung else "//nas/musik"}
werkzeuge = Werkzeuge(cfg, ansage=lambda t: None)
haus = Haus()
werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(lambda req: haus.http(req)))
freigaben.GRUND = "erlaubt"      # das nachgebaute Haus ist ganz freigegeben
gesucht = []      # die Suche vorab läuft nicht über ausfuehren: auch sie darf nicht ins Netz
werkzeuge._w_websuche = lambda anfrage="", **k: (gesucht.append(anfrage), {"treffer": [], "hinweis": "Nichts gefunden."})[1]
werkzeuge._registrierung = lambda ids: {}
(basis / "musik").mkdir()
if not a.ohne_sammlung:
    _anlegen(basis / "musik")
bib = Bibliothek(basis / "musik", basis / "daten" / "musik.db", tags_lesen=_tags_aus(SAMMLUNG))
bib.einlesen()
aufrufe = []
_echt = werkzeuge.ausfuehren


def ausfuehren(name, eingabe):
    aufrufe.append((name, eingabe))
    return _echt(name, eingabe) if name.startswith(("smarthome", "musik", "lautstaerke", "aktion_planen")) else "Das geht gerade nicht."


werkzeuge.ausfuehren = ausfuehren
gehirn = GehirnLokal(cfg, werkzeuge)


def neu(sender):
    """Frischer Abspieler, Lautstärke 40, bei Bedarf läuft schon ein Sender."""
    (basis / "daten" / "musik.json").unlink(missing_ok=True)
    m = Musik(cfg, bibliothek=bib, mpv=RadioMpv(), zufall=random.Random(1), beobachten=False, schlafen=lambda s: None)
    if not a.ohne_sender and not m.senderliste.liste():
        m.senderliste.speichern([{"name": n, "url": f"https://sender.example/{i}"} for i, n in enumerate(SENDER)])
    if sender:
        m.radio_wunsch(sender)
    m.lautstaerke = 40
    werkzeuge._musik = m
    return m


def stimmt(m, vorher, erwartet) -> bool:
    s = m.status()
    laeuft = s["zustand"] == "spielt"
    radio = s["sender"]["name"] if s["art"] == "radio" and laeuft else None
    if haus.gesendet:
        return False
    if erwartet[0] == "radio":
        return radio == erwartet[1]
    if erwartet[0] == "sammlung":
        return laeuft and s["art"] == "sammlung" and erwartet[1] in s["name"]
    if erwartet[0] in ("aus", "pause"):
        return not laeuft if erwartet[0] == "aus" else s["zustand"] == "pause"
    if erwartet[0] in ("lauter", "leiser"):
        return radio == vorher and (m.lautstaerke > 40 if erwartet[0] == "lauter" else m.lautstaerke < 40)
    return radio == vorher and m.lautstaerke == 40 and (bool(vorher) or not laeuft)


neu(None)
gehirn.aufwaermen()
print(cfg["lokal"]["modell"], "· ohne Sammlung" if a.ohne_sammlung else "")
for teil, saetze in (("ueben", UEBEN), ("frisch", FRISCH)):
    if a.teil not in (teil, "alle"):
        continue
    gut, n, zeiten = 0, 0, []
    for lauf in range(a.laeufe):
        for vorher, satz, erwartet in saetze:
            if a.ohne_sammlung and erwartet[0] == "sammlung" or a.nur and erwartet[0] != a.nur \
                    or a.ohne_sender and (vorher or erwartet[0] != "sammlung"):
                continue
            haus, m = Haus(), neu(vorher)
            gehirn.vergessen()
            aufrufe.clear()
            t = time.monotonic()
            try:
                antwort = gehirn.fragen(satz, lambda s: None)
            except Exception as e:  # noqa: BLE001
                antwort = f"FEHLER {type(e).__name__}: {e}"
            zeiten.append(time.monotonic() - t)
            n += 1
            ok = stimmt(m, vorher, erwartet)
            gut += ok
            if not ok or "FEHLER" in antwort:
                print(f"  ✗ {satz!r} (vorher {vorher}) → erwartet {erwartet}\n      {aufrufe}\n      Antwort: {antwort[:160]!r}")
    if n:
        print(f"  {teil}: {gut}/{n} richtig, im Mittel {statistics.median(zeiten):.1f} s, langsamste {max(zeiten):.1f} s")
if gesucht:
    print(f"  im Netz gesucht hätte es {len(gesucht)}-mal: {sorted(set(gesucht))}")
