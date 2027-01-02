"""Kleine Helfer, die mehrere Module brauchen. Nur Standardbibliothek: Auch das Webinterface nutzt sie, und RAM ist knapp."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def umlaute(text: str) -> str:
    """„größe“ → „groesse“, zum Vergleichen. Nur Kleinbuchstaben, der Aufrufer schreibt vorher klein."""
    return text.translate(_UMLAUTE)


def befehl_ausfuehren(befehl: list[str], timeout: float = 20.0, eingabe: str | None = None) -> tuple[int, str]:
    """Rückgabewert und Ausgabe (samt Fehlerausgabe); fehlt der Befehl oder dauert er zu lange: 1 und die Meldung.
    eingabe: Text für die Standardeingabe. Passwörter gehören hierhin, nie auf die Befehlszeile."""
    try:
        r = subprocess.run(befehl, input=eingabe, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def speicherort(text) -> str:
    r"""\\server\freigabe\ordner und smb://… → //server/freigabe/ordner; ein Pfad am Pi bleibt, wie er ist."""
    t = str(text or "").strip()
    if t.startswith("\\") or t.lower().startswith("smb:") or t.startswith("//"):
        t = t.replace("\\", "/")
        return "//" + (t[4:] if t.lower().startswith("smb:") else t).strip("/")
    return t


def json_dict(text) -> dict | None:
    """JSON-Objekt aus einem Text; None, wenn es keins ist (kein JSON, eine Liste, gar kein Text)."""
    try:
        d = json.loads(text)
    except (ValueError, TypeError):
        return None
    return d if isinstance(d, dict) else None


def json_schreiben(datei: Path, daten, rechte: int | None = None):
    """In einem Zug ersetzen: Wer die Datei liest, sieht nie eine halbe. rechte gelten schon vor dem Umbenennen."""
    datei.parent.mkdir(parents=True, exist_ok=True)
    neu = datei.with_name(datei.name + ".neu")
    neu.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
    if rechte is not None:
        neu.chmod(rechte)
    neu.replace(datei)
