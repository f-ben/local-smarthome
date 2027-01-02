"""Wertet den Mikrofon-Mitschnitt vom Pi aus: Mit welchen Einstellungen hört er dich am besten? (docs/MIKROFON_MESSUNG.md)

Läuft am PC, liest nur vom NAS und ändert keine Einstellung. Drei Schritte, jeder lässt sich unterbrechen und fortsetzen:
    python tests/auswerten_mikro.py \\\\192.168.1.250\\public\\local-smarthome-mikrofon rechnen
    python tests/auswerten_mikro.py \\\\192.168.1.250\\public\\local-smarthome-mikrofon anhoeren
    python tests/auswerten_mikro.py \\\\192.168.1.250\\public\\local-smarthome-mikrofon ergebnis

rechnen   spielt den Ton mit beiden Kanälen und mehreren Verstärkungen durch dieselbe Wake-Word-Erkennung wie der Pi
          (am besten über Nacht). Stille Stellen werden übersprungen.
anhoeren  spielt jede Stelle vor, an der es irgendwo angeschlagen hat: Warst du das? j/n
ergebnis  zählt Treffer und Fehlauslösungen je Einstellung, getrennt nach Ruhe und Musik
Zwischenstände liegen in daten/mikro_auswertung/ (nicht im Repo).
"""
import argparse
import json
import os
import sys
import time
import wave
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import numpy as np

BASIS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASIS))

from assistent.audio import FRAME, RATE_IN  # noqa: E402

BLOCK_S = FRAME / RATE_IN
VERSTAERKUNGEN = (1.0, 2.0, 3.0, 5.0)
SCHWELLEN = tuple(round(0.3 + 0.05 * i, 2) for i in range(14))       # 0,30 bis 0,95
VAD_SCHWELLEN = (0.0, 0.1, 0.2, 0.3, 0.5)
AB_SCORE = 0.3               # darunter gilt eine Stelle nicht als Anschlag (= kleinste Schwelle)
ZUSAMMEN_S = 2.0             # Anschläge so dicht beieinander sind derselbe Ruf
RAND_S = 3.0                 # um laute Stellen herum mitrechnen; so lange braucht auch das Modell zum Einschwingen
LAUTER_DB = 6.0              # so viel über dem Grundgeräusch der Minute ist „nicht still“
SICHER_AB = 20               # unter so vielen Rufen ist ein Ergebnis wacklig


# ---------------------------------------------------------------- Lesen

def ereignisse_lesen(ordner: Path) -> list[dict]:
    aus = []
    for datei in sorted(ordner.glob("*/ereignisse.jsonl")):
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(zeile)
            except ValueError:
                continue                          # angefangene Zeile nach einem Stromausfall
            if isinstance(e, dict) and "zeit" in e:
                aus.append(e | {"tag": datei.parent.name})
    return sorted(aus, key=lambda e: e["zeit"])


def dateien_finden(ordner: Path, ereignisse: list[dict]) -> list[tuple[Path, float]]:
    """(Datei, Beginn). Fehlt das Ereignis dazu, gilt die Uhrzeit im Namen."""
    beginn = {(e["tag"], e["name"]): e["zeit"] for e in ereignisse if e["art"] == "datei"}
    return [(d, beginn.get((d.parent.name, d.name))
             or datetime.strptime(f"{d.parent.name} {d.stem[:8]}", "%Y-%m-%d %H-%M-%S").timestamp())
            for d in sorted(ordner.glob("*/*.wav"))]


def musik_zeiten(ordner: Path) -> set[int]:
    """Sekunden, in denen Musik lief."""
    aus = set()
    for datei in ordner.glob("*/werte.csv"):
        for zeile in datei.read_text(encoding="utf-8").splitlines()[1:]:
            teile = zeile.split(";")
            if len(teile) == 8 and teile[6] == "1":
                aus.add(int(teile[0]))
    return aus


def ton_lesen(datei: Path, ab_s: float = 0, dauer_s: float | None = None) -> np.ndarray:
    with wave.open(str(datei), "rb") as w:
        n = w.getnframes()
        ab = min(n, max(0, int(ab_s * RATE_IN)))
        w.setpos(ab)
        roh = w.readframes(n - ab if dauer_s is None else int(dauer_s * RATE_IN))
        kanaele = w.getnchannels()
    ton = np.frombuffer(roh, dtype=np.int16)
    return ton[:len(ton) // kanaele * kanaele].reshape(-1, kanaele)


# ---------------------------------------------------------------- Rechnen

def abschnitte(ton: np.ndarray) -> list[tuple[int, int]]:
    """Blockbereiche [von, bis), in denen auf irgendeinem Kanal etwas zu hören ist, mit Rand. Der Rest ist Stille:
    Da kann niemand gerufen haben, und Rechnen lohnt nicht."""
    n = len(ton) // FRAME
    if not n:
        return []
    b = ton[:n * FRAME].astype(np.float32).reshape(n, FRAME, -1)
    db = 20 * np.log10(np.sqrt((b ** 2).mean(axis=1)) / 32768 + 1e-6)
    laut = np.zeros(n, dtype=bool)
    minute = int(60 / BLOCK_S)
    for i in range(0, n, minute):
        teil = db[i:i + minute]
        laut[i:i + minute] = (teil > np.percentile(teil, 10, axis=0) + LAUTER_DB).any(axis=1)
    rand, aus = int(RAND_S / BLOCK_S), []
    for i in np.flatnonzero(laut):
        von, bis = max(0, int(i) - rand), min(n, int(i) + rand + 1)
        if aus and von <= aus[-1][1]:
            aus[-1][1] = bis
        else:
            aus.append([von, bis])
    return [tuple(a) for a in aus]


def anschlaege(ton: np.ndarray, modell, vad_neu) -> list[tuple[int, float, float]]:
    """(Block, Score, Sprachwert) für jeden Block ab AB_SCORE. Der Sprachwert ist der, den openWakeWord mit vad_schwelle
    vergleicht (0,40 bis 0,56 s vorher). Die Sprachprüfung läuft nur um Anschläge herum, sie ist sonst die halbe Rechenzeit."""
    n = len(ton) // FRAME
    scores = [float(max(modell.predict(ton[i * FRAME:(i + 1) * FRAME]).values())) for i in range(n)]
    treffer = [i for i, s in enumerate(scores) if s >= AB_SCORE]
    aus, stimme, stand, vad = [], {}, -1, None
    for i in treffer:
        if vad is None or i - 40 > stand:            # neu beginnen, mit gut 3 s Anlauf
            vad, stand = vad_neu(), max(-1, i - 40)
        while stand < i:
            stand += 1
            stimme[stand] = float(vad.predict(ton[stand * FRAME:(stand + 1) * FRAME], 640))
        aus.append((i, round(scores[i], 3), round(max((stimme.get(k, 0.0) for k in range(i - 6, i - 3)), default=0.0), 3)))
    return aus


def verstaerken(ton: np.ndarray, faktor: float) -> np.ndarray:
    """Wie audio.Mikrofon._callback."""
    return ton if faktor == 1.0 else np.clip(ton.astype(np.int32) * faktor, -32768, 32767).astype(np.int16)


def _datei_rechnen(datei: str, beginn: float, modell: str, verstaerkungen: tuple) -> dict:
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    from openwakeword.model import Model
    from openwakeword.vad import VAD

    ton = ton_lesen(Path(datei))
    teile = abschnitte(ton)
    aus = {"beginn": beginn, "dauer": len(ton) / RATE_IN, "varianten": {}}
    if not teile:
        return aus
    for kanal in range(ton.shape[1]):
        for v in verstaerkungen:
            m, liste = Model(wakeword_models=[modell], inference_framework="onnx"), []
            t = verstaerken(ton[:, kanal], v)
            for von, bis in teile:
                m.reset()
                liste += [[round(beginn + (von + i + 1) * BLOCK_S, 2), s, st] for i, s, st in anschlaege(t[von * FRAME:bis * FRAME], m, VAD)]
            aus["varianten"][f"{kanal}/{v:g}"] = liste
    return aus


def rechnen(ordner: Path, ablage: Path, modell: str, verstaerkungen: tuple, prozesse: int):
    from openwakeword.utils import download_models

    download_models([modell] if not Path(modell).exists() else ["__nur_basis__"])     # lädt nur, was fehlt
    alle = dateien_finden(ordner, ereignisse_lesen(ordner))
    ablage.mkdir(parents=True, exist_ok=True)

    def ziel(d: Path) -> Path:
        return ablage / f"{d.parent.name}_{d.stem}.json"

    def fertig(d: Path) -> bool:
        # Nur gültig, wenn sich weder die Datei (wächst, solange der Pi schreibt) noch die Aufgabe geändert hat
        try:
            j = json.loads(ziel(d).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return j["groesse"] == d.stat().st_size and j["modell"] == modell and j["verstaerkungen"] == list(verstaerkungen)

    offen = [(d, b) for d, b in alle if not fertig(d)]
    print(f"{len(alle)} Dateien, davon {len(offen)} zu rechnen, {prozesse} gleichzeitig")
    t0 = time.time()
    with ProcessPoolExecutor(prozesse) as pool:
        laeufe = {pool.submit(_datei_rechnen, str(d), b, modell, verstaerkungen): (d, d.stat().st_size) for d, b in offen}
        for n, lauf in enumerate(as_completed(laeufe), 1):
            d, groesse = laeufe[lauf]
            try:
                e = lauf.result()
            except Exception as f:  # noqa: BLE001
                print(f"\n{d.name}: nicht lesbar ({f})")
                continue
            ziel(d).write_text(json.dumps(e | {"groesse": groesse, "modell": modell, "verstaerkungen": list(verstaerkungen)}),
                               encoding="utf-8")
            rest = (time.time() - t0) / n * (len(offen) - n) / 60
            print(f"\r{n}/{len(offen)}  noch etwa {rest:.0f} min   ", end="", flush=True)
    print("\nFertig. Weiter mit: anhoeren")


# ---------------------------------------------------------------- Stellen

def ergebnisse_laden(ablage: Path) -> tuple[dict[str, list], float]:
    """(Variante → alle Anschläge [Zeit, Score, Sprachwert], Stunden Ton)"""
    varianten, dauer = {}, 0.0
    for datei in sorted(ablage.glob("*-*.json")):
        j = json.loads(datei.read_text(encoding="utf-8"))
        dauer += j["dauer"]
        for name, liste in j["varianten"].items():
            varianten.setdefault(name, []).extend(liste)
    return varianten, dauer / 3600


def stellen_finden(varianten: dict[str, list], ereignisse: list[dict]) -> list[tuple[float, float]]:
    """Zeiträume, in denen es bei irgendeiner Einstellung angeschlagen hat – oder am Pi selbst."""
    zeiten = sorted([a[0] for liste in varianten.values() for a in liste] + [e["zeit"] for e in ereignisse if e["art"] == "wakeword"])
    aus: list[list[float]] = []
    for z in zeiten:
        if aus and z - aus[-1][1] <= ZUSAMMEN_S:
            aus[-1][1] = z
        else:
            aus.append([z, z])
    return [tuple(a) for a in aus]


def schluessel(zeit: float) -> str:
    return f"{zeit:.1f}"


def urteil_finden(urteile: dict, stelle: tuple[float, float]):
    """Nach neuem Rechnen kann eine Stelle etwas früher oder später beginnen: Das alte Urteil gilt weiter."""
    for k, u in urteile["stellen"].items():
        if stelle[0] - 1 <= float(k) <= stelle[1] + 1:
            return u
    return None


def von_selbst(stelle: tuple[float, float], ereignisse: list[dict], musik: set[int]):
    """True, wenn es sicher ein Ruf war: ohne Musik am Pi erkannt, und danach kam eine Frage. Sonst None (anhören)."""
    if any(t in musik for t in range(int(stelle[0]) - 3, int(stelle[1]) + 1)):
        return None
    wach = [e["zeit"] for e in ereignisse if e["art"] == "wakeword" and stelle[0] - 1 <= e["zeit"] <= stelle[1] + 1]
    if not wach:
        return None
    danach = [e for e in ereignisse if wach[0] < e["zeit"] <= wach[0] + 25 and e["art"] in ("frage", "wakeword", "nichts_gesagt")
              and e["zeit"] not in wach]
    return True if danach and danach[0]["art"] == "frage" and danach[0].get("wakeword") else None


# ---------------------------------------------------------------- Anhören

def ausschnitt(dateien: list[tuple[Path, float]], von: float, bis: float, kanal: int = 1) -> np.ndarray:
    """Ton zwischen zwei Zeitpunkten, auf gut hörbare Lautstärke gebracht."""
    stuecke = []
    for datei, beginn in dateien:
        if beginn >= bis or beginn + 700 < von:
            continue
        ab = max(0.0, von - beginn)
        t = ton_lesen(datei, ab, bis - max(von, beginn))
        stuecke.append(t[:, min(kanal, t.shape[1] - 1)])
    ton = np.concatenate(stuecke) if stuecke else np.zeros(0, dtype=np.int16)
    spitze = float(np.percentile(np.abs(ton.astype(np.float32)), 99.8)) if len(ton) else 0
    return np.clip(ton * min(20.0, 16000 / spitze), -32768, 32767).astype(np.int16) if spitze > 0 else ton


def abspielen(ton: np.ndarray):
    import sounddevice as sd

    sd.play(ton, RATE_IN)
    sd.wait()


def anhoeren(ordner: Path, ablage: Path, spielen=abspielen, eingabe=input):
    ereignisse, musik = ereignisse_lesen(ordner), musik_zeiten(ordner)
    dateien = dateien_finden(ordner, ereignisse)
    varianten, _ = ergebnisse_laden(ablage)
    datei = ablage / "urteile.json"
    urteile = json.loads(datei.read_text(encoding="utf-8")) if datei.exists() else {"stellen": {}, "marken": {}}

    def fragen(text: str, von: float, bis: float, erlaubt) -> str:
        ton = ausschnitt(dateien, von, bis)
        while True:
            if len(ton):
                spielen(ton)
            antwort = eingabe(text).strip().lower()
            if antwort == "q" or erlaubt(antwort):
                return antwort

    def sichern():
        datei.write_text(json.dumps(urteile, indent=1), encoding="utf-8")

    offen = [s for s in stellen_finden(varianten, ereignisse)
             if von_selbst(s, ereignisse, musik) is None and urteil_finden(urteile, s) is None]
    print(f"{len(offen)} Stellen anzuhören. j = du hast gerufen, n = nicht, Enter = nochmal, q = später weiter")
    for i, s in enumerate(offen, 1):
        a = fragen(f"{i}/{len(offen)}  {datetime.fromtimestamp(s[0]):%d.%m. %H:%M:%S}  Warst du das? ", s[0] - 2.5, s[1] + 0.7,
                   lambda x: x in ("j", "n"))
        if a == "q":
            return
        urteile["stellen"][schluessel(s[0])] = a == "j"
        sichern()
    marken = [e for e in ereignisse if e["art"] == "nicht_gehoert" and schluessel(e["zeit"]) not in urteile["marken"]]
    print(f"\n{len(marken)} Mal „nicht gehört“. Zahl eintippen: Wie oft hast du hier vergeblich gerufen?")
    for i, e in enumerate(marken, 1):
        a = fragen(f"{i}/{len(marken)}  {datetime.fromtimestamp(e['bis']):%d.%m. %H:%M:%S}  Wie oft? ", e["von"], e["bis"], str.isdigit)
        if a == "q":
            return
        urteile["marken"][schluessel(e["zeit"])] = int(a)
        sichern()
    print("Fertig. Weiter mit: ergebnis")


# ---------------------------------------------------------------- Ergebnis

def rufe_ordnen(varianten, ereignisse, musik, urteile) -> dict:
    """{"ja": [(von, bis, Musik?)], "nein": […], "offen": Anzahl, "unhoerbar": {False: n, True: n}}"""
    aus = {"ja": [], "nein": [], "offen": 0, "unhoerbar": {False: 0, True: 0}}
    for s in stellen_finden(varianten, ereignisse):
        u = von_selbst(s, ereignisse, musik)
        u = urteil_finden(urteile, s) if u is None else u
        if u is None:
            aus["offen"] += 1
        else:
            aus["ja" if u else "nein"].append((*s, any(t in musik for t in range(int(s[0]) - 3, int(s[1]) + 1))))
    wach = [e["zeit"] for e in ereignisse if e["art"] == "wakeword"]
    for e in ereignisse:
        if e["art"] != "nicht_gehoert":
            continue
        n = urteile["marken"].get(schluessel(e["zeit"]))
        if n is None:
            aus["offen"] += 1
            continue
        # Schlug eine andere Einstellung an, steht der vergebliche Ruf schon unter „ja“. Der Rest war mit keiner zu hören.
        # Rufe, auf die der Pi reagiert hat, waren nicht vergeblich
        schon = sum(e["von"] <= von <= e["bis"] and not any(von - 1 <= w <= bis + 1 for w in wach) for von, bis, _ in aus["ja"])
        aus["unhoerbar"][any(t in musik for t in range(int(e["von"]), int(e["bis"])))] += max(0, n - schon)
    return aus


def zaehlen(liste: list, rufe: dict, schwelle: float, vad: float) -> dict:
    """Treffer und Fehlauslösungen einer Einstellung: {"ruhe": (Treffer, Rufe), "musik": (…), "falsch": n}"""
    zeiten = np.array(sorted(z for z, s, st in liste if s >= schwelle and (vad <= 0 or st >= vad)))

    def an(von, bis):
        i = int(np.searchsorted(zeiten, von - 0.05))
        return i < len(zeiten) and zeiten[i] <= bis + 0.05

    aus = {}
    for name, mit in (("ruhe", False), ("musik", True)):
        da = [r for r in rufe["ja"] if r[2] == mit]
        aus[name] = (sum(an(r[0], r[1]) for r in da), len(da) + rufe["unhoerbar"][mit])
    aus["falsch"] = sum(an(r[0], r[1]) for r in rufe["nein"])
    return aus


def rangliste(varianten: dict[str, list], rufe: dict) -> list[dict]:
    aus = []
    for name, liste in varianten.items():
        kanal, v = name.split("/")
        for schwelle in SCHWELLEN:
            for vad in VAD_SCHWELLEN:
                z = zaehlen(liste, rufe, schwelle, vad)
                aus.append(z | {"kanal": int(kanal), "verstaerkung": float(v), "schwelle": schwelle, "vad": vad,
                                "treffer": z["ruhe"][0] + z["musik"][0]})
    # Bei Gleichstand die vorsichtigere Einstellung: höhere Schwelle, weniger Verstärkung
    return sorted(aus, key=lambda e: (-e["treffer"], e["falsch"], -e["schwelle"], e["verstaerkung"], e["vad"]))


def mitte(rang: list[dict], e: dict) -> dict:
    """Dieselbe Einstellung mit der Schwelle aus der Mitte des Bereichs, der gleich gut ist: Am oberen Rand fehlte schon der
    nächste etwas leisere Ruf, am unteren käme die nächste Fehlauslösung dazu."""
    gleich = sorted((x for x in rang if all(x[k] == e[k] for k in ("kanal", "verstaerkung", "vad", "treffer", "falsch"))),
                    key=lambda x: x["schwelle"])
    return gleich[len(gleich) // 2] | {"bereich": (gleich[0]["schwelle"], gleich[-1]["schwelle"])}


def zeile(e: dict) -> str:
    return (f"Kanal {e['kanal']} · Verstärkung {e['verstaerkung']:g} · Schwelle {e['schwelle']:.2f} · Sprachprüfung {e['vad']:g}"
            f"  →  Ruhe {e['ruhe'][0]}/{e['ruhe'][1]} · Musik {e['musik'][0]}/{e['musik'][1]} · falsch {e['falsch']}")


def bericht(varianten, rufe, einstellungen: dict | None, stunden: float, tage: int) -> str:
    rang = rangliste(varianten, rufe)
    aus = [f"{stunden:.1f} Stunden Ton an {tage} Tagen, {len(rufe['ja'])} Rufe, {len(rufe['nein'])} Stellen ohne Ruf, "
           f"{sum(rufe['unhoerbar'].values())} Rufe, die keine Einstellung gehört hätte"]
    if rufe["offen"]:
        aus.append(f"ACHTUNG: {rufe['offen']} Stellen sind noch nicht angehört und fehlen hier (Schritt „anhoeren“).")
    if not rang or not rufe["ja"]:
        return "\n".join(aus + ["Noch keine Rufe zum Vergleichen."])
    if einstellungen:
        liste = varianten.get(f"{einstellungen['kanal']}/{einstellungen['verstaerkung']:g}")
        if liste is not None:
            jetzt = {"kanal": einstellungen["kanal"], "verstaerkung": einstellungen["verstaerkung"],
                     "schwelle": einstellungen["schwelle"], "vad": einstellungen["vad_schwelle"]}
            aus += ["", "Zuletzt eingestellt:", "  " + zeile(jetzt | zaehlen(liste, rufe, jetzt["schwelle"], jetzt["vad"]))]

    def empfehlung(e):
        e = mitte(rang, e)
        von, bis = e["bereich"]
        return zeile(e) + (f" (Schwelle {von:.2f} bis {bis:.2f} gleich gut)" if von != bis else "")

    aus += ["", "Am besten, je nachdem, wie viele Fehlauslösungen du hinnimmst:"]
    for titel, grenze in (("gar keine", 0), ("höchstens 1 am Tag", tage), ("höchstens 3 am Tag", 3 * tage)):
        passend = [e for e in rang if e["falsch"] <= grenze]
        aus.append(f"  {titel}:\n    " + (empfehlung(passend[0]) if passend else "nichts gefunden"))
    for name, titel in (("ruhe", "ohne Musik"), ("musik", "mit Musik")):
        n = rang[0][name][1]
        if n < SICHER_AB:
            aus.append(f"Nur {n} Rufe {titel}: Dafür ist das Ergebnis wacklig, ein, zwei Rufe mehr können es drehen.")
    return "\n".join(aus)


def letzte_einstellungen(ereignisse: list[dict]) -> dict | None:
    alle = [e for e in ereignisse if e["art"] == "einstellungen"]
    return alle[-1] if alle else None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ordner", type=Path)
    p.add_argument("schritt", choices=("rechnen", "anhoeren", "ergebnis"))
    p.add_argument("--modell", help="Wake-Word-Modell, falls es am Pi eine eigene .onnx-Datei ist")
    p.add_argument("--verstaerkung", type=float, nargs="+", default=list(VERSTAERKUNGEN))
    p.add_argument("--prozesse", type=int, default=max(1, (os.cpu_count() or 2) * 3 // 8), help="so viele Dateien gleichzeitig")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if not a.ordner.is_dir():
        sys.exit(f"Ordner nicht erreichbar: {a.ordner}")
    ablage = BASIS / "daten" / "mikro_auswertung"
    ereignisse = ereignisse_lesen(a.ordner)
    if a.schritt == "rechnen":
        jetzt = letzte_einstellungen(ereignisse) or {}
        modell = a.modell or jetzt.get("modell") or "hey_jarvis"
        # die am Pi benutzten Verstärkungen immer mit, sonst fehlt der Vergleich
        benutzt = {e["verstaerkung"] for e in ereignisse if e["art"] == "einstellungen"}
        rechnen(a.ordner, ablage, modell, tuple(sorted(set(a.verstaerkung) | benutzt)), a.prozesse)
    elif a.schritt == "anhoeren":
        anhoeren(a.ordner, ablage)
    else:
        varianten, stunden = ergebnisse_laden(ablage)
        datei = ablage / "urteile.json"
        urteile = json.loads(datei.read_text(encoding="utf-8")) if datei.exists() else {"stellen": {}, "marken": {}}
        rufe = rufe_ordnen(varianten, ereignisse, musik_zeiten(a.ordner), urteile)
        print(bericht(varianten, rufe, letzte_einstellungen(ereignisse), stunden, len(list(a.ordner.glob("*/werte.csv")))))


if __name__ == "__main__":
    main()
