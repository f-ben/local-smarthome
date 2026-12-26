"""Gemeinsame Helfer (assistent/hilfen.py): Umlaute, Befehle ausführen, JSON lesen und in einem Zug schreiben."""
import json
import os
import sys
from pathlib import Path

import pytest

from assistent.hilfen import befehl_ausfuehren, json_dict, json_schreiben, umlaute


def test_umlaute():
    assert umlaute("äpfel für die größe, öl") == "aepfel fuer die groesse, oel"
    assert umlaute("Café & Ärger") == "Café & Ärger"      # nur kleine Umlaute, sonst nichts
    assert umlaute("") == ""


@pytest.mark.parametrize("text, erwartet", [
    ('{"a": 1}', {"a": 1}),
    ("{}", {}),
    ("[1, 2]", None),
    ('"text"', None),
    ("null", None),
    ("kein JSON", None),
    ("", None),
    (None, None),
    ([{"type": "text"}], None),
])
def test_json_dict(text, erwartet):
    assert json_dict(text) == erwartet


def test_befehl_ausgabe_und_rueckgabewert():
    rc, aus = befehl_ausfuehren([sys.executable, "-c",
                                 "import sys; print('raus'); print('fehler', file=sys.stderr); sys.exit(3)"])
    assert rc == 3 and "raus" in aus and "fehler" in aus


def test_befehl_mit_eingabe():
    """Passwörter gehen über die Eingabe, nie über die Befehlszeile."""
    rc, aus = befehl_ausfuehren([sys.executable, "-c", "print(input()[::-1])"], eingabe="geheim\n")
    assert (rc, aus.strip()) == (0, "mieheg")


def test_befehl_fehlt_oder_dauert_zu_lange():
    rc, aus = befehl_ausfuehren(["gibt-es-nicht-4711"])
    assert rc == 1 and aus
    rc, aus = befehl_ausfuehren([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5)
    assert rc == 1 and "timed out" in aus


def test_json_schreiben_legt_ordner_an_und_ersetzt(tmp_path):
    datei = tmp_path / "daten" / "liste.json"
    json_schreiben(datei, [{"name": "Müsli"}])
    json_schreiben(datei, [{"name": "Öl"}])
    assert json.loads(datei.read_text(encoding="utf-8")) == [{"name": "Öl"}]
    assert "Öl" in datei.read_text(encoding="utf-8")      # lesbar, nicht \u00d6
    assert os.listdir(datei.parent) == ["liste.json"]     # keine Nebendatei bleibt liegen


def test_json_schreiben_setzt_rechte_vor_dem_umbenennen(tmp_path, monkeypatch):
    """Die Schlüssel der App-Geräte sind nie für andere lesbar, auch nicht für einen Augenblick."""
    ablauf, chmod, replace = [], Path.chmod, Path.replace
    monkeypatch.setattr(Path, "chmod", lambda self, modus, **k: (ablauf.append((self.name, modus)), chmod(self, modus))[1])
    monkeypatch.setattr(Path, "replace", lambda self, ziel: (ablauf.append((self.name, "ersetzt")), replace(self, ziel))[1])
    json_schreiben(tmp_path / "g.json", [], rechte=0o600)
    assert ablauf == [("g.json.neu", 0o600), ("g.json.neu", "ersetzt")]
    ablauf.clear()
    json_schreiben(tmp_path / "offen.json", [])
    assert ablauf == [("offen.json.neu", "ersetzt")]


def test_json_schreiben_laesst_die_alte_datei_bei_einem_fehler(tmp_path):
    datei = tmp_path / "liste.json"
    json_schreiben(datei, ["alt"])
    with pytest.raises(TypeError):
        json_schreiben(datei, [object()])
    assert json.loads(datei.read_text(encoding="utf-8")) == ["alt"]
