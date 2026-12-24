"""Reiter „Werkzeuge“ im Webinterface: Übersicht aller Werkzeuge der KI."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from assistent.config import STANDARD, _mischen
from assistent.werkzeuge import BEREICHE, Werkzeuge, werkzeug_uebersicht


def _cfg(tmp_path, **extra):
    c = _mischen(STANDARD, extra)
    c["daten_ordner"] = tmp_path / "daten"
    c["basis_ordner"] = tmp_path
    return c


def _nach_name(u):
    return {w["name"]: w for w in u["werkzeuge"]}


def test_aktive_wie_im_modell_und_abgeschaltete_mit_grund(tmp_path):
    c = _cfg(tmp_path)
    u = werkzeug_uebersicht(c)
    w = _nach_name(u)
    modell = {d["name"] for d in Werkzeuge(c, ansage=print).definitionen()}
    assert modell <= {n for n, e in w.items() if e["aktiv"]}
    # Ohne Home Assistant: Smart-Home- und Strom-Werkzeug abgeschaltet, mit Grund
    assert not w["smarthome_schalten"]["aktiv"] and "HA_TOKEN" in w["smarthome_schalten"]["bedingung"]
    assert not w["strom_ueberschuss_pruefen"]["aktiv"]
    assert w["timer_stellen"]["aktiv"] and w["timer_stellen"]["bedingung"] == ""
    assert w["timer_stellen"]["schaltet"] and not w["wetter"]["schaltet"]


def test_jedes_werkzeug_hat_einen_bereich_und_parameter(tmp_path):
    u = werkzeug_uebersicht(_cfg(tmp_path))
    bekannt = {n for namen in BEREICHE.values() for n in namen}
    assert {w["name"] for w in u["werkzeuge"]} <= bekannt      # neues Werkzeug → in BEREICHE eintragen
    timer = _nach_name(u)["timer_stellen"]
    felder = {p["name"]: p for p in timer["parameter"]}
    assert felder["name"]["pflicht"] and felder["sekunden"]["typ"] == "Zahl"
    assert "Dauer in Sekunden" in felder["sekunden"]["beschreibung"]
    assert not felder["sekunden"]["pflicht"] and not felder["uhrzeit"]["pflicht"]     # eins von beiden reicht
    musik = _nach_name(u)["musik_steuern"]
    assert "naechstes" in next(p for p in musik["parameter"] if p["name"] == "aktion")["werte"]


def test_home_assistant_schaltet_strom_und_smarthome_frei(tmp_path):
    c = _cfg(tmp_path, homeassistant={"url": "http://ha:8123", "token": "x"})
    w = _nach_name(werkzeug_uebersicht(c))
    assert w["strom_ueberschuss_pruefen"]["aktiv"] and w["smarthome_frage"]["aktiv"]
    assert w["smarthome_schalten"]["planbar"]


def test_web_search_nur_bei_claude_mit_websuche(tmp_path):
    w = _nach_name(werkzeug_uebersicht(_cfg(tmp_path, gehirn="lokal")))
    assert not w["web_search"]["aktiv"] and w["web_search"]["bedingung"]


# Eigener Prozess: Hier im Testlauf haben andere Tests anthropic womöglich schon geladen
OHNE_ANTHROPIC = """
import sys
from pathlib import Path
import assistent.__main__ as m
from assistent.config import STANDARD, _mischen
cfg = _mischen(STANDARD, {"gehirn": "lokal", "lokal": {"url": "http://127.0.0.1:9/v1"}})
cfg["daten_ordner"], cfg["basis_ordner"] = Path(sys.argv[1]) / "daten", Path(sys.argv[1])
m.laden = lambda *a, **k: cfg
sys.argv = ["assistent", "--werkzeuge"]
m.main()
from assistent.gehirn import gehirn_erstellen
from assistent.werkzeuge import Werkzeuge
print(type(gehirn_erstellen(cfg, Werkzeuge(cfg, ansage=print))).__name__)
print(m.Assistent._fehlertext(ValueError("x")))
print("anthropic" in sys.modules)
"""


def test_uebersicht_und_lokales_gehirn_laden_anthropic_nicht(tmp_path):
    """Der Reiter brauchte Sekunden, weil gehirn.py immer anthropic lud (24.12.2026)."""
    r = subprocess.run([sys.executable, "-c", OHNE_ANTHROPIC, str(tmp_path)], capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60,
                       cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode == 0, r.stderr
    uebersicht, gehirn, fehlertext, geladen = r.stdout.strip().splitlines()[-4:]
    assert "video_zeigen" in _nach_name(json.loads(uebersicht))
    assert gehirn == "GehirnLokal" and "schiefgegangen" in fehlertext
    assert geladen == "False"


def test_claude_fehler_werden_weiter_erkannt():
    import anthropic
    import httpx

    from assistent.__main__ import Assistent

    anfrage = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    schluessel = anthropic.AuthenticationError("x", response=httpx.Response(401, request=anfrage), body=None)
    assert "Schlüssel für Claude" in Assistent._fehlertext(schluessel)
    assert "Internet" in Assistent._fehlertext(anthropic.APIConnectionError(request=anfrage))


def test_claude_gehirn_erstellt_seinen_client_selbst(tmp_path, monkeypatch):
    import anthropic

    from assistent.gehirn import Gehirn

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    c = _cfg(tmp_path, gehirn="claude")
    assert isinstance(Gehirn(c, Werkzeuge(c, ansage=print)).client, anthropic.Anthropic)
