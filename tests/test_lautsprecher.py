"""Lautsprecher: Wiederverbinden (Bluetooth) und Wachhalten, mit nachgebautem sounddevice."""
from __future__ import annotations

import sys
import time
import types

import numpy as np

from assistent import audio


class FakeStream:
    instanzen = []
    oeffnen_fehler = 0      # so oft schlägt das Öffnen fehl
    schreib_fehler = 0      # so oft schlägt ein write() fehl

    def __init__(self, **kw):
        if FakeStream.oeffnen_fehler > 0:
            FakeStream.oeffnen_fehler -= 1
            raise RuntimeError("Gerät nicht verbunden")
        self.bloecke = []
        FakeStream.instanzen.append(self)

    def start(self):
        pass

    def write(self, block):
        if FakeStream.schreib_fehler > 0:
            FakeStream.schreib_fehler -= 1
            raise RuntimeError("Verbindung abgebrochen")
        self.bloecke.append(np.array(block))
        time.sleep(0.002)

    def abort(self):
        pass

    def close(self):
        pass


def _fake_sd(monkeypatch):
    FakeStream.instanzen = []
    modul = types.ModuleType("sounddevice")
    modul.OutputStream = FakeStream
    monkeypatch.setitem(sys.modules, "sounddevice", modul)
    monkeypatch.setattr(audio.Lautsprecher, "WIEDERHOLEN_S", 0.05)


def _warten(bedingung, s=3.0):
    ende = time.monotonic() + s
    while time.monotonic() < ende:
        if bedingung():
            return True
        time.sleep(0.01)
    return False


def test_wartet_bis_geraet_da_ist_und_spielt_dann(monkeypatch):
    _fake_sd(monkeypatch)
    FakeStream.oeffnen_fehler = 3
    ls = audio.Lautsprecher("default", 22050)
    assert _warten(lambda: len(FakeStream.instanzen) == 1)
    ls.abspielen(np.ones(3000, dtype=np.float32) * 0.5)
    assert _warten(lambda: not ls.beschaeftigt())
    gespielt = np.concatenate(FakeStream.instanzen[0].bloecke)
    assert len(gespielt) == 3000 and gespielt.max() > 0


def test_oeffnet_nach_abbruch_neu(monkeypatch):
    _fake_sd(monkeypatch)
    FakeStream.oeffnen_fehler = 0
    ls = audio.Lautsprecher("default", 22050)
    assert _warten(lambda: len(FakeStream.instanzen) == 1)
    FakeStream.schreib_fehler = 1
    ls.abspielen(np.ones(3000, dtype=np.float32))
    assert _warten(lambda: not ls.beschaeftigt())
    assert _warten(lambda: len(FakeStream.instanzen) == 2)
    ls.abspielen(np.ones(2048, dtype=np.float32))
    assert _warten(lambda: not ls.beschaeftigt())
    assert sum(len(b) for b in FakeStream.instanzen[1].bloecke) == 2048


def test_wachhalten_spielt_stille_im_leerlauf(monkeypatch):
    _fake_sd(monkeypatch)
    FakeStream.oeffnen_fehler = 0
    ls = audio.Lautsprecher("default", 22050, kanaele=2, wachhalten=True)
    assert _warten(lambda: FakeStream.instanzen and len(FakeStream.instanzen[0].bloecke) > 5)
    assert not ls.beschaeftigt()
    assert all(not b.any() and b.shape == (audio.BLOCK_OUT, 2) for b in FakeStream.instanzen[0].bloecke[:5])
    ls.abspielen(np.ones(1500, dtype=np.float32) * 0.5)
    assert _warten(lambda: not ls.beschaeftigt())
    assert any(b.any() for b in FakeStream.instanzen[0].bloecke)


# ---------------------------------------------------------------- Mikrofon-Kanal (Schalter im Webinterface)

def _mikro(monkeypatch, kanaele, kanal):
    modul = types.ModuleType("sounddevice")
    modul.InputStream = lambda **kw: types.SimpleNamespace(**kw)
    monkeypatch.setitem(sys.modules, "sounddevice", modul)
    m = audio.Mikrofon("default", kanaele, kanal)
    m.stream.callback(np.array([[10 + k for k in range(kanaele)]] * 4, dtype=np.int16), 4, None, None)
    return int(m.lesen(0)[0])


def test_mikrofon_nimmt_den_gewaehlten_kanal(monkeypatch):
    assert _mikro(monkeypatch, 2, 0) == 10 and _mikro(monkeypatch, 2, 1) == 11


def test_mikrofon_kanal_gibt_es_nicht(monkeypatch, caplog):
    """Kanal 1 bei einem Mono-Mikrofon: Jeder Block scheiterte, der Assistent hörte nichts."""
    assert _mikro(monkeypatch, 1, 1) == 10 and "Kanal 1 gibt es nicht" in caplog.text
