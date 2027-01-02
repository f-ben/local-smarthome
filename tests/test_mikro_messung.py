"""Mikrofon-Mitschnitt über mehrere Tage (assistent/mikro_messung.py) und seine Auswertung (tests/auswerten_mikro.py)."""
from __future__ import annotations

import json
import shutil
import subprocess
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from assistent.audio import FRAME, RATE_IN
from assistent.config import STANDARD, _mischen
from assistent.mikro_messung import NICHT_GEHOERT, MikroMessung, erstellen
from tests import auswerten_mikro as aw
from tests.test_installer import WURZEL, _bash, _datei, brauchtbash

MITTAG = datetime(2026, 12, 31, 12, 0, 0).timestamp()
BLOCK_S = FRAME / RATE_IN


class Aufbau:
    """Mitschnitt mit eigener Uhr und einem Ordner statt des NAS."""

    def __init__(self, tmp: Path, **einstellungen):
        self.nas, self.jetzt, self.befehle, self.da, self.rc = tmp / "nas", MITTAG, [], True, (0, "OK")
        self.frei = 10 ** 12
        self.nas.mkdir(exist_ok=True)
        (tmp / "daten").mkdir(exist_ok=True)
        self.cfg = _mischen(STANDARD, {"mikro_messung": {"aktiv": True, **einstellungen}})
        self.cfg["daten_ordner"] = tmp / "daten"
        self.neu()

    def neu(self):
        self.m = MikroMessung(self.cfg, lambda: (True, 40), self._run, lambda: self.jetzt, lambda p: self.da,
                              str(self.nas), lambda p: self.frei)

    def _run(self, befehl, timeout=0):
        self.befehle.append(befehl[3:])
        return self.rc

    def ton(self, sekunden, wert=1000, score=0.0):
        for i in range(round(sekunden / BLOCK_S)):
            self.jetzt += BLOCK_S
            block = np.full((FRAME, 2), wert, dtype=np.int16)
            block[:, 1] = wert // 10
            self.m.ton(block)
            self.m.live(score, "bereit", False)
            if i % 12 == 0:
                self.m.takt()
        self.m.takt()

    @property
    def wavs(self):
        return sorted(self.nas.glob("*/*.wav"))

    def ereignisse(self, art):
        return [e for e in aw.ereignisse_lesen(self.nas) if e["art"] == art]


@pytest.fixture
def auf(tmp_path):
    return Aufbau(tmp_path)


def test_ton_messwerte_und_ereignisse_landen_auf_dem_nas(auf):
    auf.m.takt()
    auf.ton(25, score=0.42)
    auf.m.ereignis("frage", text="Wie spät ist es?", wakeword=True)
    auf.m._schliessen()
    (datei,) = auf.wavs
    assert datei.parent.name == "2026-12-31" and datei.name == "12-00-00.wav"
    ton = aw.ton_lesen(datei)
    assert ton.shape == (round(25 / BLOCK_S) * FRAME, 2) and set(ton[:, 0]) == {1000} and set(ton[:, 1]) == {100}
    zeilen = (datei.parent / "werte.csv").read_text(encoding="utf-8").splitlines()
    assert zeilen[0].startswith("zeit;pegel0_db") and len(zeilen) in (26, 27)
    assert zeilen[5].split(";")[1:] == ["-30.3", "-50.3", "0.42", "bereit", "0", "1", "40"]
    assert auf.ereignisse("frage")[0]["text"] == "Wie spät ist es?"
    e = auf.ereignisse("einstellungen")[0]
    assert (e["modell"], e["kanal"], e["verstaerkung"]) == ("hey_jarvis", 0, 1.0)
    assert e["aufnahme"] == STANDARD["aufnahme"] and {"vad_aggressivitaet", "stille_ende_ms"} <= set(e["aufnahme"])
    assert auf.m.status()["zustand"] == "läuft" and auf.m.bytes == pytest.approx(25 * 64000, rel=0.01)


def test_datei_ist_schon_waehrend_der_aufnahme_lesbar(auf):
    """Fällt der Strom aus, darf nicht die ganze Datei verloren sein."""
    auf.m.takt()
    auf.ton(12)
    with wave.open(str(auf.wavs[0]), "rb") as w:
        assert w.getnframes() >= 10 * RATE_IN


def test_alle_zehn_minuten_und_nach_einer_luecke_eine_neue_datei(auf):
    auf.m.takt()
    auf.ton(601)
    assert len(auf.wavs) == 2
    auf.jetzt += 5                                 # 5 s ohne Ton: Die Zeiten in der Datei stimmten sonst nicht mehr
    auf.ton(2)
    assert len(auf.wavs) == 3
    auf.m._schliessen()
    beginn = [e["zeit"] for e in auf.ereignisse("datei")]
    assert beginn == pytest.approx([MITTAG, MITTAG + 600, MITTAG + 606], abs=0.2)


def test_nachts_pause(auf):
    auf.jetzt = datetime(2026, 12, 31, 18, 59, 50).timestamp()
    auf.m.takt()
    auf.ton(30)
    assert auf.m.zustand == "pause" and not auf.m._an
    ton = sum(len(aw.ton_lesen(d)) for d in auf.wavs) / RATE_IN
    assert 9 <= ton <= 12
    auf.jetzt = datetime(2027, 1, 1, 7, 0, 1).timestamp()
    auf.m.takt()
    assert auf.m.zustand == "läuft"


@pytest.mark.parametrize("von, bis, stunde, an", [(7, 19, 6, False), (7, 19, 7, True), (7, 19, 19, False), (0, 24, 3, True),
                                                  (20, 4, 23, True), (20, 4, 3, True), (20, 4, 12, False), (8, 24, 23, True)])
def test_uhrzeiten(tmp_path, von, bis, stunde, an):
    m = Aufbau(tmp_path, von_uhr=von, bis_uhr=bis).m
    assert m._in_der_zeit(datetime(2026, 12, 31, stunde, 30).timestamp()) is an


def test_ab_werk_laeuft_er_ohne_ende_und_ohne_speichergrenze(auf):
    """Ben, 01.01.2027: Der Mitschnitt soll unendlich laufen. Nach 7 Tagen war Schluss, und die 20 GB waren auch dann erreicht."""
    auf.m.takt()
    auf.jetzt += 400 * 86400
    auf.neu()
    auf.m.takt()
    auf.m.bytes = 5 * 10 ** 12
    vorher = len(auf.wavs)
    auf.ton(12)
    assert auf.m.zustand == "läuft" and len(auf.wavs) == vorher + 1
    assert auf.m.status()["ende"] is None and auf.m.status()["max_gb"] == 0
    assert auf.m.nicht_gehoert() is True


def test_nas_laeuft_nie_ganz_voll(auf):
    auf.m.takt()
    auf.frei = 9_000_000_000
    with pytest.raises(OSError, match="Auf dem NAS ist weniger als 10 GB frei"):
        auf.m.takt()
    auf.m._stoerung(OSError("voll"))
    auf.frei, auf.jetzt = 11_000_000_000, auf.jetzt + 61            # wieder Platz: von selbst weiter
    auf.m.takt()
    assert auf.m.zustand == "läuft"


def _mitschnitt_text(**stand) -> str:
    if not shutil.which("node"):
        pytest.skip("node fehlt")
    seite = (Path(__file__).parents[1] / "assistent/web/seite.html").read_text(encoding="utf-8")
    funktion = seite[seite.index("function mitschnittText("):seite.index("function zeigeMitschnitt(")]
    m = {"zustand": "läuft", "fehler": "", "ort": "", "gb": 2.64, "max_gb": 0, "ende": None, "von_uhr": 7, **stand}
    return subprocess.run(["node", "-e", f"{funktion}\nconsole.log(mitschnittText({json.dumps(m)}))"], capture_output=True,
                          text=True, check=True, encoding="utf-8", timeout=20).stdout.strip()


def test_uebersicht_zeigt_ohne_ende():
    assert _mitschnitt_text() == "Mikrofon-Mitschnitt: läuft ohne Ende, 2,6 GB"
    text = _mitschnitt_text(max_gb=20, ende=MITTAG + 7 * 86400)
    assert "läuft bis " in text and text.endswith("2,6 von 20 GB")


def test_regler_erlauben_ohne_grenze():
    from assistent.web.regler import pruefen

    assert pruefen("mikro_messung.tage", 0) == (0, "") and pruefen("mikro_messung.max_gb", 0) == (0, "")


def test_nach_den_tagen_ist_schluss_auch_ueber_neustarts(tmp_path):
    auf = Aufbau(tmp_path, tage=7)
    auf.m.takt()
    beginn = auf.m.beginn
    auf.jetzt += 3 * 86400
    auf.neu()
    assert auf.m.beginn == beginn == MITTAG              # die Woche fängt nach einem Neustart nicht von vorn an
    auf.jetzt = MITTAG + 7 * 86400 - 5
    auf.m.takt()
    assert auf.m.zustand == "läuft"
    auf.ton(10)
    assert auf.m.zustand == "fertig" and auf.befehle[-1] == ["mikro-aushaengen"]
    assert auf.m.nicht_gehoert() is False


def test_jeder_start_schreibt_die_einstellungen_neu(auf):
    """Ben, 31.12.2026: Geräuschfilter, Ende nach Stille und die übrigen Aufnahme-Werte bei jedem Start."""
    auf.m.takt()
    auf.ton(12)
    auf.m._schliessen()
    auf.cfg["aufnahme"]["vad_aggressivitaet"] = 3
    auf.neu()
    auf.m.takt()
    auf.ton(12)
    assert [e["aufnahme"]["vad_aggressivitaet"] for e in auf.ereignisse("einstellungen")] == [2, 3]


def test_ausschalten_vergisst_den_beginn(auf):
    stand = auf.cfg["daten_ordner"] / "mikro_messung.json"
    assert stand.exists() and erstellen(auf.cfg, lambda: (False, 0)) is not None
    auf.cfg["mikro_messung"]["aktiv"] = False
    assert erstellen(auf.cfg, lambda: (False, 0)) is None and not stand.exists()
    assert STANDARD["mikro_messung"]["aktiv"] is False


def test_speichergrenze_zaehlt_auch_alte_dateien(tmp_path):
    auf = Aufbau(tmp_path, max_gb=0.002)
    alt = auf.nas / "2026-12-30"
    alt.mkdir()
    (alt / "10-00-00.wav").write_bytes(b"0" * 1_000_000)
    auf.m.takt()
    auf.ton(60)
    assert auf.m.zustand == "voll"
    assert 2_000_000 <= sum(d.stat().st_size for d in auf.wavs) < 2_700_000      # ein Schreibvorgang (10 s) darüber
    assert len((auf.nas / "2026-12-31/werte.csv").read_text().splitlines()) > 45   # Messwerte gehen weiter


def test_ohne_nas_schreibt_er_nie_auf_den_pi(auf):
    auf.da = False
    auf.rc = (2, "FEHLER: NAS nicht erreichbar oder Zugriff verweigert (//nas/public)")
    with pytest.raises(OSError, match="nicht erreichbar"):
        auf.m.takt()
    auf.m._stoerung(OSError("NAS nicht erreichbar"))
    assert auf.m.status()["zustand"] == "fehler" and "NAS" in auf.m.status()["fehler"]
    auf.ton(5)
    assert not list(auf.nas.iterdir()) and auf.m._q.empty()
    auf.da, auf.rc, auf.jetzt = True, (0, "OK"), auf.jetzt + 61         # nach einer Minute neuer Versuch
    auf.m.takt()
    assert auf.m.zustand == "läuft" and auf.m.fehler == ""


def test_alter_helfer_sagt_was_zu_tun_ist(auf):
    auf.da, auf.rc = False, (2, "Aufruf: … einhaengen //server/freigabe | aushaengen | status")
    with pytest.raises(OSError, match="bash musik_einrichten.sh"):
        auf.m.takt()


def test_eigener_nas_ordner(tmp_path):
    """Ben, 31.12.2026: Den Speicherort soll man selbst einstellen können."""
    auf = Aufbau(tmp_path, ordner="\\\\nas\\daten\\Mikro Test")
    auf.rc = (0, "OK: //nas/daten/Mikro Test\n")
    auf.m.takt()
    assert auf.befehle == [["mikro-einhaengen", "//nas/daten/Mikro Test"]]       # auch wenn dort noch der alte Ort hängt
    assert auf.m.status()["ort"] == "//nas/daten/Mikro Test" and auf.m.zustand == "läuft"


def test_ohne_angabe_neben_der_musik(auf):
    auf.rc = (0, "OK: //nas/public/local-smarthome-mikrofon\n")
    auf.m.takt()
    assert auf.befehle == [["mikro-einhaengen"]] and auf.m.status()["ort"] == "//nas/public/local-smarthome-mikrofon"


@pytest.mark.parametrize("aus", ["OK: schon eingehängt", "OK: //nas/public/local-smarthome-mikrofon"])
def test_helfer_der_die_angabe_uebergeht_wird_gemeldet(tmp_path, aus):
    auf = Aufbau(tmp_path, ordner="//nas/daten/mikro")
    auf.rc = (0, aus)
    with pytest.raises(OSError, match="bash musik_einrichten.sh"):
        auf.m.takt()


def test_ordner_am_pi_ohne_einhaengen(tmp_path):
    auf = Aufbau(tmp_path, ordner=str(tmp_path / "usb/mikro"))
    with pytest.raises(OSError, match="gibt es nicht"):           # Laufwerk nicht da
        auf.m.takt()
    (tmp_path / "usb").mkdir()
    auf.m.takt()
    auf.ton(12)
    assert auf.befehle == [] and len(list((tmp_path / "usb/mikro").glob("*/*.wav"))) == 1
    auf.m._frei = lambda p: 900_000_000                           # nie das Laufwerk am Pi vollschreiben
    with pytest.raises(OSError, match="weniger als 1 GB frei"):
        auf.m.takt()


@pytest.mark.parametrize("ort, drin", [("//nas/public/musik/Mikro", True), ("//nas/public/Musik", True), ("//nas/public/Musik2", False),
                                       ("//nas/public/Musik/local-smarthome-mikrofon", False), ("", False)])
def test_nicht_in_die_musiksammlung(tmp_path, ort, drin):
    auf = Aufbau(tmp_path, ordner=ort)
    auf.cfg["musik"]["freigabe"] = "//nas/public/Musik"
    auf.rc = (0, f"OK: {ort}")
    if drin:
        with pytest.raises(OSError, match="liegt im Musikordner"):
            auf.m.takt()
    else:
        auf.m.takt()


@pytest.mark.parametrize("eingabe, wert", [
    ("", ""), (r"\\nas\public\Mikro", "//nas/public/Mikro"), ("//nas/public/Mikro/", "//nas/public/Mikro"), ("smb://nas/public/x", "//nas/public/x"),
    (" /mnt/usb/mikro ", "/mnt/usb/mikro"), ("mikro", None), (r"C:\mikro", None), ("//nas", None), ("//nas/public/../x", None),
    ("/mnt/../etc", None), ("//nas/public/$(x)", None), ("/", None), (5, None)])
def test_speicherort_im_webinterface(eingabe, wert):
    import yaml

    from assistent.web import regler

    neu, fehler = regler.pruefen("mikro_messung.ordner", eingabe)
    assert neu == wert and bool(fehler) == (wert is None)
    if wert is not None:
        text, _, _ = regler.speichern("audio:\n  kanal: 0\n", {"mikro_messung.ordner": eingabe})
        assert yaml.safe_load(text)["mikro_messung"]["ordner"] == wert


def test_haengt_das_nas_wartet_der_ton_thread_nicht(auf, monkeypatch):
    auf.m.takt()
    for _ in range(auf.m._q.maxsize + 50):           # niemand schreibt weg
        auf.m.ton(np.zeros((FRAME, 2), dtype=np.int16))
    assert auf.m._verloren == 50


def test_fehler_beim_schreiben_faengt_neu_an(auf):
    auf.m.takt()
    auf.ton(3)

    def weg(*_):
        raise OSError("Host is down")
    auf.m._wav.writeframes = weg
    auf.m._bloecke = [np.zeros((FRAME, 2), dtype=np.int16)]
    with pytest.raises(OSError):
        auf.m._ton_schreiben()
    auf.m._stoerung(OSError("Host is down"))
    auf.jetzt += 61
    auf.m.takt()
    auf.ton(3)
    assert auf.m.zustand == "läuft" and len(auf.wavs) == 2


@pytest.mark.parametrize("text", ["Du hast mich nicht gehört.", "du hast mich eben nicht gehört", "Hast du mich nicht gehört?",
                                  "Warum hast du mich nicht gehört?", "Er hat mich nicht gehört", "Du hast mich schon wieder nicht gehört!",
                                  "Du hast mich gerade nicht gehoert"])
def test_nicht_gehoert_erkannt(text):
    assert NICHT_GEHOERT.match(text)


@pytest.mark.parametrize("text", ["Du hast mich nicht gehört, mach das Licht an", "Hast du das Lied nicht gehört?", "Was heißt nicht gehört?",
                                  "Du hast mich gehört", "Meine Frau hat mich nicht gehört", "Du hast mich nicht verstanden"])
def test_nicht_gehoert_nur_als_ganzer_satz(text):
    assert not NICHT_GEHOERT.match(text)


def test_nicht_gehoert_markiert_die_zeit_davor(auf):
    auf.m.takt()
    assert auf.m.nicht_gehoert(MITTAG - 3) and auf.m.nicht_gehoert(quelle="knopf")
    auf.ton(12)
    a, b = auf.ereignisse("nicht_gehoert")
    assert (a["von"], a["bis"], a["quelle"]) == (MITTAG - 63, MITTAG - 3, "sprache")
    assert (b["von"], b["bis"], b["quelle"]) == (MITTAG - 120, MITTAG, "knopf")


# ---------------------------------------------------------------- im Assistenten

def _assistent(texte, wake_bei=(3,)):
    from tests.test_ablauf import _frames, _vokal, baue

    stille = np.zeros(1280 * 10, dtype=np.int16)
    return baue(_frames(np.concatenate([stille, _vokal(1.6), stille, stille, stille])), wake_bei=list(wake_bei), stt_texte=texte,
                nachfrage_s=0)


class Messung:
    def __init__(self, laeuft=True):
        self.laeuft, self.marken, self.arten, self.n = laeuft, [], [], 0

    def ton(self, _): ...
    def starten(self): ...
    def beenden(self): ...

    def live(self, *_):
        self.n += 1

    def ereignis(self, art, **_):
        self.arten.append(art)

    def nicht_gehoert(self, bis=None, quelle="sprache"):
        self.marken.append(bis)
        return self.laeuft


def test_per_wake_word_markieren_ohne_ki():
    """Ben, 31.12.2026: „muss auch mit Wake Word funktionieren, damit man es im Raum einfach sagen kann“."""
    import time

    from tests.test_ablauf import laufen_lassen

    a = _assistent(["Hey Jarvis, du hast mich nicht gehört."])
    a.mikro_messung = Messung()
    t0 = time.time()
    laufen_lassen(a, 3)
    assert a.gehirn.fragen_liste == [] and a.tts.texte == []            # nur ein Ton
    assert len(a.mikro_messung.marken) == 1 and t0 - 2 < a.mikro_messung.marken[0] < t0 + 1     # vor diesem Wake Word
    assert a.mikro_messung.arten[:3] == ["wakeword", "aufnahme", "frage"] and a.mikro_messung.n > 10


def test_markieren_wenn_der_mitschnitt_nicht_laeuft():
    from tests.test_ablauf import laufen_lassen

    a = _assistent(["Du hast mich nicht gehört."])
    a.mikro_messung = Messung(laeuft=False)
    laufen_lassen(a, 3)
    assert a.gehirn.fragen_liste == [] and any("Mitschnitt läuft gerade nicht" in t for t in a.tts.texte)


def test_ohne_mitschnitt_ein_satz_wie_jeder_andere():
    from tests.test_ablauf import laufen_lassen

    a = _assistent(["Du hast mich nicht gehört."])
    laufen_lassen(a, 3)
    assert a.gehirn.fragen_liste == ["Du hast mich nicht gehört."]


def test_mikrofon_gibt_den_ton_unveraendert_weiter():
    """Mit Verstärkung oder nur einem Kanal ließe sich danach nichts mehr vergleichen."""
    import queue

    from assistent.audio import Mikrofon

    m = Mikrofon.__new__(Mikrofon)
    m.kanal, m.verstaerkung, m.stumm, m.q, bekommen = 1, 3.0, False, queue.Queue(), []
    m.abgriff = lambda x: bekommen.append(x.copy())
    m._callback(np.array([[10, 20]] * FRAME, dtype=np.int16), FRAME, None, None)
    assert bekommen[0].shape == (FRAME, 2) and list(bekommen[0][0]) == [10, 20]
    assert m.q.get_nowait()[0] == 60        # der Assistent bekommt seinen Kanal verstärkt


def test_ausgeschaltetes_mikrofon_schneidet_auch_nicht_mit():
    import queue

    from assistent.audio import Mikrofon

    m = Mikrofon.__new__(Mikrofon)
    m.kanal, m.verstaerkung, m.stumm, m.q, bekommen = 0, 1.0, True, queue.Queue(), []
    m.abgriff = bekommen.append
    m._callback(np.ones((FRAME, 2), dtype=np.int16), FRAME, None, None)
    assert bekommen == [] and m.q.empty()


def test_mitschnitt_gehoert_nicht_zur_musik(tmp_path):
    """Ist die Musik selbst die Freigabe, liegt der Ordner darin – „spiel Zufall“ darf keine Büroaufnahmen spielen."""
    from assistent.bibliothek import Bibliothek

    for d in ("lied.wav", "local-smarthome-mikrofon/2026-12-31/12-00-00.wav"):
        (tmp_path / "m" / d).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "m" / d).write_bytes(b"x")
    assert [rel for rel, _ in Bibliothek(tmp_path / "m", tmp_path / "x.db")._dateien()] == ["lied.wav"]


def test_schnittstelle_stand_und_knopf(auf):
    import urllib.error
    import urllib.request

    from assistent.steuerung import steuerung_starten
    from tests.test_ablauf import baue

    a = baue([], [], [])
    a.mikro_messung = auf.m
    auf.m.takt()
    server = steuerung_starten(a, 0)
    adresse = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        z = json.loads(urllib.request.urlopen(adresse + "/zustand").read())["mikro_messung"]
        assert z["zustand"] == "läuft" and z["max_gb"] == 0 and z["ende"] is None
        assert json.loads(urllib.request.urlopen(adresse + "/nicht_gehoert", b"{}").read()) == {"ok": True}
        assert auf.m._offen[-1]["quelle"] == "knopf"
        a.mikro_messung = None
        assert json.loads(urllib.request.urlopen(adresse + "/zustand").read())["mikro_messung"] is None
        with pytest.raises(urllib.error.HTTPError) as f:
            urllib.request.urlopen(adresse + "/nicht_gehoert", b"{}")
        assert f.value.code == 400
    finally:
        server.shutdown()


# ---------------------------------------------------------------- Einhäng-Helfer

@brauchtbash
@pytest.mark.parametrize("musik, angabe, vorher, freigabe, ziel", [
    ("//nas/public/Musik", None, None, "//nas/public", "//nas/public/local-smarthome-mikrofon"),
    ("//nas/Musik", None, None, "//nas/Musik", "//nas/Musik/local-smarthome-mikrofon"),
    ("//nas/public/Meine Musik/Alben", None, None, "//nas/public", "//nas/public/Meine Musik/local-smarthome-mikrofon"),
    ("//nas/public/Musik", "//nas/daten/Büro/Mikro Test", "//nas/public/alt", "//nas/daten", "//nas/daten/Büro/Mikro Test"),
    ("//nas/public/Musik", "//nas/mikro", None, "//nas/mikro", "//nas/mikro"),
    ("//nas/public/Musik", "//nas/daten/mikro", "//nas/daten/mikro", None, "//nas/daten/mikro"),       # hängt schon
    ("//nas/public/Musik", "//nas/public/../../etc", None, None, None),
    ("//nas/public/Musik", "/etc", None, None, None),
    ("//nas/public/Musik", "//nas/public/$(id)", None, None, None)])
def test_helfer_haengt_nur_den_mitschnitt_beschreibbar_ein(tmp_path, musik, angabe, vorher, freigabe, ziel):
    w = tmp_path.as_posix()
    text = (WURZEL / "musik_einhaengen.sh").read_text(encoding="utf-8")
    for alt in ("/etc/systemd/system", "/run/local-smarthome", "/mnt/local_smarthome_mikro"):
        text = text.replace(alt, w + alt)
    _datei(tmp_path / "helfer.sh", text)
    (tmp_path / "run").mkdir()
    unit = tmp_path / "etc/systemd/system/mnt-local_smarthome_musik.mount"
    unit.parent.mkdir(parents=True)
    unit.write_text(f"[Mount]\nWhat={musik}\nOptions=ro,credentials=/etc/x,uid=1000,file_mode=0444,dir_mode=0555,nofail\n", newline="\n")
    b = tmp_path / "bin"
    _datei(b / "id", "#!/bin/bash\necho 0\n")
    _datei(b / "mountpoint", f"#!/bin/bash\nexit {0 if vorher else 1}\n")
    _datei(b / "findmnt", f'#!/bin/bash\necho "{vorher}"\n')
    _datei(b / "timeout", '#!/bin/bash\nshift\nexec "$@"\n')
    for name in ("mount", "umount"):
        _datei(b / name, f'#!/bin/bash\nprintf "{name}" >> "$PROTOKOLL"; printf "|%s" "$@" >> "$PROTOKOLL"; echo >> "$PROTOKOLL"\n')
    import os

    r = subprocess.run(_bash(b, "helfer.sh", "mikro-einhaengen", *([angabe] if angabe else [])), cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PROTOKOLL": f"{w}/p.txt"}, timeout=60)
    p = tmp_path / "p.txt"
    aufrufe = [z.split("|") for z in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    if ziel is None:
        assert r.returncode == 2 and "ungültig" in r.stderr and aufrufe == []
        return
    assert r.returncode == 0 and r.stdout == f"OK: {ziel}\n", r.stdout + r.stderr
    if vorher == ziel:
        assert aufrufe == []
        return
    if vorher:
        assert aufrufe.pop(0) == ["umount", f"{w}/mnt/local_smarthome_mikro"]
    erst, dann, weg = aufrufe
    opt = "rw,credentials=/etc/x,uid=1000,file_mode=0644,dir_mode=0755,nofail"
    assert erst[:4] == ["mount", "-t", "cifs", freigabe] and erst[-1] == opt
    assert dann[1:] == ["-t", "cifs", ziel, f"{w}/mnt/local_smarthome_mikro", "-o", opt]
    assert weg == ["umount", erst[4]]                       # die ganze Freigabe bleibt nicht beschreibbar


# ---------------------------------------------------------------- Auswertung

def test_stille_wird_uebersprungen_leises_sprechen_nicht():
    rng = np.random.default_rng(1)
    ton = rng.normal(0, 20, (RATE_IN * 120, 2))
    ton[RATE_IN * 60:RATE_IN * 61, 1] *= 5
    (a,) = aw.abschnitte(ton.astype(np.int16))
    assert a[0] * BLOCK_S == pytest.approx(57, abs=0.2) and a[1] * BLOCK_S == pytest.approx(64, abs=0.2)


class Modell:
    def predict(self, block):
        return {"x": block[0] / 100}


class Vad:
    def predict(self, block, groesse):
        return block[1] / 100


def test_sprachwert_wie_in_openwakeword():
    """Zählt ist die Stimme 0,40 bis 0,56 s vor dem Anschlag, nicht die im selben Block."""
    ton = np.zeros((60, FRAME), dtype=np.int16)
    ton[50, 0], ton[50, 1], ton[45, 1], ton[43, 1] = 90, 99, 40, 99
    assert aw.anschlaege(ton.reshape(-1), Modell(), Vad) == [(50, 0.9, 0.4)]


def _ereignis(zeit, art, **d):
    return {"zeit": zeit, "art": art, "tag": "t", **d}


def test_urteile_von_selbst_nur_ohne_musik_und_mit_frage():
    e = [_ereignis(100.0, "wakeword"), _ereignis(105, "frage", wakeword=True), _ereignis(200.0, "wakeword"),
         _ereignis(205, "nichts_gesagt")]
    assert aw.von_selbst((99.8, 100.1), e, set()) is True
    assert aw.von_selbst((99.8, 100.1), e, {98}) is None                  # Radio könnte es gewesen sein
    assert aw.von_selbst((199.8, 200.1), e, set()) is None
    assert aw.von_selbst((300, 300.1), e, set()) is None


def test_bericht_findet_die_bessere_einstellung():
    """30 Rufe, Kanal 0 hört die 10 bei Musik nicht; Kanal 1 mit Verstärkung 5 schlägt beim Fernseher an."""
    ruhe, musik, falsch = [1000.0 + 100 * i for i in range(20)], [5000.0 + 100 * i for i in range(10)], [9000.0 + 100 * i for i in range(5)]
    varianten = {"0/1": [[z, 0.9, 1.0] for z in ruhe], "1/1": [[z, 0.9, 1.0] for z in ruhe + musik] + [[z, 0.5, 0.0] for z in falsch],
                 "1/5": [[z, 0.95, 1.0] for z in ruhe + musik + falsch]}
    e = [_ereignis(12000.0, "nicht_gehoert", von=11940, bis=12000)]
    stellen = {aw.schluessel(z): z not in falsch for z in ruhe + musik + falsch}
    lief = {int(z) for z in musik}
    rufe = aw.rufe_ordnen(varianten, e, lief, {"stellen": stellen, "marken": {"12000.0": 2}})
    assert (len(rufe["ja"]), len(rufe["nein"]), rufe["offen"], rufe["unhoerbar"][False]) == (30, 5, 0, 2)
    beste = aw.rangliste(varianten, rufe)[0]
    assert (beste["kanal"], beste["verstaerkung"], beste["schwelle"]) == (1, 1.0, 0.9)
    assert aw.mitte(aw.rangliste(varianten, rufe), beste)["bereich"] == (0.55, 0.9)     # ab 0,50 schlägt der Fernseher an
    assert beste["ruhe"] == (20, 22) and beste["musik"] == (10, 10) and beste["falsch"] == 0
    text = aw.bericht(varianten, rufe, {"kanal": 0, "verstaerkung": 1.0, "schwelle": 0.75, "vad_schwelle": 0.2}, 84.0, 7)
    assert "Kanal 0 · Verstärkung 1 · Schwelle 0.75 · Sprachprüfung 0.2  →  Ruhe 20/22 · Musik 0/10 · falsch 0" in text
    assert "Nur 10 Rufe mit Musik" in text and "ohne Musik: Dafür" not in text
    assert "ACHTUNG" in aw.bericht(varianten, aw.rufe_ordnen(varianten, e, lief, {"stellen": {}, "marken": {}}), None, 1, 1)


def test_vergebliche_rufe_nicht_doppelt_zaehlen():
    """In der Minute davor: ein erhörter Ruf und zwei vergebliche, einen davon hätte eine andere Einstellung gehört."""
    varianten = {"1/1": [[100.0, 0.9, 1], [130.0, 0.8, 1]]}
    e = [_ereignis(100.0, "wakeword"), _ereignis(160.0, "nicht_gehoert", von=98, bis=158)]
    rufe = aw.rufe_ordnen(varianten, e, set(), {"stellen": {"100.0": True, "130.0": True}, "marken": {"160.0": 2}})
    assert len(rufe["ja"]) == 2 and rufe["unhoerbar"] == {False: 1, True: 0}


def test_anhoeren_merkt_sich_den_stand(auf, tmp_path):
    auf.m.takt()
    auf.ton(30)
    auf.m.nicht_gehoert(auf.jetzt)
    auf.m._schliessen()
    ablage = tmp_path / "ablage"
    ablage.mkdir()
    (ablage / "2026-12-31_12-00-00.json").write_text(json.dumps(
        {"dauer": 30, "varianten": {"1/1": [[MITTAG + 5, 0.9, 1], [MITTAG + 20, 0.4, 1]]}}))
    gespielt = []
    antworten = iter(["", "j", "q"])
    aw.anhoeren(auf.nas, ablage, lambda t: gespielt.append(len(t) / RATE_IN), lambda _: next(antworten))
    assert gespielt[:2] == pytest.approx([3.2, 3.2], abs=0.1)              # Enter = nochmal
    antworten = iter(["n", "abc", "2"])
    aw.anhoeren(auf.nas, ablage, lambda t: None, lambda _: next(antworten))
    u = json.loads((ablage / "urteile.json").read_text())
    assert list(u["stellen"].values()) == [True, False] and list(u["marken"].values()) == [2]
    aw.anhoeren(auf.nas, ablage, lambda t: None, lambda _: pytest.fail("alles schon beantwortet"))
