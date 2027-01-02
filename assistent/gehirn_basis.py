"""Was alle Gehirne gemeinsam haben: Systemprompt, Verlauf, Werkzeuge ausführen, Schalten, Bilder und Videos."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Callable

from . import pcmusik, radio, schalten
from .adressen import NICHT_ERLAUBT, Adressen, genannte_unterseite
from .gehirn_angaben import (
    links_einsetzen, platzhalter_fuellen, seite_genannt, seiten_satz, timer_zeit_pruefen, video_adresse_pruefen, videos_im_verlauf,
    wetter_ort_pruefen,
)
from .gehirn_aufrufe import _abgeschrieben
from .gehirn_saetze import (
    AUFTRAEGE, _AKTUELL, _AUSKUNFT, AUSKUNFT_GEFRAGT, _BEHAUPTET, _BILD_NUTZEN, _LAUTSTAERKE_FRAGE, _MEHRTEILIG,
    NUR_STOPP, _RADIO_WOANDERS, SCHALT_AUFTRAG, SEITE_GESUCHT, VIDEO_WUNSCH, _ZUGEGEBEN, bedingt, rueckfrage,
)
from .gehirn_texte import (
    APP_BILDER_HINWEIS, APP_HINWEIS, APP_VIDEO_HINWEIS, BESTAETIGUNG_SPRACHE, BESTAETIGUNG_TON, BILD_WERKZEUG,
    EIGENE_WEBSUCHE_HINWEIS, KACHEL_HINWEIS, LINK_REGEL, MUSIK_HINWEIS, OHNE_BILDSCHIRM, OHNE_WEBSUCHE_HINWEIS,
    RADIO_HINWEIS, SEITE_PROMPT, SMARTHOME_HINWEIS, VIDEO_WERKZEUG, WEBSUCHE_HINWEIS, _ort_text, video_werkzeug,
    vorlage_fuellen, vorlage_laden,
)
from .hilfen import json_dict
from .timerliste import TIMER_WERKZEUGE
from .werkzeuge import HANDELN, NACHSEHEN, SMARTHOME_WERKZEUGE, Werkzeuge, ha_erledigt

log = logging.getLogger("assistent.gehirn")   # derselbe Name in allen gehirn_*.py

MAX_SCHRITTE = 8           # so oft darf das Modell je Frage antworten oder Werkzeuge aufrufen
NICHT_FERTIG = "Damit bin ich leider nicht fertig geworden."
# Zweimal dasselbe in einer Antwort will hier niemand: Aus einem gewünschten Timer wurden acht, weil das Modell den Aufruf wiederholte
# (26.12.2026). Werkzeug → (daran erkennt man, dass es geklappt hat; Satz, falls das Modell danach nichts mehr sagt)
NUR_EINMAL = {
    "timer_stellen": ("gestellt: ", ""),        # sein Ergebnis wird ohnehin vorgelesen
    "notiz_merken": ("Gemerkt.", "Das habe ich mir gemerkt."),
    "aktion_planen": ("Geplant: ", "Das ist geplant."),
    "einkaufsliste_hinzufuegen": ('"hinzugefuegt"', "Das steht auf der Einkaufsliste."),
}


class ServerFehler(RuntimeError):
    """Der KI-Server meldet einen Fehler mitten im Datenstrom (Status 200, dann `data: {"error": …}`)."""


# Werkzeuge, die nur etwas zeigen: Ist das alles, kommt kein Text unter die Bilder bzw. Videos (siehe _nur_bilder)
ZEIGE_WERKZEUGE = ("bild_suchen", "video_zeigen")

ZUSTAND_WERKZEUGE = ("smarthome_frage", "smarthome_geraete")

NICHTS_GESCHALTET = "Das Schalten hat nicht geklappt, es wurde nichts geschaltet."
NUR_BEHAUPTET = "Achtung: Ich habe gerade nichts geschaltet."


def _ganzzahl(wert, sonst: int) -> int:
    """Zahl aus dem Aufruf eines Modells; sonst: fehlt, 0 oder unbrauchbar."""
    try:
        return int(wert or sonst)
    except (TypeError, ValueError):
        return sonst


def _sagen(satz: str, gesamt: list[str], bei_text: Callable[[str], None]) -> None:
    """Text sofort ausgeben und für die ganze Antwort merken."""
    gesamt.append(satz)
    bei_text(satz)


class TonPuffer:
    """Steht zwischen Gehirn und Sprachausgabe. Reicht nach dem Schalten der Bestätigungston, soll auch nichts davor zu hören sein
    („Ich schalte das Licht ein.“) – das weiß man aber erst, wenn geschaltet ist. Bis dahin wartet der Text hier."""

    def __init__(self, bei_text: Callable[[str], None], halten: bool):
        self._bei_text, self.haelt = bei_text, halten
        self._teile: list[str] = []

    def __call__(self, stueck: str) -> None:
        if self.haelt:
            self._teile.append(stueck)
        else:
            self._bei_text(stueck)

    def freigeben(self) -> None:
        """Ab jetzt wird gesprochen, auch was bisher gewartet hat."""
        self.haelt = False
        teile, self._teile = self._teile, []
        for t in teile:
            self._bei_text(t)

    def verwerfen(self) -> None:
        self.haelt, self._teile = False, []


def _abwechselnd(verlauf) -> list[dict]:
    return [{"role": "assistant" if i % 2 else "user", "content": t} for i, t in enumerate(verlauf)]


# Warum aus einer kurzen Anfrage (_ki_json) nichts wurde. Vorher hieß es dann „In „Licht im Büro aus“ steht nichts, was sich
# schalten lässt“, und das Modell behauptete danach, das Licht sei aus (28.12.2026)
KI_FEHLER = {"abgelehnt": "Mein KI-Server hat die Anfrage abgelehnt", "kaputt": "Mein KI-Server meldet gerade einen Fehler",
             "stumm": "Mein KI-Server hat nicht geantwortet"}


class GehirnBasis:
    """Gemeinsames: System-Prompt, Gesprächsverlauf."""

    def __init__(self, cfg: dict, werkzeuge: Werkzeuge, abschnitt: dict, websuche: bool):
        self.cfg = cfg
        self.c = abschnitt
        self.werkzeuge = werkzeuge
        self.websuche = websuche
        self.runden: list[list[dict]] = []
        self.letzte_aktivitaet = 0.0
        self._lock = threading.Lock()
        self.quittung = False   # True: statt einer Antwort nur den Bestätigungston spielen
        self._frage, self._ton_moeglich = "", False     # setzt _quittung_beginnen bei jeder Frage
        self._geschaltet = self._unerledigt = 0
        self.app = False        # True: Fragen aus der Handy-App – gelesen statt gehört, Bestätigung in Worten
        self._bei_bildern: Callable[[list[dict]], None] | None = None   # App: gefundene Bilder an die App
        self._handy_timer = None   # App: Timer-Werkzeuge stellen Timer auf dem Handy (timerliste.HandyTimer)
        self._pc_musik = None      # Windows-App: Musik-Werkzeuge spielen am PC (pcmusik.PcMusik)
        self._bilder_gezeigt = ""  # Suchbegriff, wenn in dieser Antwort Bilder gezeigt wurden (siehe _nur_bilder)
        self._bei_videos: Callable[[list[dict]], None] | None = None   # App/Web-Chat: Video-Karten (videos.py)
        self._videos_gezeigt = ""  # Satz für den Verlauf, wenn video_zeigen Videos gezeigt hat
        self._video_adressen: set[str] = set()   # in dieser Antwort schon gezeigt – keine Karte doppelt
        self._videos_aus_suche = False   # Videos aus der Websuche gezeigt (Video-Auftrag gilt dann als erledigt)
        self._frage_jetzt = ""     # die laufende Frage (Kontext je nach Frage, Werkzeugauswahl im Kompaktmodus)
        self._schaltsaetze: list[str] = []      # Schaltaufträge dieser Frage, die abschließend beantwortet sind
        self._farben_fertig: set[str] = set()   # Lampen, auf die in dieser Antwort schon mehrere Farben verteilt wurden
        self._umgeschaltet: set[str] = set()    # Geräte, die in dieser Antwort schon umgeschaltet wurden
        self._bild_nachrichten: list[dict] = []   # lokal: Nachrichten mit gefundenem Bild, kommen nicht in den Verlauf
        self._schalt_fehler = 0                 # so viele Schaltaufträge sind in dieser Antwort gescheitert
        self.nicht_freigegeben = False          # die letzte Antwort sagt, dass etwas nicht freigegeben ist (Hinweis in der App)
        self._gelaufen: set[str] = set()        # Werkzeuge, die in dieser Antwort wirklich liefen
        self._ki_fehler = ""                    # Schlüssel aus KI_FEHLER, wenn die letzte kurze Anfrage scheiterte
        self._gesperrt = 0                      # davon, weil der Satz wie eine Frage klang
        self._schalt_gesagt = False             # Das Programm hat das Ergebnis schon selbst gesagt
        self._anderes_getan = False             # etwas anderes wurde ausgeführt (Musik, Timer …)
        self._nachgesehen = False               # Bild angehängt oder in dieser Antwort schon etwas nachgesehen
        self._zustand_unbekannt = False         # „wenn das Licht an ist …“, aber der Zustand ließ sich nicht abfragen
        self._blind = False                     # lokal: Der Server nimmt keine Bilder an
        self._adressen = Adressen()             # was in diesem Gespräch geöffnet werden darf
        self._unterseite_genommen = False       # siehe genannte_unterseite
        self._treffer: list[dict] = []          # Treffer der Websuche in dieser Antwort
        self._bild: dict | None = None          # gefundenes Bild, das das Modell noch ansehen soll
        self._offen: tuple[float, schalten.Plan] | None = None   # wartet auf „Ja“: geprüfter Plan, noch nichts geschaltet

    def kompakt(self) -> bool:
        """Kleines Modell mit kurzem Systemprompt? Claude nie, für die anderen siehe GehirnLokal."""
        return False

    def _definitionen(self) -> list[dict]:
        """Werkzeuge fürs Modell; die App bekommt zusätzlich Bilder- und Videosuche (der Lautsprecher hat keinen
        Bildschirm). Videos mit Adresse gehen auch ohne eigene Suchanbieter (z. B. aus Claudes Websuche)."""
        d = list(self.werkzeuge.definitionen())
        if self.app:
            suche = bool(getattr(self.werkzeuge, "bilder_aktiv", False))
            if suche:
                d.append(BILD_WERKZEUG)
            d.append(VIDEO_WERKZEUG if suche else video_werkzeug(suche=False))
        return d

    def _aufruf_pruefen(self, name: str, argumente: dict, text: str,
                        verlauf: list[dict]) -> tuple[dict, str | None]:
        """Vor jedem Werkzeugaufruf, für alle Modelle. Rückgabe: (Argumente, Fehler fürs Modell statt Ausführung)."""
        if self._zustand_unbekannt and name not in ZUSTAND_WERKZEUGE:
            log.info("%s nicht ausgeführt: Ob die Bedingung erfüllt ist, ist unbekannt", name)
            return argumente, json.dumps({"typ": "zurueckgestellt", "hinweis": (
                "Nicht ausgeführt: Ob die Bedingung erfüllt ist, ist unbekannt. Such das Gerät mit smarthome_geraete, oder sag dem Nutzer, "
                "dass du den Zustand nicht kennst, und frag, ob du es trotzdem tun sollst.")}, ensure_ascii=False)
        definition = next((d for d in self._definitionen() if d["name"] == name), None)
        kopie = _abgeschrieben(definition, argumente, text) if definition else None
        if kopie and name in ("video_zeigen", "bild_suchen", "websuche"):
            from .videos import deckung

            if deckung(kopie, text) > 0:   # „Zeig mir ein Video, wie man Brot backt“ → „Brot backen Anleitung“ ist richtig
                kopie = None
        if kopie and name == "smarthome_schalten" and kopie.strip().casefold() in {n.casefold() for n, _ in self.werkzeuge.ablaeufe}:
            kopie = None        # der Name eines Skripts steht dort, damit das Modell ihn so übergibt
        if kopie:
            # SmolLM3 schickte bei „Licht im Büro auf 50 %“ das Beispiel „Dimme das Licht in der Küche auf 30 Prozent“
            log.warning("%s nicht ausgeführt: %r ist ein Beispiel aus der Beschreibung, gesagt war %r", name, kopie, text)
            return argumente, json.dumps({"fehler": f"Nicht ausgeführt: „{kopie}“ ist nur ein Beispiel aus der "
                                                    "Werkzeugbeschreibung. Nimm Raum, Gerät und Werte aus dem Auftrag "
                                                    f"des Nutzers: „{text.strip()}“."}, ensure_ascii=False)
        if name == "einkaufsliste_hinzufuegen":
            return links_einsetzen(argumente, verlauf)
        if name == "timer_stellen":
            return timer_zeit_pruefen(argumente, text), None
        if name == "aktion_planen" and self._sender():
            return self._radio_im_plan(argumente, text), None
        if name == "musik_abspielen" and _RADIO_WOANDERS.search(text) and not self._sender_gesagt(text):
            log.info("Radio in einem anderen Raum gewünscht – Internetradio nicht gestartet")
            return argumente, ("Radio spiele ich nur hier." if not self.werkzeuge.ha_aktiv else json.dumps({"fehler": (
                "Nicht gestartet: Das Internetradio spielt nur hier. Gemeint ist ein Gerät in einem anderen Raum, nimm dafür "
                "smarthome_schalten.")}, ensure_ascii=False))
        if name == "wetter":
            return wetter_ort_pruefen(argumente, text, verlauf), None
        if name == "video_zeigen":
            if getattr(self.werkzeuge, "bilder_aktiv", False):
                argumente = video_adresse_pruefen(argumente, text, verlauf)
            return self._video_adresse_erlaubt(argumente)
        if name == "webseite_lesen" and not self._ist_videosuche(argumente):
            url = str(argumente.get("url") or "")
            # nur einmal je Antwort: Danach darf das Modell von dort aus auch auf die Startseite
            if not self._unterseite_genommen and (genannt := genannte_unterseite(url, text)):
                log.info("Der Nutzer hat %s genannt, das Modell wollte nur %s öffnen – nehme die genannte Adresse", genannt, url)
                self._unterseite_genommen = True
                url, argumente = genannt, {**argumente, "url": genannt}
            return argumente, self._adresse_gesperrt(url)
        return argumente, None

    def _adresse_gesperrt(self, url: str) -> str | None:
        """Selbst zusammengebaute Adressen öffnet das Programm nicht, siehe adressen.py. Rückgabe: Fehler fürs Modell oder None."""
        if self._adressen.erlaubt(url) or not url.startswith(("http://", "https://")):    # ohne http lehnt das Werkzeug selbst ab
            return None
        log.warning("Adresse nicht geöffnet, das Modell hat sie selbst zusammengesetzt: %s", url[:300])
        return json.dumps({"fehler": NICHT_ERLAUBT}, ensure_ascii=False)     # ohne die Adresse: sonst stünde sie in einem Ergebnis

    def _video_adresse_erlaubt(self, argumente: dict) -> tuple[dict, str | None]:
        """Auch für eine Video-Karte wird die Seite geladen. Bekannte Videoportale sind frei, die bekommt kein Fremder zu sehen."""
        from .videos import suche_aus_adresse, video_aus_adresse

        url = str(argumente.get("url") or "").strip()
        if not url or suche_aus_adresse(url) or video_aus_adresse(url) or not (fehler := self._adresse_gesperrt(url)):
            return argumente, None
        if str(argumente.get("anfrage") or "").strip():
            return {k: v for k, v in argumente.items() if k != "url"}, None
        return argumente, fehler

    def _ist_videosuche(self, eingabe: dict) -> bool:
        """webseite_lesen auf der Suchseite von YouTube, gewünscht sind Videos: Daraus wird eine Videosuche, geladen wird die Seite nicht."""
        if not (self.app and VIDEO_WUNSCH.search(self._frage_jetzt or "") and getattr(self.werkzeuge, "bilder_aktiv", False)):
            return False
        from .videos import suche_aus_adresse

        adresse = str(eingabe.get("url") or "")
        return "youtube" in adresse and bool(suche_aus_adresse(adresse))

    def _zurueckstellen(self, namen: list[str]) -> set[int]:
        """→ Stellen in namen. Erst nachsehen, dann handeln: Diese Werkzeuge eines Schritts laufen noch nicht. Ornith rief Bildersuche und Schalten
        zugleich auf und schaltete „auf Farben“, bevor es das Bild gab (24.12.2026)."""
        nachsehen = [i for i, n in enumerate(namen) if n in NACHSEHEN]
        if bedingt(self._frage_jetzt or ""):        # „wenn …, dann …“: immer nur eins, auch eine Suche kann von der Bedingung abhängen
            haus = [i for i in nachsehen if namen[i] in ZUSTAND_WERKZEUGE]
            return set(range(len(namen))) - {(haus or nachsehen or [0])[0]}
        return {i for i, n in enumerate(namen) if n in HANDELN} if nachsehen else set()

    @staticmethod
    def _zurueckgestellt(name: str) -> str:
        log.info("%s zurückgestellt: eins nach dem anderen", name)
        return json.dumps({"typ": "zurueckgestellt", "hinweis": f"Noch NICHT ausgeführt. Lies zuerst die anderen Ergebnisse. Ruf {name} "
                           "danach erneut auf, mit konkreten Angaben aus den Ergebnissen, falls sie dafür nötig sind. Hängt es von einer "
                           "Bedingung ab, die nicht erfüllt ist, ruf es nicht auf."}, ensure_ascii=False)

    def _nach_dem_bild(self) -> str:
        """„Such ein Bild von einem Papagei und stell das Badlicht auf die Farben ein“ → der Teil nach dem Bild. Leer: Die Bilder zu
        zeigen war alles."""
        teile = re.split(r"[,;.!?]|\b(?:und|dann|danach|anschließend)\b", self._frage_jetzt or "", flags=re.IGNORECASE)
        rest = [t.strip() for t in teile if not re.search(r"\b(bild|foto)", t, re.IGNORECASE)]
        return ", ".join(t for t in rest if schalten.schaltsatz(t) or _BILD_NUTZEN.search(t)
                         or any(m.search(t) and HANDELN.intersection(w) for m, w, _ in AUFTRAEGE))

    def _ausfuehren(self, name: str, eingabe: dict) -> str:
        self._nachgesehen = self._nachgesehen or name in NACHSEHEN
        self._gelaufen.add(name)
        if name == "bild_suchen" and self.app:
            return self._bilder_zeigen(eingabe or {})
        if name == "video_zeigen" and self.app:
            return self._videos_zeigen(eingabe or {})
        if self._handy_timer is not None and name in TIMER_WERKZEUGE:
            return self._handy_timer.ausfuehren(name, eingabe or {})
        if name == "webseite_lesen" and self._ist_videosuche(eingabe or {}):   # auf der Suchseite selbst steht nichts Lesbares
            ausgabe = self._videos_zeigen({"url": str(eingabe["url"])})
            self._videos_aus_suche = self._videos_aus_suche or '"gezeigt"' in ausgabe
            return ausgabe
        if name == "smarthome_schalten":
            ausgabe = self._schalten(eingabe or {})
            self._schalt_fehler += json.loads(ausgabe)["typ"] == "error"
            return ausgabe
        self._anderes_getan = self._anderes_getan or name in HANDELN
        if name == "aktion_planen":
            eingabe = self._plan_vorbereiten(eingabe or {})
            if isinstance(eingabe, str):
                return eingabe
            if self._pc_musik is not None and any(isinstance(a, dict) and str(a.get("werkzeug")) in pcmusik.WERKZEUGE
                                                  for a in eingabe.get("aktionen") or []):
                return pcmusik.NICHT_PLANBAR        # der Plan liefe hier und nicht am PC
        if self._pc_musik is not None and name in pcmusik.WERKZEUGE:
            return self._pc_musik.ausfuehren(name, eingabe or {})
        ausgabe = self.werkzeuge.ausfuehren(name, eingabe)
        if name in ("websuche", "webseite_lesen"):
            self._adressen.merken_ergebnis(ausgabe, getattr(self.werkzeuge, "seiten_links", lambda ausgabe: ())(ausgabe))
        if name in ZUSTAND_WERKZEUGE and bedingt(self._frage_jetzt or ""):
            self._zustand_unbekannt = ausgabe.startswith(("Keine passenden", "Fehler")) or '"typ": "error"' in ausgabe
        if name == "webseite_lesen" and self.app:
            ausgabe = self._video_zur_seite(eingabe or {}, ausgabe)
        if name == "websuche":
            ausgabe = self._rezept_beilegen(eingabe or {}, ausgabe)
            self._treffer += [t for t in (json_dict(ausgabe) or {}).get("treffer") or [] if isinstance(t, dict) and t.get("url")]
            if self.app:
                ausgabe = self._videos_aus_websuche(ausgabe)
        return ausgabe

    # ------------------------------------------------ Schalten (docs/PLAN_SCHALTEN.md)

    RUECKFRAGE_S = 60          # so lange gilt ein „Ja“ auf „Soll ich wirklich …?“

    def _ki_json(self, system: str, *verlauf: str) -> dict | None:
        """Kurze Anfrage ohne Werkzeuge und ohne Denkphase, die nur JSON zurückgibt. None: nicht lesbar.
        verlauf: abwechselnd Nutzer, Modell, Nutzer …"""
        raise NotImplementedError

    def _ki_fehler_merken(self, e: Exception) -> None:
        status = getattr(getattr(e, "response", None), "status_code", 0)      # httpx und anthropic
        if status:
            self._ki_fehler = "kaputt" if status >= 500 else "abgelehnt"
        elif not isinstance(e, (ValueError, LookupError, TypeError)):       # die kommen vom Lesen: Antwort da, aber unbrauchbar
            self._ki_fehler = "stumm"
        log.warning("JSON-Anfrage nicht möglich: %s", e)

    def _ki_ausgefallen(self) -> dict:
        """Ergebnis für smarthome_schalten, wenn der KI-Server die Schaltabsicht gar nicht geliefert hat: Den Satz sagt das Programm,
        und das Modell soll es nicht noch fünfmal versuchen."""
        satz = f"{KI_FEHLER[self._ki_fehler]}, deshalb habe ich nichts geschaltet."
        return {"typ": "error", "fehler": satz, "sagen": satz, "ki_fehler": True, "hinweis": (
            "Das wurde dem Nutzer schon gesagt. Schreib kein Wort mehr über das Schalten und ruf smarthome_schalten dafür nicht noch einmal auf.")}

    def schalt_absicht(self, satz: str, vorher=None, fehler: str = "") -> list[dict] | None:
        """KI-Schritt 1: gesprochener Satz → Aktionen. [] = da ist nichts zu schalten, None = Antwort unbrauchbar.
        vorher, fehler: der erste Versuch passte nicht – mit dem Grund noch einmal."""
        prompt = schalten.schalt_prompt(self.werkzeuge.raeume(), self.werkzeuge.ablaeufe)
        t = time.monotonic()
        nochmal = [json.dumps({"aktionen": vorher}, ensure_ascii=False),
                   f"Das stimmt nicht: {fehler} Schreib das JSON für denselben Satz noch einmal richtig."] if fehler else []
        d = self._ki_json(prompt, satz.strip(), *nochmal)
        aktionen = d.get("aktionen", d if "domain" in d else None) if isinstance(d, dict) else None   # Hülle vergessen
        if isinstance(aktionen, dict):
            aktionen = [aktionen]
        log.info("Schaltabsicht (%.1fs) für %r: %s", time.monotonic() - t, satz, json.dumps(aktionen, ensure_ascii=False))
        return [a for a in aktionen if isinstance(a, dict)] if isinstance(aktionen, list) else None

    def _geraete_waehlen(self, satz: str):
        """KI-Schritt 2, nur wenn das Programm einen Namen nicht zuordnen kann: aus den echten Geräten auswählen."""
        def waehlen(wunsch: str, kandidaten: list[dict]) -> list[str]:
            return schalten.auswahl_lesen(self._ki_json(schalten.AUSWAHL_PROMPT, schalten.auswahl_frage(satz, wunsch, kandidaten)),
                                          kandidaten)
        return waehlen

    def _schalten(self, eingabe: dict) -> str:
        satz = str(eingabe.get("satz") or "").strip()
        aktionen = eingabe.get("aktionen")
        if schalten.nur_nachgefragt(self._frage_jetzt):
            self._gesperrt += 1
            if self._gesperrt > 1:      # „haben im Bad auf weiß“ (verhört): Ornith versuchte es siebenmal (24.12.2026)
                return json.dumps({"typ": "error", "fehler": "Das war nur eine Frage, es wird nichts geschaltet.", "schluss": True,
                                   "sagen": "Das klang für mich wie eine Frage, deshalb habe ich nichts geschaltet."}, ensure_ascii=False)
            return json.dumps({"typ": "error", "fehler": "Das war nur eine Frage, es wird nichts geschaltet. Nimm smarthome_frage."},
                              ensure_ascii=False)
        if not aktionen:
            if not satz:
                return json.dumps({"typ": "error", "fehler": "Der Auftrag fehlt (satz)."}, ensure_ascii=False)
            aktionen = self.schalt_absicht(satz)
            if aktionen is None and self._ki_fehler:
                return json.dumps(self._ki_ausgefallen(), ensure_ascii=False)
            if aktionen is None:
                return json.dumps({"typ": "error", "fehler": f"Aus „{satz}“ ließ sich kein Schaltbefehl machen, die Antwort der KI war "
                                                             "unbrauchbar. Es wurde nichts geschaltet."}, ensure_ascii=False)
            if not aktionen:
                return json.dumps({"typ": "error", "fehler": f"In „{satz}“ steht nichts, was sich schalten lässt. Es wurde nichts "
                                                             "geschaltet."}, ensure_ascii=False)
        gesagt = self._frage_jetzt if self._frage_jetzt.strip() != satz else ""
        for versuch in (1, 2):
            try:    # auch gegen das wirklich Gesagte: Beim Umformulieren verlor Nemotron eine Ausnahme (24.12.2026)
                schalten.gesagt_pruefen(gesagt, aktionen, satz)
            except schalten.SchaltFehler as e:
                ergebnis, plan = {"typ": "error", "fehler": str(e)}, None
            else:
                ergebnis, plan = self.werkzeuge.smarthome_schalten(aktionen, satz, self._geraete_waehlen(satz),
                                                                    fertig=self._farben_fertig, umgeschaltet=self._umgeschaltet)
            if ergebnis["typ"] != "error" or ergebnis.get("sagen"):
                break
            if ergebnis.get("sonst_sagen"):      # Ornith schickte sonst jede Farbe einzeln, und die letzte gewann (24.12.2026)
                ergebnis["hinweis"] = ("Nenn im Satz bestimmte Farben mit Namen, mehrere zusammen in einem einzigen Aufruf. "
                                       "Sie werden auf die Lampen verteilt.")
            # Stammen die Angaben aus einem Bild oder Suchergebnis, stehen sie nur in satz und nicht im Gesagten (24.12.2026)
            neu = self.schalt_absicht(satz if self._nachgesehen else gesagt or satz, aktionen, ergebnis["fehler"]) if versuch == 1 else None
            if neu is None and versuch == 1 and self._ki_fehler:
                ergebnis = self._ki_ausgefallen()
                break
            if not neu:
                ergebnis["sagen"] = ergebnis.pop("sonst_sagen", "") or ("Das habe ich nicht sicher verstanden, deshalb habe ich "
                                                                        "nichts geschaltet.")
                break
            aktionen = neu
            if schalten.schaltsatz(gesagt) and not self._nachgesehen:         # der zweite Versuch gilt dem Gesagten, nicht der Umformulierung
                satz, gesagt = gesagt, ""
        if ergebnis["typ"] == "action_done":
            self.werkzeuge.aktion_ausgefuehrt = True
        # Gesperrt ist auch eine abschließende Antwort: Das Programm sagt sie, das Modell soll nichts mehr versuchen
        gesperrt = bool(ergebnis.get("gesperrt") or ergebnis.get("nicht_freigegeben"))
        self.nicht_freigegeben |= gesperrt
        if ergebnis["typ"] in ("action_done", "trocken", "unbestaetigt") or gesperrt:
            self._schaltsaetze.append(satz)
            if plan and plan.hinweis:
                self._farben_fertig.update(plan.betroffen)
            if plan and plan.umgeschaltet:
                self._umgeschaltet.update(plan.betroffen)
        if ergebnis["typ"] in ("trocken", "unbestaetigt") or gesperrt:
            offen = schalten.noch_offen(self._frage_jetzt, self._schaltsaetze)
            if offen:
                ergebnis["hinweis"] = (("Nicht alles davon ist freigegeben" if gesperrt else
                                        "Es wurde nichts geschaltet" if ergebnis["typ"] == "trocken" else
                                        "Es ist nicht nachgewiesen, dass es geklappt hat") + ", und das wurde dem Nutzer schon gesagt. Schreib kein Wort mehr über das "
                                       f"Schalten und ruf smarthome_schalten dafür nicht noch einmal auf. Offen ist nur noch: „{offen}“")
        if ergebnis["typ"] == "rueckfrage":
            self._offen = (time.monotonic(), plan)
            if self.app and len(ergebnis["geraete"]) > 3:       # auf dem Bildschirm ist Platz für die ganze Liste
                ergebnis["sagen"] += "\n\n" + ", ".join(ergebnis["geraete"])
        self._uebersprungen_zeigen(ergebnis)
        return json.dumps(ergebnis, ensure_ascii=False)

    def _uebersprungen_zeigen(self, ergebnis: dict) -> None:
        """Was still ausgelassen wurde, weil es nicht freigegeben ist, steht in der App unter der Antwort. Das Wohnzimmer sagt nichts."""
        namen = ergebnis.get("uebersprungen")
        if self.app and namen:
            rest = f" und {len(namen) - 10} weitere" if len(namen) > 10 else ""
            ergebnis["sagen"] = f"{ergebnis.get('sagen') or 'Erledigt.'}\n\nNicht freigegeben und deshalb ausgelassen: {', '.join(namen[:10])}{rest}"

    def _plan_vorbereiten(self, eingabe: dict) -> dict | str:
        """aktion_planen: Den Satz sofort in Aktionen übersetzen, damit Fehler jetzt auffallen und nicht erst um 22 Uhr.
        Text statt Eingabe: Der KI-Server hat nicht mitgemacht, es wird nichts geplant."""
        aktionen = eingabe.get("aktionen")
        if not isinstance(aktionen, list):
            return eingabe
        neu = []
        for a in aktionen:
            e = a.get("eingabe") if isinstance(a, dict) else None
            if isinstance(e, dict) and a.get("werkzeug") == "smarthome_schalten" and e.get("satz") and not e.get("aktionen"):
                absicht = self.schalt_absicht(str(e["satz"]))
                if absicht is None and self._ki_fehler:
                    return f"Nicht geplant: {KI_FEHLER[self._ki_fehler]}."
                a = {**a, "eingabe": {"satz": e["satz"], "aktionen": absicht or []}}
            neu.append(a)
        return {**eingabe, "aktionen": neu}

    @property
    def rueckfrage_offen(self) -> bool:
        """Es wurde „Soll ich wirklich …?“ gefragt – das Mikrofon soll für die Antwort einmal offen bleiben."""
        return self._offen is not None and time.monotonic() - self._offen[0] <= self.RUECKFRAGE_S

    def _rueckfrage_beantworten(self, text: str, bei_text: Callable[[str], None]) -> str | None:
        """„Ja“ oder „Nein“ auf eine offene Rückfrage, ohne KI. Alles andere ist eine neue Frage (None) – der alte Plan
        verfällt dann, ein spätes „Ja“ schaltet nichts mehr."""
        offen, gilt = self._offen, self.rueckfrage_offen
        self._offen = None
        if not offen or not gilt:
            return None
        if schalten.ist_ja(text):
            ergebnis, plan = self.werkzeuge.schalt_bestaetigt(offen[1])
            if ergebnis["typ"] == "rueckfrage":
                self._offen = (time.monotonic(), plan)
            self._uebersprungen_zeigen(ergebnis)
            self.werkzeuge.aktion_ausgefuehrt = ergebnis["typ"] == "action_done"
            self.nicht_freigegeben = bool(ergebnis.get("gesperrt") or ergebnis.get("nicht_freigegeben"))
            self.quittung = ergebnis["typ"] == "action_done" and not ergebnis.get("sagen") and self._mit_ton()
            antwort = "" if self.quittung else ergebnis.get("sagen") or "Erledigt."
        elif schalten.ist_nein(text):
            self.quittung, antwort = False, "Okay, ich lasse es."
        else:
            return None
        if antwort:
            bei_text(antwort)
        self.runden.append([{"role": "user", "content": text}, {"role": "assistant", "content": antwort or "Erledigt."}])
        self.letzte_aktivitaet = time.monotonic()
        return antwort

    def _schalt_antwort(self, aufrufe: list[tuple[str, str]]) -> str:
        """Rückfrage, Trockenmodus oder „finde ich nicht“: Der Satz steht schon fest, die KI muss nichts mehr formulieren
        (kleine Modelle machten aus Fehlern gern ein „Erledigt“). Leer: das Modell antwortet selbst."""
        if not aufrufe or any(name != "smarthome_schalten" for name, _ in aufrufe):
            return ""
        schluss = next((d["sagen"] for d in (json.loads(e) for _, e in aufrufe) if d.get("schluss")), "")
        if schluss:
            self._schalt_gesagt = True
            return schluss
        saetze, frage, fest = [], False, True
        ergebnisse = [json.loads(e) for _, e in aufrufe]
        for d in ergebnisse:
            fest = fest and (d.get("typ") in ("trocken", "action_done", "unbestaetigt") or bool(d.get("gesperrt")))
            if d.get("typ") != "action_done" or d.get("sagen"):
                if not d.get("sagen"):
                    return ""
                saetze.append(d["sagen"])
                frage = frage or d.get("typ") == "rueckfrage"
        # „Die Lichter waren schon auf 50 Prozent.“ allein klänge, als wäre der andere Auftrag vergessen
        if saetze and all(d.get("unveraendert") or not d.get("sagen") for d in ergebnisse) and not all(d.get("sagen") for d in ergebnisse):
            saetze.append("Der Rest ist erledigt.")
        # Im Trockenmodus formulierte Ornith „ich würde“ zu „sind eingeschaltet worden“ um (24.12.2026)
        if not saetze or not (frage or schalten.nur_schalten(self._frage_jetzt)
                              or (fest and not schalten.noch_offen(self._frage_jetzt, self._schaltsaetze))):
            return ""
        self._schalt_gesagt = True
        return " ".join(saetze)

    def _radio_antwort(self, aufrufe: list[tuple[str, str]]) -> str:
        """Radio gestartet, Sender tot, unbekannt oder nicht eindeutig: Auch dieser Satz steht schon fest. Bei toten Sendern sagte
        Nemotron E4B meistens gar nichts, Ornith probierte denselben Sender bis zu viermal – mit je bis zu 8 s Stille
        (25.12.2026). Leer: das Modell antwortet selbst, etwa weil noch mehr gewünscht war."""
        if [n for n, _ in aufrufe] != ["musik_abspielen"] or _MEHRTEILIG.search(self._frage_jetzt or ""):
            return ""
        from .musik import RADIO_SAETZE

        satz = str(aufrufe[0][1])
        return satz if satz.startswith(RADIO_SAETZE) else ""

    def _nichts_geschaltet_ansagen(self, runde: list[dict], gesamt: list[str], bei_text: Callable[[str], None]) -> None:
        """Ging kein Schaltauftrag durch, muss die Antwort das sagen. Ornith endete nach sieben Fehlern mit „Ich setze sie alle auf
        weiß“ (24.12.2026). Gibt das Modell es selbst zu oder fragt es nach, bleibt seine Antwort, wie sie ist."""
        if falsch := self._falsch_behauptet("".join(gesamt)):
            log.warning("Schalten nur behauptet, kein Aufruf (%r) – stelle es richtig", falsch)
            self._nachtragen(NUR_BEHAUPTET, runde, gesamt, bei_text)
            return
        if not self._schalt_fehler or self._schaltsaetze or self._schalt_gesagt or self._offen:
            return
        letzte = runde[-1]
        inhalt = letzte.get("content") if letzte["role"] == "assistant" else ""
        text = inhalt if isinstance(inhalt, str) else "".join(getattr(b, "text", None) or "" for b in inhalt or [])
        if _ZUGEGEBEN.search(text) or rueckfrage(text):
            return
        # Eine Antwort auf eine echte Frage („Ja, es ist an.“) oder ein anderer erledigter Auftrag („Musik ist leiser.“)
        if text.strip() and not _BEHAUPTET.search(text) and (
                self._gesperrt or self._anderes_getan and not schalten.schaltsatz(self._frage_jetzt)):
            return
        log.warning("Nichts geschaltet, die Antwort sagt es nicht (%r) – sage es selbst", text)
        self._nachtragen(NICHTS_GESCHALTET, runde, gesamt, bei_text)

    @staticmethod
    def _nachtragen(satz: str, runde: list[dict], gesamt: list[str], bei_text: Callable[[str], None]) -> None:
        """Einen Satz des Programms an die Antwort hängen, gesprochen und im Verlauf."""
        _sagen((" " if "".join(gesamt).strip() else "") + satz, gesamt, bei_text)
        letzte = runde[-1]
        if letzte["role"] == "assistant":
            inhalt = letzte.get("content")
            text = inhalt if isinstance(inhalt, str) else "".join(getattr(b, "text", None) or "" for b in inhalt or [])
            letzte["content"] = f"{text} {satz}".strip()
        else:
            runde.append({"role": "assistant", "content": satz})

    def _falsch_behauptet(self, text: str) -> list[str]:
        """Sätze wie „Das Licht im Büro ist jetzt aus“, obwohl kein Schaltbefehl lief. Gemma und Qwen taten das am 28.12.2026 viermal."""
        if not text or self._gelaufen.intersection(SCHALT_AUFTRAG) or not schalten.auftrag_im_satz(self._frage_jetzt or ""):
            return []
        # „Es ist trocken, das Licht bleibt an“ ist bei „Wenn es regnet, …“ keine Behauptung
        return schalten.behauptungen(text, self._frage_jetzt, bool(self._gelaufen.intersection(ZUSTAND_WERKZEUGE)) or bedingt(self._frage_jetzt),
                                     bool(self._gelaufen & HANDELN))

    def _stummes_ende(self, runde: list[dict], gesamt: list[str], bei_text: Callable[[str], None], saetze: list[str]) -> None:
        """Das Modell kam zu keiner Antwort (nur noch Wiederholungen oder MAX_SCHRITTE erreicht): sagen, was erledigt ist, statt zu
        schweigen – und die Runde abschließen, sonst fehlt sie im Verlauf (26.12.2026). saetze: was schon erledigt ist."""
        if runde[-1]["role"] == "assistant":
            return
        gesagt = "".join(gesamt).strip()
        if not gesagt:
            gesagt = " ".join(dict.fromkeys(s for s in saetze if s)) or NICHT_FERTIG
            _sagen(gesagt, gesamt, bei_text)
        log.warning("Keine Antwort nach %d Nachrichten – beende die Frage mit %r", len(runde), gesagt)
        runde.append({"role": "assistant", "content": gesagt})

    def _seite_nennen(self, runde: list[dict], gesamt: list[str], bei_text: Callable[[str], None]) -> None:
        """„Such mir eine Webseite, die über Downhill informiert“: Nemotron suchte, antwortete dann aber nur „Möchtest du eine bestimmte
        Seite lesen?“ oder gar nichts (28.12.2026). Nennt die Antwort keinen Treffer, nennt ihn das Programm."""
        text = platzhalter_fuellen("".join(gesamt), runde)
        gezeigt = self._videos_gezeigt or self._videos_aus_suche or self._bilder_gezeigt
        if not self._treffer or gezeigt or seite_genannt(text, self._treffer, self.app):
            return
        if text.strip() and not self._seite_gewuenscht():
            return
        satz = seiten_satz(self._treffer, self.app)
        log.info("Die Antwort nennt keine gefundene Seite (%r) – nenne sie selbst", text[:120])
        satz = (("\n\n" if self.app else " ") if text.strip() else "") + satz
        _sagen(satz, gesamt, bei_text)
        letzte = runde[-1]
        if letzte["role"] != "assistant":
            runde.append({"role": "assistant", "content": satz})
        elif isinstance(letzte.get("content"), list):       # Claude: Liste aus Blöcken
            letzte["content"] = [*letzte["content"], {"type": "text", "text": satz}]
        else:
            letzte["content"] = (letzte.get("content") or "") + satz

    def _seite_gewuenscht(self) -> bool:
        """Will der Nutzer eine Seite genannt bekommen oder nur die Auskunft? Klare Wünsche erkennt das Programm, über alle anderen
        Formulierungen entscheidet das Modell (kurze Anfrage, nur nach einer Websuche, deren Treffer die Antwort nicht nennt)."""
        frage = self._frage_jetzt or ""
        if self._anderes_getan:         # „such ein Rezept und setz den Link auf die Einkaufsliste“: Die Seite war nur Mittel zum Zweck
            return False
        if SEITE_GESUCHT.search(frage):
            return True
        # „Was gibt es Neues von der NASA?“: Hier wollte Nemotron manchmal trotzdem Seiten nennen
        if _AKTUELL.search(frage) or AUSKUNFT_GEFRAGT.search(frage):
            return False
        return (self._ki_json(SEITE_PROMPT, frage) or {}).get("seite") is True

    def _trocken_ansagen(self, aufrufe: list[tuple[str, str]], gesamt: list[str], bei_text: Callable[[str], None]) -> None:
        """Es war noch etwas anderes gefragt, das Modell antwortet also weiter. Was der Trockenmodus zu sagen hat, welches
        Gerät nicht reagiert hat oder nicht freigegeben ist, sagt trotzdem das Programm, wörtlich und vorweg."""
        for name, ergebnis in aufrufe:
            if name == "smarthome_schalten" and any(x in ergebnis for x in (
                    '"typ": "trocken"', '"typ": "unbestaetigt"', '"gesperrt": true', '"nicht_freigegeben"', '"ki_fehler": true')):
                satz = json.loads(ergebnis)["sagen"] + " "
                self._schalt_gesagt = self._schalt_gesagt or '"ki_fehler": true' in ergebnis
                if satz not in gesamt:
                    _sagen(satz, gesamt, bei_text)

    def _rezept_beilegen(self, eingabe: dict, ausgabe: str) -> str:
        """Rezept gesucht: Das erste lesbare kommt mit den Treffern, siehe Werkzeuge.rezept_beilegen."""
        from .rezept import rezept_gesucht

        if not rezept_gesucht(self._frage_jetzt or "", str(eingabe.get("anfrage") or "")):
            return ausgabe
        d = json_dict(ausgabe)
        if not d or not d.get("treffer"):
            return ausgabe
        return json.dumps(self.werkzeuge.rezept_beilegen(d), ensure_ascii=False)

    def _videos_aus_websuche(self, ausgabe: str, hoechstens: int = 3) -> str:
        """Wollte jemand ein Video oder eine Doku und liefert die Websuche Video-Adressen, kommen die ersten als Karten
        unter die Antwort. Log 21.12.2026: „Kannst du mir eine Dokumentation raussuchen …“ → Websuche fand „DOKU /
        Flugzeugbau bei AIRBUS – YouTube“, das Modell schrieb „Hier sind einige Dokumentationen“ – zu sehen war nichts."""
        if self._bei_videos is None or not VIDEO_WUNSCH.search(self._frage_jetzt or ""):
            return ausgabe
        d = json_dict(ausgabe)
        if d is None:
            return ausgabe
        karten = []
        from .videos import gehoert_zum_anderen_wunsch

        ende = VIDEO_WUNSCH.search(self._frage_jetzt).end()
        for url, titel in videos_im_verlauf([{"role": "tool", "content": ausgabe}]):   # Trefferreihenfolge
            if gehoert_zum_anderen_wunsch(self._frage_jetzt, ende, titel):
                continue
            try:
                karte = self.werkzeuge.video_karte(url, titel.removesuffix(" - YouTube").strip())
            except Exception as e:  # noqa: BLE001
                log.warning("Video-Karte für %s fehlgeschlagen: %s", url, e)
                karte = None
            if karte:
                karten.append(karte)
            if len(karten) >= hoechstens:
                break
        if not karten or not self._videos_senden(karten):
            return ausgabe
        self._videos_aus_suche = True
        log.info("Websuche: %d Videos gezeigt", len(karten))
        d["videos"] = (f"{len(karten)} der Videos ({', '.join(k['titel'] for k in karten if k['titel'])}) sind unter "
                       "deiner Antwort zu sehen und lassen sich dort abspielen. Verweise darauf, statt Links aufzuzählen.")
        return json.dumps(d, ensure_ascii=False)

    def _videos_senden(self, karten: list[dict]) -> list[dict]:
        neu = [k for k in karten if k["url"] not in self._video_adressen]
        self._video_adressen.update(k["url"] for k in neu)
        if neu and self._bei_videos is not None:
            self._bei_videos(neu)
        return neu

    def _videos_zeigen(self, eingabe: dict) -> str:
        """Video-Karten an App/Web-Chat; das Modell bekommt nur Anzahl und Titel, keine Adressen."""
        url, anfrage = str(eingabe.get("url") or "").strip(), str(eingabe.get("anfrage") or "").strip()
        if not url and not anfrage:
            return json.dumps({"fehler": "Gib die Adresse des Videos (url) oder einen Suchbegriff (anfrage) an."},
                              ensure_ascii=False)
        from .videos import suche_aus_adresse

        if url and (begriff := suche_aus_adresse(url) or ("" if url.startswith("http") else url)):
            # Qwen3.5-2B: Adresse einer YouTube-Suche oder der Suchbegriff selbst im Feld url
            log.info("Video: %r ist keine Video-Adresse – suche nach %r", url, anfrage or begriff)
            url, anfrage = "", anfrage or begriff
        anzahl = _ganzzahl(eingabe.get("anzahl"), 3)
        karten = []
        try:
            if url:
                karte = self.werkzeuge.video_karte(url, str(eingabe.get("titel") or ""))
                karten = [karte] if karte else []
            if not karten and anfrage and getattr(self.werkzeuge, "bilder_aktiv", False):
                karten = self.werkzeuge.videos_suchen(anfrage, anzahl)
        except Exception as e:  # noqa: BLE001
            log.warning("Videos zeigen fehlgeschlagen: %s", e)
        if not karten:
            if url and not anfrage:
                return json.dumps({"fehler": "Unter dieser Adresse ist kein Video, das die App zeigen kann. Nimm eine "
                                             "Video-Adresse aus den Suchtreffern."}, ensure_ascii=False)
            return json.dumps({"fehler": "Kein Video gefunden."}, ensure_ascii=False)
        self._videos_senden(karten)
        if len(karten) == 1:
            self._videos_gezeigt = f"Hier ist das Video „{karten[0]['titel']}“." if karten[0]["titel"] \
                else "Hier ist das Video."
        else:
            self._videos_gezeigt = f"Hier sind Videos zu {anfrage}." if anfrage else "Hier sind die Videos."
        ergebnis = {"gezeigt": len(karten), "titel": [k["titel"] for k in karten if k["titel"]]}
        if self.kompakt():
            ergebnis.pop("titel")
        return json.dumps(ergebnis, ensure_ascii=False)

    def _video_zur_seite(self, eingabe: dict, ausgabe: str) -> str:
        """„Öffne doch mal so einen Link“: Liest das Modell eine Video-Seite (Mediathek, YouTube …), kommt das Video
        als Karte unter die Antwort – vorher fasste es nur den Seitentext zusammen (Log vom 21.12.2026)."""
        from .videos import ist_video

        url = str(eingabe.get("url") or "")
        if self._bei_videos is None or not ist_video(url):
            return ausgabe
        d = json_dict(ausgabe)
        titel = str(d.get("titel") or "") if d else ""
        # YouTube-Titel nur ohne Anhängsel („- YouTube“ allein: das Video gibt es nicht, video_karte prüft das dann)
        titel = re.sub(r"\s*-\s*YouTube\s*$", "", titel) if "YouTube" in titel else titel.split(" - ")[0]
        try:
            karte = self.werkzeuge.video_karte(url, titel.strip())
        except Exception as e:  # noqa: BLE001
            log.warning("Video-Karte für %s fehlgeschlagen: %s", url, e)
            karte = None
        if not karte or not self._videos_senden([karte]):
            return ausgabe
        log.info("Video-Seite gelesen: Karte gezeigt (%s)", karte["quelle"])
        if d is not None:
            d["video"] = "Das Video ist unter deiner Antwort zu sehen und lässt sich dort abspielen."
            return json.dumps(d, ensure_ascii=False)
        return ausgabe

    def _bilder_zeigen(self, eingabe: dict) -> str:
        """Bilder suchen und an die App schicken; das Modell bekommt nur, wie viele es sind – keine Adressen."""
        anfrage = str(eingabe.get("anfrage") or "").strip()
        if not anfrage:
            return json.dumps({"fehler": "Suchbegriff fehlt."}, ensure_ascii=False)
        anzahl = _ganzzahl(eingabe.get("anzahl"), 8)
        try:
            bilder = self.werkzeuge.bilder_suchen(anfrage, anzahl)
        except Exception as e:  # noqa: BLE001
            log.warning("Bildersuche fehlgeschlagen: %s", e)
            bilder = []
        if not bilder:
            return json.dumps({"fehler": "Keine Bilder gefunden."}, ensure_ascii=False)
        if self._bei_bildern is not None:
            self._bei_bildern(bilder)
        self._bilder_gezeigt = anfrage
        ergebnis = {"gezeigt": len(bilder), "titel": [b["titel"] for b in bilder[:5] if b["titel"]]}
        if self.kompakt():
            ergebnis.pop("titel")   # Qwen 2.5 1,5B zählte sonst alle Titel als Liste mit Links auf
        rest = self._nach_dem_bild()
        if rest:
            if self._darf_bilder_sehen():
                self._bild = self.werkzeuge.bild_laden(bilder)
                log.info("Bild für das Modell: %s", f"{len(self._bild['b64']) * 3 // 4 // 1000} kB" if self._bild else "keins ladbar")
            ergebnis["hinweis"] = (("Das erste Bild bekommst du zu sehen. " if self._bild else "Du siehst die Bilder nicht. ")
                                   + f"Der Nutzer sieht sie schon. Jetzt fehlt noch: „{rest}“")
        return json.dumps(ergebnis, ensure_ascii=False)

    def _darf_bilder_sehen(self) -> bool:
        return bool((self.cfg.get("app") or {}).get("anhaenge_bilder", True))

    def _nur_bilder(self, aufrufe: list[tuple[str, str]]) -> bool:
        """„Zeig mir ein Bild von …“: Sind Bilder zu sehen und war die Bildersuche alles, ist die Antwort fertig – ohne
        Text darunter (Ben: „einfach das Bild und fertig“). Das Modell schrieb sonst Sätze wie „Die Bilder sind bereits
        in deiner App zu sehen. Keine Links wurden angegeben …“ oder ließ eine „**tool_call**“-Marke stehen (19.12.2026)."""
        gezeigt = self._bilder_gezeigt or self._videos_gezeigt
        if not (gezeigt and aufrufe and all(name in ZEIGE_WERKZEUGE for name, _ in aufrufe)) or self._nach_dem_bild():
            return False
        log.info("Bilder/Videos gezeigt: Antwort ohne Text")
        return True

    def _nur_bild_aufrufe(self, namen: list) -> bool:
        """Nur Bildersuche in der App: dann gehört kein Text zur Antwort (siehe _nur_bilder)."""
        return self.app and bool(namen) and all(n in ZEIGE_WERKZEUGE for n in namen)

    def _bilder_satz(self) -> str:
        """Steht im Verlauf statt einer Antwort, damit das Modell bei der nächsten Frage weiß, was zu sehen war. Ein
        normaler Satz: Kleine Modelle ahmen Klammer-Vermerke sonst in ihren Antworten nach."""
        teile = [f"Hier sind Bilder von {self._bilder_gezeigt}."] if self._bilder_gezeigt else []
        return " ".join(teile + ([self._videos_gezeigt] if self._videos_gezeigt else []))

    def _eigene_websuche_hinweis(self) -> str:
        """Lautsprecher: Adressen nicht vorlesen. App/Web-Chat: auf Nachfrage die vollständige Adresse schreiben."""
        if self.app:
            return EIGENE_WEBSUCHE_HINWEIS.replace(", aber lies keine Adressen vor.", ". " + LINK_REGEL)
        return EIGENE_WEBSUCHE_HINWEIS

    def _mit_ton(self) -> bool:
        if self.app:   # in der App sieht man keinen Ton: Aktionen in Worten bestätigen
            return False
        return self.cfg["homeassistant"].get("bestaetigung", "ton") == "ton"

    def _quittung_beginnen(self, text: str, mit_anhang: bool = False):
        self.quittung = self.nicht_freigegeben = False
        self._bilder_gezeigt = ""
        self._videos_gezeigt = ""
        self._video_adressen = set()
        self._videos_aus_suche = False
        self._treffer = []
        self._unterseite_genommen = False
        self._frage = text
        self._geschaltet = self._unerledigt = 0
        self._schaltsaetze = []
        self._gelaufen = set()
        self._schalt_fehler = self._gesperrt = 0
        self._schalt_gesagt = self._anderes_getan = False
        self._farben_fertig = set()
        self._umgeschaltet = set()
        self._nachgesehen = mit_anhang
        self._zustand_unbekannt = False
        self._bild = None
        self._ton_moeglich = self._mit_ton() and not _AUSKUNFT.search(text)

    def _quittung_pruefen(self, aufrufe: list[tuple[str, str]]) -> bool:
        """aufrufe: (Werkzeug, Ergebnis) einer Runde. True = fertig, das Modell nicht noch einmal fragen."""
        if any(name not in SMARTHOME_WERKZEUGE for name, _ in aufrufe):
            self._ton_moeglich = False
        erledigt = [ha_erledigt(name, ergebnis) for name, ergebnis in aufrufe]
        self._geschaltet += sum(erledigt)
        # Nicht geschaltet, aber auch nicht nur nachgesehen oder zurückgestellt: Dazu ist noch etwas zu sagen
        self._unerledigt += sum(1 for (name, ergebnis), ok in zip(aufrufe, erledigt)
                                if not ok and name not in ZUSTAND_WERKZEUGE and '"typ": "zurueckgestellt"' not in ergebnis)
        if not (self._ton_moeglich and erledigt and all(erledigt)):
            return False
        # „Licht aus und Rollos runter“ steckt in einem Aufruf; „Licht aus und spiel Musik“ nicht
        alles = all(n == "smarthome_schalten" for n, _ in aufrufe) and schalten.nur_schalten(self._frage)
        if not alles and self._geschaltet < 2 and _MEHRTEILIG.search(self._frage):
            return False
        self.quittung = True
        log.info("Aktion erledigt: nur Bestätigungston")
        return True

    def _ton_puffer(self, bei_text: Callable[[str], None]) -> TonPuffer:
        """Text nur zurückhalten, wenn es nach einem Smarthome-Befehl klingt: Sonst käme jede Antwort später."""
        befehl = schalten.schaltsatz(self._frage) or any(
            muster.search(self._frage) and {"smarthome_schalten", "musik_steuern"}.intersection(w) for muster, w, _ in AUFTRAEGE)
        return TonPuffer(bei_text, self._ton_moeglich and befehl)

    def _nur_noch_bestaetigt(self, runde: list[dict], gesamt: list[str], puffer: TonPuffer) -> None:
        """Ende der Antwort im Modus „nur Ton“: Bei „Licht im Büro an, dann das im Flur“ wird das Modell noch einmal gefragt, ob
        etwas fehlt. Es antwortet dann oft nur „Beides ist an.“ – auch das ist eine Bestätigung, also Ton statt Worte."""
        text = "".join(gesamt)
        if not (puffer.haelt and self._ton_moeglich and self._geschaltet and self._schaltsaetze) \
                or self._unerledigt or self._schalt_gesagt or self._zustand_unbekannt or rueckfrage(text) \
                or schalten.noch_offen(self._frage, self._schaltsaetze) or runde[-1]["role"] != "assistant":
            return
        log.info("Aktion erledigt: nur Bestätigungston statt %r", text.strip())
        self.quittung = True
        gesamt.clear()
        puffer.verwerfen()

    def _system_texte(self) -> tuple[str, str]:
        a = self.cfg["assistent"]
        ort_text = _ort_text(a)
        notizen = self.werkzeuge.notizen()
        notiz_text = ""
        if notizen:
            notiz_text = "\nDas hast du dir über den Haushalt gemerkt:\n" + "\n".join(f"- {n}" for n in notizen)
        vorlage, _ = vorlage_laden(self.cfg)
        fest = vorlage_fuellen(vorlage, dict(
            name=a["name"], ort_text=ort_text, persoenlichkeit=a["persoenlichkeit"], notizen=notiz_text,
            websuche=(WEBSUCHE_HINWEIS + ("\n" + self._eigene_websuche_hinweis()
                                          if getattr(self.werkzeuge, "web_aktiv", False) else ""))
            if self.websuche else OHNE_WEBSUCHE_HINWEIS,
            smarthome=SMARTHOME_HINWEIS.replace("{bestaetigung}", BESTAETIGUNG_TON if self._mit_ton()
                                               else BESTAETIGUNG_SPRACHE) if self.werkzeuge.ha_aktiv else ""))
        musik = getattr(self.werkzeuge, "musik_moeglich", None)
        if musik is not None and musik():
            fest += "\n\n" + MUSIK_HINWEIS + ("\n" + RADIO_HINWEIS if self._sender() else "")
        zusatz = (a.get("zusatz_regeln") or "").strip()
        if zusatz:
            fest += "\n\nZusätzliche Regeln vom Haushalt:\n" + zusatz
        if self.app:
            fest = fest.replace(OHNE_BILDSCHIRM + "\n", "").replace(OHNE_BILDSCHIRM, "")
            fest += "\n\n" + APP_HINWEIS
            suche = bool(getattr(self.werkzeuge, "bilder_aktiv", False))
            if suche:
                fest += "\n" + APP_BILDER_HINWEIS
            fest += "\n" + APP_VIDEO_HINWEIS.replace("{oder_suche}", ", sonst mit \"anfrage\" (Suchbegriff)"
                                                      if suche else "")
        return fest, self._kontext()

    def _sender(self) -> list[dict]:
        """Eingetragene Radiosender (ohne Musik: keine)."""
        liste = getattr(self.werkzeuge, "radiosender", None)
        return liste() if liste is not None else []

    def _sender_gesagt(self, text: str) -> dict | None:
        """Der Radiosender, den der Satz nennt („SWR drei an“)."""
        sender = self._sender()
        return radio.im_satz(text, sender) if sender else None

    def _radio_im_plan(self, argumente: dict, text: str) -> dict:
        """„Mach in 10 Minuten SWR3 an“: Nemotron E4B plante „Musik abspielen“ ohne den Sender (25.12.2026)."""
        sender = self._sender_gesagt(text)
        musik = [a for a in argumente.get("aktionen") or [] if isinstance(a, dict) and a.get("werkzeug") == "musik_abspielen"
                 and isinstance(a.get("eingabe"), dict)]
        if len(musik) == 1 and (sender or re.search(r"\bradio\b", text, re.IGNORECASE)):
            musik[0]["eingabe"]["art"] = "radio"
            if sender:
                musik[0]["eingabe"]["suche"] = sender["name"]
        return argumente

    def _kontext(self) -> str:
        """„Stand jetzt“: Uhrzeit, Lautstärke, Timer – bei Fragen aus der App die Timer des Handys.

        Die Lautstärke nur, wenn die Frage danach klingt („lauter“, „leiser“, „Lautstärke“): Sonst kommentierte das
        Modell sie ungefragt („Die Uhrzeit und die Lautstärke haben keinen Einfluss auf die Zubereitung“, 19.12.2026).
        Die Uhrzeit bleibt immer drin – „morgen“, „heute Abend“, Timer und Termine brauchen sie."""
        frage = getattr(self, "_frage_jetzt", "")
        laut = not frage or bool(_LAUTSTAERKE_FRAGE.search(frage))
        eigenes = {} if self._handy_timer is None else {"timer_text": self._handy_timer.kontext()}
        if self._pc_musik is not None:          # die Lautstärke des Pi ist am PC nicht gemeint
            eigenes["musik_text"], laut = self._pc_musik.kontext(), False
        return self.werkzeuge.kontext(lautstaerke=laut, **eigenes)

    def _verlauf(self) -> list[dict]:
        nachrichten: list[dict] = []
        for runde in self.runden:
            nachrichten.extend(runde)
        return nachrichten

    def _verlauf_vorbereiten(self):
        if time.monotonic() - self.letzte_aktivitaet > self.c["verlauf_minuten"] * 60:
            self.runden = []
            self._adressen.leeren()
        n = int(self.c["max_runden"])
        self.runden = self.runden[-(n - 1):] if n > 1 else []

    def _frage_beginnen(self, text: str, bei_text, bei_bildern, bei_videos, handy_timer, pc_musik=None) -> str | None:
        """Anfang jeder Frage. → die fertige Antwort, wenn es nur ein Ja oder Nein auf eine Rückfrage war, sonst None."""
        self._bei_bildern, self._bei_videos, self._handy_timer = bei_bildern, bei_videos, handy_timer
        self._pc_musik = pc_musik
        self._frage_jetzt = text.removesuffix(KACHEL_HINWEIS)       # sonst gälte der Hinweis als weiterer Wunsch (27.12.2026)
        self._verlauf_vorbereiten()
        self._adressen.merken_frage(text)
        getattr(self.werkzeuge, "ablaeufe_auffrischen", lambda: None)()
        return self._klingeln_beenden(text, bei_text) or self._rueckfrage_beantworten(text, bei_text)

    def _klingeln_beenden(self, text: str, bei_text: Callable[[str], None]) -> str | None:
        """„Stop“, während ein Timer klingelt: Das Klingeln geht vor. Vorher stoppte es zweimal die Musik (28.12.2026)."""
        if not text.strip() or not NUR_STOPP.search(text):
            return None
        am_geraet = self._handy_timer is not None and self._handy_timer.klingeln_stoppen()      # Handy oder PC (30.12.2026)
        if not getattr(self.werkzeuge, "klingeln_stoppen", lambda: False)() and not am_geraet:
            return None
        self._offen, self.quittung = None, False
        self.werkzeuge.aktion_ausgefuehrt = True
        antwort = "Okay, das Klingeln ist aus."
        bei_text(antwort)
        self.runden.append([{"role": "user", "content": text}, {"role": "assistant", "content": antwort}])
        self.letzte_aktivitaet = time.monotonic()
        return antwort

    def vergessen(self):
        with self._lock:
            self.runden = []
            self._adressen.leeren()
            self._offen = None

    def rueckfrage_verwerfen(self):
        """„Stopp“ statt Ja oder Nein: Ein späteres „Ja“ darf nichts mehr schalten."""
        self._offen = None

    def gedaechtnis(self) -> dict:
        """Was der Verlauf gerade noch weiß: Anzahl Runden (Frage + Antwort) und Sekunden bis zum Vergessen
        (die Uhr läuft ab der letzten Antwort; 0 = nichts mehr im Gedächtnis)."""
        with self._lock:
            n = int(self.c["max_runden"])
            runden = len(self.runden[-n:]) if n > 0 else 0
            rest = self.c["verlauf_minuten"] * 60 - (time.monotonic() - self.letzte_aktivitaet)
        if runden == 0 or rest <= 0:
            return {"runden": 0, "rest_s": 0}
        return {"runden": runden, "rest_s": int(rest)}
