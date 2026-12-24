"""Schutz beim Schalten über Home Assistant: An Assist gehen nur Fragen (es kennt erlaubte_domains nicht und schaltet sofort),
und weggelassene Aufrufe gelten nicht als „Erledigt“. Das Schalten selbst: test_schalten.py, test_schalten_ablauf.py."""
from __future__ import annotations

import json

import httpx
import pytest

from assistent.config import STANDARD, _mischen
from assistent.werkzeuge import Werkzeuge, ha_erledigt

from .test_kleine_modelle import _gehirn
from .test_lokal import _aufrufe


@pytest.fixture
def cfg(tmp_path):
    c = _mischen(STANDARD, {"gehirn": "lokal", "lokal": {"modell": "Qwen4-35B-NVFP4"}})
    c["daten_ordner"] = tmp_path
    c["websuche"]["anbieter"] = "aus"
    c["homeassistant"].update(url="http://ha.invalid", token="t")
    return c


def _haus(w):
    gesendet = []

    def antwort(req):
        gesendet.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={"response": {"response_type": "action_done", "data": {
            "success": [{"name": "Tür", "type": "entity", "id": "lock.tuer"}]}}})

    w.ha_http = httpx.Client(transport=httpx.MockTransport(antwort))
    return gesendet


BEFEHLE = ["Schließ die Haustür auf", "Schließe die Haustür ab", "Entriegle das Schloss", "Mach die Haustür auf",
           "Öffne die Wohnungstür", "Haustür aufschließen", "Kannst du die Haustür aufschließen?",
           "Ist es warm und schließ die Haustür auf", "Schalte die Alarmanlage aus", "Alarm unscharf schalten",
           "Öffne das Kellertor", "Schalte die Automatisierung Urlaub aus", "Schalte das Licht im Büro an", "Mach die Rollos zu",
           "Stell die Heizung im Bad auf 21 Grad", "Aktiviere die Szene Kino", "Ist das Licht an? Mach es aus."]
FRAGEN = ["Ist die Haustür abgeschlossen?", "Wie warm ist es im Büro?", "Welche Lichter sind an?", "Sind die Rollos im Bad zu?"]


@pytest.mark.parametrize("satz", BEFEHLE)
@pytest.mark.parametrize("trocken", [True, False])
def test_befehle_gehen_nie_an_assist(cfg, satz, trocken):
    cfg["homeassistant"]["trockenmodus"] = trocken
    w = Werkzeuge(cfg, ansage=print)
    gesendet = _haus(w)
    antwort = w.ausfuehren("smarthome_frage", {"satz": satz})
    assert json.loads(antwort)["typ"] == "error" and "smarthome_schalten" in antwort and not gesendet
    assert not ha_erledigt("smarthome_frage", antwort) and not w.aktion_ausgefuehrt


@pytest.mark.parametrize("satz", FRAGEN)
@pytest.mark.parametrize("trocken", [True, False])
def test_fragen_gehen_an_assist(cfg, satz, trocken):
    cfg["homeassistant"]["trockenmodus"] = trocken
    w = Werkzeuge(cfg, ansage=print)
    gesendet = _haus(w)
    w.ausfuehren("smarthome_frage", {"satz": satz})
    assert [d["text"] for _, d in gesendet] == [satz]


def test_weggelassene_aufrufe_sind_kein_erledigt(cfg):
    auftraege = [("smarthome_schalten", {"satz": f"Schalte das Licht {i} aus"}) for i in range(8)]
    g, api, _, geschickt = _gehirn(cfg, [_aufrufe(*auftraege), _aufrufe(*auftraege[6:])], ha=True)
    g.fragen("Alle Lichter aus", lambda t: None)
    assert "2 weitere Aufrufe wurden NICHT" in json.dumps(api.anfragen[1], ensure_ascii=False)
    assert len(geschickt) == 8 and g.quittung
