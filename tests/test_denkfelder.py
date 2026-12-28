"""Felder für die Denkphase, wenn der Server sie nicht kennt. Anlass: Log vom 28.12.2026, Qwen3.5-9B bei OVH. Der Dienst lehnte
chat_template_kwargs ab, jede Schaltabsicht scheiterte, und der Assistent sagte „Licht im Büro ist jetzt aus“."""
from __future__ import annotations

import json

import httpx
import pytest

from assistent.gehirn import Gehirn, GehirnLokal, GehirnOpenAI
from assistent.gehirn_basis import KI_FEHLER
from assistent.werkzeuge import Werkzeuge

from .haus_nachbau import Haus
from .test_lokal import _aufrufe, _text

CFG = {"gehirn": "lokal", "lokal": {"modell": "Qwen3.5-9B", "url": "http://ki.invalid/v1"}, "websuche": {"anbieter": "aus"},
       "openai": {"modell": "gpt-4.1-mini"}, "homeassistant": {"url": "http://ha.invalid", "token": "t"}}
OVH = '{"message":"feature \'extra arguments: {\\"chat_template_kwargs\\":{\\"enable_thinking\\":false}}\' is not currently supported"}'
BUERO_AUS = json.dumps({"aktionen": [{"domain": "light", "dienst": "turn_off", "bereiche": ["Büro"], "alle": True}]}, ensure_ascii=False)
CTK, RE = "chat_template_kwargs", "reasoning_effort"


class Dienst:
    """Nachgebauter KI-Dienst. kennt_nicht: diese Felder lehnt er ab (400). denkt: Ohne genug Platz bleibt die Antwort leer."""

    def __init__(self, kennt_nicht=(), grund=OVH, inhalt=BUERO_AUS, strom=(), denkt=False, status=0):
        self.kennt_nicht, self.grund, self.inhalt, self.strom = set(kennt_nicht), grund, inhalt, list(strom)
        self.denkt, self.status, self.anfragen = denkt, status, []

    def __call__(self, r):
        a = json.loads(r.content)
        self.anfragen.append(a)
        if self.kennt_nicht & set(a):
            return httpx.Response(400, text=self.grund)
        if a["stream"]:
            return httpx.Response(200, content=self.strom.pop(0) if self.strom else _text("Gut."))
        if self.status:
            return httpx.Response(self.status, text="nein")
        platz = a.get("max_tokens") or a.get("max_completion_tokens")
        inhalt = None if self.denkt and platz <= 700 else self.inhalt
        return httpx.Response(200, json={"choices": [{"message": {"content": inhalt}}],
                                         "usage": {"prompt_tokens": 900 if a.get("tools") else 10}})

    @property
    def felder(self):
        return [tuple(f for f in (CTK, RE) if f in a) for a in self.anfragen]


def _bauen(cfg, dienst, art=GehirnLokal, **lokal):
    cfg["lokal"].update(lokal)
    haus = Haus()
    w = Werkzeuge(cfg, ansage=lambda t: None)
    w.ha_http = httpx.Client(transport=httpx.MockTransport(haus.http))
    w._warten = lambda s: None
    return art(cfg, w, http=httpx.Client(transport=httpx.MockTransport(dienst))), haus


def _sag(g, satz):
    gesagt = []
    g.fragen(satz, gesagt.append)
    return "".join(gesagt).strip()


# ---------------------------------------------------------------- Ablehnung

def test_ovh_licht_im_buero_geht_aus(cfg):
    d = Dienst({CTK})
    g, haus = _bauen(cfg, d)
    _sag(g, "Licht im Büro aus")
    assert [dienst for dienst, _ in haus.gesendet] == ["light.turn_off"]
    assert d.felder == [(CTK, RE), (RE,)]                       # nur das genannte Feld fällt weg
    assert d.anfragen[1][RE] == "none" and d.anfragen[1]["messages"] == d.anfragen[0]["messages"]
    _sag(g, "Licht im Büro aus")
    assert d.felder[2:] == [(RE,)]                              # gemerkt: kein zweiter Fehlversuch


@pytest.mark.werkzeuge_pruefen
def test_aufwaermen_lernt_es_vor_dem_ersten_befehl(cfg):
    d = Dienst({CTK}, inhalt='{"aktionen": []}')
    g, haus = _bauen(cfg, d)
    g.aufwaermen()
    assert d.felder[0] == (CTK, RE) and set(d.felder[1:]) == {(RE,)}
    d.inhalt, vorher = BUERO_AUS, len(d.anfragen)
    _sag(g, "Licht im Büro aus")
    assert haus.gesendet and d.felder[vorher:] == [(RE,)]


@pytest.mark.parametrize("kennt_nicht, grund, folge", [
    ({CTK}, "bad request", [(CTK, RE), (RE,)]),
    ({RE}, "bad request", [(CTK, RE), (RE,), (CTK,)]),
    ({RE}, "unknown field reasoning_effort", [(CTK, RE), (CTK,)]),
    ({CTK}, "enable_thinking is not allowed", [(CTK, RE), (RE,)]),
    ({CTK, RE}, "bad request", [(CTK, RE), (RE,), (CTK,), ()]),
])
def test_nur_das_stoerende_feld_faellt_weg(cfg, kennt_nicht, grund, folge):
    d = Dienst(kennt_nicht, grund)
    g, _ = _bauen(cfg, d)
    assert g.schalt_absicht("Licht im Büro aus") and d.felder == folge
    assert g._denk_abgelehnt == kennt_nicht


def test_alle_vier_stellen_teilen_das_gelernte(cfg):
    wahl = json.dumps({"werkzeug": "wetter", "argumente": {}})
    for erste in range(4):
        d = Dienst({CTK}, inhalt=wahl)
        g, _ = _bauen(cfg, d, denken="aus")
        stellen = [lambda: g.schalt_absicht("Hallo"),
                   lambda: g._werkzeug_waehlen("Wie wird das Wetter?", [x for x in g._definitionen() if x["name"] == "wetter"]),
                   lambda: g._kurz_anfragen({"model": "x", "stream": False, "max_tokens": 1, "messages": []}),
                   lambda: g.fragen("Wie geht es dir?", lambda t: None)]
        for s in stellen[erste:] + stellen[:erste]:
            s()
        assert d.felder == [(CTK, RE)] + [(RE,)] * 4, erste


def test_andere_ursache_wird_nicht_den_feldern_angelastet(cfg):
    d = Dienst(status=400)
    g, _ = _bauen(cfg, d)
    assert g.schalt_absicht("Licht aus") is None and not g._denk_abgelehnt
    d.status = 0
    assert g.schalt_absicht("Licht aus") and d.felder[-1] == (CTK, RE)


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 503])
def test_schluessel_modell_und_serverfehler_werden_nicht_wiederholt(cfg, status):
    d = Dienst(status=status)
    g, _ = _bauen(cfg, d)
    assert g.schalt_absicht("Licht aus") is None and len(d.anfragen) == 1 and not g._denk_abgelehnt


def test_eigene_angaben_in_extra_bleiben(cfg):
    extra = {CTK: {"eigen": 1}, RE: "low"}
    d = Dienst()
    g, _ = _bauen(cfg, d, extra=extra)
    g.schalt_absicht("Licht aus")
    assert d.anfragen[0][CTK] == {"eigen": 1, "enable_thinking": False} and d.anfragen[0][RE] == "low"
    assert extra == {CTK: {"eigen": 1}, RE: "low"}


def test_grund_des_servers_steht_im_log(cfg, caplog):
    g, _ = _bauen(cfg, Dienst({CTK}))
    g.schalt_absicht("Licht aus")
    assert "Server lehnt chat_template_kwargs ab" in caplog.text and "not currently supported" in caplog.text


def test_openai_bekommt_die_felder_nie(cfg):
    d = Dienst()
    g, _ = _bauen(cfg, d, GehirnOpenAI)
    assert g.schalt_absicht("Licht aus") and d.felder == [()]


# ---------------------------------------------------------------- leere Antwort

def test_leere_antwort_einmal_mit_mehr_platz_nachgefragt_und_gemerkt(cfg):
    d = Dienst(denkt=True)
    g, haus = _bauen(cfg, d)
    _sag(g, "Licht im Büro aus")
    assert haus.gesendet and [a["max_tokens"] for a in d.anfragen] == [700, 2800]
    assert d.anfragen[1]["messages"][0]["content"].endswith("/no_think")
    _sag(g, "Licht im Büro aus")
    assert [a["max_tokens"] for a in d.anfragen[2:]] == [2800]


@pytest.mark.parametrize("inhalt", ["", "<think>hm, das Büro", "<think>hm</think>\n"])
def test_bleibt_die_antwort_leer_ist_nach_zwei_anfragen_schluss(cfg, inhalt):
    d = Dienst(inhalt=inhalt)
    g, _ = _bauen(cfg, d)
    assert g.schalt_absicht("Licht aus") is None and len(d.anfragen) == 2
    assert g._ki_fehler == "stumm" and not g._json_mehr_platz


@pytest.mark.parametrize("inhalt", ['{"aktionen": []}', "Das verstehe ich nicht.", "<think>hm</think>" + BUERO_AUS])
def test_antwort_mit_inhalt_wird_nicht_nachgefragt(cfg, inhalt):
    d = Dienst(inhalt=inhalt)
    g, _ = _bauen(cfg, d)
    g.schalt_absicht("Licht aus")
    assert len(d.anfragen) == 1 and not g._ki_fehler


# ---------------------------------------------------------------- ehrliche Meldung

@pytest.mark.parametrize("status, art", [(400, "abgelehnt"), (429, "abgelehnt"), (500, "kaputt")])
def test_ki_faellt_aus_dann_sagt_das_programm_es(cfg, status, art):
    d = Dienst(status=status, strom=[_aufrufe(("smarthome_schalten", {"satz": "Licht im Büro aus"})),
                                     _text("Okay, Licht im Büro ist jetzt aus.")])
    g, haus = _bauen(cfg, d)
    assert _sag(g, "Licht im Büro aus") == f"{KI_FEHLER[art]}, deshalb habe ich nichts geschaltet."
    assert not haus.gesendet and len(d.strom) == 1              # das Modell kommt nicht mehr dazu, etwas zu behaupten


def test_mit_weiterem_wunsch_wird_es_genau_einmal_gesagt(cfg):
    d = Dienst(status=400, strom=[_aufrufe(("smarthome_schalten", {"satz": "Licht im Büro aus"})), _text("Mir geht es gut.")])
    g, _ = _bauen(cfg, d)
    antwort = _sag(g, "Mach das Licht im Büro aus und erzähl mir einen Witz")
    assert antwort == f"{KI_FEHLER['abgelehnt']}, deshalb habe ich nichts geschaltet. Mir geht es gut."


def test_keine_verbindung(cfg):
    def weg(r):
        raise httpx.ConnectError("weg")
    g, _ = _bauen(cfg, weg)
    assert g._schalten({"satz": "Licht aus"}).count(KI_FEHLER["stumm"]) == 2


def test_unbrauchbare_antwort_ist_kein_leerer_auftrag(cfg):
    g, _ = _bauen(cfg, Dienst(inhalt="Klar, mache ich."))
    e = json.loads(g._schalten({"satz": "Licht im Büro aus"}))
    assert "unbrauchbar" in e["fehler"] and "sagen" not in e    # das Modell darf es anders formuliert noch einmal versuchen
    g, _ = _bauen(cfg, Dienst(inhalt='{"aktionen": []}'))
    assert "steht nichts, was sich schalten lässt" in g._schalten({"satz": "Hallo"})


def test_zweiter_versuch_scheitert_am_server(cfg):
    g, haus = _bauen(cfg, Dienst(status=400))
    ohne_ausnahme = [{"domain": "light", "dienst": "turn_off", "bereiche": ["Wohnzimmer"], "alle": True}]
    e = json.loads(g._schalten({"satz": "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe", "aktionen": ohne_ausnahme}))
    assert e["sagen"].startswith(KI_FEHLER["abgelehnt"]) and not haus.gesendet


def test_geplantes_schalten_nennt_den_grund(cfg):
    g, _ = _bauen(cfg, Dienst(status=400))
    plan = {"name": "Licht", "sekunden": 60, "aktionen": [{"werkzeug": "smarthome_schalten", "eingabe": {"satz": "Licht im Büro aus"}}]}
    assert g._ausfuehren("aktion_planen", plan) == f"Nicht geplant: {KI_FEHLER['abgelehnt']}." and not g.werkzeuge.timer


def test_claude_meldet_es_genauso(cfg):
    class Fehler(Exception):
        response = httpx.Response(400)

    class Client:
        class messages:  # noqa: N801
            @staticmethod
            def create(**kw):
                raise Fehler("abgelehnt")

    g = Gehirn(cfg, Werkzeuge(cfg, ansage=print), client=Client())
    assert KI_FEHLER["abgelehnt"] in g._schalten({"satz": "Licht aus"})
