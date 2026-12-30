"""Verbindung zum Pi über die App-Schnittstelle (docs/API.md)."""
from __future__ import annotations

import http.client
import json
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

ANTWORT_TIMEOUT_S = 310         # so lange darf zwischen zwei Antwortstücken Ruhe sein (Werkzeuge, Websuche)
UNERREICHBAR = "Der Pi antwortet nicht. Stimmt die Adresse, und ist er an?"


class PiFehler(Exception):
    def __init__(self, text: str, code: int = 0):
        super().__init__(text)
        self.code = code


class _KeineUmleitung(urllib.request.HTTPRedirectHandler):
    """Der Zugangsschlüssel darf nicht zu einem anderen Rechner wandern."""

    def redirect_request(self, *a, **kw):
        return None


_oeffnen = urllib.request.build_opener(urllib.request.ProxyHandler({}), _KeineUmleitung).open


def adresse_pruefen(text: str) -> str:
    """„claude.heim.local“ → „http://claude.heim.local“; ValueError, wenn es keine Adresse ist."""
    t = str(text or "").strip().rstrip("/")
    if "://" not in t:
        t = "http://" + t
    if not re.fullmatch(r"https?://(\[[0-9a-fA-F:]+\]|[\w.-]+)(:\d{1,5})?", t):
        raise ValueError("Das ist keine Adresse. Beispiel: claude.heim.local")
    return t


class Pi:
    def __init__(self, adresse: str, schluessel: str = "", oeffnen=_oeffnen):
        self.adresse, self.schluessel, self._oeffnen = adresse, schluessel, oeffnen

    def _kopf(self) -> dict:
        return {"X-Assistent": "1", **({"Authorization": "Bearer " + self.schluessel} if self.schluessel else {})}

    def anfrage(self, pfad: str, daten: dict | None = None, timeout: float = 6, wav: bytes | None = None) -> dict:
        kopf, koerper = self._kopf(), wav
        if wav is not None:
            kopf["Content-Type"] = "audio/wav"
        if daten is not None:
            koerper, kopf["Content-Type"] = json.dumps(daten).encode(), "application/json; charset=utf-8"
        try:
            with self._oeffnen(urllib.request.Request(self.adresse + pfad, koerper, kopf), timeout=timeout) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                text = json.loads(e.read())["fehler"]
            except (ValueError, KeyError, TypeError, OSError):
                text = f"Fehler {e.code}"
            raise PiFehler(str(text), e.code) from None
        except (OSError, ValueError):
            raise PiFehler(UNERREICHBAR) from None
        if not isinstance(d, dict):
            raise PiFehler(UNERREICHBAR)
        return d

    def koppeln(self, code: str, name: str) -> str:
        """Code aus System → Handy-App gegen einen Zugangsschlüssel tauschen."""
        self.schluessel = ""
        self.schluessel = str(self.anfrage("/api/app/koppeln", {"code": code, "name": name}).get("token") or "")
        if not self.schluessel:
            raise PiFehler("Der Pi hat keinen Schlüssel geschickt.")
        return self.schluessel

    def sender(self) -> list[dict]:
        liste = self.anfrage("/api/app/radio").get("sender")
        if not isinstance(liste, list):
            raise PiFehler("Die Senderliste ist nicht abrufbar.")
        return liste

    def befehle(self) -> list[dict]:
        liste = self.anfrage("/api/app/befehle").get("befehle")
        return [b for b in liste if isinstance(b, dict) and b.get("titel")] if isinstance(liste, list) else []

    def status(self, geraete: list[str]) -> dict:
        return self.anfrage("/api/app/status" + ("?geraete=" + quote(",".join(geraete), safe=",") if geraete else ""), timeout=10)

    def schalten(self, geraet: str) -> dict:
        return self.anfrage("/api/app/schalten", {"entity": geraet}, timeout=20)

    def vergessen(self):
        self.anfrage("/api/app/vergessen", {})

    def musik_ergebnis(self, kennung: str, text: str):
        self.anfrage("/api/app/pc_musik", {"id": kennung, "text": text})

    def hoeren(self, wav: bytes) -> str:
        return str(self.anfrage("/api/app/hoeren", timeout=70, wav=wav).get("text") or "").strip()

    def fragen(self, daten: dict) -> Antwort:
        return Antwort(self.adresse, self._kopf(), daten)


class Antwort:
    """Laufende Antwort auf /api/app/fragen: liefert (Ereignis, Daten). trennen() geht jederzeit."""

    def __init__(self, adresse: str, kopf: dict, daten: dict):
        ziel = urlsplit(adresse)
        art = http.client.HTTPSConnection if ziel.scheme == "https" else http.client.HTTPConnection
        v = art(ziel.hostname, ziel.port, timeout=8)
        try:
            v.connect()
            self._sock = v.sock                  # http.client gibt ihn nach der Antwort ab
            self._sock.settimeout(ANTWORT_TIMEOUT_S)
            v.request("POST", "/api/app/fragen", json.dumps(daten).encode(), {**kopf, "Content-Type": "application/json; charset=utf-8"})
            self._r = v.getresponse()
            if self._r.status == 200:
                return
            try:
                text = json.loads(self._r.read(10_000))["fehler"]
            except (ValueError, KeyError, TypeError):
                text = f"Fehler {self._r.status}"
        except (OSError, http.client.HTTPException):
            v.close()
            raise PiFehler(UNERREICHBAR) from None
        self._r.close()
        raise PiFehler("Dieser PC ist nicht mehr gekoppelt." if self._r.status == 401 else str(text), self._r.status)

    def __iter__(self):
        ereignis, roh = "", ""
        try:
            for zeile in self._r:
                z = zeile.decode("utf-8", "replace").rstrip("\r\n")
                if z.startswith("event:"):
                    ereignis = z[6:].strip()
                elif z.startswith("data:"):
                    roh += z[5:].strip()
                elif not z and roh:
                    try:
                        daten = json.loads(roh)
                    except ValueError:
                        daten = None
                    if isinstance(daten, dict):
                        yield ereignis, daten
                    ereignis, roh = "", ""
        except (OSError, http.client.HTTPException):
            return                               # abgerissen oder getrennt
        finally:
            self._r.close()

    def trennen(self):
        try:
            self._sock.shutdown(socket.SHUT_RDWR)      # beim nächsten Stück merkt es der Pi und bricht ab
        except OSError:
            pass
