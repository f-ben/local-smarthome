"""Hört die XVF3800 das Wake Word bei Musik? Misst beide Mikrofon-Kanäle: in Ruhe, bei Stereo- und bei Mono-Musik.

Läuft auf dem Pi, der Assistent muss dafür aus sein (sonst hält er die Musik an):
    sudo systemctl stop local-smarthome
    .venv/bin/python tests/messen_mikro.py                 Radio, Lautstärke 100 %
    .venv/bin/python tests/messen_mikro.py --quelle /mnt/local_smarthome_musik/lied.mp3 --lautstaerke 60
    sudo systemctl start local-smarthome

Ändert keine Einstellung, liest von der XVF3800 nur. Der Ton bleibt im Arbeitsspeicher und wird nicht gespeichert."""
import argparse
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistent.audio import FRAME, RATE_IN  # noqa: E402

VORLAUF_S = 8          # nur Musik: Die Echounterdrückung braucht ein paar Sekunden, danach wird der Rest gemessen
RUHE_AB_S = 5          # ab hier zählt der Pegel ohne Sprache
FENSTER_S = 4          # je Aufruf „jetzt sprechen“
PHASEN = (("Ruhe", None), ("Musik stereo", "stereo"), ("Musik mono", "mono"))
# Name: (Ressource, Befehl, Anzahl, Typ) aus Seeeds xvf_host.py
REGISTER = {"VERSION": (48, 0, 3, "B"), "AEC_AECCONVERGED": (33, 3, 1, "i"), "AEC_ASROUTONOFF": (33, 35, 1, "i"),
            "AUDIO_MGR_OP_L": (35, 15, 2, "B"), "AUDIO_MGR_OP_R": (35, 19, 2, "B"), "AUDIO_MGR_REF_GAIN": (35, 1, 1, "f"),
            "AUDIO_MGR_SYS_DELAY": (35, 26, 1, "i"), "PP_ECHOONOFF": (17, 23, 1, "i"), "PP_DTSENSITIVE": (17, 31, 1, "i")}


def register_lesen(dev, name: str) -> list:
    """Einen Wert lesen (nie schreiben). Das erste Byte der Antwort ist der Status, 64 heißt „gleich nochmal“."""
    ressource, befehl, anzahl, typ = REGISTER[name]
    muster = f"<{anzahl}{typ}"
    for _ in range(50):
        antwort = bytes(dev.ctrl_transfer(0xC0, 0, 0x80 | befehl, ressource, struct.calcsize(muster) + 1, 2000))
        if antwort[0] == 0:
            return [round(w, 3) for w in struct.unpack(muster, antwort[1:])]
        if antwort[0] != 64:
            raise OSError(f"Status {antwort[0]}")
        time.sleep(0.01)
    raise OSError("keine Antwort")


def pegel(ton: np.ndarray) -> float:
    return 20 * float(np.log10(np.sqrt(np.mean(ton.astype(np.float64) ** 2)) / 32768 + 1e-9))


def werte(ton: np.ndarray, modell, vad=None, vad_schwelle: float = 0.0) -> list[float]:
    """Wake-Word-Score je 80 ms. Mit vad: Sprachprüfung wie in openWakeWord (0,40 bis 0,56 s vorher)."""
    aus, stimme = [], []
    for i in range(0, len(ton) - FRAME + 1, FRAME):
        block = ton[i:i + FRAME]
        score = float(max(modell.predict(block).values()))
        if vad is not None:
            stimme.append(float(vad.predict(block, 640)))
            if max(stimme[-7:-4], default=0.0) < vad_schwelle:
                score = 0.0
        aus.append(score)
    return aus


def beste_je_aufruf(scores: list[float], aufrufe: int) -> list[float]:
    """Höchster Score in jedem Sprechfenster."""
    je_s = RATE_IN / FRAME
    return [round(max(scores[int((VORLAUF_S + n * FENSTER_S) * je_s):int((VORLAUF_S + (n + 1) * FENSTER_S) * je_s)],
                      default=0.0), 2) for n in range(aufrufe)]


def aufnehmen(name: str, aufrufe: int, wort: str) -> np.ndarray:
    import sounddevice as sd

    bloecke = []
    print(f"\n== {name}: {VORLAUF_S} s bitte still sein")
    with sd.InputStream(samplerate=RATE_IN, channels=2, dtype="int16", blocksize=FRAME,
                        callback=lambda daten, *_: bloecke.append(daten.copy())):
        time.sleep(VORLAUF_S)
        for n in range(aufrufe):
            print(f"   {n + 1}/{aufrufe}  JETZT: „{wort}“", flush=True)
            time.sleep(FENSTER_S)
    return np.concatenate(bloecke)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quelle", default="http://mp3.ffh.de/radioffh/hqlivestream.aac", help="Radio-Adresse oder Musikdatei")
    p.add_argument("--lautstaerke", type=int, default=100, help="Musik in Prozent, wie in der App")
    p.add_argument("--aufrufe", type=int, default=4, help="so oft das Wake Word je Durchgang sagen")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if subprocess.run(["systemctl", "is-active", "-q", "local-smarthome"]).returncode == 0:
        sys.exit("Der Assistent läuft noch. Erst: sudo systemctl stop local-smarthome")

    from openwakeword.model import Model
    from openwakeword.vad import VAD

    from assistent import config
    from assistent.musik import mpv_lautstaerke

    w = config.laden()["wakeword"]
    schwelle, vad_schwelle = w["schwelle"], float(w.get("vad_schwelle", 0) or 0)
    print(f"Wake Word {w['modell']}, Schwelle {schwelle}, vad_schwelle {vad_schwelle}, Musik {a.lautstaerke} %")
    try:
        import usb.core

        dev = usb.core.find(idVendor=0x2886, idProduct=0x001A)
    except Exception as e:  # noqa: BLE001
        dev = None
        print("USB:", e)

    def zeigen(namen):
        for name in namen if dev is not None else ():
            try:
                print(f"   {name}: {register_lesen(dev, name)}")
            except Exception as e:  # noqa: BLE001
                print(f"   {name}: nicht lesbar ({e})")

    zeigen(REGISTER)
    aufnahmen = []
    for name, kanaele in PHASEN:
        spieler = None
        if kanaele:
            spieler = subprocess.Popen(["mpv", "--no-video", "--no-terminal", "--no-config", "--ao=pipewire", "--volume-max=100",
                                        f"--volume={mpv_lautstaerke(a.lautstaerke)}", f"--audio-channels={kanaele}", a.quelle])
            time.sleep(4)
        try:
            ton = aufnehmen(name, a.aufrufe, w["modell"].replace("_", " "))
            if spieler:
                zeigen(["AEC_AECCONVERGED"])
                if spieler.poll() is not None:
                    print("   ACHTUNG: Die Musik lief nicht durch – dieser Durchgang zählt nicht.")
        finally:
            if spieler:
                spieler.terminate()
                spieler.wait(5)
        aufnahmen.append((name, ton))

    print("\nRechne …\n")
    for name, ton in aufnahmen:
        for kanal in (0, 1):
            t = ton[:, kanal]
            roh = beste_je_aufruf(werte(t, Model(wakeword_models=[w["modell"]], inference_framework="onnx")), a.aufrufe)
            zeile = (f"{name:13} Kanal {kanal}: Rest ohne Sprache {pegel(t[RUHE_AB_S * RATE_IN:VORLAUF_S * RATE_IN]):4.0f} dB · "
                     f"erkannt {sum(s >= schwelle for s in roh)}/{a.aufrufe} {roh}")
            if vad_schwelle > 0:
                mit = beste_je_aufruf(werte(t, Model(wakeword_models=[w["modell"]], inference_framework="onnx"), VAD(),
                                            vad_schwelle), a.aufrufe)
                zeile += f" · mit vad_schwelle {sum(s >= schwelle for s in mit)}/{a.aufrufe} {mit}"
            print(zeile, flush=True)


if __name__ == "__main__":
    main()
