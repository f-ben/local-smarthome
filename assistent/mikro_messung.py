"""Mikrofon-Mitschnitt über mehrere Tage, um die besten Einstellungen zu finden (docs/MIKROFON_MESSUNG.md).

Läuft neben dem Assistenten: Der Ton beider Mikrofon-Kanäle kommt so, wie das Mikrofon ihn liefert (ohne
audio.mikro_verstaerkung), als WAV aufs NAS, dazu je Sekunde eine Zeile Messwerte und alles, was der Assistent erkannt hat.
Ausgewertet wird am PC: tests/auswerten_mikro.py.

    <Speicherort>/2026-12-31/13-00-00.wav         16 kHz, 16 bit, zwei Kanäle, je 10 Minuten
    <Speicherort>/2026-12-31/werte.csv            je Sekunde: Pegel, Wake-Word-Score, Zustand, Musik
    <Speicherort>/2026-12-31/ereignisse.jsonl     Einstellungen, Dateien, Wake Word, Fragen, „nicht gehört“

Das NAS darf langsam sein oder fehlen: Geschrieben wird in einem eigenen Thread, der Assistent wartet nie darauf.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from .audio import FRAME, RATE_IN
from .hilfen import befehl_ausfuehren, json_dict, json_schreiben, speicherort

log = logging.getLogger(__name__)

HELFER = "/usr/local/sbin/local-smarthome-musik-einhaengen"
HELFER_ALT = "Der Einhäng-Helfer ist alt oder fehlt – auf dem Pi einmal ausführen: bash musik_einrichten.sh"
EINHAENGEPUNKT = "/mnt/local_smarthome_mikro"      # wie in musik_einhaengen.sh
NAS_ORDNER = "local-smarthome-mikrofon"            # überspringt die Musiksammlung (bibliothek.AUSLASSEN)
FREI_PI, FREI_NAS = 1_000_000_000, 10_000_000_000      # so viel bleibt am Speicherort immer frei
PUFFER = 120 * RATE_IN // FRAME      # so viele Blöcke (2 min, knapp 8 MB) warten im RAM, wenn das NAS hängt
DATEI_S = 600                        # je Datei
SCHREIBEN_S = 10                     # so oft geht der gesammelte Ton aufs NAS
NEUVERSUCH_S = 60                    # nach einem Fehler
LUECKE_S = 0.5                       # fehlt so viel Ton, beginnt eine neue Datei – sonst stimmen die Zeiten darin nicht mehr
MUSIK_ALLE_S = 2
VOR_WAKEWORD_S, VOR_KNOPF_S = 60, 120    # so weit zurück kann der überhörte Ruf liegen
WERTE_KOPF = "zeit;pegel0_db;pegel1_db;score;zustand;spricht;musik;musik_lautstaerke\n"

# „Hey Jarvis, du hast mich nicht gehört“ – nur als ganzer Satz, sonst ist es eine Frage an die KI
NICHT_GEHOERT = re.compile(
    r"^\W*(?:(?:warum|wieso)\s+)?(?:(?:du|er|sie|jarvis|alexa)\s+(?:hast|hat|hattest|hatte)|(?:hast|hat)\s+(?:du|er|sie))\s+"
    r"mich\s+(?:(?:gerade|eben|grad|vorhin|schon|wieder|mal|leider|jetzt|da|auch|einmal|überhaupt|gar)\s+){0,4}"
    r"nicht\s+geh(?:ö|oe)rt(?:\s+(?:gerade|eben|vorhin))?\W*$", re.IGNORECASE)


def in_der_musik(ort: str, freigabe: str) -> bool:
    """Läge der Mitschnitt in der Musiksammlung? Dann spielte „Musik an“ Büroaufnahmen."""
    ort, musik = ort.lower() + "/", freigabe.replace("\\", "/").rstrip("/").lower() + "/"
    return musik != "/" and ort.startswith(musik) and f"/{NAS_ORDNER}/" not in ort


def pegel(ton: np.ndarray) -> float:
    return 20 * float(np.log10(np.sqrt(np.mean(ton.astype(np.float32) ** 2)) / 32768 + 1e-6))


class MikroMessung:
    """aktiv → wartet auf das NAS → schreibt, ohne Ende oder bis die Tage um sind. Nachts (von_uhr/bis_uhr) Pause."""

    def __init__(self, cfg: dict, musik_stand: Callable[[], tuple[bool, int]] = lambda: (False, 0),
                 run: Callable = befehl_ausfuehren, uhr: Callable[[], float] = time.time,
                 eingehaengt: Callable[[str], bool] = os.path.ismount, einhaengepunkt: str = EINHAENGEPUNKT,
                 frei: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free):
        m = cfg["mikro_messung"]
        self.ort = speicherort(m.get("ordner"))
        self.nas = not self.ort or self.ort.startswith("//")
        self.cfg, self.ordner = cfg, Path(einhaengepunkt if self.nas else self.ort)
        self._frei, self._geprueft = frei, False       # geprüft: Speicherort seit dem Start einmal eingehängt
        self.tage, self.max_bytes = float(m["tage"]), int(float(m["max_gb"]) * 1e9)      # 0 = ohne Grenze
        self.von, self.bis = int(m["von_uhr"]), int(m["bis_uhr"])
        self.musik_stand, self.run, self.uhr, self.eingehaengt = musik_stand, run, uhr, eingehaengt
        self._stand = Path(cfg["daten_ordner"]) / "mikro_messung.json"
        self.beginn = self._beginn_laden()
        self.zustand, self.fehler, self.bytes = "wartet", "", 0
        self._q: queue.Queue = queue.Queue(maxsize=PUFFER)
        self._an = False                  # nimmt gerade Ton an (nur dann füllt sich der Puffer)
        self._stopp = threading.Event()
        self._verloren = 0
        self._neu_ab = 0.0                # nach einem Fehler erst dann wieder
        self._eingestellt = False         # stehen die Einstellungen dieses Starts schon in ereignisse.jsonl?
        self._offen: list[dict] = []      # Ereignisse, die noch nicht auf dem NAS sind
        self._wav: wave.Wave_write | None = None
        self._wav_beginn = self._wav_ende = 0.0
        self._wav_name = ""
        self._bloecke: list[np.ndarray] = []
        self._zeilen: list[str] = []
        self._sekunde: dict | None = None
        self._musik, self._musik_zeit = (False, 0), float("-inf")
        self._live: tuple[float, str, bool] = (0.0, "bereit", False)      # Score, Zustand, spricht – aus der Hauptschleife

    # ------------------------------------------------------------ aus dem Assistenten (dürfen nie warten)

    def ton(self, indata: np.ndarray):
        """Aus dem Ton-Callback: der unveränderte Block aller Kanäle."""
        if not self._an:
            return
        try:
            self._q.put_nowait((self.uhr(), indata[:, :2].copy()))
        except queue.Full:
            self._verloren += 1

    def live(self, score: float, zustand: str, spricht: bool):
        """Je Block aus der Hauptschleife. Der höchste Score zählt, bis die Sekunde geschrieben ist."""
        self._live = (max(score, self._live[0]), zustand, spricht)

    def ereignis(self, art: str, **daten):
        if self._an:
            self._offen.append({"zeit": round(self.uhr(), 2), "art": art, **daten})

    def nicht_gehoert(self, bis: float | None = None, quelle: str = "sprache") -> bool:
        """„Du hast mich nicht gehört“: die Zeit davor markieren. False = es läuft gerade kein Mitschnitt."""
        if self.zustand != "läuft":
            return False
        bis = self.uhr() if bis is None else bis
        self.ereignis("nicht_gehoert", quelle=quelle, bis=round(bis, 2),
                      von=round(bis - (VOR_KNOPF_S if quelle == "knopf" else VOR_WAKEWORD_S), 2))
        log.info("Mikrofon-Mitschnitt: „nicht gehört“ markiert (%s)", quelle)
        return True

    def status(self) -> dict:
        return {"zustand": self.zustand, "fehler": self.fehler, "ort": self.ort, "gb": round(self.bytes / 1e9, 2),
                "max_gb": round(self.max_bytes / 1e9, 1), "beginn": self.beginn,
                "ende": self._ende(), "von_uhr": self.von, "bis_uhr": self.bis}

    def _ende(self) -> float | None:
        """None = läuft, bis man ihn ausschaltet."""
        return self.beginn + self.tage * 86400 if self.tage > 0 else None

    def _voll(self) -> bool:
        return 0 < self.max_bytes <= self.bytes

    # ------------------------------------------------------------ Ablauf

    def starten(self):
        threading.Thread(target=self._lauf, name="mikro-messung", daemon=True).start()

    def beenden(self, warten: float = 5.0):
        """Beim Beenden des Assistenten: den Rest noch schreiben."""
        self._stopp.set()
        for t in threading.enumerate():
            if t.name == "mikro-messung":
                t.join(warten)

    def _beginn_laden(self) -> float:
        """Der Beginn überlebt Neustarts, sonst finge die Woche jedes Mal von vorn an."""
        try:
            beginn = float((json_dict(self._stand.read_text(encoding="utf-8")) or {})["beginn"])
        except (OSError, KeyError, TypeError, ValueError):
            beginn = self.uhr()
            try:
                json_schreiben(self._stand, {"beginn": beginn})
            except OSError as e:
                log.warning("Mikrofon-Mitschnitt: Beginn nicht gespeichert: %s", e)
        return beginn

    def _lauf(self):
        while not self._stopp.is_set():
            try:
                self.takt()
            except Exception as e:  # noqa: BLE001
                self._stoerung(e)
            if self.zustand == "fertig":
                return
            self._stopp.wait(1.0 if self._an else 5.0)
        try:
            self.takt()
            self._schliessen()
        except Exception as e:  # noqa: BLE001
            log.warning("Mikrofon-Mitschnitt: Ende nicht mehr geschrieben: %s", e)

    def takt(self):
        """Einmal je Sekunde: Zustand prüfen, dann alles Gesammelte verarbeiten."""
        jetzt = self.uhr()
        ende = self._ende()
        if ende is not None and jetzt >= ende:
            self._verarbeiten()
            self._schliessen()
            self._wechsel("fertig")
            if self.nas:
                self.run(["sudo", "-n", HELFER, "mikro-aushaengen"], 30)
            return
        if jetzt < self._neu_ab:
            return
        if not self._in_der_zeit(jetzt):
            self._verarbeiten()
            self._schliessen()
            self._wechsel("pause")
            return
        if not self._an:
            self._einhaengen()
            self.bytes = sum(d.stat().st_size for d in self.ordner.glob("*/*.wav"))
            self._an = True
            if not self._eingestellt:
                self._eingestellt = True
                self._einstellungen()
        frei = FREI_NAS if self.nas else FREI_PI
        if self._frei(self.ordner) < frei:
            raise OSError(f"{'Auf dem NAS' if self.nas else f'In {self.ordner}'} ist weniger als {frei // 10**9} GB frei")
        self._verarbeiten()
        self._wechsel("voll" if self._voll() else "läuft")

    def _in_der_zeit(self, jetzt: float) -> bool:
        stunde = datetime.fromtimestamp(jetzt).hour
        if self.von == self.bis % 24:
            return True
        return self.von <= stunde < self.bis if self.von < self.bis else stunde >= self.von or stunde < self.bis

    def _wechsel(self, zustand: str):
        self._an = zustand in ("läuft", "voll")
        self.fehler = ""
        if zustand == self.zustand:
            return
        self.zustand = zustand
        grenze = f" von {self.max_bytes / 1e9:.0f}" if self.max_bytes else ""
        text = {"läuft": f"läuft, bisher {self.bytes / 1e9:.1f}{grenze} GB",
                "voll": "Speichergrenze erreicht – nur noch Messwerte, kein Ton mehr",
                "pause": f"Pause bis {self.von} Uhr", "fertig": "fertig, die eingestellten Tage sind um"}[zustand]
        log.info("Mikrofon-Mitschnitt: %s", text)

    def _einhaengen(self):
        if not self.nas:
            if not self.ordner.parent.is_dir():        # z. B. USB-Laufwerk nicht da
                raise OSError(f"Den Ordner {self.ordner.parent} gibt es nicht")
            self.ordner.mkdir(exist_ok=True)
            return
        if self._geprueft and self.eingehaengt(str(self.ordner)):
            return
        if in_der_musik(self.ort, str(self.cfg.get("musik", {}).get("freigabe") or "")):
            raise OSError("Der Speicherort liegt im Musikordner, die Aufnahmen kämen in die Musiksammlung. Bitte einen anderen wählen")
        # Nach dem Start immer fragen: Hängt noch der alte Speicherort, wechselt der Helfer
        rc, aus = self.run(["sudo", "-n", HELFER, "mikro-einhaengen", *([self.ort] if self.ort else [])], 90)
        if rc != 0 and ("Aufruf:" in aus or "not found" in aus):
            raise OSError(HELFER_ALT)
        # Ohne NAS nie weiterschreiben: Der Ordner läge dann auf dem kleinen Speicher des Pi
        if rc != 0 or not self.eingehaengt(str(self.ordner)):
            raise OSError(aus.strip()[-300:] or "NAS-Ordner nicht eingehängt")
        m = re.search(r"^OK: (//.+)$", aus, re.MULTILINE)
        if self.ort and (m is None or m.group(1).strip() != self.ort):     # kennt die Angabe noch nicht
            raise OSError(HELFER_ALT)
        self._geprueft = True
        if m:
            self.ort = m.group(1).strip()              # für die Anzeige: der Ordner neben der Musik

    def _stoerung(self, e: Exception):
        text = str(e) or type(e).__name__
        if text != self.fehler:
            log.warning("Mikrofon-Mitschnitt gestört, neuer Versuch jede Minute: %s", text)
        self.zustand, self.fehler, self._an = "fehler", text, False
        self._neu_ab = self.uhr() + NEUVERSUCH_S
        self._q = queue.Queue(maxsize=PUFFER)
        self._bloecke, self._zeilen, self._sekunde = [], [], None
        wav, self._wav = self._wav, None
        if wav is not None:
            try:
                wav.close()
            except Exception:  # noqa: BLE001
                log.debug("Mitschnitt-Datei nicht sauber geschlossen", exc_info=True)

    # ------------------------------------------------------------ Schreiben (nur im eigenen Thread)

    def _verarbeiten(self):
        for _ in range(self._q.qsize()):
            zeit, block = self._q.get_nowait()
            self._messwert(zeit, block)
            if not self._voll():
                self._aufnehmen(zeit, block)
            elif self._wav is not None:
                self._wav_schliessen()
        if self._verloren:
            n, self._verloren = self._verloren, 0
            log.warning("Mikrofon-Mitschnitt: NAS zu langsam, %.1f s Ton fehlen", n * FRAME / RATE_IN)
        if len(self._bloecke) * FRAME / RATE_IN >= SCHREIBEN_S:
            self._ton_schreiben()
        if len(self._zeilen) >= SCHREIBEN_S:
            self._texte_schreiben()

    def _aufnehmen(self, zeit: float, block: np.ndarray):
        beginn = zeit - len(block) / RATE_IN          # zeit = der Block ist fertig
        if self._wav is not None and (abs(beginn - self._wav_ende) > LUECKE_S or beginn - self._wav_beginn >= DATEI_S):
            self._wav_schliessen()
        if self._wav is None:
            t = datetime.fromtimestamp(beginn)
            datei = self._tagesordner(beginn) / f"{t:%H-%M-%S}.wav"
            if datei.exists():                          # zweimal in einer Sekunde: nie etwas überschreiben
                datei = datei.with_name(f"{t:%H-%M-%S}-{t.microsecond // 1000:03d}.wav")
            self._wav = wave.open(str(datei), "wb")
            self._wav.setnchannels(block.shape[1])
            self._wav.setsampwidth(2)
            self._wav.setframerate(RATE_IN)
            self._wav_beginn = self._wav_ende = beginn
            self._wav_name = datei.name
            self._offen.append({"zeit": round(beginn, 3), "art": "datei", "name": datei.name})
        self._bloecke.append(block)
        self._wav_ende += len(block) / RATE_IN          # nach Abtastwerten: Die Ankunft der Blöcke schwankt

    def _ton_schreiben(self):
        if self._wav is None or not self._bloecke:
            return
        roh = np.concatenate(self._bloecke).tobytes()
        self._bloecke = []
        self._wav.writeframes(roh)                      # trägt auch die neue Länge ein: nach Stromausfall bleibt sie lesbar
        self.bytes += len(roh)

    def _wav_schliessen(self):
        self._ton_schreiben()
        wav, self._wav = self._wav, None
        if wav is not None:
            wav.close()

    def _messwert(self, zeit: float, block: np.ndarray):
        s = self._sekunde
        if s is not None and int(zeit) != s["zeit"]:
            self._sekunde_fertig()
            s = None
        if s is None:
            s = self._sekunde = {"zeit": int(zeit), "bloecke": []}
        s["bloecke"].append(block)

    def _sekunde_fertig(self):
        s, self._sekunde = self._sekunde, None
        if s is None:
            return
        ton = np.concatenate(s["bloecke"])
        db = [f"{pegel(ton[:, k]):.1f}" for k in range(ton.shape[1])] + [""]
        score, zustand, spricht = self._live
        self._live = (0.0, zustand, spricht)
        if self.uhr() - self._musik_zeit >= MUSIK_ALLE_S:
            self._musik, self._musik_zeit = self.musik_stand(), self.uhr()
        self._zeilen.append(f"{s['zeit']};{db[0]};{db[1]};{score:.2f};{zustand};{int(spricht)};{int(self._musik[0])};{self._musik[1]}\n")

    def _texte_schreiben(self):
        ordner = self._tagesordner(self.uhr())
        if self._zeilen:
            datei = ordner / "werte.csv"
            neu = not datei.exists()
            with datei.open("a", encoding="utf-8", newline="") as f:
                f.write((WERTE_KOPF if neu else "") + "".join(self._zeilen))
            self._zeilen = []
        offen = self._offen[:]
        if offen:
            with (ordner / "ereignisse.jsonl").open("a", encoding="utf-8", newline="") as f:
                f.write("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in offen))
            del self._offen[:len(offen)]                # was inzwischen dazukam, bleibt für das nächste Mal

    def _schliessen(self):
        if self._wav is None and not self._zeilen and not self._offen and self._sekunde is None:
            return
        self._sekunde_fertig()
        self._wav_schliessen()
        self._texte_schreiben()

    def _tagesordner(self, zeit: float) -> Path:
        ordner = self.ordner / f"{datetime.fromtimestamp(zeit):%Y-%m-%d}"
        ordner.mkdir(exist_ok=True)
        return ordner

    def _einstellungen(self):
        """Womit gerade gehört wird: Die Auswertung vergleicht alles andere damit. aufnahme (Geräuschfilter, Ende nach Stille …)
        ganz, damit man später sieht, ab wann er anders aufgehört hat zuzuhören."""
        a, w, m = self.cfg["audio"], self.cfg["wakeword"], self.cfg.get("musik", {})
        self.ereignis("einstellungen", modell=str(w["modell"]), schwelle=float(w["schwelle"]),
                      vad_schwelle=float(w.get("vad_schwelle", 0) or 0), kanal=int(a["kanal"]),
                      verstaerkung=float(a.get("mikro_verstaerkung", 1.0)), mono=bool(m.get("mono")),
                      aufnahme=dict(self.cfg["aufnahme"]))


def erstellen(cfg: dict, musik_stand: Callable[[], tuple[bool, int]]) -> MikroMessung | None:
    """None = ausgeschaltet. Dann wird auch der gemerkte Beginn vergessen: Beim nächsten Einschalten zählen die Tage neu."""
    if cfg.get("mikro_messung", {}).get("aktiv"):
        return MikroMessung(cfg, musik_stand)
    (Path(cfg["daten_ordner"]) / "mikro_messung.json").unlink(missing_ok=True)
    return None
