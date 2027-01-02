"""local-smarthome – Hauptprogramm.

    python -m assistent                 normaler Betrieb (Wake Word → Frage → Antwort)
    python -m assistent --text          Chat im Terminal (ohne Mikrofon), gut zum Testen
    python -m assistent --text --laut   wie --text, aber Antworten werden gesprochen
    python -m assistent --geraete       Audiogeräte anzeigen
    python -m assistent --test-mikro    Pegel und Wake-Word-Score live anzeigen
    python -m assistent --test-sprache "Hallo"   Sprachausgabe testen
    python -m assistent --test-ha       Home-Assistant-Verbindung prüfen
"""
from __future__ import annotations

import argparse
import logging
import re
import signal
import sys
import threading
from collections import deque
from pathlib import Path
import time

import numpy as np

from . import audio
from .config import laden
from .hilfen import json_dict, json_schreiben

log = logging.getLogger("assistent")

_STOPP = (r"(?:(?:bitte|jetzt)[\s,]+)?"
          r"(?:stopp?|halt|abbrechen|aufhören|hör auf|ruhe|sei still|sei ruhig|nichts|vergiss es|"
          r"danke(?: dir| schön| sehr)?|das wars?|das war's|tschüss)"
          r"(?:[\s,]+(?:bitte|jetzt|mal))?")
# Auch wiederholt ("Stopp, stopp!"), aber nichts mit Ziel: "Stopp die Musik" ist ein Befehl
STOPPWOERTER = re.compile(rf"^{_STOPP}(?:[\s,.!]+{_STOPP})*[\s.!…]*$", re.IGNORECASE)
# Davon die, die laufende Musik anhalten („Alexa, Stopp“) – „nichts“, „danke“, „vergiss es“ lassen sie weiterlaufen
MUSIK_STOPP = re.compile(r"\b(stopp?|halt|abbrechen|aufhören|hör auf|ruhe|sei still|sei ruhig)\b", re.IGNORECASE)


VORLAUF_FRAMES = 15  # 1,2 s vor der Erkennung
KLINGEL_PAUSE_S = 1.5  # Pause zwischen den Piep-Folgen eines abgelaufenen Timers


# So schreiben Spracherkenner (gerade Vosk und Parakeet ohne Wortliste) die englischen Wake Words gern
WAKEWORD_VARIANTEN = {
    "jarvis": [r"jahr\s?bis", r"jar\s?wis", r"jar\s?bis", r"dschar\s?wis", r"tschar\s?wis", r"charvis"],
    "alexa": [r"alexia", r"aleksa", r"elexa"],
    "mycroft": [r"mai\s?kroft", r"my\s?kraft", r"mai\s?kraft"],
    "rhasspy": [r"raspi", r"rasp\s?ie", r"ras\s?pi"],
    "hey:vorne": [r"(?:hey|hei|hay|he|ey)"],
}


UNSCHARF_AB = 0.5   # Ähnlichkeit der ersten Wörter zum Wake Word, ab der sie als Verschreibung gelten


def _unscharf_entfernen(text: str, woerter: list[str]) -> str:
    """"herr jahres wie spät" → "wie spät": die ersten 1–3 Wörter, die dem Wake Word am ähnlichsten sind.
    Nur aufrufen, wenn das Gespräch per Wake Word begann – dann steht es sicher am Anfang der Aufnahme."""
    import difflib

    def buchstaben(s: str) -> str:
        return re.sub(r"[^a-zäöüß]", "", s.lower())

    ziele = {buchstaben("".join(woerter)), buchstaben(woerter[-1])}
    teile = text.split()
    beste, anzahl = 0.0, 0
    for k in range(1, min(3, len(teile) - 1) + 1):   # mindestens ein Wort muss übrig bleiben
        anfang = buchstaben(" ".join(teile[:k]))
        for ziel in ziele:
            wert = difflib.SequenceMatcher(None, anfang, ziel).ratio()
            if wert > beste:
                beste, anzahl = wert, k
    if beste < UNSCHARF_AB:
        return text
    rest = " ".join(teile[anzahl:]).lstrip(" ,.!?:;-")
    log.info("Wake Word als %r erkannt und entfernt (Ähnlichkeit %.2f)", " ".join(teile[:anzahl]), beste)
    return rest


def wakeword_entfernen(text: str, modell: str, unscharf: bool = False) -> str:
    """"Alexa, wann wurde …" → "wann wurde …". Name aus dem Modell: alexa, hey_jarvis, …/hey_claude.onnx.
    unscharf=True (Gespräch per Wake Word gestartet): auch ähnlich klingende Verschreibungen entfernen."""
    name = Path(str(modell)).stem.lower()
    name = re.sub(r"_v\d+(\.\d+)*$", "", name)
    woerter = [w for w in re.split(r"[_\-\s]+", name) if w]
    if not woerter:
        return text.strip()
    # Hauptwort auch ohne "hey"; ähnliche Schreibweisen der Spracherkennung zulassen
    kern = "(?:" + "|".join([re.escape(woerter[-1])] + WAKEWORD_VARIANTEN.get(woerter[-1], [])) + ")"
    vorne = (r"(?:" + r"[\s,]*".join(WAKEWORD_VARIANTEN.get(w + ":vorne", [re.escape(w)])[0] for w in woerter[:-1])
             + r"[\s,]*)?") if len(woerter) > 1 else ""
    muster = re.compile(r"^\W*" + vorne + kern + r"\w{0,2}\b[\s,.!?:;-]*", re.IGNORECASE)
    rest = muster.sub("", text.strip(), count=1)
    if unscharf and rest == text.strip():
        rest = _unscharf_entfernen(rest, woerter)
    return rest[:1].upper() + rest[1:] if rest else rest

MIKRO_STUMM_S = 5.0      # so lange kein Ton vom Mikrofon: im Log melden


def nachfrage_noetig(antwort: str, modus: str, aktion: bool = False) -> bool:
    """Soll nach der Antwort ohne Wake Word weiter zugehört werden?

    "aktion": immer – außer nach einer ausgeführten Aktion (Licht, Timer …); Rückfragen zählen trotzdem
    "frage":  nur wenn die Antwort mit einer Rückfrage endet ("Welches Zimmer?")
    "immer":  nach jeder Antwort · "aus": nie
    """
    text = antwort.strip()
    if not text or modus == "aus":
        return False
    if modus == "immer":
        return True
    rueckfrage = text.rstrip(" \"'“”„»«)").endswith("?")
    if modus == "frage":
        return rueckfrage
    return rueckfrage or not aktion


class Assistent:
    # Vorgaben (im Konstruktor gesetzt; hier, damit Tests ohne __init__ auskommen)
    pegel_db = -90.0
    letzte_frage = ""
    letzte_antwort = ""
    letzte_zeit = 0.0
    _rueckfrage = False        # wartet auf Ja oder Nein (siehe GehirnBasis.rueckfrage_offen)
    _musik_pausieren = False
    _mit_wakeword = False      # begann das laufende Gespräch mit dem Wake Word (nicht Nachfrage, nicht App)?
    _vorab = None              # Spracherkennung, die schon in der Sprechpause läuft (hoeren.VorabErkennung)
    _messung: dict | None = None   # Zeitpunkte des laufenden Durchgangs
    _klingelt = 0                  # so viele abgelaufene Timer piepen gerade
    _klingeln_gestoppt = float("-inf")     # wann zuletzt jemand das Klingeln gestoppt hat (time.monotonic)
    score_verlauf: deque = deque(maxlen=12)
    _aufnahme_info: tuple[float, bool] | None = None   # (Sekunden Sprache, bis zur Höchstdauer?) der letzten Aufnahme, fürs Log
    mikro_messung = None           # Mitschnitt über mehrere Tage (mikro_messung.py), None = aus
    _wake_zeit = 0.0               # wann das laufende Gespräch mit dem Wake Word begann (time.time)
    _led_fehler = False            # Fehler in diesem Durchgang: Leuchtring bleibt rot, auch während der Fehlermeldung

    def __init__(self, cfg: dict):
        from .gehirn import gehirn_erstellen
        from .hoeren import Aufnahme, WakeWord, sprachpruefung_laden, stt_erstellen
        from .leds import Leds
        from .sprechen import Stimme
        from .werkzeuge import Werkzeuge

        self.cfg = cfg
        a, au, w = cfg["audio"], cfg["aufnahme"], cfg["wakeword"]
        self.leds = Leds(cfg["leds"]["aktiv"], cfg["leds"]["helligkeit"])
        self.tts, self.lautsprecher = _sprachausgabe(cfg)
        self.stimme = Stimme(self.tts, self.lautsprecher, beim_sprechen=self._led_sprechen)
        self._klingeln_stopp = threading.Event()
        self.werkzeuge = Werkzeuge(cfg, ansage=self.ansage, lautsprecher=self.lautsprecher,
                                    zwischendurch=self.stimme.sagen, fuellen=self._fuellsatz)
        self.werkzeuge.klingeln_stoppen = self.klingeln_stoppen
        self.gehirn = gehirn_erstellen(cfg, self.werkzeuge)
        self.stt = stt_erstellen(cfg)
        self.wakeword = WakeWord(w["modell"], w["schwelle"], w.get("vad_schwelle", 0))
        self.aufnahme = Aufnahme(au["vad_aggressivitaet"], au["stille_ende_ms"], au["max_sekunden"],
                                 sprachpruefung_laden(au, self.wakeword), float(au["sprache_ab"]))
        self.mikro = audio.Mikrofon(a["eingang"], a["eingangskanaele"], a["kanal"], a.get("mikro_verstaerkung", 1.0))
        self._mikrofon_laden()
        self._einstellungen_loggen()
        from .mikro_messung import erstellen as messung_erstellen

        self.mikro_messung = messung_erstellen(cfg, self._musik_stand)
        if self.mikro_messung is not None:
            self.mikro.abgriff = self.mikro_messung.ton

        self.zustand = "bereit"          # bereit | zuhoeren | arbeiten
        self.arbeiter: threading.Thread | None = None
        self.abbruch = threading.Event()
        self.nachfrage_erlaubt = False
        self.laeuft = True
        self._stumm_bis = 0.0
        # Für das Webinterface (über die Steuer-Schnittstelle)
        self.pegel_db = -90.0
        self.score_verlauf: deque = deque(maxlen=12)   # Wake-Word-Scores der letzten Sekunde
        self.letzte_frage = ""
        self.letzte_antwort = ""
        self.letzte_zeit = 0.0
        bt = cfg.get("bluetooth", {})
        self._musik_pausieren = bool(bt.get("empfaenger") and bt.get("musik_pausieren", True))

    # ------------------------------------------------------------ Hilfen

    def _ton(self, erzeuger):
        self.lautsprecher.abspielen(erzeuger(self.tts.rate), sprache=False)

    def _led_sprechen(self):
        self.leds.setzen("fehler" if self._led_fehler else "sprechen")

    def _led_abgleichen(self):
        """Ist gerade nichts zu hören, zeigt der Leuchtring wieder den Zustand: violett nach „Moment, ich schau nach“,
        aus nach einer Timer-Ansage."""
        if self._led_fehler or self.stimme.beschaeftigt():
            return
        if self.zustand == "arbeiten":
            if self.arbeiter is not None and self.arbeiter.is_alive():
                self.leds.setzen("denken")
        else:
            self.leds.setzen(self._led_ruhe() if self.zustand == "bereit" else self.zustand)

    def _led_ruhe(self) -> str:
        return "stumm" if self.mikro.stumm else "bereit"

    def _mikrofon_datei(self) -> Path:
        return Path(self.cfg["daten_ordner"]) / "mikrofon.json"

    def _mikrofon_laden(self):
        """Ausgeschaltet bleibt ausgeschaltet, auch nach Update, Neustart oder Stromausfall."""
        try:
            self.mikro.stumm = (json_dict(self._mikrofon_datei().read_text(encoding="utf-8")) or {}).get("an") is False
        except (OSError, ValueError):
            self.mikro.stumm = False

    def mikrofon_schalten(self, an: bool):
        """Knopf im Webinterface und in der App (läuft in deren Thread). Eine laufende Aufnahme verwirft die Hauptschleife.
        Ein klingelnder Timer hört dabei auf: Ohne Mikrofon ginge das per Wake Word nicht."""
        self.klingeln_stoppen()
        if an != self.mikro.stumm:
            return
        if an:
            self.mikro.leeren()
        self.mikro.stumm = not an
        log.info("Mikrofon eingeschaltet" if an else "Mikrofon ausgeschaltet – hört nichts, auch nicht das Wake Word")
        try:
            json_schreiben(self._mikrofon_datei(), {"an": an})
        except OSError as e:
            log.warning("Mikrofon: Zustand nicht gespeichert, gilt nur bis zum Neustart: %s", e)

    def ansage(self, text: str):
        """Für Timer: Alarm spielen und Text sprechen (auch aus anderen Threads), dann weiter piepen, bis
        timer.klingeldauer_s um ist oder jemand das Wake Word sagt (läuft im Thread des Timers)."""
        self._klingeln_stopp.clear()
        self._klingelt += 1
        self._musik_gespraech(True)
        try:
            self._ton(audio.ton_alarm)
            self.stimme.sagen(text)
            ende = time.monotonic() + float((self.cfg.get("timer") or {}).get("klingeldauer_s", 600) or 0)
            while time.monotonic() < ende and not self._klingeln_stopp.is_set():
                # erst fertig sprechen bzw. piepen, dann eine Pause – in der hört das Mikro das Wake Word gut
                while self.stimme.beschaeftigt() and not self._klingeln_stopp.is_set():
                    self._klingeln_stopp.wait(0.1)
                if self._klingeln_stopp.wait(KLINGEL_PAUSE_S) or time.monotonic() >= ende:
                    break
                self._ton(lambda rate: audio.ton_alarm(rate, 2))
        finally:
            self._klingelt -= 1
        if self._klingelt <= 0 and getattr(self, "zustand", "bereit") == "bereit":
            self._musik_gespraech(False)   # sonst setzt _bereit() sie fort, wenn das Gespräch vorbei ist
        if self._klingeln_stopp.is_set():
            log.info("Klingeln gestoppt")

    def klingeln_stoppen(self) -> bool:
        """Klingelnde Timer stoppen; True = es hat gerade geklingelt."""
        if self._klingelt <= 0:
            return False
        self._klingeln_stopp.set()
        self._klingeln_gestoppt = time.monotonic()
        self.lautsprecher.stop()
        return True

    def _fuellsatz(self):
        """„Moment, ich schau nach.“ – sofort und vorab gerechnet, wenn eine Websuche startet. Nur einmal je Frage
        und nur, solange noch nichts gesagt wurde."""
        satz = str(self.cfg["tts"].get("fuellsatz") or "")
        m = self._messung
        if not satz or m is None or m.get("fuellsatz") or "erster_satz" in m:
            return
        m["fuellsatz"] = True
        vorgerechnet = getattr(self.stimme, "vorgerechnet_sagen", None)
        if vorgerechnet is not None and vorgerechnet(satz):
            log.info("Füllsatz nach %.1fs: %r", time.monotonic() - m["start"], satz)

    def _vorab_pruefen(self):
        """Spracherkennung schon in der Sprechpause starten; spricht man weiter, wird sie verworfen."""
        ab_ms = int(self.cfg["aufnahme"].get("vorab_erkennung_ms", 0) or 0)
        if not ab_ms or not getattr(self.stt, "vorab_geeignet", False):
            return
        if self._vorab is not None and self.aufnahme.sprache_ms != self._vorab.sprache_ms:
            self._vorab = None           # weitergesprochen: das alte Ergebnis passt nicht mehr
        if self._vorab is None and self.aufnahme.vorab_moeglich(ab_ms):
            from .hoeren import VorabErkennung

            self._vorab = VorabErkennung(self.stt, self.aufnahme.audio, self.aufnahme.sprache_ms)

    def _zuhoeren(self, nachfrage: bool, vorlauf: list | None = None):
        self.wakeword.zuruecksetzen()
        self._mit_wakeword = not nachfrage
        self._vorab = None
        if nachfrage:
            self.mikro.leeren()
            self._ton(audio.ton_nachfrage)
            timeout, ignorieren, mindest = self.cfg["aufnahme"]["nachfrage_s"], 2, 3
            if self._rueckfrage:
                timeout = max(float(timeout), 6.0)
            log.info("Höre ohne Wake Word weiter zu (%s, %.0f s)", "wartet auf Ja oder Nein" if self._rueckfrage else "Nachfrage",
                     float(timeout))
        else:
            self._ton(audio.ton_zuhoeren)
            timeout, ignorieren, mindest = self.cfg["aufnahme"]["start_timeout_s"], 4, 1
        # Im Nachfrage-Fenster strenger: erst 3 Sprach-Blöcke am Stück (240 ms) starten die Aufnahme,
        # damit Geräusche (Fernseher, Klappern) nicht ständig ein neues Gespräch auslösen
        self.aufnahme.starten(timeout, ignorieren=ignorieren, mindest_start=mindest, vorlauf=vorlauf)
        self.zustand = "zuhoeren"
        self._led_fehler = False
        self.leds.setzen("zuhoeren")

    def _bereit(self, ton: bool = False):
        """Zurück zum Warten aufs Wake Word. ton=True: hörbar machen, dass das Mikro wieder zu ist."""
        if ton and self.zustand == "zuhoeren":
            self._ton(audio.ton_ende)
        if self.zustand != "bereit":
            log.info("Bereit – Mikrofon ist ausgeschaltet" if self.mikro.stumm else "Bereit – warte auf das Wake Word")
        self.zustand = "bereit"
        self._led_fehler = False
        self.leds.setzen(self._led_ruhe())
        if self._musik_pausieren:
            self._im_hintergrund(self.werkzeuge.bt.musik_fortsetzen, verzoegerung=0.6)
        self._musik_gespraech(False)

    def _musik_objekt(self):
        """Der Abspieler, oder None: seit dem Start lief keine Musik (oder es gibt noch keine Werkzeuge)."""
        return getattr(getattr(self, "werkzeuge", None), "_musik", None)

    def _musik_stand(self) -> tuple[bool, int]:
        """(spielt, Lautstärke) für den Mitschnitt."""
        musik = self._musik_objekt()
        if musik is None:
            return False, 0
        s = musik.status()
        return s["zustand"] == "spielt", int(s["lautstaerke"])

    def _merken(self, art: str, **daten):
        if self.mikro_messung is not None:
            self.mikro_messung.ereignis(art, **daten)

    def _nicht_gehoert(self, text: str) -> bool:
        """„Hey Jarvis, du hast mich nicht gehört“: im Mitschnitt die Zeit vor diesem Wake Word markieren. Ohne
        Mitschnitt ist es ein Satz wie jeder andere."""
        from .mikro_messung import NICHT_GEHOERT

        if self.mikro_messung is None or not NICHT_GEHOERT.match(text):
            return False
        if self.mikro_messung.nicht_gehoert(self._wake_zeit - 1.5 if self._mit_wakeword else None):
            self._ton(audio.ton_bestaetigung)
        else:
            self.stimme.sagen("Der Mitschnitt läuft gerade nicht.")
        return True

    def _stoppwort_musik(self, text: str) -> bool:
        """„Alexa, Stopp“ hält laufende Musik an (sonst liefe sie nach dem Gespräch weiter). „Nichts“, „danke“ nicht."""
        musik = self._musik_objekt()
        if time.monotonic() - self._klingeln_gestoppt < 20:
            return False        # „Alexa“ hat eben das Klingeln beendet, das „Stopp“ danach meint noch den Timer (28.12.2026)
        if musik is None or not MUSIK_STOPP.search(text):
            return False
        return musik.stoppwort()

    def _musik_gespraech(self, beginnt: bool):
        """Musik vom NAS anhalten (bzw. leiser), solange der Assistent zuhört oder spricht."""
        musik = self._musik_objekt()
        if musik is None:
            return
        try:
            musik.assistent_beginnt() if beginnt else musik.assistent_fertig()
        except Exception:  # noqa: BLE001
            log.warning("Musik %s fehlgeschlagen", "anhalten" if beginnt else "fortsetzen", exc_info=True)

    def _nachlauf(self) -> float:
        a = self.cfg["audio"]
        weg = getattr(self, "audioweg", None)
        if weg is not None and weg.ist_bluetooth():
            return float(a.get("halbduplex_nachlauf_bt_s", 0.6))
        return float(a.get("halbduplex_nachlauf_s", 0.2))

    @staticmethod
    def _im_hintergrund(funktion, verzoegerung: float = 0.0):
        def lauf():
            if verzoegerung:
                time.sleep(verzoegerung)
            try:
                funktion()
            except Exception:  # noqa: BLE001
                log.warning("Bluetooth-Steuerung fehlgeschlagen", exc_info=True)
        threading.Thread(target=lauf, daemon=True).start()

    def _unterbrechen(self):
        self.abbruch.set()
        self.stimme.abbrechen()

    def _einstellungen_loggen(self):
        """Beim Start einmal alles, was eine Antwort bestimmt – damit im Log steht, womit gearbeitet wird."""
        c = self.cfg
        a, w, au = c["audio"], c["wakeword"], c["aufnahme"]
        log.info("Einstellung Wake Word: %s, Schwelle %.2f, Unterbrechen %s", w["modell"], float(w["schwelle"]),
                 "an" if w.get("unterbrechen") else "aus")
        log.info("Einstellung Mikrofon: %s (Kanal %s, Verstärkung %s), Halbduplex %s", a["eingang"], a["kanal"],
                 a.get("mikro_verstaerkung", 1.0), "an" if a.get("halbduplex") else "aus")
        genau = getattr(getattr(self, "aufnahme", None), "pruefung", None) is not None
        log.info("Einstellung Aufnahme: Ende nach %d ms Stille, höchstens %d s, Nachfrage %s, Sprache erkennen: %s",
                 int(au["stille_ende_ms"]), int(au["max_sekunden"]), au.get("nachfrage_modus", "aus"),
                 f"genau (ab {float(au['sprache_ab']):.2f})" if genau else f"einfach (Geräuschfilter {au['vad_aggressivitaet']})")
        for teil, obj in (("Spracherkennung", getattr(self, "stt", None)), ("Gehirn", getattr(self, "gehirn", None)),
                          ("Sprachausgabe", getattr(self, "tts", None))):
            log.info("Einstellung %s: %s", teil, getattr(obj, "beschreibung", "") or type(obj).__name__)
        log.info("Einstellung Lautsprecher: %s, Lautstärke %s %%", a["ausgang"], a["lautstaerke"])

    # ------------------------------------------------------------ Ein Durchgang

    def _zweiter_versuch(self, text: str, pcm: np.ndarray, sprache_ms: int) -> str:
        """Passt das Verstandene nicht zur Aufnahme, dieselbe Aufnahme noch einmal erkennen lassen (nur eigener Server)."""
        from .hoeren import zweifelhaft

        def zweifel(t: str) -> bool:
            rest = wakeword_entfernen(t, self.cfg["wakeword"]["modell"], unscharf=self._mit_wakeword)
            return zweifelhaft(rest, sprache_ms, self._mit_wakeword)

        if not getattr(self.stt, "zweiter_versuch", False) or not zweifel(text):
            return text
        try:
            neu = self.stt.nochmal(pcm)
        except Exception as e:  # noqa: BLE001
            log.warning("Zweiter Versuch der Spracherkennung fehlgeschlagen (%s) – nehme den ersten", e)
            return text
        besser = not zweifel(neu)
        log.info("Spracherkennung: %r passt nicht zu %.1fs Sprache, zweiter Versuch %r – %s", text, sprache_ms / 1000, neu,
                 "genommen" if besser else "auch nicht besser, bleibe beim ersten")
        self._merken("zweiter_versuch", erster=text, zweiter=neu, genommen=besser)
        return neu if besser else text

    def _durchgang(self, pcm: np.ndarray, abbruch: threading.Event, vorab=None):
        from .hoeren import geraeusch_hinweis
        from .sprechen import SatzSplitter

        self.nachfrage_erlaubt = self._rueckfrage = False
        aufnahme_info, self._aufnahme_info = self._aufnahme_info, None
        self.leds.setzen("denken")
        messung = {"start": time.monotonic(), "stille_s": float(self.cfg["aufnahme"]["stille_ende_ms"]) / 1000}
        self._messung = messung
        if hasattr(self.stimme, "messung_starten"):
            self.stimme.messung_starten(messung)
        try:
            text = vorab.ergebnis() if vorab is not None else None
            if text is not None:
                messung["stt_vorab"] = True
                log.info("Spracherkennung: Ergebnis aus der Sprechpause genutzt (%.1fs vor dem Aufnahme-Ende gestartet)",
                         messung["start"] - vorab.t0)
            else:
                text = self.stt.transkribieren(pcm)
            if aufnahme_info and not abbruch.is_set():
                text = self._zweiter_versuch(text, pcm, int(aufnahme_info[0] * 1000))
            messung["stt_ende"] = time.monotonic()
        except Exception:  # noqa: BLE001
            log.exception("Spracherkennung fehlgeschlagen")
            if abbruch.is_set():         # es läuft schon die nächste Frage
                return
            self._led_fehler = True
            self.leds.setzen("fehler")
            self.stimme.sagen("Ich konnte dich gerade nicht verstehen, die Spracherkennung ist nicht erreichbar.")
            return
        if aufnahme_info and (hinweis := geraeusch_hinweis(aufnahme_info[0], text, aufnahme_info[1])):
            log.warning("%s", hinweis)
        if abbruch.is_set():
            log.info("Verworfen, es läuft schon die nächste Frage: %r", text)
            return
        if not text:
            log.info("Nichts verstanden – die Spracherkennung lieferte keinen Text")
            self._ton(audio.ton_ende)
            return
        text = wakeword_entfernen(text, self.cfg["wakeword"]["modell"], unscharf=self._mit_wakeword)
        if not text:
            log.info("Nur das Wake Word verstanden, keine Frage")
            self._ton(audio.ton_ende)
            return
        log.info("Du: %s", text)
        self.letzte_frage, self.letzte_antwort, self.letzte_zeit = text, "", time.time()
        self._merken("frage", text=text, wakeword=self._mit_wakeword)
        if self._nicht_gehoert(text):
            return
        if STOPPWOERTER.match(text.strip()):
            getattr(self.gehirn, "rueckfrage_verwerfen", lambda: None)()
            log.info("Schnellbefehl: Stoppwort, ohne KI beantwortet%s",
                     "" if self._stoppwort_musik(text) else " (keine Musik anzuhalten)")
            self._ton(audio.ton_ende)
            return

        def sagen(satz: str):
            if not abbruch.is_set():     # nach einem Abbruch kommt kein Wort mehr
                messung.setdefault("erster_satz", time.monotonic())
                self.stimme.sagen(satz)

        splitter = SatzSplitter(sagen)

        def weiter(stueck: str):
            if stueck.strip():
                messung.setdefault("erstes_wort", time.monotonic())
            splitter.feed(stueck)
        werkzeuge = getattr(self, "werkzeuge", None)
        if werkzeuge is not None:
            werkzeuge.aktion_ausgefuehrt = False
        try:
            antwort = self.gehirn.fragen(text, weiter, abbruch)
            log.info("%s: %s", self.cfg["assistent"]["name"], antwort.strip())
            if abbruch.is_set():         # nichts mehr sprechen, keine Nachfrage
                return
            splitter.flush()
            modus = self.cfg["aufnahme"].get("nachfrage_modus", "aus")
            if getattr(self.gehirn, "quittung", False):   # Smart-Home-Aktion erledigt: Ton statt Antwort
                self._ton(audio.ton_bestaetigung)
                if "stt_ende" in messung:
                    log.info("Zeiten: Bestätigungston %.1fs nach Ende der Aufnahme – Spracherkennung %.1fs, "
                             "Gehirn mit Aktion %.1fs", time.monotonic() - messung["start"],
                             messung["stt_ende"] - messung["start"], time.monotonic() - messung["stt_ende"])
                self.letzte_antwort = antwort.strip() or "(Bestätigungston)"
                self.nachfrage_erlaubt = modus == "immer"
                return
            self.letzte_antwort = antwort.strip()
            # „Soll ich wirklich 18 Rollos schließen?“: Das Ja braucht kein Wake Word, auch bei nachfrage_modus: aus
            self._rueckfrage = bool(getattr(self.gehirn, "rueckfrage_offen", False))
            self.nachfrage_erlaubt = self._rueckfrage or nachfrage_noetig(
                antwort, modus, bool(werkzeuge is not None and werkzeuge.aktion_ausgefuehrt))
        except Exception as e:  # noqa: BLE001
            from .gehirn_basis import ServerFehler

            if isinstance(e, ServerFehler):
                log.error("KI-Server meldet einen Fehler: %s", e)
            else:
                log.exception("Anfrage an das Gehirn fehlgeschlagen")
            if not abbruch.is_set():
                self._led_fehler = True
                self.leds.setzen("fehler")
                self.stimme.sagen(self._fehlertext(e))

    @staticmethod
    def _fehlertext(e: Exception) -> str:
        import httpx

        from .gehirn_basis import ServerFehler

        if isinstance(e, ServerFehler):
            if re.search(r"\bRAM\b|memory|speicher", str(e), re.IGNORECASE):
                return "Mein KI-Server hat gerade zu wenig Arbeitsspeicher. Versuch es gleich nochmal."
            return "Mein KI-Server meldet gerade einen Fehler. Versuch es gleich nochmal."
        bei_openai = isinstance(e, httpx.HTTPStatusError) and e.request.url.host.endswith("openai.com")
        if isinstance(e, httpx.HTTPStatusError) and e.response.status_code in (401, 403):
            if bei_openai:
                return "OpenAI lehnt den Schlüssel ab. Bitte prüfe OPENAI_API_KEY in der Datei punkt e n v."
            return "Mein KI-Server lehnt den Schlüssel ab. Bitte prüfe LOKAL_API_KEY in der Datei punkt e n v."
        if bei_openai and e.response.status_code == 429:
            return "OpenAI nimmt gerade keine Anfragen an: zu viele auf einmal, oder das Guthaben ist aufgebraucht."
        if bei_openai and e.response.status_code == 404:
            return "OpenAI kennt das eingestellte Modell nicht. Bitte wähle im Webinterface ein anderes."
        if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
            return "Ich erreiche meinen KI-Server gerade nicht."
        if isinstance(e, httpx.ReadTimeout):
            return "Mein KI-Server antwortet gerade nicht rechtzeitig."

        # Nicht importieren: Ist anthropic nicht geladen, kommt der Fehler nicht daher, und das Laden würde die Ansage
        # um Sekunden verzögern
        anthropic = sys.modules.get("anthropic")
        if anthropic is None:
            return "Da ist etwas schiefgegangen. Versuch es bitte nochmal."
        if isinstance(e, anthropic.AuthenticationError):
            return "Mein API-Schlüssel für Claude funktioniert nicht. Bitte prüfe die Datei punkt e n v."
        if isinstance(e, anthropic.RateLimitError):
            return "Ich habe gerade zu viele Anfragen gestellt. Versuch es gleich nochmal."
        if isinstance(e, (anthropic.APIConnectionError, anthropic.APITimeoutError)):
            return "Ich erreiche gerade das Internet nicht."
        return "Da ist etwas schiefgegangen. Versuch es bitte nochmal."

    # ------------------------------------------------------------ Hauptschleife

    def starten(self):
        name = self.cfg["assistent"]["name"]
        from .audioweg import starten_falls_pipewire

        from .hoeren import PegelWaechter, pegel_db

        self.audioweg = starten_falls_pipewire(self.cfg)
        port = int(self.cfg.get("steuerung", {}).get("port", 0) or 0)
        if port:
            from .steuerung import steuerung_starten

            try:
                steuerung_starten(self, port)
            except OSError as e:
                log.warning("Steuer-Schnittstelle auf Port %d nicht gestartet: %s", port, e)
        werkzeuge = getattr(self, "werkzeuge", None)
        if getattr(werkzeuge, "musik_moeglich", lambda: False)():
            _ = werkzeuge.musik   # Wachhund starten: liest die Sammlung beim ersten Mal und dann täglich ein
        aufwaermen = getattr(self.gehirn, "aufwaermen", None)
        if aufwaermen:
            threading.Thread(target=aufwaermen, name="aufwaermen", daemon=True).start()
        fuellsatz = str(self.cfg["tts"].get("fuellsatz") or "")
        if fuellsatz and hasattr(self.stimme, "vorrechnen"):
            self.stimme.vorrechnen(fuellsatz)   # im Stimmen-Thread, verzögert den Start nicht
        self.mikro.start()
        if self.mikro_messung is not None:
            self.mikro_messung.starten()
        log.info("%s ist bereit. Wake Word: %s", name, self.cfg["wakeword"]["modell"])
        if self.mikro.stumm:
            log.warning("Mikrofon ist noch ausgeschaltet – einschalten im Webinterface (Übersicht) oder in der App")
        self._ton(audio.ton_nachfrage)
        unterbrechen = self.cfg["wakeword"]["unterbrechen"]
        halbduplex = self.cfg["audio"].get("halbduplex", False)
        if halbduplex:
            log.info("Halbduplex: Mikrofon ist taub, solange der Lautsprecher spielt")

        # Das Wake Word wird erst ein paar hundert ms nach dem Wort erkannt. Wer in einem Atemzug
        # weiterredet ("Alexa wann wurde …"), hat dann schon angefangen: diese Frames mitnehmen.
        # Das Wake Word selbst landet so mit in der Aufnahme und wird nach der Erkennung entfernt.
        letzte = deque(maxlen=VORLAUF_FRAMES)
        waechter = PegelWaechter()
        ton_zuletzt, ton_fehlt = time.monotonic(), False
        war_stumm = False
        while self.laeuft:
            frame = self.mikro.lesen(timeout=0.3)
            stumm = self.mikro.stumm
            if stumm:
                frame, ton_zuletzt = None, time.monotonic()      # Stille ist jetzt gewollt, keine Warnung
                if not war_stumm:          # nichts von vorher aufheben
                    letzte.clear()
                    self.wakeword.zuruecksetzen()
                    self.pegel_db = -90.0
                    self.score_verlauf.clear()
                if self.zustand == "zuhoeren":
                    log.info("Aufnahme verworfen, das Mikrofon wurde ausgeschaltet")
                    self._vorab = None
                    self._bereit(ton=True)
            war_stumm = stumm
            if frame is not None:
                ton_zuletzt = time.monotonic()
                if ton_fehlt:
                    log.info("Mikrofon liefert wieder Ton")
                ton_fehlt = False
            elif not ton_fehlt and time.monotonic() - ton_zuletzt > MIKRO_STUMM_S:
                ton_fehlt = True
                log.warning("Mikrofon liefert seit %.0f s keinen Ton – ist es noch eingesteckt?", MIKRO_STUMM_S)
            self._led_abgleichen()
            if self.mikro_messung is not None:
                self.mikro_messung.live(0.0, self.zustand, self.stimme.spricht())
            if halbduplex and frame is not None:
                # Mikrofon ohne Echounterdrückung: eigene Sprache nicht hören (Signaltöne schon)
                if self.stimme.spricht():
                    self._stumm_bis = time.monotonic() + self._nachlauf()
                    frame = None
                elif time.monotonic() < self._stumm_bis:
                    frame = None

            if self.zustand == "zuhoeren":
                if frame is None:
                    if self.aufnahme.abgelaufen():
                        self._nichts_gesagt()
                        self._bereit(ton=True)
                    continue
                status = self.aufnahme.feed(frame)
                if status in ("fertig", "leer"):
                    self._merken("aufnahme", dauer_s=round(len(self.aufnahme.bloecke) * audio.FRAME / audio.RATE_IN, 1),
                                 sprache_s=self.aufnahme.sprache_ms / 1000, ende=self.aufnahme.ende)
                if status == "aufnahme":
                    self._vorab_pruefen()
                if status == "fertig":
                    self.zustand = "arbeiten"
                    if self.cfg["aufnahme"].get("verstanden_ton", True):
                        self._ton(audio.ton_verstanden)
                    vorab, self._vorab = self._vorab, None
                    if vorab is not None and vorab.sprache_ms != self.aufnahme.sprache_ms:
                        vorab = None
                    self._aufnahme_info = (self.aufnahme.sprache_ms / 1000, self.aufnahme.hoechstdauer)
                    self.abbruch = threading.Event()
                    self.arbeiter = threading.Thread(
                        target=self._durchgang, args=(self.aufnahme.audio, self.abbruch, vorab), daemon=True)
                    self.arbeiter.start()
                elif status in ("timeout", "leer"):
                    if status == "leer":
                        log.info("Nur Geräusch, keine Sprache – verworfen")
                    else:
                        self._nichts_gesagt()
                    self._bereit(ton=True)
                continue

            if frame is not None:
                letzte.append(frame)
                db = pegel_db(frame)
                waechter.feed(db)
                self.pegel_db = 0.7 * self.pegel_db + 0.3 * db
                wake = self.wakeword.erkannt(frame)
                score = float(getattr(self.wakeword, "letzter_score", 0.0))
                self.score_verlauf.append(score)
                if self.mikro_messung is not None:
                    self.mikro_messung.live(score, self.zustand, self.stimme.spricht())
                if wake:
                    self._wake_zeit = time.time()
                    self._merken("wakeword", score=round(score, 3))
                if wake and self.klingeln_stoppen():
                    log.info("Wake Word: klingelnden Timer gestoppt")
                if wake and (self.zustand == "bereit" or unterbrechen):
                    if self.zustand == "arbeiten" or self.stimme.beschaeftigt():
                        log.info("Unterbrochen (Wake Word, während %s)",
                                 "die Antwort vorbereitet wurde" if not self.stimme.beschaeftigt() else "gesprochen wurde")
                        self._unterbrechen()
                    if self._musik_pausieren:
                        self._im_hintergrund(self.werkzeuge.bt.musik_pausieren)
                    self._musik_gespraech(True)
                    self._zuhoeren(nachfrage=False, vorlauf=list(letzte))
                    letzte.clear()
                    continue

            if self.zustand == "arbeiten":
                fertig = self.arbeiter is None or not self.arbeiter.is_alive()
                if fertig and not self.stimme.beschaeftigt():
                    if self.nachfrage_erlaubt and (self.cfg["aufnahme"]["nachfrage_s"] > 0 or self._rueckfrage) \
                            and not self.abbruch.is_set() and not self.mikro.stumm:
                        self._zuhoeren(nachfrage=True)
                    else:
                        self._bereit()

    def _nichts_gesagt(self):
        from .hoeren import pegel_bereich

        self._merken("nichts_gesagt", wakeword=self._mit_wakeword)
        log.info("Nichts gesagt nach %s – Grundgeräusch %.0f dB, lauteste Stelle %.0f dB",
                 "dem Wake Word" if self._mit_wakeword else "der Antwort",
                 *pegel_bereich(self.aufnahme.bloecke or list(self.aufnahme.vorlauf)))

    def beenden(self, *_):
        log.info("Assistent wird beendet")
        self.laeuft = False
        musik = self._musik_objekt()
        if musik is not None:
            musik.beenden()
        self._unterbrechen()
        self.leds.setzen("bereit")
        if self.mikro_messung is not None:
            self.mikro_messung.beenden()


def _sprachausgabe(cfg: dict) -> tuple:
    """(Stimme zum Sprechen, Lautsprecher mit ihrer Abtastrate), beide wie in der config.yaml eingestellt."""
    from .sprechen import tts_erstellen

    a, tts = cfg["audio"], tts_erstellen(cfg)
    return tts, audio.Lautsprecher(a["ausgang"], tts.rate, a["ausgangskanaele"], a["lautstaerke"],
                                   a.get("wachhalten", False))


# ---------------------------------------------------------------- Testmodi

def textmodus(cfg: dict, laut: bool):
    from .gehirn import gehirn_erstellen
    from .sprechen import SatzSplitter
    from .werkzeuge import Werkzeuge

    stimme = None
    if laut:
        from .sprechen import Stimme

        stimme = Stimme(*_sprachausgabe(cfg))

    def ansage(text):
        print(f"\n⏰ {text}")
        if stimme:
            stimme.sagen(text)

    werkzeuge = Werkzeuge(cfg, ansage=ansage, lautsprecher=stimme.lautsprecher if stimme else None,
                          zwischendurch=(stimme.sagen if stimme else print))
    gehirn = gehirn_erstellen(cfg, werkzeuge)
    print(f"Textmodus – schreib eine Frage an {cfg['assistent']['name']} (leere Zeile beendet).")
    while True:
        try:
            frage = input("\nDu: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not frage:
            break
        print(f"{cfg['assistent']['name']}: ", end="", flush=True)
        splitter = SatzSplitter(stimme.sagen) if stimme else None

        def ausgabe(t):
            print(t, end="", flush=True)
            if splitter:
                splitter.feed(t)

        gehirn.fragen(frage, ausgabe)
        if splitter:
            splitter.flush()
        if gehirn.quittung:
            print("[Bestätigungston]", end="")
            if stimme:
                stimme.lautsprecher.abspielen(audio.ton_bestaetigung(stimme.tts.rate), sprache=False)
        print()
        while stimme and stimme.beschaeftigt():
            time.sleep(0.1)


def test_mikro(cfg: dict):
    from .hoeren import WakeWord

    w = cfg["wakeword"]
    ww = WakeWord(w["modell"], w["schwelle"], w.get("vad_schwelle", 0))
    mikro = audio.Mikrofon(cfg["audio"]["eingang"], cfg["audio"]["eingangskanaele"], cfg["audio"]["kanal"],
                           cfg["audio"].get("mikro_verstaerkung", 1.0))
    mikro.start()
    print("Sprich ins Mikrofon und sag das Wake Word. Strg+C beendet.")
    try:
        while True:
            frame = mikro.lesen(1.0)
            if frame is None:
                print("Keine Audiodaten – Gerät/Kanal prüfen.")
                continue
            pegel = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            score = ww.pruefen(frame)
            balken = "█" * int(min(40, pegel / 250))
            print(f"\rPegel {pegel:6.0f} {balken:<40} Wake {score:4.2f}{'  <<< ERKANNT' if score >= w['schwelle'] else '':14}",
                  end="", flush=True)
    except KeyboardInterrupt:
        print()
    finally:
        mikro.stop()


def test_sprache(cfg: dict, text: str):
    from .sprechen import Stimme

    tts, ls = _sprachausgabe(cfg)
    ls.abspielen(audio.ton_zuhoeren(tts.rate))
    stimme = Stimme(tts, ls)
    stimme.sagen(text)
    time.sleep(0.2)
    while stimme.beschaeftigt():
        time.sleep(0.1)
    time.sleep(0.3)


def systemprompt_befehl(cfg: dict, anlegen: bool):
    from .gehirn_basis import GehirnBasis
    from .gehirn_texte import PLATZHALTER, SYSTEM_VORLAGE, vorlage_laden
    from .werkzeuge import Werkzeuge

    if anlegen:
        pfad = Path(cfg["assistent"].get("systemprompt_datei") or "systemprompt.txt")
        if not pfad.is_absolute():
            pfad = Path(cfg["basis_ordner"]) / pfad
        if pfad.exists():
            print(f"{pfad} gibt es schon – nicht überschrieben. Zum Neuanlegen erst löschen.")
            return
        kopf = ("# Eigene Vorlage für den Systemprompt. Wird bei jeder Frage neu gelesen – kein Neustart nötig.\n"
                "# Platzhalter, die das Programm füllt: " + ", ".join("{" + k + "}" for k in PLATZHALTER) + "\n"
                "# Zurück zur eingebauten Vorlage: diese Datei löschen.\n\n")
        pfad.write_text(kopf + SYSTEM_VORLAGE, encoding="utf-8")
        print(f"Angelegt: {pfad}\nBearbeiten mit:  nano {pfad}")
        return
    w = Werkzeuge(cfg, ansage=print)
    wahl = cfg.get("gehirn") if cfg.get("gehirn") in ("lokal", "openai") else "claude"
    g = GehirnBasis(cfg, w, cfg[wahl], websuche=w.web_aktiv or (wahl == "claude" and bool(cfg["claude"].get("websuche"))))
    fest, kontext = g._system_texte()
    _, quelle = vorlage_laden(cfg)
    print(f"# Vorlage: {quelle or 'eingebaut'}\n")
    print(fest)
    print("\n# Wird bei jeder Frage ergänzt:\n" + kontext)


def systemprompt_vorlage_json(cfg: dict):
    """Für das Webinterface (System → Systemprompt): eingebaute und eigene Vorlage als eine JSON-Zeile."""
    import json

    from .gehirn_lokal import kompakt_fuer
    from .gehirn_texte import (
        KOMPAKT_AUFTRAG, PLATZHALTER, PLATZHALTER_KLEIN, SYSTEM_VORLAGE, kleine_vorlage_laden, vorlage_laden,
    )

    text, quelle = vorlage_laden(cfg)
    klein, klein_quelle = kleine_vorlage_laden(cfg)
    # Kleine lokale Modelle laufen im Kompaktmodus mit eigener Kurzvorlage – dort gilt diese Vorlage nicht
    wahl = cfg.get("gehirn", "claude")
    abschnitt = cfg.get(wahl) or {} if wahl in ("lokal", "openai") else {}
    print(json.dumps({"eingebaut": SYSTEM_VORLAGE, "eigen": text if quelle else None, "datei": quelle or "",
                      "platzhalter": list(PLATZHALTER),
                      "klein": {"eingebaut": KOMPAKT_AUFTRAG, "eigen": klein if klein_quelle else None,
                                "datei": klein_quelle or "", "platzhalter": list(PLATZHALTER_KLEIN)},
                      "kompakt": bool(abschnitt) and kompakt_fuer(abschnitt),
                      "modell": str(abschnitt.get("modell") or "")}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description="local-smarthome mit Claude als Gehirn")
    p.add_argument("--config", help="Pfad zur config.yaml")
    p.add_argument("--text", action="store_true", help="Chat im Terminal")
    p.add_argument("--laut", action="store_true", help="im Textmodus Antworten sprechen")
    p.add_argument("--geraete", action="store_true", help="Audiogeräte auflisten")
    p.add_argument("--test-mikro", action="store_true")
    p.add_argument("--test-sprache", metavar="TEXT")
    p.add_argument("--test-ha", action="store_true", help="Home-Assistant-Verbindung prüfen")
    p.add_argument("--systemprompt", action="store_true", help="fertigen Systemprompt anzeigen")
    p.add_argument("--systemprompt-anlegen", action="store_true",
                   help="eingebaute Vorlage nach systemprompt.txt kopieren, um sie zu bearbeiten")
    p.add_argument("--systemprompt-vorlage", action="store_true",
                   help="Vorlage des Systemprompts als JSON (für das Webinterface)")
    p.add_argument("--werkzeuge", action="store_true", help="Werkzeuge der KI als JSON (für das Webinterface)")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    for gespraechig in ("httpx", "httpcore", "anthropic", "urllib3", "primp", "ddgs"):
        logging.getLogger(gespraechig).setLevel(logging.WARNING)

    cfg = laden(args.config)
    from .sprechen import woerterbuch_setzen

    woerterbuch_setzen(cfg["tts"].get("aussprache"))

    if args.werkzeuge or args.systemprompt_vorlage:
        logging.getLogger().setLevel(logging.WARNING)   # das Webinterface liest stdout und stderr zusammen
    if args.werkzeuge:
        import json

        from .werkzeuge import werkzeug_uebersicht

        print(json.dumps(werkzeug_uebersicht(cfg), ensure_ascii=False))
        return
    if args.systemprompt_vorlage:
        systemprompt_vorlage_json(cfg)
        return
    if args.systemprompt or args.systemprompt_anlegen:
        systemprompt_befehl(cfg, anlegen=args.systemprompt_anlegen)
        return
    if args.geraete:
        import sounddevice as sd

        print(sd.query_devices())
        return
    if args.text:
        if not args.debug:
            logging.getLogger().setLevel(logging.WARNING)
        textmodus(cfg, args.laut)
        return
    if args.test_mikro:
        test_mikro(cfg)
        return
    if args.test_ha:
        from .werkzeuge import Werkzeuge

        w = Werkzeuge(cfg, ansage=print)
        if not w.ha_aktiv:
            print("Home Assistant nicht eingerichtet: url in config.yaml und HA_TOKEN in .env setzen.")
            return
        print(w.ha_testen())
        return
    if args.test_sprache:
        test_sprache(cfg, args.test_sprache)
        return

    assistent = Assistent(cfg)
    signal.signal(signal.SIGTERM, assistent.beenden)
    signal.signal(signal.SIGINT, assistent.beenden)
    assistent.starten()
    time.sleep(0.3)
    sys.exit(0)


if __name__ == "__main__":
    main()
