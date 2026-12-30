"""Windows-App (windows/pc_app): Named Pipe, mpv-Aufruf, Brücke zur Oberfläche, Verbindung zum Pi. Ohne Fenster und ohne Ton."""
from __future__ import annotations

import array
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import winreg
from pathlib import Path

import pytest

_winapi = pytest.importorskip("_winapi", reason="nur unter Windows")
WURZEL = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WURZEL / "windows"), str(Path(__file__).parent)]

from pc_app import abspieler, app, fenster, kuerzel, mikrofon, popup, wecker, win  # noqa: E402
from pc_app.chat import Chat, Ereignisse  # noqa: E402
from pc_app.pi import Pi, PiFehler, adresse_pruefen  # noqa: E402
from test_musik import bib, musik  # noqa: E402,F401

from assistent.musik import Mpv, MpvFehler  # noqa: E402

SEITE = WURZEL / "windows/pc_app/seite.html"
SENDER = [{"id": "aaaaaaaa", "name": "SWR3", "url": "https://swr.example/3.mp3"}]


# ---------------------------------------------------------------- Named Pipe und Prozesse

@pytest.fixture
def gegenstelle():
    """Eine echte Named Pipe; die Funktion bekommt den Griff, sobald sich jemand verbunden hat."""
    griffe = []

    def bauen(verhalten, name=""):
        name = name or rf"\\.\pipe\local-smarthome-test-{os.getpid()}-{time.monotonic_ns()}"
        griff = _winapi.CreateNamedPipe(name, _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 65536, 65536, 0, _winapi.NULL)
        griffe.append(griff)

        def lauf():
            try:
                _winapi.ConnectNamedPipe(griff)
            except OSError:
                pass                             # war schneller verbunden
            verhalten(griff)
        threading.Thread(target=lauf, daemon=True).start()
        return name
    yield bauen
    for g in griffe:
        try:
            _winapi.CloseHandle(g)
        except OSError:
            pass


def test_mpv_protokoll_ueber_named_pipe(gegenstelle, tmp_path):
    """Dasselbe Protokoll wie auf dem Pi, auch wenn Ereignisse dazwischenkommen und die Antwort in Stücken kommt."""
    def mpv(griff):
        anfrage = json.loads(_winapi.ReadFile(griff, 65536)[0])
        antwort = b'{"event":"idle"}\n' + json.dumps({"request_id": anfrage["request_id"], "error": "success", "data": "Bä"}).encode()
        _winapi.WriteFile(griff, antwort[:30])
        time.sleep(0.02)
        _winapi.WriteFile(griff, antwort[30:] + b"\n")

    name = rf"\\.\pipe\local-smarthome-test-mpv-{os.getpid()}"
    m = Mpv(name, oeffnen=lambda *a, **k: gegenstelle(mpv, name) and _Prozess(), verbinden=win.Leitung)
    m.starten(40)
    assert m.befehl("get_property", "x") == "Bä"
    m._sock_schliessen()


def test_haengendes_mpv_blockiert_nicht_ewig(gegenstelle):
    leitung = win.Leitung(gegenstelle(lambda griff: time.sleep(2)), 0.1)
    with pytest.raises(TimeoutError):
        leitung.recv(100)
    leitung.close()
    with pytest.raises(OSError):
        leitung.sendall(b"x")


def test_mpv_beendet_sich_mitten_im_gespraech(gegenstelle):
    leitung = win.Leitung(gegenstelle(_winapi.CloseHandle), 2)
    assert leitung.recv(100) == b""
    leitung.close()


def test_mpv_endet_mit_der_app():
    """Stürzt die App ab, darf die Musik nicht unbedienbar weiterlaufen."""
    code = ("import sys, os; sys.path.insert(0, sys.argv[1]); from pc_app import win; "
            "p = win.starten([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid, flush=True); os._exit(3)")
    pid = int(subprocess.run([sys.executable, "-c", code, str(WURZEL / "windows")], capture_output=True, text=True, timeout=30).stdout)
    try:
        griff = _winapi.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    except OSError:
        return                                                   # schon weg
    try:
        assert _winapi.WaitForSingleObject(griff, 5000) == _winapi.WAIT_OBJECT_0
    finally:
        _winapi.CloseHandle(griff)


def test_schluessel_liegt_nicht_im_klartext():
    geheim = win.verschluesseln("tökén-123")
    assert "tökén-123".encode().hex() not in geheim and win.entschluesseln(geheim) == "tökén-123"
    with pytest.raises((OSError, ValueError)):
        win.entschluesseln("00ff")


# ---------------------------------------------------------------- mpv für Windows

class _Prozess:
    pid = 1

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


class _StummeLeitung:
    def __init__(self, pfad, timeout):
        self.pfad = pfad

    def close(self):
        pass


@pytest.fixture
def mpv_bauen(tmp_path, monkeypatch):
    exe = tmp_path / "mpv.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(abspieler, "ausgaben", lambda exe: [{"id": "wasapi/{da}", "name": "Headset"}])
    aufrufe = []

    def bauen(ausgabe=""):
        m = abspieler.MpvWindows(exe, ausgabe, oeffnen=lambda b, **k: aufrufe.append(b) or _Prozess(), verbinden=_StummeLeitung)
        m.starten(50)
        return aufrufe[-1]
    return bauen


def test_mpv_aufruf(mpv_bauen, tmp_path):
    befehl = mpv_bauen()
    assert befehl[0] == str(tmp_path / "mpv.exe") and "--ao=wasapi" in befehl and "--audio-device=auto" in befehl
    assert any(b.startswith("--input-ipc-server=\\\\.\\pipe\\") for b in befehl)
    assert "--audio-device=wasapi/{da}" in mpv_bauen("wasapi/{da}")


def test_abgezogenes_geraet_nimmt_den_standard(mpv_bauen):
    assert "--audio-device=auto" in mpv_bauen("wasapi/{weg}")


def test_auf_dem_pi_bleibt_der_aufruf_gleich(tmp_path):
    aufrufe = []
    Mpv(tmp_path / "s", oeffnen=lambda b, **k: aufrufe.append(b) or _Prozess(), verbinden=_StummeLeitung).starten(50)
    assert aufrufe[0][0] == "mpv" and "--ao=pipewire,pulse,alsa" in aufrufe[0]


def test_ohne_mpv_steht_da_was_zu_tun_ist(tmp_path):
    with pytest.raises(MpvFehler, match="einrichten.ps1"):
        abspieler.MpvWindows(tmp_path / "fehlt.exe").starten(50)


def test_ausgaben_lesen():
    text = ("List of detected audio devices:\r\n  'auto' (Autoselect device)\r\n"
            "  'wasapi/{18-ab}' (LG ULTRAWIDE (NVIDIA High Definition Audio))\r\n  'openal' (Default (openal))\r\n")
    assert abspieler.ausgaben_lesen(text) == [{"id": "wasapi/{18-ab}", "name": "LG ULTRAWIDE (NVIDIA High Definition Audio)"}]


# ---------------------------------------------------------------- Pi

class _Antwort(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def test_koppeln_und_senderliste():
    anfragen = []

    def oeffnen(req, timeout):
        anfragen.append(req)
        return _Antwort(json.dumps({"token": "geheim"} if req.data else {"sender": SENDER}).encode())

    pi = Pi("http://pi", "alt", oeffnen)
    assert pi.koppeln("123456", "PC") == "geheim" and pi.sender() == SENDER
    assert anfragen[0].get_header("Authorization") is None and anfragen[0].get_header("X-assistent") == "1"
    assert anfragen[1].get_header("Authorization") == "Bearer geheim"


def test_fehler_vom_pi_verstaendlich():
    def falsch(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "", {}, io.BytesIO('{"fehler": "Code falsch"}'.encode()))

    def weg(req, timeout):
        raise urllib.error.URLError("timed out")

    with pytest.raises(PiFehler, match="Code falsch") as e:
        Pi("http://pi", "", falsch).koppeln("1", "PC")
    assert e.value.code == 401
    with pytest.raises(PiFehler, match="antwortet nicht"):
        Pi("http://pi", "x", weg).sender()


def test_schluessel_folgt_keiner_umleitung():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    pfade = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            pfade.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/woanders")
            self.end_headers()

        def log_message(self, *a):
            pass

    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with pytest.raises(PiFehler):
            Pi(f"http://127.0.0.1:{s.server_port}", "geheim").sender()
        assert pfade == ["/api/app/radio"]
    finally:
        s.shutdown()
        s.server_close()


@pytest.mark.parametrize("ein, aus", [("claude.heim.local", "http://claude.heim.local"), (" http://192.168.1.20:8080/ ", "http://192.168.1.20:8080"),
                                      ("https://[fd00::1]", "https://[fd00::1]")])
def test_adresse(ein, aus):
    assert adresse_pruefen(ein) == aus


@pytest.mark.parametrize("ein", ["", "file:///c:/x", "http://a b", "http://nutzer@pi", "http://pi/pfad"])
def test_adresse_abgelehnt(ein):
    with pytest.raises(ValueError):
        adresse_pruefen(ein)


# ---------------------------------------------------------------- Brücke zur Oberfläche

class PiAttrappe:
    antwort = SENDER
    fehler: PiFehler | None = None

    def __init__(self, adresse, schluessel=""):
        self.adresse, self.schluessel = adresse, schluessel

    def koppeln(self, code, name):
        if code != "123456":
            raise PiFehler("Code falsch", 401)
        return "geheim"

    def sender(self):
        assert self.schluessel == "geheim"
        if self.fehler:
            raise self.fehler
        return self.antwort


class KuerzelAttrappe:
    belegt = ("Strg + Alt + Leertaste",)

    def __init__(self):
        self.gilt = ""

    def setzen(self, text):
        self.gilt = "" if text in self.belegt else text
        return text not in self.belegt


class AutostartAttrappe:
    an = False

    def autostart(self):
        return self.an

    def autostart_setzen(self, an):
        self.an = an


@pytest.fixture
def bruecke(musik, tmp_path):  # noqa: F811
    class Klasse(PiAttrappe):
        pass

    musik.mpv.ausgabe_setzen = lambda name: setattr(musik.mpv, "geraet", name)
    (tmp_path / "pc").mkdir()
    b = app.Bruecke(tmp_path / "pc", musik=musik, pi=Klasse, ausgaben=lambda: [{"id": "wasapi/{da}", "name": "Headset"}],
                    kuerzel=KuerzelAttrappe(), autostart=AutostartAttrappe())
    b._wecker._klingeln = lambda an: None
    b._musik.senderliste.datei.parent.mkdir(parents=True, exist_ok=True)
    return b


def test_suchen_spielen_steuern(bruecke):
    treffer = bruecke.suche("queen")
    assert treffer["kuenstler"][0]["name"] == "Queen"
    e = bruecke.befehl({"album": "Planet Punk", "kuenstler": "Die Ärzte"})
    assert e["zustand"] == "spielt" and e["anzahl"] == 2 and e["text"] == ""
    assert bruecke.befehl({"aktion": "pause"})["zustand"] == "pause"
    assert "letzte Titel" in [bruecke.befehl({"aktion": "naechstes"}) for _ in range(2)][-1]["text"]
    assert "fehler" in bruecke.befehl({"aktion": "lautstaerke", "wert": "laut"}) and "fehler" in bruecke.befehl({"radio": "weg"})
    assert bruecke.stand()["lautstaerke"] == 40


def test_koppeln_und_sender_auch_ohne_pi(bruecke):
    assert bruecke.sender() == {"sender": [], "gekoppelt": False, "meldung": ""}
    assert bruecke.koppeln("pi", "000000") == {"fehler": "Code falsch"} and "Adresse" in bruecke.koppeln("a b", "123456")["fehler"]
    assert bruecke.koppeln("pi", "123 456")["gekoppelt"]
    assert bruecke.sender()["sender"] == SENDER
    bruecke._pi_klasse.fehler = PiFehler("Der Pi antwortet nicht.")
    assert bruecke.sender() == {"sender": SENDER, "gekoppelt": True, "meldung": "Der Pi antwortet nicht."}
    bruecke._pi_klasse.fehler = PiFehler("nicht gekoppelt", 401)
    assert "nicht mehr gekoppelt" in bruecke.sender()["meldung"]


def test_sender_nur_http(bruecke):
    """mpv öffnete sonst auch lokale Dateien."""
    bruecke.koppeln("pi", "123456")
    bruecke._pi_klasse.antwort = [{"id": "aaaaaaaa", "name": "Böse", "url": "file:///c:/x.mp3"}]
    e = bruecke.sender()
    assert e["sender"] == [] and "nicht lesbar" in e["meldung"]


def test_schluessel_verlaesst_die_app_nicht(bruecke):
    antwort = bruecke.koppeln("pi", "123456")
    gespeichert = (bruecke._daten / "einstellungen.json").read_text(encoding="utf-8")
    assert "geheim" not in json.dumps(antwort) + json.dumps(bruecke.einstellungen()) + gespeichert
    assert all(callable(getattr(bruecke, n)) for n in dir(bruecke) if not n.startswith("_"))     # sonst reicht pywebview es weiter


def test_ausgabe_waehlen_und_merken(bruecke):
    assert bruecke.ausgabe_waehlen("wasapi/{da}") == {"ok": True} and bruecke._musik.mpv.geraet == "wasapi/{da}"
    assert app.Einstellungen(bruecke._daten / "einstellungen.json")["ausgabe"] == "wasapi/{da}"
    assert "nicht angeschlossen" in bruecke.ausgabe_waehlen("wasapi/{weg}")["fehler"]
    bruecke._ausgaben = lambda: []
    assert bruecke.einstellungen()["ausgaben"] == [{"id": "wasapi/{da}", "name": "Gewähltes Gerät (nicht angeschlossen)"}]


def test_kaputte_einstellungen_schaden_nicht(tmp_path):
    (tmp_path / "e.json").write_text("{kaputt", encoding="utf-8")
    assert app.Einstellungen(tmp_path / "e.json")["musikordner"].endswith("Musik")


def test_musikordner_ist_nur_anzeige(bruecke):
    """Bens Wunsch: anzeigen, nicht ändern."""
    seite = (WURZEL / "windows/pc_app/seite.html").read_text(encoding="utf-8")
    assert '<div class="klein" id="ordner"></div>' in seite and bruecke.einstellungen()["musikordner"].endswith("Musik")


def test_oberflaeche_ruft_nur_was_es_gibt():
    seite = SEITE.read_text(encoding="utf-8")
    rufe = set(re.findall(r'\bruf\("(\w+)"', seite))
    assert rufe and all(callable(getattr(app.Bruecke, r, None)) for r in rufe)
    assert "innerHTML" not in seite                 # Titel, Sendernamen und Antworten kommen von außen
    ids = set(re.findall(r'\bid="(\w+)"', seite)) | {"neu"}
    assert not set(re.findall(r'\$\("(\w+)"\)', seite)) - ids


def test_kein_wohnzimmer_in_der_app():
    """Bens Wunsch (30.12.2026): Die App handelt nur von diesem PC."""
    seite = SEITE.read_text(encoding="utf-8")
    assert "ohnzimmer" not in seite


def test_einstellungen_ohne_untertexte():
    """Bens Wunsch (30.12.2026). Klein steht dort nur noch der Musikordner selbst."""
    teil = SEITE.read_text(encoding="utf-8").split('<section class="bereich" id="einstellungen"')[1].split("</section>")[0]
    assert re.findall(r'class="klein"[^>]*>', teil) == ['class="klein" id="ordner">']


def test_einstellungen_schalter_und_koppeln_erst_nach_klick():
    """Bens Wunsch (30.12.2026): Schiebeschalter, Adresse und Code erst nach „Koppeln“, alles in einem Fenster."""
    seite = SEITE.read_text(encoding="utf-8")
    assert '<input type="checkbox" class="schalter" role="switch" id="autostart">' in seite
    felder = seite.split('<form id="koppeln" hidden>')[1].split("</form>")[0]
    assert 'id="piadresse"' in felder and 'id="picode"' in felder and seite.index('id="koppelnauf"') < seite.index('<form id="koppeln"')


@pytest.mark.parametrize("vorn, besitzer, taste, maus, unter, erwartet", [
    (7, 7, 0, (5, 5), 7, True),                    # Klick in ein anderes Programm
    (1, 1, 0, (5, 5), 7, False),                   # wieder das eigene Fenster
    (8, 1, 0, (5, 5), 7, False),                   # „Datei auswählen“ gehört dem Fenster
    (0, 0, 0, (5, 5), 7, None),                    # Windows wechselt gerade
    (7, 7, 0x8000, (5, 5), 7, None),               # Maustaste noch gedrückt: vielleicht wird eine Datei gezogen
    (7, 7, 0, (150, 150), 1, False),               # über dem Fenster losgelassen
    (7, 7, 0, (150, 150), 7, True),                # an derselben Stelle liegt aber das andere Programm darüber
])
def test_klick_ausserhalb(monkeypatch, vorn, besitzer, taste, maus, unter, erwartet):
    """Bens Wunsch (30.12.2026): Ein Klick außerhalb blendet das Fenster (Griff 1, von 100 bis 200) aus."""
    class User32:
        GetForegroundWindow = staticmethod(lambda: vorn)
        GetAsyncKeyState = staticmethod(lambda t: taste)
        WindowFromPoint = staticmethod(lambda p: 55)

        def GetAncestor(self, griff, was):
            return unter if griff.value == 55 else besitzer

        def GetCursorPos(self, p):
            p._obj.x, p._obj.y = maus

        def GetWindowRect(self, griff, r):
            r._obj.left, r._obj.top, r._obj.right, r._obj.bottom = 100, 100, 200, 200
    monkeypatch.setattr(fenster, "_user32", User32())
    assert fenster.klick_ausserhalb(1) is erwartet


def test_nach_dem_hineinziehen_zaehlt_der_naechste_klick(monkeypatch):
    """Windows gibt dem Fenster nach dem Ablegen den Vordergrund nicht: Der nächste Klick außerhalb blieb unbemerkt (30.12.2026)."""
    lage = {"vorn": 7, "taste": 0, "draussen": False}

    class User32:
        GetForegroundWindow = staticmethod(lambda: lage["vorn"])
        GetAsyncKeyState = staticmethod(lambda t: lage["taste"])
        GetAncestor = staticmethod(lambda griff, was: griff.value)
    monkeypatch.setattr(fenster, "_user32", User32())
    monkeypatch.setattr(fenster, "klick_ausserhalb", lambda griff: lage["draussen"])
    f, getan = object.__new__(fenster.Fenster), []
    f._abgelegt, f._griff, f._verstecken = 0, lambda: 1, lambda: getan.append("zu")
    f._uhr = type("Uhr", (), {"Stop": lambda self: getan.append("halt")})()
    f._f = type("F", (), {"native": type("N", (), {"Visible": True})})
    f._pruefen()
    lage["draussen"] = True                        # die Maus ist wieder draußen, aber noch kein Klick
    f._pruefen()
    assert getan == [] and f._abgelegt == 7
    lage["taste"] = 1                              # kurz gedrückt seit der letzten Frage
    f._pruefen()
    assert getan == ["halt", "zu"]


def test_kein_eintrag_in_der_taskleiste(monkeypatch):
    """Windows Forms setzt WS_EX_APPWINDOW: Damit stand das Fenster trotz WS_EX_TOOLWINDOW in der Taskleiste."""
    stil = [0x40000 | 0x10000]

    class User32:
        def GetWindowLongW(self, griff, was):
            return stil[0]

        def SetWindowLongW(self, griff, was, neu):
            stil[0] = neu
    monkeypatch.setattr(fenster, "_user32", User32())
    fenster.ohne_taskleiste(1)
    assert stil == [0x10000 | 0x80]


def test_chat_logik_gleich_wie_im_webinterface():
    """Links und Grenzen der Anhänge: dort ausführlich getestet (test_web.py), hier nur abgeschrieben."""
    hier = SEITE.read_text(encoding="utf-8").split("// CHAT-LOGIK-ANFANG")[1].split("// CHAT-LOGIK-ENDE")[0].split("\n", 1)[1]
    dort = (WURZEL / "assistent/web/seite.html").read_text(encoding="utf-8")
    anfang, ende = hier.split("const CHAT_MAX_ANHAENGE")
    assert anfang in dort and "const CHAT_MAX_ANHAENGE" + ende in dort


def test_kacheln_gleiche_symbole_wie_im_webinterface():
    zeilen = [re.search(rf"const {n} = {{\n(.*?)\n}};", d.read_text(encoding="utf-8"), re.S)[1]
              for n, d in (("KACHELN", SEITE), ("SZ_PFADE", WURZEL / "assistent/web/seite.html"))]
    assert zeilen[0] == zeilen[1]


def test_icon_wie_android():
    """Bens Wunsch: dasselbe Icon. Ändert sich das der Android-App: python windows/icon_bauen.py"""
    from icon_bauen import GROESSEN, svg
    assert (WURZEL / "windows/pc_app/icon.svg").read_text(encoding="utf-8") == svg()
    ico, neu = app.ICON.read_bytes(), app.ICON_NEU.read_bytes()
    assert all(i[:4] == b"\0\0\1\0" and i[4] == len(GROESSEN) for i in (ico, neu)) and ico != neu
    assert "app_neu.ico;pc_app" in (WURZEL / "windows/bauen.ps1").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Hinweise bei geschlossenem Fenster

class PopupAttrappe:
    def __init__(self):
        self.text, self.darunter, self.hoehe = None, 0, 50

    offen = property(lambda self: self.text is not None)

    def zeigen(self, text, darunter=0):
        self.text, self.darunter = text, darunter

    def setzen(self, darunter=0):
        self.darunter = darunter

    def weg(self):
        self.text = None


@pytest.fixture
def zu():
    """Fenster ohne Windows Forms, gerade geschlossen."""
    f = object.__new__(fenster.Fenster)
    f._f = type("F", (), {})()
    f._f.native = type("N", (), {"Visible": False})()
    f._symbol, f._ruhig, f._neu = type("S", (), {"Icon": "ruhig", "Text": ""})(), "ruhig", "neu"
    f._hinweis, f._alarm, f.timer, f._im_fenster = PopupAttrappe(), PopupAttrappe(), "", lambda was: was()
    f._timertext = lambda: f.timer
    return f


def test_antwort_bei_geschlossenem_fenster(zu):
    """Bens Wunsch (30.12.2026): roter Punkt am Symbol und Popup unten rechts, aber nur, wenn das Fenster zu ist."""
    zu.antwort("Morgen wird es sonnig.")
    assert zu._symbol.Icon == "neu" and zu._hinweis.text == "Morgen wird es sonnig."
    zu._punkt(False)
    zu._hinweis.weg()
    zu._f.native.Visible = True
    zu.antwort("Noch eine.")
    assert zu._symbol.Icon == "ruhig" and not zu._hinweis.offen


def test_timer_popup_verdeckt_die_antwort_nicht(zu):
    zu.timer = "Der Tee ist fertig."
    zu.timer_zeigen()
    zu.antwort("Hallo")
    assert zu._alarm.text == "Der Tee ist fertig." and zu._hinweis.darunter == 50
    zu.timer = ""                                  # gestoppt: Die Antwort rutscht nach unten
    zu.timer_zeigen()
    assert not zu._alarm.offen and zu._hinweis.offen and zu._hinweis.darunter == 0
    zu.timer, zu._f.native.Visible = "Der Tee ist fertig.", True
    zu.timer_zeigen()
    assert not zu._alarm.offen


@pytest.mark.parametrize("skala, darunter, erwartet", [(1.0, 0, (2228, 1330, 320, 50)), (1.0, 60, (2228, 1262, 320, 50)),
                                                       (1.5, 0, (2062, 1324, 480, 50))])
def test_platz_des_popups(skala, darunter, erwartet):
    assert popup.platz((0, 0, 2560, 1392), skala, 50, darunter) == erwartet


def test_text_des_popups():
    assert popup.kurz("Du brauchst:\n- Milch\n- Eier\n\nMehr nicht - glaube ich.") == "Du brauchst: Milch, Eier Mehr nicht - glaube ich."
    lang = popup.kurz("Wort " * 200)
    assert len(lang) <= popup.MAX_ZEICHEN + 2 and lang.endswith("Wort …")


def test_bruecke_meldet_antworten_und_timer_ans_fenster(bruecke):
    gerufen = []

    class FensterAttrappe:
        def antwort(self, text):
            gerufen.append(text)
            raise RuntimeError("Popup kaputt")     # darf niemanden stören

        def timer_zeigen(self):
            gerufen.append(bruecke._timer_text())
    bruecke._fenster = FensterAttrappe()
    bruecke._chat_melden("chat", nummer=1, ereignis="text", daten={"text": "Hal"})
    bruecke._chat_melden("musik")
    bruecke._chat_melden("chat", nummer=1, ereignis="fertig", daten={"antwort": "Hallo"})
    bruecke._chat_melden("chat", nummer=2, ereignis="fehler", daten={"fehler": "Der Pi antwortet nicht."})
    bruecke._chat_melden("chat", nummer=3, ereignis="fertig", daten={"antwort": ""})
    assert gerufen == ["Hallo", "Der Pi antwortet nicht.", "Die Antwort ist da."]
    gerufen.clear()
    bruecke._wecker.verarbeiten({"stellen": {"id": "a", "name": "Tee", "dauer_s": -1, "nachricht": "Der Tee ist fertig.", "klingeln_s": 5}})
    bruecke._wecker.pruefen()
    bruecke._timer_stoppen()                       # Klick auf das Popup
    assert gerufen == ["Der Tee ist fertig.", ""] and bruecke.timer() == {"laufend": [], "abgelaufen": []}
    bruecke._chat_melden("timer")                  # „stop“ im Chat: Das Popup geht auch weg
    assert gerufen == ["Der Tee ist fertig.", "", ""]


def test_beim_oeffnen_steht_der_chat_ganz_unten():
    seite = SEITE.read_text(encoding="utf-8")
    offen = next(z for z in seite.splitlines() if 'e.art === "offen"' in z)
    assert "unten(); requestAnimationFrame(unten)" in offen and "pfeile(); unten();" in seite


def test_windows_app_gehoert_nicht_ins_pi_paket():
    """mpv.exe allein ist größer als die 50 MB, die das Webinterface annimmt."""
    text = (WURZEL / "CLAUDE.md").read_text(encoding="utf-8")
    assert "'local-smarthome/windows/*'" in text and "--exclude=local-smarthome/windows " in text
    assert "'local-smarthome/windows/*'" in (WURZEL / "docs/ENTWICKLUNG.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Tastenkürzel

def test_kuerzel_lesen_und_schreiben():
    assert kuerzel.text_aus(["Umschalt", "Strg"], 0x20) == "Strg + Umschalt + Leertaste"
    assert kuerzel.lesen("Strg + Leertaste") == (2, 0x20) and kuerzel.lesen("Win+F5") == (8, 0x74)
    for zusatz, taste in (([], 65), (["Umschalt"], 65), (["Strg"], 0xE9)):      # sonst fehlte die Taste beim Schreiben
        with pytest.raises(ValueError):
            kuerzel.text_aus(zusatz, taste)
    for text in ("", "Strg", "Strg + Quatsch", "A", "Hyper + A"):
        with pytest.raises(ValueError):
            kuerzel.lesen(text)


def test_kuerzel_bei_windows_anmelden():
    """Zwei wie zwei Programme: Wer zuerst kommt, hat es; nach dem Abmelden ist es wieder frei."""
    a, b = kuerzel.Tastenkuerzel(lambda: None), kuerzel.Tastenkuerzel(lambda: None)
    selten = "Strg + Alt + Umschalt + F22"
    assert a.setzen(selten) and not b.setzen(selten)
    assert a.setzen("") and b.setzen(selten) and b.setzen("")


def test_kuerzel_druecken_ruft_die_app():
    gedrueckt = threading.Event()
    k = kuerzel.Tastenkuerzel(gedrueckt.set)
    k._user32.PostThreadMessageW(k._nummer, 0x0312, 1, 0)
    assert gedrueckt.wait(3)


def test_kuerzel_aendern(bruecke):
    k = bruecke._kuerzel
    bruecke._kuerzel_anmelden(bruecke._e["kuerzel"])
    assert k.gilt == "Strg + Leertaste"                         # Bens Standard
    bruecke.kuerzel_aufnehmen(True)
    assert k.gilt == ""                                         # sonst käme Strg + Leertaste nicht bei der Oberfläche an
    e = bruecke.kuerzel_setzen(["Strg", "Alt"], 0x20)
    assert "anderes Programm" in e["fehler"] and e["kuerzel"] == k.gilt == "Strg + Leertaste" and e["kuerzel_frei"]
    assert "Strg, Alt oder Win" in bruecke.kuerzel_setzen([], 65)["fehler"] and k.gilt == "Strg + Leertaste"
    assert "AltGr" in bruecke.kuerzel_setzen(["Strg", "Alt"], ord("Q"))["hinweis"] and k.gilt == "Strg + Alt + Q"
    assert app.Einstellungen(bruecke._daten / "einstellungen.json")["kuerzel"] == "Strg + Alt + Q"


# ---------------------------------------------------------------- Fenster, Autostart, nur einmal

@pytest.mark.parametrize("skala, erwartet", [(1.0, (2108, 580, 440, 800)), (1.5, (1882, 174, 660, 1200))])
def test_fenster_unten_rechts(skala, erwartet):
    assert fenster.platz((0, 0, 2560, 1392), skala) == erwartet


def test_fenster_auf_kleinem_und_linkem_bildschirm():
    x, y, b, h = fenster.platz((-1280, 100, 1280, 600), 1.0)
    assert (x + b, y + h) == (-12, 688) and h == 576


def test_autostart():
    schluessel = rf"Software\LocalSmarthomeTest{os.getpid()}"
    try:
        assert not win.autostart(schluessel)
        win.autostart_setzen(True, schluessel)
        assert win.autostart(schluessel) and win.startbefehl().endswith("--still")
        win.autostart_setzen(False, schluessel)
        win.autostart_setzen(False, schluessel)
        assert not win.autostart(schluessel)
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, schluessel)


def test_zweiter_start_zeigt_das_fenster_des_ersten():
    name, gerufen = f"LocalSmarthome-Test-{os.getpid()}", threading.Event()
    erster, zweiter = win.Einmal(name), win.Einmal(name)
    assert erster.erste and not zweiter.erste
    erster.warten(gerufen.set)
    zweiter.rufen()
    assert gerufen.wait(3)
    zweiter.schliessen()


# ---------------------------------------------------------------- Mikrofon

def _ton(laut: int) -> bytes:
    return array.array("h", [laut, -laut] * 640).tobytes()


def test_aufnahme_endet_nach_der_pause():
    gelesen = []

    def quelle(stopp):
        for laut in [30] * 5 + [6000] * 10 + [30] * 200:
            gelesen.append(laut)
            yield _ton(laut)

    wav = mikrofon.aufnehmen(threading.Event(), quelle)
    assert wav[:4] == b"RIFF" and len(gelesen) == 30           # 1,2 s Stille reichen
    from assistent.steuerung import wav_lesen
    assert len(wav_lesen(wav)) == 30 * 1280                    # der Pi nimmt genau dieses Format


def test_stille_wird_nicht_verschickt():
    assert mikrofon.aufnehmen(threading.Event(), lambda s: (_ton(30) for _ in range(500))) is None
    assert mikrofon.aufnehmen(threading.Event(), lambda s: iter(())) is None


def test_von_hand_beendet_zaehlt_das_gesagte():
    assert mikrofon.aufnehmen(threading.Event(), lambda s: iter([_ton(30)] * 4 + [_ton(6000)] * 5))


# ---------------------------------------------------------------- Timer am PC

@pytest.fixture
def uhr_wecker(tmp_path):
    uhr, klingelt, gemeldet = [1000.0], [], []
    return uhr, klingelt, gemeldet, lambda: wecker.Wecker(tmp_path / "timer.json", gemeldet.append, klingelt.append, lambda: uhr[0])


def _stellen(w, kennung="a", dauer=60, **mehr):
    w.verarbeiten({"stellen": {"id": kennung, "name": "Tee", "dauer_s": dauer, "nachricht": "", "klingeln_s": 30, **mehr}})


def test_timer_klingelt_bis_aus(uhr_wecker):
    uhr, klingelt, gemeldet, neu = uhr_wecker
    w = neu()
    _stellen(w)
    _stellen(w, "b", 600)
    uhr[0] += 59
    w.pruefen()
    assert not klingelt and w.an_pi()[0] == {"id": "a", "name": "Tee", "dauer_s": 60.0, "rest_s": 1.0}
    uhr[0] += 2
    w.pruefen()
    assert klingelt == [True] and gemeldet == ["Tee ist abgelaufen."] == w.stand()["abgelaufen"]
    assert [t["id"] for t in w.stand()["laufend"]] == ["b"]
    w.aus()
    assert klingelt == [True, False] and not w.stand()["abgelaufen"]
    w.verarbeiten({"loeschen": ["b"]})
    assert not w.an_pi()


def test_der_pi_macht_das_klingeln_aus(uhr_wecker):
    uhr, klingelt, _, neu = uhr_wecker
    w = neu()
    _stellen(w)
    _stellen(w, "b")
    _stellen(w, "c", 600)
    assert not any(t.get("klingelt") for t in w.fuer_frage())
    uhr[0] += 61
    w.pruefen()
    assert [(t["id"], t.get("klingelt", False)) for t in w.fuer_frage()] == [("c", False), ("a", True), ("b", True)]
    w.verarbeiten({"loeschen": ["a"]})
    assert klingelt == [True] and len(w.stand()["abgelaufen"]) == 1
    w.verarbeiten({"loeschen": ["b"]})
    assert klingelt == [True, False] and not w.stand()["abgelaufen"] and [t["id"] for t in w.fuer_frage()] == ["c"]


def test_klingeln_hoert_von_selbst_auf(uhr_wecker):
    uhr, klingelt, _, neu = uhr_wecker
    w = neu()
    _stellen(w, nachricht="Der Tee ist fertig.")
    for _ in range(3):
        uhr[0] += 61
        w.pruefen()
    assert klingelt == [True, False] and w.stand()["abgelaufen"] == ["Der Tee ist fertig."]
    assert not w.fuer_frage()            # still: „stop“ meint wieder die Musik


def test_timer_ueberlebt_neustart(uhr_wecker):
    uhr, klingelt, _, neu = uhr_wecker
    w = neu()
    _stellen(w)
    _stellen(w, "b", 600)
    uhr[0] += 100
    w = neu()
    w.pruefen()
    assert [t["rest_s"] for t in w.an_pi()] == [500.0] and w.stand()["abgelaufen"] == ["Tee ist abgelaufen."] and not klingelt


# ---------------------------------------------------------------- Unterhaltung

class AntwortAttrappe(list):
    getrennt = False

    def trennen(self):
        self.getrennt = True


class ChatPi:
    def __init__(self, *ereignisse):
        self.ereignisse, self.gefragt, self.ergebnisse = AntwortAttrappe(ereignisse), [], []

    def fragen(self, daten):
        self.gefragt.append(daten)
        return self.ereignisse

    def musik_ergebnis(self, kennung, text):
        self.ergebnisse.append((kennung, text))

    def hoeren(self, wav):
        return "Mach das Licht an" if wav == b"wav" else ""


def _bis(ereignisse, art, wann=lambda e: True):
    alle, ende = [], time.monotonic() + 5
    while time.monotonic() < ende:
        alle += ereignisse.holen(0.2)
        if any(e["art"] == art and wann(e) for e in alle):
            return alle
    raise AssertionError(f"{art} kam nicht: {alle}")


def _fertig(e):
    return e["ereignis"] in ("fertig", "fehler")


@pytest.fixture
def chat_bauen(musik, tmp_path):  # noqa: F811
    def bauen(pi, aufnehmen=None):
        er = Ereignisse()
        return Chat(lambda: pi, musik, wecker.Wecker(tmp_path / "t.json", lambda t: None, lambda an: None), er.melden, aufnehmen), er
    return bauen


def test_antwort_kommt_in_stuecken(chat_bauen):
    pi = ChatPi(("text", {"text": "Hal"}), ("unbekannt", {}), ("text", {"text": "lo"}), ("fertig", {"antwort": "Hallo"}))
    chat, er = chat_bauen(pi)
    n = chat.fragen("Hi", [{"name": "a"}], True)["nummer"]
    assert [(e["ereignis"], e["nummer"]) for e in _bis(er, "chat", _fertig)] == [("text", n), ("text", n), ("fertig", n)]
    assert pi.gefragt == [{"text": "Hi", "laut": False, "kachel": True, "handy_timer": [], "pc_musik": {"stand": ""}, "anhaenge": [{"name": "a"}]}]


def test_musik_aus_dem_chat_spielt_am_pc(chat_bauen):
    """„Spiel Planet Punk“: Die KI bekommt gesagt, was wirklich passiert ist."""
    pi = ChatPi(("musik", {"id": "1", "werkzeug": "musik_abspielen", "eingabe": {"suche": "Planet Punk", "art": "album"}}),
                ("musik", {"id": "2", "werkzeug": "musik_steuern", "eingabe": {"aktion": "lautstaerke", "wert": 25}}),
                ("musik", {"id": "3", "werkzeug": "musik_abspielen", "eingabe": {"suche": "Gibt es nicht"}}),
                ("musik", {"id": "4", "werkzeug": "beenden", "eingabe": {}}), ("fertig", {"antwort": "ok"}))
    chat, er = chat_bauen(pi)
    chat.fragen("Spiel Planet Punk", [], False)
    _bis(er, "chat", _fertig)
    assert dict(pi.ergebnisse) == {"1": "Spiele das Album Planet Punk von Die Ärzte (2 Titel).", "2": "Musik auf 25 Prozent.",
                                   "3": "Zu 'Gibt es nicht' habe ich in der Musiksammlung nichts gefunden.", "4": "Das kann der PC nicht."}
    assert chat._musik.status()["zustand"] == "spielt"
    chat.fragen("lauter", [], False)
    _bis(er, "chat", _fertig)
    assert "Musik läuft: " in pi.gefragt[1]["pc_musik"]["stand"]


def test_timer_aus_dem_chat_laeuft_am_pc(chat_bauen):
    chat, er = chat_bauen(ChatPi(("timer", {"stellen": {"id": "t", "name": "Tee", "dauer_s": 60, "nachricht": "", "klingeln_s": 5}}),
                                 ("fertig", {"antwort": "ok"})))
    chat.fragen("Timer", [], False)
    assert "timer" in [e["art"] for e in _bis(er, "chat", _fertig)] and chat._wecker.an_pi()[0]["id"] == "t"


def test_abgerissene_antwort_haengt_nicht(chat_bauen):
    chat, er = chat_bauen(ChatPi(("text", {"text": "Hal"})))
    chat.fragen("Hi", [], False)
    assert "abgerissen" in _bis(er, "chat", _fertig)[-1]["daten"]["fehler"]
    assert "nummer" in chat.fragen("nochmal", [], False)


def test_abbrechen_verwirft_den_rest(chat_bauen):
    weiter = threading.Event()

    class Langsam(AntwortAttrappe):
        def __iter__(self):
            yield "text", {"text": "a"}
            weiter.wait(5)
            yield "text", {"text": "zu spät"}

    pi = ChatPi()
    pi.ereignisse = Langsam()
    chat, er = chat_bauen(pi)
    chat.fragen("Hi", [], False)
    _bis(er, "chat")
    assert "noch eine Antwort" in chat.fragen("zweite", [], False)["fehler"]
    chat.abbrechen()
    weiter.set()
    assert pi.ereignisse.getrennt and not er.holen(0.3)


def test_sprechen(chat_bauen):
    pausiert = []
    chat, er = chat_bauen(ChatPi(), lambda stopp: b"wav")
    chat._musik.assistent_beginnt, chat._musik.assistent_fertig = lambda: pausiert.append(1), lambda: pausiert.append(0)
    chat.hoeren()
    e = _bis(er, "mikro", lambda e: e["stand"] == "fertig")
    assert [x["stand"] for x in e] == ["hoert", "erkennt", "fertig"] and e[-1]["text"] == "Mach das Licht an" and pausiert == [1, 0]
    chat._aufnehmen = lambda stopp: None
    chat.hoeren()
    assert "nichts verstanden" in _bis(er, "mikro", lambda e: e["stand"] == "fertig")[-1]["fehler"]

    def kaputt(stopp):
        raise mikrofon.MikrofonFehler("Kein Mikrofon gefunden")
    chat._aufnehmen = kaputt
    chat.hoeren()
    assert "Kein Mikrofon" in _bis(er, "mikro", lambda e: e["stand"] == "fertig")[-1]["fehler"] and pausiert == [1, 0] * 3


def test_antwort_ueber_echtes_http():
    """Umlaute, die Meldung bei 401, und nach dem Trennen merkt es der Pi (dann hört die KI auf)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    abgelegt = threading.Event()

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers["Authorization"] != "Bearer geheim":
                self.send_response(401)
                self.end_headers()
                return self.wfile.write(b'{"fehler": "nicht gekoppelt"}')
            self.send_response(200)
            self.end_headers()
            self.wfile.write('event: text\ndata: {"text": "Bä"}\n\n'.encode())
            try:
                for _ in range(200):
                    time.sleep(0.02)
                    self.wfile.write(b": weiter\n\n")
            except OSError:
                abgelegt.set()

        def log_message(self, *a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        adresse = f"http://127.0.0.1:{s.server_port}"
        antwort = Pi(adresse, "geheim").fragen({"text": "Hi"})
        lauf = iter(antwort)
        assert next(lauf) == ("text", {"text": "Bä"})
        antwort.trennen()
        assert list(lauf) == [] and abgelegt.wait(3)
        with pytest.raises(PiFehler, match="nicht mehr gekoppelt"):
            Pi(adresse, "falsch").fragen({"text": "Hi"})
    finally:
        s.shutdown()
        s.server_close()
    with pytest.raises(PiFehler, match="antwortet nicht"):
        Pi(adresse, "geheim").fragen({"text": "Hi"})


# ---------------------------------------------------------------- Brücke: Kacheln, Links

def test_kacheln_mit_zustand(bruecke):
    assert bruecke.kacheln()["gekoppelt"] is False
    bruecke.koppeln("pi", "123456")
    K, gefragt = bruecke._pi_klasse, []
    K.befehle = lambda self: [{"titel": "Büro", "entity": "light.buero"}, {"titel": "Wetter", "satz": "Wie wird es?", "symbol": "wetter"}]
    K.status = lambda self, g: gefragt.append(g) or {"assistent": {"geraete": {"light.buero": {"zustand": "on"}}}, "pc_musik": True}
    e = bruecke.kacheln()
    assert e["kacheln"][0] == {"titel": "Büro", "satz": "", "symbol": "", "entity": "light.buero"} and gefragt == [["light.buero"]]
    assert e["geraete"]["light.buero"]["zustand"] == "on" and e["pc_musik"] and not e["meldung"]
    K.status = lambda self, g: {"assistent": None}              # Pi ohne Update und Assistent aus
    assert not bruecke.kacheln()["pc_musik"] and "läuft gerade nicht" in bruecke.kacheln()["meldung"]

    def weg(self, *a):
        raise PiFehler("nicht freigegeben", 400)
    K.schalten = weg
    assert bruecke.schalten("light.buero") == {"fehler": "nicht freigegeben"}


def test_nur_webadressen_oeffnen(bruecke, monkeypatch):
    offen = []
    monkeypatch.setattr(app.webbrowser, "open", offen.append)
    for böse in ("file:///c:/windows/system32/calc.exe", "javascript:alert(1)", "calc.exe", "https://a b", ""):
        assert "fehler" in bruecke.oeffnen(böse)
    assert bruecke.oeffnen("https://example.org/x?y=1") == {"ok": True} and offen == ["https://example.org/x?y=1"]


def test_leere_frage(bruecke):
    assert "fehler" in bruecke.fragen("  ") and "fehler" in bruecke.fragen("", "kein Array")
