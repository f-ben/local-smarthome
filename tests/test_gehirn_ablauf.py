"""Der Ablauf einer Frage im Gehirn: Wiederholungen, unbrauchbare Angaben, stummes Ende, „Stopp“ (docs/PLAN_GEHIRN.md)."""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace as N

import httpx
import pytest

from .test_kleine_modelle import _gehirn, nur_werkzeug
from .test_lokal import _aufrufe, _sse, _text

GROSS = "Qwen4-35B-NVFP4"
KLEIN = "unsloth/SmolLM3-3B-128K-GGUF"
CFG = {"gehirn": "lokal", "lokal": {"modell": GROSS, "werkzeuge": "nativ"}, "websuche": {"anbieter": "aus"},
       "einkaufsliste": {"quelle": "lokal"}}


def _roh(name: str, argumente: str) -> bytes:
    """Ein Aufruf, dessen Argumente wörtlich so beim Assistenten ankommen."""
    return _sse([{"choices": [{"index": 0, "delta": {"tool_calls": [
        {"index": 0, "id": "c0", "type": "function", "function": {"name": name, "arguments": argumente}}]}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}])


def _fragen(g, satz: str) -> str:
    gesagt = []
    g.fragen(satz, gesagt.append)
    return "".join(gesagt).strip()


def _timer_weg(w):
    w.ausfuehren("timer_loeschen", {"name": "alle"})


# ---------------------------------------------------------------- unbrauchbare Angaben

@pytest.mark.parametrize("argumente", ["null", "[]", '"{\\"sekunden\\": 300}"', "5", '{"sekunden": 300'])
def test_argumente_ohne_objekt_brechen_die_frage_nicht_ab(cfg, argumente):
    """Gültiges JSON, das kein Objekt ist, brach die ganze Frage ab: 'NoneType' object has no attribute 'values' (26.12.2026)."""
    g, api, w, _ = _gehirn(cfg, [_roh("timer_stellen", argumente), _aufrufe(("timer_stellen", {"sekunden": 300, "name": "Tee"})),
                                 _text("Der Timer läuft.")])
    assert _fragen(g, "Stell einen Timer auf 5 Minuten für den Tee") == "Der Timer läuft."
    assert "kein gültiges JSON" in api.anfragen[1]["messages"][-1]["content"]        # das Modell erfährt es und versucht es noch einmal
    assert list(w.timer) == ["Tee"]
    _timer_weg(w)


def test_leere_argumente_sind_kein_fehler(cfg):
    g, api, *_ = _gehirn(cfg, [_roh("timer_auflisten", ""), _text("Es läuft keiner.")])
    assert _fragen(g, "Welche Timer laufen?") == "Es läuft keiner."
    assert "gültiges JSON" not in api.anfragen[1]["messages"][-1]["content"]


# ---------------------------------------------------------------- Wiederholungen

def test_grosses_modell_wiederholt_den_timer_nur_einer_entsteht(cfg):
    """Aus einem Timer wurden acht („Tee“, „Tee 5 Minuten“ …), und am Ende blieb der Assistent stumm (26.12.2026)."""
    tee = ("timer_stellen", {"sekunden": 300, "name": "Tee"})
    g, api, w, _ = _gehirn(cfg, [_aufrufe(tee)] * 8)
    gesagt = _fragen(g, "Stell einen Timer auf 5 Minuten für den Tee")
    assert list(w.timer) == ["Tee"] and len(api.anfragen) == 3
    assert gesagt.startswith("Timer 'Tee' gestellt: 5 Minuten") and "nicht fertig" not in gesagt
    assert "schon ausgeführt" in api.anfragen[2]["messages"][-1]["content"]
    assert g.runden[-1][0]["content"].startswith("Stell einen Timer") and g.runden[-1][-1] == {"role": "assistant", "content": gesagt}
    _timer_weg(w)


@pytest.mark.parametrize("modell, art", [(GROSS, "nativ"), (KLEIN, "nativ")])
@pytest.mark.parametrize("name, eingabe, frage, satz", [
    ("notiz_merken", {"text": "Ben mag Tee"}, "Merk dir, dass Ben Tee mag", "Das habe ich mir gemerkt."),
    ("einkaufsliste_hinzufuegen", {"artikel": ["Mehl"]}, "Setz Mehl auf die Einkaufsliste", "Das steht auf der Einkaufsliste."),
    ("aktion_planen", {"name": "Leiser", "sekunden": 600, "aktionen": [{"werkzeug": "lautstaerke_setzen", "eingabe": {"prozent": 20}}]},
     "Mach in 10 Minuten leiser", "Das ist geplant."),
])
def test_nur_wiederholungen_enden_nicht_stumm(cfg, modell, art, name, eingabe, frage, satz):
    g, api, w, _ = _gehirn(cfg, [_aufrufe((name, eingabe))] * 8, modell=modell, werkzeuge=art)
    assert _fragen(g, frage) == satz
    assert len(api.anfragen) == 3 and g.runden[-1][-1]["content"] == satz
    assert len(w.notizen()) + len(w.einkaufsliste().anzeigen()["artikel"]) + len(w.timer) == 1
    _timer_weg(w)


def test_wiederholung_neben_neuem_aufruf(cfg):
    a, b = ("notiz_merken", {"text": "A"}), ("notiz_merken", {"text": "B"})
    g, api, w, _ = _gehirn(cfg, [_aufrufe(a), _aufrufe(a, b), _text("Beides gemerkt.")])
    assert _fragen(g, "Merk dir A und B") == "Beides gemerkt." and w.notizen() == ["A", "B"]
    assert [x["function"]["name"] for x in api.anfragen[2]["messages"][-2]["tool_calls"]] == ["notiz_merken"]


def test_gescheitertes_darf_das_grosse_modell_noch_einmal_versuchen(cfg, monkeypatch):
    g, api, w, _ = _gehirn(cfg, [_aufrufe(("einkaufsliste_hinzufuegen", {"artikel": ["Mehl"]}))] * 2 + [_text("Mehl steht drauf.")])
    echt, versuche = w._w_einkaufsliste_hinzufuegen, []

    def wackelig(artikel):
        versuche.append(artikel)
        if len(versuche) == 1:
            raise RuntimeError("Home Assistant antwortet nicht")
        return echt(artikel)
    monkeypatch.setattr(w, "_w_einkaufsliste_hinzufuegen", wackelig)
    assert _fragen(g, "Setz Mehl auf die Einkaufsliste") == "Mehl steht drauf."
    assert len(versuche) == 2 and w.einkaufsliste().anzeigen()["artikel"] == ["Mehl"]


@pytest.mark.parametrize("modell", [GROSS, KLEIN])
def test_zurueckgestelltes_gilt_nicht_als_ausgefuehrt(cfg, modell):
    """„Wenn …, dann A und B“: B wird zuerst zurückgestellt. Ruft das Modell es danach wieder genauso auf, muss es laufen."""
    schalten = [("smarthome_schalten", {"satz": "Licht im Büro an"}), ("smarthome_schalten", {"satz": "Licht im Bad an"})]
    g, api, w, befehle = _gehirn(cfg, [_aufrufe(*schalten), _aufrufe(schalten[1]), _text("Beide sind an.")], modell=modell, ha=True)
    cfg["homeassistant"]["bestaetigung"] = "sprache"
    assert _fragen(g, "Wenn es dunkel ist, mach das Licht im Büro und im Bad an") == "Beide sind an."
    assert befehle == ["Licht im Büro an", "Licht im Bad an"]


def test_zurueckgestellte_einkaufsliste_laeuft_beim_zweiten_mal(cfg):
    liste = ("einkaufsliste_hinzufuegen", {"artikel": ["Regenschirm"]})
    g, api, w, _ = _gehirn(cfg, [_aufrufe(("timer_auflisten", {}), liste), _aufrufe(liste), _text("Steht drauf.")])
    assert _fragen(g, "Schau, welche Timer laufen, und setz einen Regenschirm auf die Einkaufsliste") == "Steht drauf."
    assert w.einkaufsliste().anzeigen()["artikel"] == ["Regenschirm"]


def test_lauter_darf_das_grosse_modell_wiederholen(cfg):
    g, api, w, _ = _gehirn(cfg, [_aufrufe(("lautstaerke_setzen", {"prozent": 60}))] * 2 + [_text("Ist lauter.")])
    w.lautsprecher = N(lautstaerke=40)
    assert _fragen(g, "Mach lauter") == "Ist lauter."
    assert [m["content"] for m in api.anfragen[2]["messages"] if m["role"] == "tool"] == ["Lautstärke jetzt 60 Prozent."] * 2


# ---------------------------------------------------------------- stummes Ende nach zu vielen Schritten

def test_zu_viele_schritte_enden_nicht_stumm(cfg):
    """Acht Schritte ohne Antwort: Was bei den Timern herauskam, wird gesagt."""
    g, api, *_ = _gehirn(cfg, [_aufrufe(("timer_loeschen", {"name": f"Nr. {i}"})) for i in range(8)])
    gesagt = _fragen(g, "Räum bitte auf")
    assert len(api.anfragen) == 8 and gesagt and "nicht fertig" not in gesagt
    assert g.runden[-1][-1] == {"role": "assistant", "content": gesagt}


def test_nichts_erledigt_heisst_nicht_fertig(cfg):
    g, api, *_ = _gehirn(cfg, [_aufrufe(("ausgaben_zeigen", {}))] * 8)
    g._ausfuehren = lambda name, eingabe: "Fehler: geht nicht"
    assert _fragen(g, "Was gibt es Neues bei dir?") == "Damit bin ich leider nicht fertig geworden."
    assert len(api.anfragen) == 8 and len(g.runden) == 1


def test_schon_gesagtes_bleibt_und_kommt_in_den_verlauf(cfg):
    mit_text = _sse([{"choices": [{"index": 0, "delta": {"content": "Moment, ich schaue nach."}}]},
                     {"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "c0", "type": "function", "function": {
                         "name": "ausgaben_zeigen", "arguments": "{}"}}]}}]}])
    g, api, *_ = _gehirn(cfg, [mit_text] + [_aufrufe(("ausgaben_zeigen", {}))] * 7)
    g._ausfuehren = lambda name, eingabe: "Fehler: geht nicht"
    assert _fragen(g, "Was gibt es Neues bei dir?") == "Moment, ich schaue nach."
    assert g.runden[-1][-1] == {"role": "assistant", "content": "Moment, ich schaue nach."}


# ---------------------------------------------------------------- „Stopp“: nichts mehr ausführen, nicht in den Verlauf

class Stopper:
    """Fragt und drückt „Stopp“, sobald `wann` es sagt."""

    def __init__(self, g):
        self.g, self.ab, self.gesagt = g, threading.Event(), []

    def fragen(self, satz: str) -> str:
        antwort = self.g.fragen(satz, self.gesagt.append, self.ab)
        assert self.g.runden == []
        return antwort

    def nach(self, methode: str, mal: int = 1):
        """„Stopp“ nach dem mal-ten Aufruf dieser Methode des Gehirns."""
        echt, zahl = getattr(self.g, methode), []

        def aufruf(*a, **k):
            ergebnis = echt(*a, **k)
            zahl.append(1)
            if len(zahl) == mal:
                self.ab.set()
            return ergebnis
        setattr(self.g, methode, aufruf)


def test_stopp_waehrend_die_antwort_kommt(cfg):
    g, *_ = _gehirn(cfg, [_text("Eins. ", "Zwei. ", "Drei.")])
    s = Stopper(g)
    antwort = g.fragen("Zähl bis drei", lambda t: s.gesagt.append(t) or s.ab.set(), s.ab)
    assert antwort == "Eins. " and s.gesagt == ["Eins. "] and g.runden == []


def test_stopp_nach_dem_werkzeug_fragt_nicht_weiter(cfg):
    g, api, *_ = _gehirn(cfg, [_aufrufe(("timer_auflisten", {})), _text("Es läuft keiner.")])
    s = Stopper(g)
    s.nach("_ausfuehren")
    assert s.fragen("Welche Timer laufen?") == "" and len(api.anfragen) == 1


def test_stopp_zwischen_zwei_werkzeugen(cfg):
    g, api, w, _ = _gehirn(cfg, [_aufrufe(("notiz_merken", {"text": "A"}), ("notiz_merken", {"text": "B"}))])
    s = Stopper(g)
    s.nach("_ausfuehren")
    assert s.fragen("Merk dir A und B") == "" and w.notizen() == ["A"]


def test_stopp_beim_zweiten_versuch_nach_leerer_antwort(cfg):
    g, api, *_ = _gehirn(cfg, [_text(""), _text("Zu spät.")])
    s = Stopper(g)
    echt = g._ein_aufruf

    def aufruf(*a, ohne_denken=False, **k):
        if ohne_denken:
            s.ab.set()
        return echt(*a, ohne_denken=ohne_denken, **k)
    g._ein_aufruf = aufruf
    assert s.fragen("Wie geht es dir?") == "" and s.gesagt == [] and len(api.anfragen) == 2
    assert not g._denken_aus        # der zweite Versuch hat nichts bewiesen


# ---------------------------------------------------------------- Anfrage und Datenstrom

def test_musikwunsch_ohne_aufruf_startet_das_programm_selbst(tmp_path):
    """Nemotron fragte nach, statt anzufangen. Der Satz nennt mehr als den Sender, deshalb wird zuerst das Modell gefragt."""
    from assistent.gehirn import GehirnLokal

    from .test_radio import _werkzeug

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    aufrufe, antworten = [], ["Welchen Sender möchtest du hören?", "Viel Spaß."]
    w.ausfuehren = lambda name, eingabe: aufrufe.append((name, eingabe)) or "Radio: SWR3."
    g = GehirnLokal(w.cfg, w, http=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=_text(antworten.pop(0))))))
    assert _fragen(g, "Mach doch mal bitte SWR3 an, ich bin noch so müde") == "Viel Spaß."
    assert aufrufe == [("musik_abspielen", {"suche": "SWR3", "art": "radio"})]


def _server(cfg, *antworten, **lokal):
    """Gehirn mit einem Server, der auch ablehnen kann. antworten: Funktion(Anfrage) → httpx.Response"""
    from assistent.gehirn import GehirnLokal
    from assistent.werkzeuge import Werkzeuge

    cfg["lokal"].update(url="http://ki.invalid/v1", **lokal)
    anfragen, rest = [], list(antworten)

    def handler(r):
        anfragen.append(json.loads(r.content))
        return rest.pop(0)
    return GehirnLokal(cfg, Werkzeuge(cfg, ansage=lambda t: None), http=httpx.Client(transport=httpx.MockTransport(handler))), anfragen


def _gut(text="Gut."):
    return httpx.Response(200, content=_text(text))


@pytest.mark.parametrize("extra, danach", [
    ({}, None),
    ({"chat_template_kwargs": {"eigenes": 1}}, {"eigenes": 1}),        # Bens Angabe bleibt, nur unsere Ergänzung fällt weg
])
def test_server_lehnt_die_denkfelder_ab(cfg, extra, danach):
    cfg["lokal"]["extra"] = extra
    grund = "unknown fields: chat_template_kwargs, reasoning_effort"
    g, anfragen = _server(cfg, httpx.Response(400, text=grund), _gut(), _gut("Auch gut."), denken="aus")
    assert _fragen(g, "Wie geht es dir?") == "Gut."
    erste, zweite = anfragen
    assert erste["chat_template_kwargs"] == {**(danach or {}), "enable_thinking": False} and erste["reasoning_effort"] == "none"
    assert "reasoning_effort" not in zweite and zweite.get("chat_template_kwargs") == danach
    assert zweite["messages"] == erste["messages"] and zweite["tools"] == erste["tools"]
    assert _fragen(g, "Und sonst?") == "Auch gut." and len(anfragen) == 3        # gemerkt: kein zweiter Fehlversuch
    assert "reasoning_effort" not in anfragen[2]


def test_serverfehler_500_wird_nicht_wiederholt(cfg):
    g, anfragen = _server(cfg, httpx.Response(500, text="kaputt"), denken="aus")
    with pytest.raises(httpx.HTTPStatusError):
        g.fragen("Wie geht es dir?", lambda t: None)
    assert len(anfragen) == 1


def test_denken_an_nimmt_reasoning_effort_none_heraus(cfg):
    cfg["lokal"]["extra"] = {"reasoning_effort": "none"}
    g, anfragen = _server(cfg, _gut(), denken="an")
    assert _fragen(g, "Wie geht es dir?") == "Gut."
    assert "reasoning_effort" not in anfragen[0] and anfragen[0]["chat_template_kwargs"] == {"enable_thinking": True}
    assert anfragen[0]["messages"][0]["content"].endswith("\n/think")


def test_unlesbare_zeile_im_datenstrom_wird_uebersprungen(cfg):
    strom = _text("Alles ", "gut.").replace(b"data: [DONE]", b": Kommentar\n\ndata: {kaputt\n\ndata: [DONE]")
    zeilen = strom.split(b"\n\n")
    zeilen.insert(2, b"data: {auch kaputt")        # auch mitten in der Antwort
    g, _ = _server(cfg, httpx.Response(200, content=b"\n\n".join(zeilen)))
    assert _fragen(g, "Wie geht es dir?") == "Alles gut."


# ---------------------------------------------------------------- Claude: dieselben Enden

class Claude:
    """Nachgebauter Claude: jede Antwort ist (Grund, Blöcke). Text kommt wie echt in Stücken."""

    def __init__(self, *folge):
        self.folge, self.anfragen = list(folge), []
        self.messages = N(stream=self._stream)

    def _stream(self, **k):
        self.anfragen.append(json.loads(json.dumps(k["messages"], default=vars)))
        grund, inhalt = self.folge.pop(0)
        ereignisse = [N(type="content_block_delta", delta=N(type="text_delta", text=b.text)) if b.type == "text"
                      else N(type="content_block_start", content_block=b) for b in inhalt]

        class Strom:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def __iter__(s): return iter(ereignisse)
            def get_final_message(s): return N(content=inhalt, stop_reason=grund, usage=N(input_tokens=1, output_tokens=1))
        return Strom()


def _t(text):
    return N(type="text", text=text)


def _w(name, i="1", **eingabe):
    return N(type="tool_use", id=i, name=name, input=eingabe)


def _claude(cfg, *folge):
    from assistent.gehirn import Gehirn
    from assistent.werkzeuge import Werkzeuge

    c = Claude(*folge)
    return Gehirn(cfg, Werkzeuge(cfg, ansage=lambda t: None), client=c), c


def test_claude_stopp_im_datenstrom(cfg):
    g, _ = _claude(cfg, ("end_turn", [_t("Eins. "), _t("Zwei.")]))
    ab, gesagt = threading.Event(), []
    assert g.fragen("Zähl", lambda t: gesagt.append(t) or ab.set(), ab) == "Eins. "
    assert gesagt == ["Eins. "] and g.runden == []


def test_claude_stopp_zwischen_zwei_werkzeugen(cfg):
    g, c = _claude(cfg, ("tool_use", [_w("notiz_merken", "1", text="A"), _w("notiz_merken", "2", text="B")]))
    s = Stopper(g)
    s.nach("_ausfuehren")
    assert s.fragen("Merk dir A und B") == "" and g.werkzeuge.notizen() == ["A"] and len(c.anfragen) == 1


def test_claude_nur_ton(cfg):
    g, c = _claude(cfg, ("tool_use", [_w("smarthome_schalten", satz="Licht im Büro an")]))
    nur_werkzeug(g, befehle := [])
    assert _fragen(g, "Licht im Büro an") == "" and g.quittung and befehle == ["Licht im Büro an"]
    assert len(c.anfragen) == 1 and g.runden[-1][-1] == {"role": "assistant", "content": "Erledigt."}


def test_claude_nur_bilder(cfg):
    g, c = _claude(cfg, ("tool_use", [_w("bild_suchen", anfrage="Papagei")]))
    g.app = True
    g.werkzeuge.bilder_suchen = lambda anfrage, anzahl: [{"bild": "http://b.invalid/1.jpg", "titel": "Papagei"}]
    bilder = []
    assert g.fragen("Zeig mir ein Bild von einem Papagei", lambda t: None, bei_bildern=bilder.append).strip() == ""
    assert len(bilder) == 1 and len(c.anfragen) == 1
    assert g.runden[-1][-1] == {"role": "assistant", "content": "Hier sind Bilder von Papagei."}


def test_claude_pause_turn_fragt_weiter(cfg):
    g, c = _claude(cfg, ("pause_turn", [_t("Ich suche noch. ")]), ("end_turn", [_t("Gefunden.")]))
    assert _fragen(g, "Was gibt es Neues?") == "Ich suche noch. Gefunden."
    assert len(c.anfragen) == 2 and c.anfragen[1][-1]["role"] == "assistant" and len(g.runden) == 1


def test_claude_endet_nach_zu_vielen_schritten_nicht_stumm(cfg):
    g, c = _claude(cfg, *[("tool_use", [_w("ausgaben_zeigen", str(i))]) for i in range(8)])
    assert _fragen(g, "Was gibt es Neues bei dir?") == "Damit bin ich leider nicht fertig geworden."
    assert len(c.anfragen) == 8 and g.runden[-1][-1]["content"] == "Damit bin ich leider nicht fertig geworden."
