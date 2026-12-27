"""Die Webseite „Freigaben“: Geräteliste und Änderungen aus Home Assistant (freigaben_live.py), Speichern, Weg bis in den Browser."""
from __future__ import annotations

import json
import queue
import threading
import time
import types
import urllib.request

import pytest

from assistent import steuerung
from assistent.freigaben import Freigaben
from assistent.freigaben_live import liste, mitlesen

from .test_web import web  # noqa: F401 – Fixture

ENTITAETEN = [("light.flur", "Flur", "hue", "g1", {}), ("light.lampe", "Flurlampe", "hue", "g2", {}), ("scene.hell", "Flur Hell", "hue", "g1", {}),
              ("scene.leer", "Marisa", "hue", "g3", {}), ("switch.pumpe", "Pumpe", "tasmota", "g4", {}), ("sensor.zaehler", "Zähler", "tasmota", "g4", {}),
              ("switch.sauger", "Sauger", "template", "", {}), ("light.yaml", "Alt", "", "", {})]


class FakeLive:
    def __init__(self, ha):
        self.ha, self.hoerer = ha, []

    def fragen(self, *befehle):
        if self.ha.weg:
            raise OSError("weg")
        a = {"config/entity_registry/list": [{"id": "k_" + e, "entity_id": e, "device_id": g or None, "platform": i, "area_id": None, **x}
                                             for e, _, i, g, x in self.ha.entitaeten if i],
             "config/device_registry/list": [{"id": g, "name": n, "name_by_user": eigen, "area_id": "flur"} for g, n, eigen in (
                 ("g1", "Flur", None), ("g2", "Lampe", "Meine Lampe"), ("g3", "Anderes", None), ("g4", "Tasmota", None))],
             "config/area_registry/list": [{"area_id": "flur", "name": "Flur"}, {"area_id": "bad", "name": "Bad"}],
             "manifest/list": [{"domain": "hue", "name": "Philips Hue"}, {"domain": "tasmota", "name": "Tasmota"}]}
        return [a[b["type"]] for b in befehle]

    def mithoeren(self, befehle, melden):
        assert {"type": "subscribe_events", "event_type": "state_changed"} in befehle
        self.hoerer.append(melden)
        if not self.ha.weg:
            melden({"art": "verbunden"})
            melden({"art": "meldung", "daten": [{"type": None, "entry": {"domain": "hue"}}]})      # Bestand, keine Änderung
        return lambda: self.hoerer.remove(melden)


class FakeHa:
    ha_aktiv = True

    def __init__(self, ordner):
        self.entitaeten, self.weg = list(ENTITAETEN), False
        self.cfg = {"strom": {"zaehler_sensor": "sensor.zaehler", "modus": "schwelle"}, "steuerung": {}}
        self.freigaben = Freigaben(ordner / "daten" / "freigaben.json")
        self._live = FakeLive(self)

    def live(self):
        return self._live

    def _ha(self, methode, pfad, json=None):
        if self.weg:
            raise OSError("weg")
        return [{"entity_id": e, "name": n, "zustand": "on", "mitglieder": ["light.lampe"] if e == "light.flur" else []}
                for e, n, *_ in self.entitaeten]

    def melden(self, d):
        for h in list(self._live.hoerer):
            h(d)

    def zustand(self, e, alt, neu, name=None):
        def z(s):
            return s and {"state": s, "attributes": {"friendly_name": name or next(n for x, n, *_ in ENTITAETEN if x == e)}}
        self.melden({"art": "meldung", "daten": {"event_type": "state_changed", "data": {"entity_id": e, "old_state": z(alt), "new_state": z(neu)}}})


@pytest.fixture
def ha(tmp_path):
    (tmp_path / "daten").mkdir(exist_ok=True)
    return FakeHa(tmp_path)


@pytest.fixture
def seite(ha):
    """Eine offene Webseite: .naechstes(art) wartet auf das nächste Ereignis dieser Art."""
    class Seite:
        def __init__(self):
            self.post, self.zu, self.alles = queue.Queue(), False, []
            self.faden = threading.Thread(target=self._lauf, daemon=True)
            self.faden.start()

        def _lauf(self):
            try:
                mitlesen(ha, self._senden)
            except BrokenPipeError:
                pass

        def _senden(self, art, daten):
            if self.zu:
                raise BrokenPipeError
            self.post.put((art, daten))

        def naechstes(self, art, dauer=3.0):
            ende = time.monotonic() + dauer
            while True:
                a, d = self.post.get(timeout=max(0.01, ende - time.monotonic()))
                self.alles.append(a)
                if a == art:
                    return d
    s = Seite()
    yield s
    s.zu = True
    s.faden.join(3)


def test_liste_ordnet_nach_integration_und_geraet(ha):
    d = liste(ha)
    hue = d["integrationen"]["hue"]
    assert hue["name"] == "Philips Hue" and [g["name"] for g in hue["geraete"]] == ["Anderes", "Flur", "Meine Lampe"]
    flur = hue["geraete"][1]
    assert (flur["id"], flur["raum"]) == ("g1", "Flur")
    assert flur["entitaeten"] == [{"k": "k_light.flur", "e": "light.flur", "n": "Flur", "z": "on", "m": ["light.lampe"]},
                                  {"k": "k_scene.hell", "e": "scene.hell", "n": "Flur Hell", "z": "on"}]
    unbekannt = {e["e"] for i in d["integrationen"].values() for g in i["geraete"] for e in g["entitaeten"] if e.get("u")}
    assert unbekannt == {"scene.leer", "switch.sauger"}
    assert d["integrationen"][""]["geraete"][0]["entitaeten"][0]["k"] == "light.yaml"       # ohne feste Kennung gilt der Name
    assert d["strom"] == ["sensor.zaehler"] and "light" in d["arten"] and "lock" not in d["arten"]


def test_seite_bekommt_erst_alles_dann_aenderungen(ha, seite):
    assert seite.naechstes("einstellungen")["einstellungen"]["integration"] == {}
    seite.naechstes("liste")
    assert seite.naechstes("verbindung") == {"verbunden": True}
    ha.zustand("light.lampe", "on", "off")
    ha.zustand("switch.pumpe", "off", "on")
    assert seite.naechstes("zustand") == {"light.lampe": "off", "switch.pumpe": "on"}       # zusammengefasst
    assert "liste" not in seite.alles[3:]


@pytest.mark.parametrize("was", ["umbenannt", "neu", "geloescht", "registrierung"])
def test_aenderung_ist_in_unter_einer_sekunde_da(ha, seite, was):
    seite.naechstes("liste")
    start = time.monotonic()
    if was == "umbenannt":
        ha.zustand("light.lampe", "on", "on", name="Neuer Name")
    elif was == "neu":
        ha.zustand("light.lampe", None, "on")
    elif was == "geloescht":
        ha.zustand("light.lampe", "on", None)
    else:
        for _ in range(50):     # Neustart von Home Assistant: viele Meldungen, eine Aktualisierung
            ha.melden({"art": "meldung", "daten": {"event_type": "entity_registry_updated", "data": {"action": "update"}}})
    seite.naechstes("liste")
    assert time.monotonic() - start < 1
    with pytest.raises(queue.Empty):
        seite.naechstes("liste", 0.5)


def test_dauerfeuer_verzoegert_die_liste_nicht_endlos(ha, seite):
    seite.naechstes("liste")
    ende = threading.Event()

    def feuer():
        while not ende.wait(0.02):
            ha.melden({"art": "meldung", "daten": {"event_type": "device_registry_updated"}})
    threading.Thread(target=feuer, daemon=True).start()
    start = time.monotonic()
    seite.naechstes("liste")
    ende.set()
    assert time.monotonic() - start < 1


def test_freigabe_aus_einem_anderen_browser_erscheint(ha, seite):
    seite.naechstes("liste")
    Freigaben(ha.freigaben.datei).speichern({"integration": {"hue": {"stufe": "erlaubt"}}})
    assert seite.naechstes("einstellungen", 1.5)["einstellungen"]["integration"]["hue"]["stufe"] == "erlaubt"


def test_unterbrochene_verbindung_wird_gesagt(ha, seite):
    seite.naechstes("liste")
    seite.naechstes("verbindung")
    ha.melden({"art": "getrennt"})
    assert seite.naechstes("verbindung") == {"verbunden": False}
    ha.melden({"art": "verbunden"})
    seite.naechstes("liste")
    assert seite.naechstes("verbindung") == {"verbunden": True}


def test_home_assistant_nicht_da(ha, monkeypatch):
    monkeypatch.setattr("assistent.freigaben_live.NOCHMAL_S", 0.1)
    ha.weg = True
    gesagt = []

    def senden(art, d):
        gesagt.append((art, d))
        if art == "verbindung":
            raise BrokenPipeError
    with pytest.raises(BrokenPipeError):
        mitlesen(ha, senden)
    assert [a for a, _ in gesagt] == ["einstellungen", "verbindung"] and gesagt[1][1] == {"verbunden": False}
    assert not ha._live.hoerer      # Seite zu: abgemeldet


# ---------------------------------------------------------------- Webserver

def test_speichern_und_laden(web, caplog):  # noqa: F811
    caplog.set_level("INFO")
    c, app, _, ordner = web
    assert c("/api/freigaben")[0] == 401 and c("/api/freigaben", {"einstellungen": {}})[0] == 401 and c("/api/freigaben/live")[0] == 401
    c.anmelden()
    _, vorher = c("/api/freigaben")
    neu = {"integration": {"hue": {"stufe": "erlaubt", "name": "Hue"}}, "geraet": {"g1": {"stufe": "lesen"}}, "entitaet": {}}
    code, j = c("/api/freigaben", {"einstellungen": neu, "stand": vorher["stand"]})
    assert code == 200 and "ab sofort" in j["hinweis"] and "Freigaben speichern: 1 erlaubt, 1 lesen, 0 verboten" in caplog.text
    assert Freigaben(ordner / "daten" / "freigaben.json").daten()["integration"]["hue"]["stufe"] == "erlaubt"
    code, j = c("/api/freigaben", {"einstellungen": {}, "stand": vorher["stand"]})      # alter Stand
    assert code == 400 and j["veraltet"]
    for falsch in (None, [], {"integration": {"hue": {"stufe": "alles"}}}, "x"):
        assert c("/api/freigaben", {"einstellungen": falsch})[0] == 400
    assert c("/api/freigaben")[1]["einstellungen"]["integration"]["hue"]["stufe"] == "erlaubt"


def test_app_kann_freigaben_nicht_aendern(web):  # noqa: F811
    c, *_ = web
    c.anmelden()
    for pfad in ("/api/app/freigaben", "/api/app/freigaben/live"):
        assert c(pfad, {"einstellungen": {}})[0] in (401, 404) and c(pfad)[0] in (401, 404)


def test_live_kommt_bis_in_den_browser_und_endet_mit_der_seite(web, ha):  # noqa: F811
    c, app, *_ = web
    s = steuerung.steuerung_starten(types.SimpleNamespace(werkzeuge=ha, cfg=ha.cfg), 0)
    app.cfg["steuerung"] = {"port": s.server_port}
    try:
        c.anmelden()
        with urllib.request.urlopen(urllib.request.Request(c.basis + "/api/freigaben/live", headers={"Cookie": c.cookie}), timeout=5) as r:
            assert r.headers["Content-Type"].startswith("text/event-stream")
            zeilen = [r.readline().decode().strip() for _ in range(6)]
            assert zeilen[0] == "event: einstellungen" and zeilen[3] == "event: liste" and "Philips Hue" in json.loads(zeilen[4][6:])["integrationen"]["hue"]["name"]
        ende = time.monotonic() + 5
        while ha._live.hoerer and time.monotonic() < ende:      # der nächste Versand merkt, dass niemand mehr da ist
            ha.zustand("light.lampe", "on", "off")
            time.sleep(0.1)
        assert not ha._live.hoerer
    finally:
        s.shutdown()


def test_ohne_assistent_oder_home_assistant_eine_klare_meldung(web, ha):  # noqa: F811
    c, app, *_ = web
    c.anmelden()
    assert c("/api/freigaben/live")[0] == 503
    ha.ha_aktiv = False
    s = steuerung.steuerung_starten(types.SimpleNamespace(werkzeuge=ha, cfg=ha.cfg), 0)
    app.cfg["steuerung"] = {"port": s.server_port}
    try:
        assert c("/api/freigaben/live") == (400, {"fehler": "Home Assistant ist nicht eingerichtet."})
    finally:
        s.shutdown()


def test_hinweis_zu_schloessern_steht_auf_der_seite(web):  # noqa: F811
    c, *_ = web
    seite = c("/")[1]
    assert ("Schlösser und Alarmanlagen kann der Assistent aus Sicherheitsgründen nicht schalten. Sie lassen sich hier auch nicht freigeben." in seite)
