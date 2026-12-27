"""Die offene Verbindung zu Home Assistant (assistent/ha_live.py), gegen eine nachgebaute Leitung."""
from __future__ import annotations

import json
import queue
import threading
import time

import pytest

from assistent.ha_live import LESEBEFEHLE, REGISTER_MELDUNGEN, HaLive

ANTWORTEN = {
    "config/area_registry/list": [{"name": "Stube", "aliases": ["Wohnzimmer"]}, {"name": "Bad", "aliases": []}],
    "config/floor_registry/list": [{"name": "Oben", "aliases": ["Dachgeschoss"]}],
    # None steht in Home Assistant für „der eigentliche Name“
    "config/entity_registry/get_entries": {
        "light.a": {"id": "k1", "device_id": "g1", "platform": "hue", "aliases": [None, "Mondlampe"]}, "light.b": None},
}


class Leitung:
    """Nachgebaute WebSocket-Verbindung. post ist, was Home Assistant schickt; None heißt: abgerissen."""

    def __init__(self, token_ok=True, stumm=False):
        self.gesendet, self.post = [], queue.Queue()
        self.token_ok, self.stumm, self.zu = token_ok, stumm, False
        self.post.put({"type": "auth_required"})

    def __enter__(self):
        return self

    def send(self, text):
        if self.zu:
            raise RuntimeError("ConnectionClosed")      # websockets hat eigene Ausnahmen, keine OSError
        d = json.loads(text)
        self.gesendet.append(d)
        if d["type"] == "auth":
            self.post.put({"type": "auth_ok" if self.token_ok else "auth_invalid"})
        elif d["type"] in ANTWORTEN and not self.stumm:
            self.post.put({"id": d["id"], "type": "result", "success": True, "result": ANTWORTEN[d["type"]]})
        elif d["type"] not in ("ping",) and not self.stumm:
            self.post.put({"id": d["id"], "type": "result", "success": True, "result": None})

    def recv(self, timeout=None):
        try:
            m = self.post.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError from None
        if m is None:
            raise RuntimeError("ConnectionClosed")
        return json.dumps(m)

    def reissen(self):
        self.zu = True
        self.post.put(None)

    def close(self):
        self.zu = True
        self.post.put(None)


def _live(*leitungen, adressen=None):
    rest = list(leitungen)

    def verbinden(adresse, ssl):
        if adressen is not None:
            adressen.append(adresse)
        if not rest or rest[0] is None:
            if rest:
                rest.pop(0)
            raise OSError("nicht erreichbar")
        return rest.pop(0)
    return HaLive("https://ha:8123/", "geheim", verbinden=verbinden, warten=lambda s: time.sleep(0.01))


def _bis(bedingung, dauer=3.0):
    ende = time.monotonic() + dauer
    while not bedingung():
        assert time.monotonic() < ende, "kam nicht"
        time.sleep(0.005)


def test_registrierung_nennt_geraet_integration_und_aliase():
    leitung, adressen = Leitung(), []
    live = _live(leitung, adressen=adressen)
    assert live.registrierung(["light.a", "light.b"]) == {
        "eintraege": {"light.a": {"kennung": "k1", "geraet": "g1", "integration": "hue"}},
        "geraete": {"light.a": ["Mondlampe"]}, "bereiche": {"Stube": ["Wohnzimmer"]}, "etagen": {"Oben": ["Dachgeschoss"]}}
    assert adressen == ["wss://ha:8123/api/websocket"]
    live.registrierung(["light.a"])
    assert len(adressen) == 1       # dieselbe Verbindung, aber neu gefragt
    assert [d["type"] for d in leitung.gesendet].count("config/entity_registry/get_entries") == 2
    live.schliessen()


def test_nur_lesebefehle():
    leitung = Leitung()
    live = _live(leitung)
    for befehl in ("call_service", "config/entity_registry/update", "config/device_registry/update", "execute_script", "fire_event"):
        with pytest.raises(PermissionError):
            live.frage(befehl)
    assert not leitung.gesendet
    assert all(b.endswith(("/list", "/get_entries", "/get", "/subscribe")) or b in ("subscribe_events", "unsubscribe_events", "ping")
               for b in LESEBEFEHLE)


def test_falsches_token():
    leitung = Leitung(token_ok=False)
    with pytest.raises(PermissionError):
        _live(leitung).frage("config/area_registry/list")
    assert leitung.zu


def test_abgelehnte_frage_ist_ein_fehler_und_kein_leeres_ergebnis():
    class Nein(Leitung):
        def send(self, text):
            d = json.loads(text)
            if d["type"] == "auth":
                return super().send(text)
            self.post.put({"id": d["id"], "type": "result", "success": False, "error": {"message": "Unauthorized"}})
    with pytest.raises(RuntimeError, match="Unauthorized"):
        _live(Nein()).frage("config_entries/get")


def test_tote_verbindung_wird_bei_der_naechsten_frage_ersetzt():
    erste, zweite = Leitung(), Leitung()
    live = _live(erste, zweite)
    live.frage("config/area_registry/list")
    erste.reissen()
    assert live.frage("config/floor_registry/list") == ANTWORTEN["config/floor_registry/list"]
    assert live.verbunden and [d["type"] for d in zweite.gesendet] == ["auth", "config/floor_registry/list"]
    live.schliessen()


def test_ohne_antwort_kein_gemerkter_stand(monkeypatch):
    from assistent import ha_live

    monkeypatch.setattr(ha_live, "ANTWORT_S", 0.05)
    live = _live(Leitung(), Leitung(stumm=True), Leitung(stumm=True))
    live.frage("config/area_registry/list")
    live.schliessen()
    with pytest.raises(ConnectionError):
        live.frage("config/area_registry/list")


def test_meldungen_kommen_an_und_ueberstehen_einen_neustart_von_home_assistant():
    erste, zweite = Leitung(), Leitung()
    live = _live(erste, None, None, zweite)         # nach dem Abriss zweimal nicht erreichbar
    gehoert = []
    aufhoeren = live.mithoeren(REGISTER_MELDUNGEN, gehoert.append)
    _bis(lambda: gehoert == [{"art": "verbunden"}])
    abo = {d.get("event_type", d["type"]): d["id"] for d in erste.gesendet if d["type"] != "auth"}
    assert set(abo) == {"entity_registry_updated", "device_registry_updated", "area_registry_updated", "floor_registry_updated",
                        "config_entries/subscribe"}
    erste.post.put({"id": abo["entity_registry_updated"], "type": "event", "event": {"data": {"action": "update"}}})
    _bis(lambda: len(gehoert) == 2)
    assert gehoert[1] == {"art": "meldung", "daten": {"data": {"action": "update"}}}
    erste.reissen()
    _bis(lambda: gehoert[2:] == [{"art": "getrennt"}, {"art": "verbunden"}])
    neu = next(d["id"] for d in zweite.gesendet if d.get("event_type") == "area_registry_updated")
    zweite.post.put({"id": neu, "type": "event", "event": {}})
    _bis(lambda: len(gehoert) == 5)
    aufhoeren()
    zweite.post.put({"id": neu, "type": "event", "event": {}})
    assert [d["type"] for d in zweite.gesendet].count("unsubscribe_events") == len(REGISTER_MELDUNGEN)
    live.frage("config/area_registry/list")         # die Meldung davor ist damit verarbeitet
    assert len(gehoert) == 5
    live.schliessen()


def test_stille_verbindung_wird_bemerkt(monkeypatch):
    """HA ist weg, ohne sich zu verabschieden (Stecker gezogen): Ohne Lebenszeichen gilt die Verbindung als getrennt."""
    from assistent import ha_live

    monkeypatch.setattr(ha_live, "LEBENSZEICHEN_S", 0.05)
    monkeypatch.setattr(ha_live, "ANTWORT_S", 0.3)
    erste, zweite = Leitung(), Leitung()
    live = _live(erste, zweite)
    gehoert = []
    live.mithoeren(REGISTER_MELDUNGEN[:1], gehoert.append)
    _bis(lambda: {"art": "getrennt"} in gehoert)
    assert {"type": "ping"}.items() <= erste.gesendet[-1].items()
    live.schliessen()


def test_viele_fragen_gleichzeitig():
    live = _live(Leitung())
    ergebnisse = []
    faeden = [threading.Thread(target=lambda: ergebnisse.append(live.registrierung(["light.a"])["geraete"])) for _ in range(20)]
    [f.start() for f in faeden]
    [f.join(5) for f in faeden]
    assert ergebnisse == [{"light.a": ["Mondlampe"]}] * 20
    live.schliessen()


def test_ein_kaputter_mithoerer_reisst_die_verbindung_nicht_mit():
    leitung = Leitung()
    live = _live(leitung)

    def kaputt(d):
        raise ValueError
    live.mithoeren(REGISTER_MELDUNGEN[:1], kaputt)
    _bis(lambda: live.verbunden)
    assert live.frage("config/area_registry/list")
    live.schliessen()
