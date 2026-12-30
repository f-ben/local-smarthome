"""Timer am PC: Die KI stellt und löscht sie über das Ereignis „timer“ (docs/API.md), klingeln tut der PC."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import winsound
from pathlib import Path
from typing import Callable

from assistent.hilfen import json_schreiben

log = logging.getLogger(__name__)
TON = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Media" / "Alarm01.wav"


def klingeln(an: bool):
    winsound.PlaySound(str(TON) if an else None, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP if an else 0)


class Wecker:
    """Überlebt einen Neustart der App. Was währenddessen ablief, steht danach da, klingelt aber nicht mehr nach."""

    def __init__(self, datei: Path, abgelaufen: Callable[[str], None], klingeln=klingeln, uhr=time.time):
        self._datei, self._abgelaufen, self._klingeln, self._uhr = datei, abgelaufen, klingeln, uhr
        self._lock = threading.RLock()
        self._ruhe_ab = 0.0                      # bis dahin klingelt es; 0 = still
        try:
            gelesen = json.loads(datei.read_text(encoding="utf-8"))
            self._timer = [{"id": str(t["id"]), "name": str(t["name"]), "dauer_s": float(t["dauer_s"]), "ende": float(t["ende"]),
                            "nachricht": str(t["nachricht"]), "klingeln_s": float(t["klingeln_s"])} for t in gelesen]
        except (OSError, ValueError, KeyError, TypeError):
            self._timer = []
        self._fertig = [t for t in self._timer if t["ende"] <= uhr()]
        self._timer = [t for t in self._timer if t not in self._fertig]

    def an_pi(self) -> list[dict]:
        with self._lock:
            return [{"id": t["id"], "name": t["name"], "dauer_s": t["dauer_s"], "rest_s": max(0.0, t["ende"] - self._uhr())}
                    for t in self._timer]

    def fuer_frage(self) -> list[dict]:
        """Für jede Frage an den Pi: laufende Timer, dazu die klingelnden, damit „stop“ sie ausmachen kann."""
        with self._lock:
            return self.an_pi() + [{"id": t["id"], "name": t["name"], "dauer_s": t["dauer_s"], "rest_s": 0.0, "klingelt": True}
                                   for t in self._fertig if self._ruhe_ab]

    def stand(self) -> dict:
        with self._lock:
            return {"laufend": sorted(self.an_pi(), key=lambda t: t["rest_s"]),
                    "abgelaufen": [t["nachricht"] or f"{t['name']} ist abgelaufen." for t in self._fertig]}

    def verarbeiten(self, daten: dict):
        """Ereignis „timer“ vom Pi."""
        with self._lock:
            t = daten.get("stellen")
            if isinstance(t, dict):
                dauer = float(t.get("dauer_s") or 0)
                self._timer.append({"id": str(t.get("id")), "name": str(t.get("name") or "Timer"), "dauer_s": dauer, "ende": self._uhr() + dauer,
                                    "nachricht": str(t.get("nachricht") or ""), "klingeln_s": float(t.get("klingeln_s") or 0) or 600})
            weg = daten.get("loeschen") or []
            self.loeschen(*weg)
            if any(t["id"] in weg for t in self._fertig):
                self._fertig = [t for t in self._fertig if t["id"] not in weg]
                if not self._fertig:
                    self.aus()

    def loeschen(self, *ids: str):
        with self._lock:
            self._timer = [t for t in self._timer if t["id"] not in ids]
            json_schreiben(self._datei, self._timer)

    def aus(self):
        """Klingeln beenden und die Meldungen wegräumen."""
        with self._lock:
            if self._ruhe_ab:
                self._klingeln(False)
            self._ruhe_ab, self._fertig = 0.0, []

    def pruefen(self):
        with self._lock:
            jetzt = self._uhr()
            faellig = [t for t in self._timer if t["ende"] <= jetzt]
            if faellig:
                self._fertig += faellig
                self.loeschen(*[t["id"] for t in faellig])
                self._ruhe_ab = max(self._ruhe_ab, jetzt + max(t["klingeln_s"] for t in faellig))
                self._klingeln(True)
            elif self._ruhe_ab and jetzt > self._ruhe_ab:
                self._klingeln(False)
                self._ruhe_ab = 0.0
        for t in faellig:
            log.info("Timer abgelaufen: %s", t["name"])
            self._abgelaufen(t["nachricht"] or f"{t['name']} ist abgelaufen.")

    def laufen(self):
        while True:
            time.sleep(0.3)
            try:
                self.pruefen()
            except Exception:  # noqa: BLE001
                log.exception("Timer")
