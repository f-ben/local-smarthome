"""Internetradio: Senderliste (radio.json), Abspielen mit der mpv-Attrappe, Steuer-Schnittstelle, Web- und App-Routen."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from assistent import musik as musikmodul  # noqa: E402
from assistent import steuerung  # noqa: E402
from assistent.bibliothek import Bibliothek  # noqa: E402
from assistent.musik import Mpv, Musik, mpv_lautstaerke  # noqa: E402
from assistent.radio import HOECHSTENS, Senderliste, finden, genau_finden, im_satz, pruefen, url_fehler  # noqa: E402
from assistent.werkzeuge import Werkzeuge, ha_erledigt  # noqa: E402
from test_musik import MpvAttrappe, ProzessAttrappe, bib  # noqa: E402,F401
from test_musik_schnittstellen import A, _cfg, _schicke, web  # noqa: E402,F401

SWR3 = "https://liveradio.example/swr3.mp3"
EINSLIVE = "https://stream.example/1live.m3u"
DLF = "http://stream.example:8000/dlf"


class RadioMpv(MpvAttrappe):
    """Wie MpvAttrappe, dazu Sender: `tot` = Verbindung scheitert, `haengt` = meldet sich nie."""

    def __init__(self):
        super().__init__()
        self.tot, self.haengt = set(), set()
        self.metadata = {}
        self.cache = None

    @property
    def geladen(self):
        return [b[1] for b in self.befehle if b[0] == "loadfile" and b[2] == "replace"]

    def befehl(self, *a):
        if a[0] == "loadfile" and a[2] == "replace":
            self.befehle.append(a)
            self.liste, self.pos = [a[1]], -1 if a[1] in self.tot else 0
        else:
            super().befehl(*a)

    def lesen(self, name, standard=None):
        if self.an and name in ("audio-codec-name", "time-pos") and self.liste[:1] and self.liste[0].startswith("http"):
            bereit = self.pos >= 0 and self.liste[0] not in self.haengt
            return "mp3" if bereit and name == "audio-codec-name" else standard
        if self.an and name == "metadata":
            return self.metadata
        return super().lesen(name, standard)

    def setzen(self, name, wert):
        if name == "cache":
            self.cache = wert
        super().setzen(name, wert)


@pytest.fixture
def radio(bib, tmp_path):  # noqa: F811
    cfg = {"daten_ordner": str(tmp_path / "daten"),
           "musik": {"ordner": str(bib.ordner), "lautstaerke": 40, "schritt": 10, "freigabe": "//nas/musik"}}
    m = Musik(cfg, bibliothek=bib, mpv=RadioMpv(), beobachten=False, schlafen=lambda s: None)
    m.uhr = [1000.0]
    m._zeit = lambda: m.uhr[0]
    e = m.senderliste.speichern([{"name": "SWR3", "url": SWR3}, {"name": "1LIVE", "url": EINSLIVE},
                                 {"name": "Deutschlandfunk", "url": DLF}])
    m.ids = [s["id"] for s in e["sender"]]
    return m


# ---------------------------------------------------------------- Senderliste

def test_anlegen_aendern_loeschen(tmp_path):
    s = Senderliste(tmp_path / "daten" / "radio.json")
    assert s.liste() == []
    e = s.setzen("  SWR3 ", f" {SWR3} ")
    assert e["ok"] and e["sender"][0]["name"] == "SWR3" and e["sender"][0]["url"] == SWR3
    kennung = e["sender"][0]["id"]
    s.setzen("1LIVE", EINSLIVE)
    e = s.setzen("SWR3 Rock", SWR3, kennung)
    assert [(x["id"] == kennung, x["name"]) for x in e["sender"]] == [(True, "SWR3 Rock"), (False, "1LIVE")]
    assert [x["name"] for x in s.loeschen(kennung)["sender"]] == ["1LIVE"]
    assert "nicht mehr" in s.loeschen(kennung)["fehler"] and "nicht mehr" in s.setzen("x", SWR3, kennung)["fehler"]


@pytest.mark.parametrize("url", ["", "file:///etc/passwd", "/etc/passwd", "av://alsa:default", "https://", "ftp://x/y",
                                 "https://x.de/a b", "https://x.de/a\nb", "http://x:notaport/", "https://x.de/" + "a" * 500])
def test_nur_http_adressen(url):
    assert url_fehler(url)


def test_gute_adressen():
    for url in (SWR3, EINSLIVE, DLF, "HTTPS://X.de/live?a=1&b=2", "http://192.168.1.5:8000/;stream"):
        assert url_fehler(url) == "", url


def test_pruefen_namen_und_anzahl():
    assert "Name fehlt" in pruefen([{"url": SWR3}])[1][0]
    assert "gibt es schon" in pruefen([{"name": "SWR3", "url": SWR3}, {"name": "swr 3", "url": DLF}])[1][0]
    assert "Buchstaben" in pruefen([{"name": "!!!", "url": SWR3}])[1][0]
    assert "höchstens 40" in pruefen([{"name": "x" * 41, "url": SWR3}])[1][0]
    assert pruefen("quatsch")[1] and pruefen(["quatsch"])[1]
    assert pruefen([{"name": f"S{i}", "url": SWR3} for i in range(HOECHSTENS + 1)])[1]


def test_kennungen_sind_eindeutig():
    aus, fehler = pruefen([{"id": "0123abcd", "name": "a", "url": SWR3}, {"id": "0123abcd", "name": "b", "url": SWR3},
                           {"id": "../x", "name": "c", "url": SWR3}])
    assert not fehler and aus[0]["id"] == "0123abcd" and len({s["id"] for s in aus}) == 3


def test_fehler_speichert_nichts(tmp_path):
    s = Senderliste(tmp_path / "radio.json")
    s.setzen("SWR3", SWR3)
    assert "fehler" in s.speichern([{"name": "SWR3", "url": "file:///x"}])
    assert s.liste()[0]["url"] == SWR3


def test_assistent_sieht_aenderung_des_webinterfaces(tmp_path):
    """Zwei Prozesse, eine Datei: gelesen wird neu, sobald sie sich ändert."""
    web_seite, assistent = Senderliste(tmp_path / "radio.json"), Senderliste(tmp_path / "radio.json")
    web_seite.setzen("SWR3", SWR3)
    assert [s["name"] for s in assistent.liste()] == ["SWR3"]
    web_seite.setzen("1LIVE", EINSLIVE)
    assert len(assistent.liste()) == 2
    os.unlink(tmp_path / "radio.json")
    assert assistent.liste() == []


def test_beschaedigte_und_fremde_eintraege(tmp_path, caplog):
    datei = tmp_path / "radio.json"
    datei.write_text("{kaputt", encoding="utf-8")
    assert Senderliste(datei).liste() == [] and "beschädigt" in caplog.text
    datei.write_text(json.dumps([{"id": "a", "name": "böse", "url": "file:///etc/passwd"}, 5,
                                 {"id": "b", "name": "gut", "url": SWR3}]), encoding="utf-8")
    assert [s["name"] for s in Senderliste(datei).liste()] == ["gut"]


def test_veralteter_stand_ueberschreibt_nichts(tmp_path):
    """Der Browser hat die Liste offen, am Handy kommt ein Sender dazu: Speichern darf ihn nicht löschen."""
    s = Senderliste(tmp_path / "radio.json")
    alt = s.setzen("SWR3", SWR3)
    s.setzen("1LIVE", EINSLIVE)
    assert "neu laden" in s.speichern(alt["sender"], alt["stand"])["fehler"] and len(s.liste()) == 2
    jetzt = s.uebersicht()
    assert s.speichern(jetzt["sender"][:1], jetzt["stand"])["ok"] and len(s.liste()) == 1


# ---------------------------------------------------------------- Abspielen

def test_sender_spielt(radio):
    assert radio.radio_abspielen(radio.ids[0]) == (True, "Radio: SWR3.")
    assert radio.mpv.geladen == [SWR3] and not radio.mpv.pause and radio.mpv.cache == "yes"
    assert radio.mpv.volume == mpv_lautstaerke(40) and radio.spielt()
    radio.mpv.metadata = {"icy-name": "SWR3", "icy-title": "Toto - Africa"}
    s = radio.status()
    assert (s["art"], s["zustand"], s["sender"], s["laeuft"]) == (
        "radio", "spielt", {"id": radio.ids[0], "name": "SWR3"}, "Toto - Africa")
    # Felder, die eine App von vor dem Radio braucht: Sender als Titel, keine Zeitanzeige
    assert s["titel"]["titel"] == "SWR3" and s["titel"]["pfad"] == "" and s["dauer_s"] is None and s["anzahl"] == 1
    assert radio.steuern("info") == "Gerade läuft: SWR3, Toto - Africa."
    assert radio.kontext() == "Radio läuft: SWR3, Musiklautstärke 40 Prozent."


def test_sender_ist_selbst_eine_liste(radio):
    """Eine .m3u-Adresse wird in mpv zur Abspielliste; ihr Platz darin sagt nichts über unsere Liste."""
    radio.radio_abspielen(radio.ids[1])
    radio.mpv.pos = 3
    assert radio.status()["zustand"] == "spielt" and radio.aktueller()["titel"] == "1LIVE"


def test_toter_sender_sagt_es(radio, caplog):
    radio.mpv.tot.add(SWR3)
    ok, text = radio.radio_abspielen(radio.ids[0])
    assert not ok and text == "Den Sender SWR3 erreiche ich gerade nicht." and not radio.mpv.an
    assert radio.status()["zustand"] == "aus" and "nicht erreichbar" in caplog.text


def test_haengender_sender_wird_aufgegeben(radio):
    gewartet = []
    radio._schlafen = gewartet.append
    radio.mpv.haengt.add(DLF)
    assert not radio.radio_abspielen(radio.ids[2])[0]
    assert sum(gewartet) == musikmodul.RADIO_WARTEN_S and not radio.mpv.an


def test_warten_blockiert_das_gespraech_nicht(radio):
    """Während ein Sender nicht antwortet, müssen Wake Word (Pause) und „Stopp“ aus einem anderen Thread durchkommen."""
    radio.mpv.haengt.add(SWR3)
    erledigt = []

    def nebenher(_):
        if not erledigt:
            t = threading.Thread(target=lambda: erledigt.append((radio.status()["zustand"], radio.steuern("stopp"))))
            t.start()
            t.join(5)
            assert not t.is_alive()
    radio._schlafen = nebenher
    assert radio.radio_abspielen(radio.ids[0]) == (False, "Abgebrochen.")
    assert erledigt == [("spielt", "Radio gestoppt.")] and not radio.mpv.an


def test_unbekannter_sender_und_fehlendes_mpv(radio):
    assert radio.radio_abspielen("ffffffff") == (False, "Den Sender gibt es nicht mehr.")

    def fehlt(_):
        raise musikmodul.MpvFehler("mpv ist nicht installiert")
    radio.mpv.starten = fehlt
    ok, text = radio.radio_abspielen(radio.ids[0])
    assert not ok and "nicht installiert" in text and radio.status()["art"] == "sammlung"


def test_wechsel_zwischen_radio_und_sammlung(radio):
    radio.radio_abspielen(radio.ids[0])
    assert radio.abspielen("Queen").startswith("Spiele Musik von Queen")
    s = radio.status()
    assert s["art"] == "sammlung" and s["sender"] is None and s["anzahl"] == 3 and radio.mpv.cache == "no"
    radio.radio_abspielen(radio.ids[0])
    assert radio.status()["art"] == "radio" and radio.liste == [] and radio.mpv.starts == 1


def test_naechster_sender_im_kreis(radio):
    radio.radio_abspielen(radio.ids[1])
    assert radio.steuern("naechstes") == "Radio: Deutschlandfunk."
    assert radio.steuern("naechstes") == "Radio: SWR3."
    assert radio.steuern("vorheriges") == "Radio: Deutschlandfunk."
    radio.senderliste.loeschen(radio.ids[2])                 # der laufende wird gelöscht: weiter mit dem ersten
    assert radio.spielt() and radio.steuern("naechstes") == "Radio: SWR3."
    radio.senderliste.loeschen(radio.ids[1])
    assert radio.steuern("naechstes") == "Es ist nur ein Sender eingetragen."


def test_steuern(radio):
    radio.radio_abspielen(radio.ids[0])
    assert radio.steuern("lauter") == "Radio auf 50 Prozent." and radio.mpv.volume == mpv_lautstaerke(50)
    assert radio.steuern("mischen") == radio.steuern("nochmal") == "Das geht beim Radio nicht."
    assert radio.steuern("spulen", 15) == radio.steuern("springen", 60) == "Das geht beim Radio nicht."
    assert radio.steuern("pause") == "Radio pausiert." and radio.status()["zustand"] == "pause"
    assert radio.steuern("weiter") == "Radio läuft weiter." and radio.mpv.geladen == [SWR3]   # kurz: nicht neu verbunden
    assert radio.steuern("stopp") == "Radio gestoppt." and not radio.mpv.an
    assert radio.status()["zustand"] == "gestoppt" and radio.steuern("naechstes") == "Es läuft gerade keine Musik."
    assert radio.steuern("weiter") == "Radio: SWR3." and radio.spielt()
    for text in ("Radio pausiert.", "Radio auf 50 Prozent.", "Radio: SWR3.", "Radio gestoppt.", "Radio läuft weiter."):
        assert ha_erledigt("musik_steuern", text), text
    assert not ha_erledigt("musik_steuern", "Den Sender SWR3 erreiche ich gerade nicht.")


def test_nach_langer_pause_wieder_live(radio):
    radio.radio_abspielen(radio.ids[0])
    radio.steuern("pause")
    radio.uhr[0] += 600
    radio.steuern("weiter")
    assert radio.mpv.geladen == [SWR3, SWR3] and not radio.mpv.pause


def test_gespraech_pausiert_radio(radio):
    radio.radio_abspielen(radio.ids[0])
    radio.assistent_beginnt()
    assert radio.mpv.pause
    radio.uhr[0] += 4
    radio.assistent_fertig()
    assert not radio.mpv.pause and radio.mpv.geladen == [SWR3]
    radio.assistent_beginnt()
    radio.uhr[0] += 60                                       # langes Gespräch: danach neu verbinden
    radio.assistent_fertig()
    assert not radio.mpv.pause and radio.mpv.geladen == [SWR3, SWR3]


def test_start_im_gespraech_spielt_erst_danach(radio):
    radio.assistent_beginnt()
    assert radio.radio_abspielen(radio.ids[0])[0] and radio.mpv.pause
    radio.assistent_fertig()
    assert not radio.mpv.pause


def test_stoppwort_haelt_radio_an(radio):
    radio.radio_abspielen(radio.ids[0])
    radio.assistent_beginnt()
    assert radio.stoppwort()
    radio.assistent_fertig()
    assert radio.mpv.pause and radio.status()["zustand"] == "pause"


def test_abbruch_verbindet_neu(radio):
    radio.radio_abspielen(radio.ids[0])
    radio.mpv.pos = -1                                       # Strom weg → mpv im Leerlauf
    assert radio.status()["zustand"] == "spielt"             # für den Nutzer läuft das Radio noch
    radio.radio_pruefen()
    assert radio.mpv.geladen == [SWR3, SWR3] and radio.mpv.pos == 0
    radio.radio_pruefen()
    assert radio._versuche == 0


def test_abbruch_gibt_irgendwann_auf(radio, caplog):
    radio.radio_abspielen(radio.ids[0])
    radio.mpv.tot.add(SWR3)
    radio.mpv.pos = -1
    for _ in range(200):
        radio.radio_pruefen()
        radio.uhr[0] += 5
    assert len(radio.mpv.geladen) == 1 + musikmodul.RADIO_VERSUCHE and not radio.mpv.an
    assert radio.status()["zustand"] == "gestoppt" and "aufgegeben" in caplog.text


def test_pausiertes_radio_wird_nicht_neu_verbunden(radio):
    radio.radio_abspielen(radio.ids[0])
    radio.steuern("pause")
    radio.mpv.pos = -1
    radio.radio_pruefen()
    radio.uhr[0] += 1000
    radio.pruefen()                                          # der Leerlauf-Wächter der Sammlung lässt es auch in Ruhe
    radio.uhr[0] += 1000
    radio.pruefen()
    assert radio.mpv.geladen == [SWR3] and radio.mpv.an


def test_mpv_optionen_fuer_sender(tmp_path):
    befehle = []

    def oeffnen(befehl, **kw):
        befehle.append(befehl)
        return ProzessAttrappe()
    Mpv(tmp_path / "s", oeffnen=oeffnen, verbinden=lambda *a: object()).starten(50)
    assert "--network-timeout=10" in befehle[0] and any("reconnect_streamed=1" in o for o in befehle[0])


@pytest.mark.parametrize("mono", [False, True])
def test_mono_fuer_die_echounterdrueckung(tmp_path, mono):
    """Die XVF3800 kennt als Referenz nur den linken Kanal: Stereo-Musik blieb im Mikrofon (gemessen 31.12.2026)."""
    m = Musik(_cfg(tmp_path, mono=mono, mpv_optionen=["--replaygain=album"]), beobachten=False)
    assert m.mpv.optionen == (["--audio-channels=mono"] if mono else []) + ["--replaygain=album"]


# ---------------------------------------------------------------- Ohne NAS

def test_radio_ohne_nas(tmp_path):
    cfg = _cfg(tmp_path, ordner=str(tmp_path / "gibtsnicht"))
    w = Werkzeuge(cfg, ansage=lambda t: None)
    assert not w.musik_moeglich()
    sender = Senderliste(tmp_path / "daten" / "radio.json").setzen("SWR3", SWR3)["sender"][0]
    assert w.musik_moeglich()
    w._musik = Musik(cfg, bibliothek=Bibliothek(tmp_path / "gibtsnicht", tmp_path / "daten" / "musik.db"),
                     mpv=RadioMpv(), beobachten=False, schlafen=lambda s: None)
    assert w._musik.eingerichtet() and not w._musik.hat_sammlung()
    assert w._musik.radio_abspielen(sender["id"])[0] and w._musik.status()["sammlung"] is False
    w._musik.senderliste.loeschen(sender["id"])
    assert not w._musik.eingerichtet()
    cfg["musik"]["aktiv"] = False
    assert not w.musik_moeglich()


# ---------------------------------------------------------------- Schnittstellen

def test_steuerung_spielt_sender(radio):
    a = A()
    a.werkzeuge = type("W", (), {"_musik": radio, "musik": radio, "musik_moeglich": lambda s: True})()
    s = steuerung.steuerung_starten(a, 0)
    url = f"http://127.0.0.1:{s.server_port}/musik"
    try:
        code, e = _schicke(url, {"radio": radio.ids[0]})
        assert code == 200 and e["text"] == "" and e["zustand"] == "spielt" and e["eingerichtet"]
        assert _schicke(url, {"radio": "ffffffff"})[0] == 404
        radio.mpv.tot.add(DLF)
        code, e = _schicke(url, {"radio": radio.ids[2]})
        assert code == 502 and "Deutschlandfunk" in e["fehler"]
    finally:
        s.shutdown()


def test_web_und_app_teilen_eine_liste(web):  # noqa: F811
    from test_app_api import anfrage, koppeln

    c, app, eingabe, a, basis = web
    a.werkzeuge.musik.mpv = RadioMpv()
    assert c("/api/radio")[1]["sender"] == []
    code, e = c("/api/radio", {"sender": [{"name": "SWR3", "url": SWR3}]})
    # „hinweis“ braucht die Seite: ohne ihn wartet sie nach dem Speichern auf einen Modell-Download
    assert code == 200 and e["ok"] and e["hinweis"]
    assert anfrage(c.basis, "/api/app/radio")[0] == 401
    assert anfrage(c.basis, "/api/app/radio", {"name": "x", "url": SWR3})[0] == 401
    token = koppeln(c.basis, c)
    assert anfrage(c.basis, "/api/app/radio", token=token)[1]["sender"][0]["name"] == "SWR3"
    code, neu = anfrage(c.basis, "/api/app/radio", {"name": "1LIVE", "url": EINSLIVE}, token=token)
    assert code == 200 and len(neu["sender"]) == 2
    # der Browser hat noch den alten Stand offen
    code, f = c("/api/radio", {"sender": [], "stand": e["stand"]})
    assert code == 400 and "neu laden" in f["fehler"] and f["veraltet"]
    kennung = neu["sender"][1]["id"]
    code, f = anfrage(c.basis, "/api/app/radio", {"id": kennung, "name": "1LIVE", "url": "file:///x"}, token=token)
    assert code == 400 and "http://" in f["fehler"]
    # sofort abspielbar, ohne Neustart
    code, s = anfrage(c.basis, "/api/app/musik", {"radio": kennung}, token=token)
    assert code == 200 and s["art"] == "radio" and s["sender"]["name"] == "1LIVE"
    assert c("/api/musik", {"radio": kennung})[1]["sender"]["name"] == "1LIVE"
    code, e = anfrage(c.basis, "/api/app/radio", {"loeschen": kennung}, token=token)
    assert code == 200 and [x["name"] for x in e["sender"]] == ["SWR3"]


# ---------------------------------------------------------------- Webseite: Reiter „Musik“

def test_reiter_musik_mit_steuerung_zuerst():
    seite = (Path(__file__).parent.parent / "assistent" / "web" / "seite.html").read_text(encoding="utf-8")
    reiter = re.findall(r'<button data-ziel="(\w+)"', seite)
    assert reiter[:3] == ["uebersicht", "musik", "schnellzugriff"]
    assert set(reiter) == set(re.findall(r'<section id="(\w+)"', seite))
    musik = seite.split('<section id="musik">')[1].split("</section>")[0]
    assert re.findall(r"<h2>(.*?)</h2>", musik) == ["Musiksteuerung", "Radiostationen", "Musik vom NAS"]
    spieler = musik.split('id="karte-radio"')[0]
    for k in ("sptitel", "spzurueck", "spstopp", "spspielen", "spweiter", "spmischen", "splaut", "spsuche", "sptreffer"):
        assert f'id="{k}"' in spieler, k
    assert "musiksuche" not in seite                          # das alte Probefeld bei der Freigabe ist weg
    # darunter die Regler der Gruppe „Musik“, samt eigener Meldung, falls Speichern scheitert
    assert musik.index("karte-musik") < musik.index('id="reglermusik"') < musik.index('id="reglermusikmeldung"')
    assert 'g.titel === "Musik" ? "reglermusik"' in seite
    from assistent.web.regler import GRUPPEN
    assert "Musik" in [g["titel"] for g in GRUPPEN]           # der Name, an dem die Seite die Gruppe erkennt


def test_radio_haengt_am_gemeinsamen_speichern():
    seite = (Path(__file__).parent.parent / "assistent" / "web" / "seite.html").read_text(encoding="utf-8")
    assert 'if (radioGeaendert()) dazu("Radiostationen", false, ladeRadio' in seite      # false = kein Neustart
    assert "if (!radioGeaendert()) ladeRadio();" in seite     # Ungespeichertes übersteht den Wechsel der Reiter
    assert 'laeuft && reiter === "musik") musikUhr' in seite  # Fortschritt beim Einlesen läuft im neuen Reiter weiter


# ---------------------------------------------------------------- Sprache

NAMEN = [{"id": str(i), "name": n, "url": "http://x"} for i, n in enumerate(
    ["SWR3", "SWR1", "1LIVE", "Deutschlandfunk", "Radio Bob", "Antenne Bayern"])]


@pytest.mark.parametrize("wunsch, gemeint", [
    ("SWR3", ["SWR3"]), ("SWR drei", ["SWR3"]), ("s w r 3", ["SWR3"]), ("Eins Live", ["1LIVE"]), ("einslive", ["1LIVE"]),
    ("Radio SWR eins", ["SWR1"]), ("Bob", ["Radio Bob"]), ("den Sender Antenne Bayern", ["Antenne Bayern"]),
    ("Antenne", ["Antenne Bayern"]), ("Deutschland Funk", ["Deutschlandfunk"]), ("Deutschlandfung", ["Deutschlandfunk"]),
    ("SWR", ["SWR3", "SWR1"]),                       # nicht eindeutig: nachfragen
    ("SWR2", []), ("SWR4", []), ("NDR2", []), ("Radio", []), ("", []), ("Queen", []),
])
def test_sender_finden(wunsch, gemeint):
    assert [s["name"] for s in finden(wunsch, NAMEN)] == gemeint


def test_genau_finden_raet_nicht():
    assert genau_finden("swr drei", NAMEN)["name"] == "SWR3"
    for wunsch in ("SWR", "Antenne", "Bob Marley", "Radiohead", "Radio", ""):
        assert genau_finden(wunsch, NAMEN) is None, wunsch


@pytest.mark.parametrize("satz, name", [
    ("Mach SWR drei an", "SWR3"), ("Ich will Eins Live hören", "1LIVE"), ("Licht aus und Antenne Bayern an", "Antenne Bayern"),
    ("Mach Bob an", "Radio Bob"), ("Spiel mal Bob", "Radio Bob"), ("Spiel Bob Marley", None), ("Mach das an", None), ("Mach das Licht an", None), ("Um 3 Uhr", None),
])
def test_sender_im_satz(satz, name):
    assert (im_satz(satz, NAMEN) or {}).get("name") == name


def test_wunsch_nach_namen(radio):
    assert radio.abspielen("SWR drei", "radio") == "Radio: SWR3." and radio.status()["sender"]["name"] == "SWR3"
    # Das Modell lässt die Art weg oder nennt den Sender einen Künstler: in der Sammlung gibt es ihn nicht
    assert radio.abspielen("Eins Live") == "Radio: 1LIVE."
    assert radio.abspielen("SWR3", "kuenstler") == "Radio: SWR3."
    assert "Queen" in radio.abspielen("Queen") and radio.status()["art"] == "sammlung"


def test_radio_an_nimmt_den_zuletzt_gehoerten(radio, bib):  # noqa: F811
    assert radio.abspielen("", "radio") == "Radio: SWR3."            # noch keiner gehört: der erste
    radio.abspielen("Deutschlandfunk", "radio")
    radio.steuern("stopp")
    radio.abspielen("Queen")
    neu = Musik(radio.cfg, bibliothek=bib, mpv=RadioMpv(), beobachten=False, schlafen=lambda s: None)   # nach einem Neustart
    assert neu.abspielen("Radio") == "Radio: Deutschlandfunk."
    neu.senderliste.loeschen(radio.ids[2])                           # inzwischen gelöscht: wieder der erste
    assert neu.abspielen("", "radio") == "Radio: SWR3."


def test_toter_sender_wird_nicht_gemerkt(radio):
    radio.abspielen("SWR3", "radio")
    radio.mpv.tot.add(EINSLIVE)
    assert "erreiche ich gerade nicht" in radio.abspielen("1LIVE", "radio")
    assert radio.abspielen("", "radio") == "Radio: SWR3."


def test_unbekannter_und_mehrdeutiger_sender(radio):
    assert radio.abspielen("NDR 2", "radio") == \
        "Den Sender NDR 2 kenne ich nicht. Eingetragen sind: SWR3, 1LIVE, Deutschlandfunk."
    radio.senderliste.setzen("SWR1", "https://x.example/1")
    assert radio.abspielen("SWR", "radio") == "Welchen Sender meinst du: SWR3 oder SWR1?"
    assert not radio.mpv.geladen
    radio.senderliste.speichern([])
    assert "noch kein Radiosender eingetragen" in radio.abspielen("", "radio")


def test_laufender_sender_wird_nicht_unterbrochen(radio):
    radio.abspielen("SWR3", "radio")
    assert radio.abspielen("SWR3", "radio") == "Radio: SWR3." and radio.mpv.geladen == [SWR3]


def test_ohne_sammlung_ist_musik_radio(tmp_path):
    cfg = {"daten_ordner": str(tmp_path / "daten"), "musik": {"ordner": str(tmp_path / "leer")}}
    (tmp_path / "leer").mkdir()
    b = Bibliothek(tmp_path / "leer", tmp_path / "daten" / "musik.db")
    m = Musik(cfg, bibliothek=b, mpv=RadioMpv(), beobachten=False, schlafen=lambda s: None)
    m.senderliste.speichern([{"name": "SWR3", "url": SWR3}])
    assert m.abspielen("", "alles") == "Radio: SWR3."
    b.schliessen()


def _werkzeug(tmp_path, sender):
    cfg = _cfg(tmp_path, freigabe="//nas/Musik")
    w = Werkzeuge(cfg, ansage=lambda t: None)
    if sender:
        Senderliste(tmp_path / "daten" / "radio.json").speichern([{"name": n, "url": SWR3} for n in sender])
    return w, {d["name"]: d for d in w.definitionen() if d["name"].startswith("musik")}


def test_werkzeug_nennt_radio_nur_mit_sendern(tmp_path):
    w, d = _werkzeug(tmp_path, [])
    assert "adio" not in json.dumps(d, ensure_ascii=False)
    w, d = _werkzeug(tmp_path, ["SWR3", "1LIVE"])
    assert "radio" in d["musik_abspielen"]["input_schema"]["properties"]["art"]["enum"]
    assert "SWR3, 1LIVE" in d["musik_abspielen"]["description"] and "nächster Sender" in d["musik_steuern"]["description"]
    w.cfg["musik"]["aktiv"] = False
    assert w.radiosender() == []


@pytest.mark.parametrize("satz, auftrag", [
    ("Mach das Radio an", "musik_abspielen"), ("Radio an", "musik_abspielen"), ("Ich will Radio hören", "musik_abspielen"),
    ("Starte das Radio", "musik_abspielen"), ("Radio aus", "musik_steuern"), ("Nächster Sender", "musik_steuern"),
    ("Einen anderen Sender bitte", "musik_steuern"), ("Wer hat das Radio erfunden?", None),
    ("Mach das Radio im Bad an", None),              # kann ein Gerät sein: das Modell entscheidet
])
def test_radio_saetze_sind_auftraege(satz, auftrag):
    from assistent.gehirn_saetze import AUFTRAEGE, _FRAGE

    frage = bool(_FRAGE.search(satz))
    gefunden = [w[0] for muster, w, bei_frage in AUFTRAEGE if muster.search(satz) and (bei_frage or not frage)]
    assert gefunden[:1] == ([auftrag] if auftrag else [])


@pytest.mark.parametrize("satz, auftrag", [
    ("SWR3 an", "musik_abspielen"), ("Schalt um auf SWR eins", "musik_abspielen"), ("SWR3 bitte", "musik_abspielen"),
    ("SWR3 aus", "musik_steuern"), ("Licht im Bad aus und SWR3 an", "musik_abspielen"),
    ("Gestern lief auf SWR3 ein schönes Lied", None),
])
def test_sendername_im_satz_ist_ein_auftrag(satz, auftrag):
    from assistent.gehirn_saetze import sender_auftrag

    assert (sender_auftrag(satz, NAMEN) or (None,))[0] == auftrag


def test_sender_an_schaltet_nichts_im_haus_und_notweg(tmp_path):
    """„SWR3 an“ klingt wie „Stehlampe an“: Es darf nicht ans Haus gehen. Ruft das Modell nichts auf, startet das Programm
    den Sender selbst."""
    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3", "1LIVE"])
    w.ha_aktiv = True
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    g = GehirnLokal(w.cfg, w)
    g._ki_json = lambda *t: pytest.fail("Schaltabsicht erfragt")
    assert g._direkt_schalten("SWR3 an") == []
    assert g._notweg(("musik_abspielen",), "Mach mal Eins Live an", []) == ("musik_abspielen", {"suche": "1LIVE", "art": "radio"})
    assert g._notweg(("musik_abspielen",), "Mach das Radio an", []) == ("musik_abspielen", {"suche": "", "art": "radio"})
    assert g._musik_aufruf(("musik_abspielen",), "Spiel Radio Gaga") is None        # ein Lied, kein Sender
    for satz in ("Spiel Musik", "Mach bitte Musik an", "Starte mal etwas Musik"):
        assert g._musik_aufruf(("musik_abspielen",), satz) == ("musik_abspielen", {"suche": "", "art": "alles"}), satz
    for satz in ("Spiel Musik von Queen", "Mach Musik lauter", "Spiel Musik aus dem Album Planet Punk"):
        assert g._musik_aufruf(("musik_abspielen",), satz) is None, satz
    assert "musik_abspielen" in [d["name"] for d in g._kandidaten("SWR3 an")]
    from assistent.gehirn_texte import KOMPAKT_RADIO, RADIO_HINWEIS
    assert KOMPAKT_RADIO in g._system_texte()[0]
    w.cfg["lokal"]["kompakt"] = False
    assert RADIO_HINWEIS in g._system_texte()[0]
    Senderliste(tmp_path / "daten" / "radio.json").speichern([])
    assert RADIO_HINWEIS not in g._system_texte()[0]


@pytest.mark.parametrize("satz, aufruf", [("Ich will Radio hören", {"suche": "", "art": "radio"}),
                                          ("Spiel Musik", {"suche": "", "art": "alles"}),
                                          ("Mach SWR drei an", {"suche": "SWR3", "art": "radio"})])
def test_klarer_wunsch_ohne_modell(tmp_path, satz, aufruf):
    """Nemotron E4B fragte bei „Ich will Radio hören“ nach dem Sender und bei „Spiel Musik“ nach dem Künstler (25.12.2026)."""
    import httpx

    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B", stream=False)
    aufrufe, antworten = [], ["Okay."]
    ergebnis = "Radio: SWR3." if aufruf["art"] == "radio" else "Spiele Zufallsmusik."
    w.ausfuehren = lambda name, eingabe: aufrufe.append((name, eingabe)) or ergebnis

    def server(req):
        teil = {"choices": [{"index": 0, "delta": {"content": antworten.pop(0)}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(teil)}\n\ndata: [DONE]\n\n",
                              headers={"content-type": "text/event-stream"})

    g = GehirnLokal(w.cfg, w, http=httpx.Client(transport=httpx.MockTransport(server)))
    g._modus = "nativ"
    assert g.fragen(satz, lambda t: None) == ("Radio: SWR3." if aufruf["art"] == "radio" else "Okay.")
    assert aufrufe == [("musik_abspielen", aufruf)]


@pytest.mark.parametrize("satz, ergebnis, gesagt", [
    ("Spiel bitte den tollen Sender SWR3", "Den Sender SWR3 erreiche ich gerade nicht.", "Den Sender SWR3 erreiche ich gerade nicht."),
    ("Spiel NDR2", "Den Sender NDR2 kenne ich nicht. Eingetragen ist: SWR3.", "Den Sender NDR2 kenne ich nicht. Eingetragen ist: SWR3."),
    ("Spiel Quien", "Zu 'Quien' habe ich in der Musiksammlung nichts gefunden.",
     "Zu 'Quien' habe ich in der Musiksammlung nichts gefunden."),
])
def test_fehlschlag_wird_ausgesprochen(tmp_path, satz, ergebnis, gesagt):
    """Nemotron E4B schwieg nach einem toten Sender, Ornith probierte ihn mehrfach (25.12.2026): Beim Radio spricht das Programm
    das Ergebnis selbst, bei der Sammlung nur, wenn das Modell schweigt."""
    import httpx

    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B", stream=False)
    w.ausfuehren = lambda name, eingabe: ergebnis
    anfragen = []

    def server(req):
        anfragen.append(req)
        delta = {"tool_calls": [{"index": 0, "id": "a", "type": "function", "function": {
            "name": "musik_abspielen", "arguments": json.dumps({"suche": satz[6:]})}}]} if len(anfragen) == 1 else {"content": ""}
        teil = {"choices": [{"index": 0, "delta": delta, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(teil)}\n\ndata: [DONE]\n\n",
                              headers={"content-type": "text/event-stream"})

    g = GehirnLokal(w.cfg, w, http=httpx.Client(transport=httpx.MockTransport(server)))
    g._modus = "nativ"
    teile = []
    assert g.fragen(satz, teile.append) == gesagt and "".join(teile).strip() == gesagt
    assert len(anfragen) == (2 if "Musiksammlung" in ergebnis else 1)      # beim Radio kein zweiter Versuch


def test_mehrteiliger_wunsch_laeuft_weiter(tmp_path):
    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    g = GehirnLokal(w.cfg, w)
    g._frage_jetzt = "Spiel SWR3 und stell einen Timer auf 5 Minuten"
    assert g._radio_antwort([("musik_abspielen", "Radio: SWR3.")]) == ""
    g._frage_jetzt = "Spiel SWR3"
    assert g._radio_antwort([("musik_abspielen", "Radio: SWR3.")]) == "Radio: SWR3."
    assert g._radio_antwort([("musik_abspielen", "Spiele Queen (3 Titel).")]) == ""


@pytest.mark.parametrize("satz", ["Mach in 10 Minuten SWR3 an", "Um 7 Uhr Radio an", "Spiel morgen früh SWR3", "Radio an, wenn es regnet"])
def test_spaeter_startet_nicht_sofort(tmp_path, satz):
    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    g = GehirnLokal(w.cfg, w)
    assert g._musik_aufruf(("musik_abspielen",), satz) is None and g._direkt_musik(satz, [("musik_abspielen",)]) == []


@pytest.mark.parametrize("satz, ohne_modell", [
    ("Spiel SWR3", True), ("Radio an", True), ("Spiel Musik", True), ("Mach Bob an", True),
    ("Mach das Radio im Bad an", False), ("Spiel Radio Gaga", False), ("Spiel Bob Marley", False), ("SWR3 aus", False),
    ("Spiel Musik von Queen", False), ("Spiel was Ruhiges auf SWR3", False),
])
def test_direkt_nur_bei_eindeutigen_saetzen(tmp_path, satz, ohne_modell):
    from assistent.gehirn import GehirnLokal
    from assistent.gehirn_saetze import AUFTRAEGE, sender_auftrag

    w, _ = _werkzeug(tmp_path, ["SWR3", "Radio Bob"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    g = GehirnLokal(w.cfg, w)
    offen = [a for muster, a, _ in AUFTRAEGE if muster.search(satz)]
    if not offen and im_satz(satz, g._sender()):
        offen = [sender_auftrag(satz, g._sender())]
    assert bool(g._direkt_musik(satz, offen)) == ohne_modell


def test_geplantes_radio(tmp_path):
    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-4B")
    geplant = []
    w._planen = lambda name, sekunden, nachricht, aktionen: geplant.extend(aktionen)
    g = GehirnLokal(w.cfg, w)
    # So kam es von Nemotron E4B: ohne Sender, dafür mit einer Angabe, die das Werkzeug nicht kennt
    plan = {"name": "SWR3 an", "sekunden": 600,
            "aktionen": [{"werkzeug": "musik_abspielen", "eingabe": {"werkzeug": "musik_abspielen"}}]}
    plan, fehler = g._aufruf_pruefen("aktion_planen", plan, "Mach in 10 Minuten SWR drei an", [])
    assert fehler is None and w.ausfuehren("aktion_planen", plan).startswith("Geplant")
    assert geplant == [{"werkzeug": "musik_abspielen", "eingabe": {"art": "radio", "suche": "SWR3"}}]


@pytest.mark.parametrize("satz, gestartet", [
    ("Mach das Radio im Bad an", False), ("Radio in der Küche an", False), ("Mach das Radio im Wohnzimmer an", True),
    ("Mach das Radio an", True),
])
def test_radio_in_einem_anderen_raum(tmp_path, satz, gestartet):
    from assistent.gehirn import GehirnLokal

    w, _ = _werkzeug(tmp_path, ["SWR3"])
    w.cfg["lokal"].update(url="http://x.invalid/v1", modell="Test-9B")
    g = GehirnLokal(w.cfg, w)
    for ha in (True, False):
        w.ha_aktiv = ha
        assert (g._aufruf_pruefen("musik_abspielen", {"art": "radio"}, satz, [])[1] is None) == gestartet
