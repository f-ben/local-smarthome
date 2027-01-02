"""Wake Word, Sprachaufnahme mit Pausenerkennung und Spracherkennung (STT)."""
from __future__ import annotations

import copy
import io
import json
import logging
import re
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

from .audio import FRAME, RATE_IN

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- Pegel (nur fürs Log, der Ton selbst wird nie gespeichert)

def pegel_db(frame: np.ndarray) -> float:
    """Lautstärke in dB: 0 = Vollausschlag, −90 = nichts."""
    rms = float(np.sqrt(np.mean(np.asarray(frame, dtype=np.float32) ** 2))) if len(frame) else 0.0
    return max(-90.0, 20 * float(np.log10(rms / 32768 + 1e-9)))


def pegel_bereich(bloecke: list[np.ndarray]) -> tuple[float, float]:
    """(Grundgeräusch, lauteste Stelle) in dB. Grundgeräusch: das leiseste Zehntel – auch wer durchredet, macht kleine Pausen."""
    werte = [pegel_db(b) for b in bloecke] or [-90.0]
    return float(np.percentile(werte, 10)), max(werte)


def geraeusch_hinweis(sprache_s: float, text: str, hoechstdauer: bool) -> str:
    """Passt zu viel „Sprache“ zu wenig Text, hielt ein Geräusch die Aufnahme offen (Log vom 31.12.2026: 10,6 s, verstanden nur
    „Hey Travis.“). Langsam gesprochen sind es noch gut 1,5 Wörter je Sekunde. "" = unauffällig."""
    if sprache_s >= 4 and len(text.split()) < 0.7 * sprache_s:
        return (f"Vermutlich Dauergeräusch: {sprache_s:.1f}s als Sprache erkannt, verstanden "
                + (f"nur {text.strip()!r}" if text.strip() else "nichts"))
    return "Aufnahme lief bis zur Höchstdauer – das Ende der Frage kann fehlen" if hoechstdauer else ""


class PegelWaechter:
    """Meldet im Log, wenn es im Raum dauerhaft lauter oder leiser wird – daran sieht man, seit wann ein Geräusch da ist."""

    FENSTER = 60 * RATE_IN // FRAME      # eine Minute
    SPRUNG_DB = 6.0

    def __init__(self):
        self._werte: list[float] = []
        self._gemeldet: float | None = None

    def feed(self, db: float):
        self._werte.append(db)
        if len(self._werte) < self.FENSTER:
            return
        grund, self._werte = float(np.percentile(self._werte, 10)), []
        alt = self._gemeldet
        if alt is not None and abs(grund - alt) < self.SPRUNG_DB:
            return
        self._gemeldet = grund
        if alt is None:
            log.info("Mikrofon: Grundgeräusch %.0f dB", grund)
        else:
            log.info("Mikrofon: Grundgeräusch jetzt %.0f dB (vorher %.0f dB) – es ist %s geworden", grund, alt,
                     "lauter" if grund > alt else "leiser")


# ---------------------------------------------------------------- Wake Word

class WakeWord:
    _fast = 0.0            # höchster Score seit dem letzten Anstieg, der nicht gereicht hat
    _fast_sperre = 0.0

    def __init__(self, modell: str, schwelle: float = 0.5, vad_schwelle: float = 0.0):
        from openwakeword.model import Model
        from openwakeword.utils import download_models

        ist_datei = Path(modell).suffix in (".onnx", ".tflite") and Path(modell).exists()
        # Lädt die Feature-Modelle (und ggf. das benannte Wake-Word-Modell) nur, wenn sie fehlen.
        # Achtung: eine leere Liste würde ALLE Modelle laden, daher ein Platzhaltername.
        download_models([modell] if not ist_datei else ["__nur_basis__"])
        kwargs = {"wakeword_models": [modell], "inference_framework": "onnx"}
        if vad_schwelle > 0:
            kwargs["vad_threshold"] = vad_schwelle
        self.modell = Model(**kwargs)
        self.schwelle = schwelle
        self._sperre_bis = 0.0
        log.info("Wake Word geladen: %s (Schwelle %.2f)", modell, schwelle)

    def pruefen(self, frame: np.ndarray) -> float:
        """Gibt den höchsten Score zurück (0..1)."""
        werte = self.modell.predict(frame)
        return max(werte.values()) if werte else 0.0

    def erkannt(self, frame: np.ndarray) -> bool:
        score = self.pruefen(frame)
        self.letzter_score = score
        if score >= self.schwelle and time.monotonic() >= self._sperre_bis:
            log.info("Wake Word erkannt (Score %.2f)", score)
            self._sperre_bis = time.monotonic() + 1.5
            self._fast = 0.0
            return True
        self._fast_melden(score)
        return False

    def _fast_melden(self, score: float):
        """„Er hört mich nicht“: War das Wort fast erkannt, steht es im Log – höchstens alle 5 s (Fernseher)."""
        jetzt = time.monotonic()
        if jetzt < self._sperre_bis:
            return
        if score >= 0.6 * self.schwelle:
            self._fast = max(self._fast, score)
        elif self._fast and score < 0.3 * self.schwelle:
            if jetzt >= self._fast_sperre:
                log.info("Wake Word fast erkannt (Score %.2f, nötig %.2f)", self._fast, self.schwelle)
                self._fast_sperre = jetzt + 5
            self._fast = 0.0

    def zuruecksetzen(self):
        self._fast = 0.0
        self.modell.reset()


# ---------------------------------------------------------------- Aufnahme

class SprachPruefung:
    """Sagt je Frame, wie wahrscheinlich darin gesprochen wird (0..1). Rechnet mit Silero, dem Sprachmodell, das openWakeWord für
    „Nur bei Sprache auslösen“ mitbringt. Anders als webrtcvad hält es Klappern, Tastatur und Lüfter nicht für Sprache; reden andere
    im Raum, ist das für beide Sprache."""

    TEIL = 640   # 40 ms

    def __init__(self, vad):
        self.vad = copy.copy(vad)   # Modell mitbenutzen, aber ein eigenes Gedächtnis führen
        self.zuruecksetzen()

    def zuruecksetzen(self):
        self.vad.reset_states()

    def __call__(self, frame: np.ndarray) -> float:
        return float(self.vad.predict(frame, self.TEIL))


def sprachpruefung_laden(aufnahme: dict, wakeword=None) -> SprachPruefung | None:
    """None = der einfache Filter (webrtcvad) entscheidet: so eingestellt, oder das Modell fehlt."""
    if aufnahme.get("sprachpruefung", "genau") != "genau":
        return None
    try:
        vad = getattr(getattr(wakeword, "modell", None), "vad", None)   # schon geladen, wenn wakeword.vad_schwelle > 0
        if vad is None:
            from openwakeword.vad import VAD

            vad = VAD()
        return SprachPruefung(vad)
    except Exception as e:  # noqa: BLE001
        log.warning("Genaue Spracherkennung fürs Satzende geht nicht (%s) – nehme den einfachen Geräuschfilter", e)
        return None


class Aufnahme:
    """Nimmt eine Äußerung auf: startet bei Sprache, endet nach Stille.

    feed() liefert: 'warten', 'aufnahme', 'fertig', 'timeout' oder 'leer' (nur Geräusch, kaum Sprache).
    """

    MIN_SPRACHE_MS = 400
    WAKE_MIT_BEFEHL_MS = 1100  # so viel Sprache im Vorlauf = Wake Word UND Befehl ("Alexa, Licht an")

    def __init__(self, vad_modus: int = 2, stille_ende_ms: int = 800, max_sekunden: float = 15,
                 pruefung: SprachPruefung | None = None, sprache_ab: float = 0.4):
        import webrtcvad

        self.vad = webrtcvad.Vad(vad_modus)
        self.pruefung, self.sprache_ab = pruefung, sprache_ab
        self.stille_ende_ms = stille_ende_ms
        self.max_frames = int(max_sekunden * RATE_IN / FRAME)
        self.starten(5.0)

    def starten(self, start_timeout: float, ignorieren: int = 0, mindest_start: int = 1,
                vorlauf: list[np.ndarray] | None = None):
        """ignorieren: so viele Frames zählen nicht als Sprache (eigener Signalton), bleiben aber in der Aufnahme.
        vorlauf: die Frames bis zur Wake-Word-Erkennung. Dann läuft die Aufnahme sofort – wer in einem Atemzug
        weiterredet ("Alexa wann wurde …"), verliert kein Wort, und wer nach dem Wake Word eine Pause macht,
        hat bis start_timeout Zeit."""
        if self.pruefung is not None:
            self.pruefung.zuruecksetzen()
        self.start_timeout = start_timeout
        self.mindest_start = max(1, mindest_start)
        self._folge = 0
        self.t0 = time.monotonic()
        self.vorlauf: deque[np.ndarray] = deque(maxlen=4)
        self.bloecke: list[np.ndarray] = []
        self.gestartet = False
        self.stille_ms = 0
        self.sprache_ms = 0
        self.ignorieren = ignorieren
        self.mit_wake = bool(vorlauf)
        self.frames_vorab = len(vorlauf or [])
        self.ende = ""             # warum sie zu Ende ging, für Log und Mitschnitt
        self.hoechstdauer = False  # endete erst, weil die Höchstdauer erreicht war
        self.nach_sprache_ms = 0   # Sprache nach der Erkennung
        self.vor_sprache_ms = 0    # Sprache im Vorlauf (Wake Word + evtl. schon der Befehl)
        if vorlauf:
            self.gestartet = True
            self.bloecke = list(vorlauf)
            for f in vorlauf:
                if self._ist_sprache(f):
                    self.vor_sprache_ms += 80
                    self.stille_ms = 0
                else:
                    self.stille_ms += 80
            self.sprache_ms = self.vor_sprache_ms

    def _befehl_gehoert(self) -> bool:
        """Mit Wake Word: Wurde schon mehr gesagt als nur das Wake Word?"""
        return self.nach_sprache_ms >= 160 or self.vor_sprache_ms >= self.WAKE_MIT_BEFEHL_MS

    def vorab_moeglich(self, ab_ms: int) -> bool:
        """Lohnt es, die Spracherkennung schon jetzt zu starten? Es wurde etwas gesagt, und seit ab_ms ist Stille."""
        # Nach dem Wake Word zählen die ersten ~160 ms Stille noch als Sprache (Nachhall des VAD) – das ist noch kein
        # Befehl. Sonst würde schon das nackte Wake Word erkannt und gleich wieder verworfen.
        befehl = self.nach_sprache_ms >= 320 or self.vor_sprache_ms >= self.WAKE_MIT_BEFEHL_MS
        return (ab_ms > 0 and self.gestartet and self.stille_ms >= ab_ms and self.sprache_ms >= self.MIN_SPRACHE_MS
                and (not self.mit_wake or befehl))

    def abgelaufen(self) -> bool:
        wartet = not self.gestartet or (self.mit_wake and not self._befehl_gehoert())
        return wartet and time.monotonic() - self.t0 > self.start_timeout

    def _ist_sprache(self, frame: np.ndarray) -> bool:
        if self.pruefung is not None:
            try:
                return self.pruefung(frame) >= self.sprache_ab
            except Exception as e:  # noqa: BLE001
                log.warning("Genaue Spracherkennung fürs Satzende ausgefallen (%s) – nehme den einfachen Geräuschfilter", e)
                self.pruefung = None
        teil = 320  # 20 ms
        treffer = 0
        for i in range(0, FRAME, teil):
            if self.vad.is_speech(frame[i : i + teil].tobytes(), RATE_IN):
                treffer += 1
        return treffer >= 2

    def feed(self, frame: np.ndarray) -> str:
        sprache = self._ist_sprache(frame)
        if self.ignorieren > 0:  # eigener Signalton: zählt nicht, bleibt aber in der Aufnahme
            self.ignorieren -= 1
            if self.gestartet:
                self.bloecke.append(frame)
                return "aufnahme"
            self.vorlauf.append(frame)
            return "warten"
        if not self.gestartet:
            self.vorlauf.append(frame)
            self._folge = self._folge + 1 if sprache else 0
            if self._folge >= self.mindest_start:
                self.gestartet = True
                self.bloecke = list(self.vorlauf)
                self.sprache_ms = 80 * self._folge
                return "aufnahme"
            if time.monotonic() - self.t0 > self.start_timeout:
                return "timeout"
            return "warten"

        self.bloecke.append(frame)
        if sprache:
            self.stille_ms = 0
            self.sprache_ms += 80
            if self.mit_wake:
                self.nach_sprache_ms += 80
        else:
            self.stille_ms += 80
        if len(self.bloecke) >= self.max_frames:
            self.hoechstdauer = True
            return self._ende("die Höchstdauer")
        if self.mit_wake and not self._befehl_gehoert():
            # bisher nur das Wake Word: auf den Befehl warten (Pause nach dem Piep ist erlaubt)
            return "timeout" if time.monotonic() - self.t0 > self.start_timeout else "aufnahme"
        if self.stille_ms >= self.stille_ende_ms:
            return self._ende(f"{self.stille_ms / 1000:.1f}s Pause")
        return "aufnahme"

    def _ende(self, grund: str) -> str:
        """Schließt die Aufnahme ab und protokolliert, woraus sie bestand (zur Suche nach Wartezeiten)."""
        status = "fertig" if self.sprache_ms >= self.MIN_SPRACHE_MS else "leer"
        self.ende = grund
        sekunden = FRAME / RATE_IN
        # Weicht die Uhr deutlich vom Ton ab, kommt der Pi mit dem Verarbeiten nicht hinterher.
        # "Als Sprache erkannt" weit über der Sprechzeit heißt: Geräusche halten die Aufnahme offen.
        log.info("Aufnahme %s nach %.1fs: %.1fs Ton (davon %.1fs vor der Erkennung), %.1fs als Sprache erkannt, "
                 "Ende durch %s · Grundgeräusch %.0f dB, lauteste Stelle %.0f dB", status, time.monotonic() - self.t0,
                 len(self.bloecke) * sekunden, self.frames_vorab * sekunden, self.sprache_ms / 1000, grund,
                 *pegel_bereich(self.bloecke))
        return status

    @property
    def audio(self) -> np.ndarray:
        return np.concatenate(self.bloecke) if self.bloecke else np.zeros(0, dtype=np.int16)


# ---------------------------------------------------------------- Spracherkennung

# Typische Whisper-Halluzinationen bei Stille/Rauschen im Deutschen
_HALLUZINATIONEN = re.compile(
    r"untertitel|amara\.org|im auftrag des zdf|fürs zuschauen|für's zuschauen|abonnieren|"
    r"bis zum nächsten mal|swr 20\d\d|copyright",
    re.IGNORECASE,
)


def _als_wav(pcm: np.ndarray) -> bytes:
    puffer = io.BytesIO()
    with wave.open(puffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE_IN)
        w.writeframes(pcm.astype(np.int16).tobytes())
    return puffer.getvalue()


class VorabErkennung:
    """Spracherkennung, die schon in der Sprechpause läuft, während die Aufnahme noch auf ihr Ende wartet.
    Kommt danach keine Sprache mehr dazu, ist das Ergebnis dasselbe – und schon (fast) fertig."""

    def __init__(self, stt, pcm: np.ndarray, sprache_ms: int):
        self.sprache_ms = sprache_ms     # so viel Sprache war drin – kommt mehr dazu, gilt das Ergebnis nicht
        self.t0 = time.monotonic()
        self._fertig = threading.Event()
        self.text: str | None = None
        self.fehler: Exception | None = None
        threading.Thread(target=self._lauf, args=(stt, pcm), name="stt-vorab", daemon=True).start()

    def _lauf(self, stt, pcm):
        try:
            self.text = stt.transkribieren(pcm)
        except Exception as e:  # noqa: BLE001
            self.fehler = e
        finally:
            self._fertig.set()

    def ergebnis(self, timeout: float = 60) -> str | None:
        """Text, oder None, wenn es nicht geklappt hat (dann normal erkennen)."""
        if not self._fertig.wait(timeout) or self.fehler is not None:
            if self.fehler is not None:
                log.warning("Vorab-Erkennung fehlgeschlagen (%s) – erkenne neu", self.fehler)
            return None
        return self.text


def bereinigen(text: str) -> str:
    text = (text or "").strip()
    if not text or _HALLUZINATIONEN.search(text):
        return ""
    if len(re.sub(r"\W", "", text)) < 2:
        return ""
    return text


# Wörter, an denen man merkt, dass der Erkenner die falsche Sprache geraten hat ("Alexa, you can't.")
_ENGLISCH = frozenset("the you your you're that that's it it's can't what's what which where where's have and this of i'm i yeah don't has there "
                      "than with she'll".split())
_DEUTSCH = frozenset("der die das den dem ein eine einen ist sind war wie wo wer wann warum welche welcher welches und oder nicht auf aus "
                     "im ins zu zur zum mir mich dir ich du er sie es wir mit für von bis bitte mach mache spiel spiele stell "
                     "stelle licht musik wecker heute morgen jetzt noch mal nach hallo ja nein".split())


def falsche_sprache(text: str) -> bool:
    woerter = re.findall(r"[a-zäöüß]+(?:'[a-z]+)?", text.lower().replace("’", "'"))
    return (any(w in _ENGLISCH for w in woerter) and not any(w in _DEUTSCH for w in woerter)
            and not re.search(r"[äöüß]", text.lower()))


def zweifelhaft(rest: str, sprache_ms: int, mit_wakeword: bool) -> bool:
    """Passt das Verstandene (ohne Wake Word) nicht zur Aufnahme? Nichts, obwohl länger gesprochen wurde, oder Englisch.
    Parakeet rät die Sprache und lässt sich nicht auf Deutsch festlegen: „Alexa, welche Timer hast du gerade?“ wurde je nach
    ein paar Zehntelsekunden Versatz zu „Alexa.“ oder „Alexa, you can't.“ (31.12.2026)."""
    if not rest.strip():
        return sprache_ms >= (Aufnahme.WAKE_MIT_BEFEHL_MS if mit_wakeword else 800)
    return falsche_sprache(rest)


class _Erkenner:
    """Gemeinsames aller Spracherkennungen."""

    beschreibung = ""

    def _ergebnis(self, text: str, pcm: np.ndarray, t0: float) -> str:
        """Ins Log, was der Erkenner seit t0 geliefert hat; zurück kommt der bereinigte Text."""
        log.info("STT %s: %.1fs für %.1fs Ton: %r", self.beschreibung, time.monotonic() - t0, len(pcm) / RATE_IN, text)
        return bereinigen(text)


class CloudSTT(_Erkenner):
    """OpenAI-kompatibler Transkriptions-Endpunkt (Groq, OpenAI, …)."""

    vorab_geeignet = True   # rechnet woanders: darf schon in der Sprechpause loslegen (auf dem Pi nicht)
    ZWEITE_STILLE_MS = 400  # Stille davor beim zweiten Versuch – anders als beim ersten, sonst käme dasselbe heraus

    def __init__(self, url: str, modell: str, api_key: str, prompt: str = "", eigener_server: bool = False,
                 name: str = "", stille_davor_ms: int = 0, zweiter_versuch: bool = False):
        import httpx

        from .protokoll import ziel

        if eigener_server and not url:
            raise RuntimeError("Für stt.anbieter: server muss in config.yaml unter stt.server_url die Adresse stehen.")
        if not api_key and not eigener_server:
            raise RuntimeError("Kein API-Schlüssel für die Spracherkennung in .env gefunden.")
        self.url, self.modell, self.prompt = url, modell, prompt
        self.stille_davor_ms, self.zweiter_versuch = max(0, int(stille_davor_ms)), zweiter_versuch
        name = name or ("Eigener Server" if eigener_server else "Cloud")
        self.beschreibung = f"{name} → {ziel(url)}, Modell {modell}"
        kopf = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.client = httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0), headers=kopf)

    def nochmal(self, pcm: np.ndarray) -> str:
        """Dieselbe Aufnahme leicht verschoben: reicht oft, damit der Erkenner die richtige Sprache trifft."""
        return self.transkribieren(pcm, self.ZWEITE_STILLE_MS if self.stille_davor_ms != self.ZWEITE_STILLE_MS else 500)

    def transkribieren(self, pcm: np.ndarray, stille_ms: int | None = None) -> str:
        stille = np.zeros(RATE_IN * (self.stille_davor_ms if stille_ms is None else stille_ms) // 1000, dtype=np.int16)
        daten = {"model": self.modell, "language": "de", "response_format": "json", "temperature": "0"}
        if self.prompt:
            daten["prompt"] = self.prompt
        t = time.monotonic()
        antwort = self.client.post(
            self.url, data=daten, files={"file": ("sprache.wav", _als_wav(np.concatenate([stille, pcm])), "audio/wav")}
        )
        antwort.raise_for_status()
        text = antwort.json().get("text", "")
        return self._ergebnis(text, pcm, t)


class LokalesSTT(_Erkenner):
    """faster-whisper direkt auf dem Pi – langsamer, aber offline."""

    def __init__(self, modell: str = "small", prompt: str = ""):
        from faster_whisper import WhisperModel

        self.modell = WhisperModel(modell, device="cpu", compute_type="int8")
        self.prompt = prompt or None
        self.beschreibung = f"Whisper auf dem Pi, Modell {modell}"

    def transkribieren(self, pcm: np.ndarray) -> str:
        t = time.monotonic()
        audio = pcm.astype(np.float32) / 32768.0
        segmente, _ = self.modell.transcribe(
            audio, language="de", beam_size=1, vad_filter=False, initial_prompt=self.prompt
        )
        text = " ".join(s.text for s in segmente)
        return self._ergebnis(text, pcm, t)


class VoskSTT(_Erkenner):
    """Kleines deutsches Modell direkt auf dem Pi – schnell, aber ungenauer als Whisper."""

    BLOCK = 4000   # Abtastwerte je Schritt (0,25 s)

    def __init__(self, ordner):
        if not (Path(ordner) / "am" / "final.mdl").is_file():
            raise RuntimeError(f"Vosk-Modell fehlt in {ordner} – im Webinterface unter Spracherkennung wählen.")
        import vosk   # lazy: nur laden, wenn Vosk auch benutzt wird

        vosk.SetLogLevel(-1)
        self._vosk = vosk
        self.modell = vosk.Model(str(ordner))
        self.beschreibung = f"Vosk auf dem Pi, Modell {Path(ordner).name}"

    def transkribieren(self, pcm: np.ndarray) -> str:
        t = time.monotonic()
        erkenner = self._vosk.KaldiRecognizer(self.modell, RATE_IN)
        teile = []
        roh = np.asarray(pcm, dtype="<i2")
        for i in range(0, len(roh), self.BLOCK):
            # True = Sprechpause erkannt: dieses Stück sofort abholen, sonst fehlt es am Ende
            if erkenner.AcceptWaveform(roh[i:i + self.BLOCK].tobytes()):
                teile.append(json.loads(erkenner.Result()).get("text", ""))
        teile.append(json.loads(erkenner.FinalResult()).get("text", ""))
        text = " ".join(x for x in teile if x)
        return self._ergebnis(text, pcm, t)


def stt_erstellen(cfg: dict):
    stt = cfg["stt"]
    if stt["anbieter"] == "lokal":
        return LokalesSTT(stt.get("lokal_modell", "small"), stt.get("prompt", ""))
    if stt["anbieter"] == "vosk":
        from .config import BASIS, VOSK_ORDNER

        return VoskSTT(Path(cfg.get("basis_ordner", BASIS)) / VOSK_ORDNER)
    namen = {"groq": "Groq (Cloud)", "openai": "OpenAI (Cloud)", "server": "Eigener Server"}
    server = stt["anbieter"] == "server"
    return CloudSTT(stt["url"], stt["modell"], stt.get("api_key", ""), stt.get("prompt", ""),
                    eigener_server=server, name=namen.get(stt["anbieter"], stt["anbieter"]),
                    stille_davor_ms=stt.get("server_stille_davor_ms", 500) if server else 0,
                    zweiter_versuch=server and bool(stt.get("server_zweiter_versuch", True)))
