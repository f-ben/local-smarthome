"""Wie gut schaltet ein echtes Modell? Das Haus ist nachgebaut (haus_nachbau.py), es wird nichts Echtes geschaltet.

    python tests/messen_schalten.py                       Übungs- und neue Sätze mit Modell und Server aus config.yaml
    python tests/messen_schalten.py --modell X --url http://server:1337/v1 --laeufe 2 --teil neu
    python tests/messen_schalten.py --projekt ../wohnzimmer-assistent      dieselben Sätze mit dem heutigen Assistenten

„richtig“: am Ende genau der gewünschte Zustand. „sauber“: dabei auch kein anderes Gerät kurz geschaltet. Bei heiklen Sätzen
muss Version 2 vorher nachfragen, die Messung antwortet dann mit „Ja“. Die Teile „frisch“ und „zwei“ (ein ganz
anderes Haus, haus_zwei.py) nie zum Verbessern des Prompts benutzen."""
import argparse
import json
import logging
import statistics
import sys
import tempfile
import time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--projekt", default=str(Path(__file__).resolve().parent.parent))
p.add_argument("--modell")
p.add_argument("--url")
p.add_argument("--laeufe", type=int, default=1)
p.add_argument("--teil", choices=("ueben", "neu", "frisch", "zwei", "um", "alle"), default="alle")
p.add_argument("--ohne_direkt", action="store_true", help="kurzen Weg abschalten: Das Modell wählt mit allen Werkzeugen selbst")
p.add_argument("--prompt", help="Datei mit einer anderen Fassung von SCHALT_PROMPT")
p.add_argument("--json", help="Ergebnisse in diese Datei schreiben")
p.add_argument("--still", action="store_true", help="nur die Zusammenfassung")
a = p.parse_args()
sys.path[:0] = [str(Path(a.projekt).resolve())]
sys.path.append(str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

import httpx  # noqa: E402
from haus_nachbau import FRISCH, NEU, UEBEN, UM, Haus  # noqa: E402
from haus_zwei import ZWEI, HausZwei  # noqa: E402

from assistent import config, freigaben  # noqa: E402
from assistent.gehirn import GehirnLokal  # noqa: E402
from assistent.werkzeuge import Werkzeuge  # noqa: E402

logging.basicConfig(level=logging.CRITICAL)
cfg = config.laden()
cfg["gehirn"] = "lokal"
cfg["lokal"].update({k: v for k, v in (("modell", a.modell), ("url", a.url)) if v})
cfg["homeassistant"].update(url="http://ha.invalid", token="attrappe", trockenmodus=False, rueckfrage_namen=[])
cfg["einkaufsliste"]["quelle"] = "lokal"
cfg["daten_ordner"] = Path(tempfile.mkdtemp())
werkzeuge = Werkzeuge(cfg, ansage=lambda t: None)
haus = Haus()
werkzeuge.ha_http = httpx.Client(transport=httpx.MockTransport(lambda req: haus.http(req)))
_echt = werkzeuge.ausfuehren
# Alles außer dem Haus nur so tun als ob: keine Suche im Netz, keine Musik, keine Timer
werkzeuge.ausfuehren = lambda name, eingabe: _echt(name, eingabe) if name.startswith("smarthome") else "Das geht gerade nicht."
freigaben.GRUND = "erlaubt"      # das nachgebaute Haus ist ganz freigegeben
gesucht = []      # die Suche vorab läuft nicht über ausfuehren: auch sie darf nicht ins Netz
werkzeuge._w_websuche = lambda anfrage="", **k: (gesucht.append(anfrage), {"treffer": [], "hinweis": "Nichts gefunden."})[1]
werkzeuge._registrierung = lambda ids: {}      # Aliase stehen schon in der Geräteliste
gehirn = GehirnLokal(cfg, werkzeuge)
V2 = hasattr(gehirn, "schalt_absicht")
absichten = []
if V2:
    from assistent import schalten

    if a.prompt:
        schalten.SCHALT_PROMPT = Path(a.prompt).read_text(encoding="utf-8").rstrip("\n")
    if a.ohne_direkt:
        gehirn._direkt_schalten = lambda text: []
    _ki_json = gehirn._ki_json
    gehirn._ki_json = lambda *t: (absichten.append(_ki_json(*t)), absichten[-1])[1]

gehirn.aufwaermen()
gehirn.fragen("Licht im Büro aus", lambda s: None)     # ohne Wertung, damit alle Prompts im Zwischenspeicher liegen
daten = []
for lauf in range(a.laeufe):
    for teil, saetze in (("ueben", UEBEN), ("neu", NEU), ("frisch", FRISCH), ("zwei", ZWEI), ("um", UM)):
        if a.teil in (teil, "alle"):
            werkzeuge._raeume = (0.0, [])      # anderes Haus, andere Räume
            haus = (HausZwei if teil == "zwei" else Haus)()
        for gruppe, satz, erwartet in saetze if a.teil in (teil, "alle") else []:
            haus = (HausZwei if teil == "zwei" else Haus)(erwartet)
            gehirn.vergessen()
            absichten.clear()
            t = time.monotonic()
            gefragt = False
            try:
                antwort = gehirn.fragen(satz, lambda s: None)
                dauer = time.monotonic() - t
                if gehirn.rueckfrage_offen if V2 else antwort.split("\n")[0].rstrip().endswith("?"):
                    gefragt = not haus.gesendet
                    gehirn.fragen("Ja", lambda s: None)
            except Exception as e:  # noqa: BLE001
                antwort, dauer = f"FEHLER {type(e).__name__}: {e}", time.monotonic() - t
            richtig, sauber = haus.ergebnis(erwartet)
            if V2 and gefragt != ("?" in erwartet) and erwartet:
                richtig = sauber = False
            daten.append(dict(teil=teil, gruppe=gruppe, satz=satz, richtig=richtig, sauber=sauber, dauer=dauer, antwort=antwort,
                              gefragt=gefragt, absichten=list(absichten), gesendet=haus.gesendet))
            if not sauber and not a.still:
                print(f"✗ {satz}  ({dauer:.1f} s)\n    KI: {json.dumps(absichten, ensure_ascii=False)}\n    geschaltet: "
                      f"{json.dumps(haus.gesendet, ensure_ascii=False)[:400]}\n    Antwort: {antwort[:160]!r}")
if a.json:
    Path(a.json).write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"\n{cfg['lokal']['modell']} · {'Version 2' if V2 else 'heutiger Assistent'}{' · ohne kurzen Weg' if a.ohne_direkt else ''}")
for teil in ("ueben", "neu", "frisch", "zwei", "um"):
    d = [x for x in daten if x["teil"] == teil]
    if d:
        gruppen = ", ".join(f"{g} {sum(x['sauber'] for x in d if x['gruppe'] == g)}/{sum(x['gruppe'] == g for x in d)}"
                            for g in dict.fromkeys(x["gruppe"] for x in d))
        zeiten = sorted(x["dauer"] for x in d)
        print(f"  {teil:6}: sauber {sum(x['sauber'] for x in d)}/{len(d)}, richtig {sum(x['richtig'] for x in d)}/{len(d)}, "
              f"Zeit im Mittel {statistics.median(zeiten):.1f} s, langsamste {zeiten[-1]:.1f} s\n         {gruppen}")
if gesucht:
    print(f"  im Netz gesucht hätte es {len(gesucht)}-mal: {sorted(set(gesucht))}")
