"""Fremde Adressen laden (Bilder, Video-Seiten): Nichts aus dem Heimnetz, auch nicht über eine Weiterleitung."""
from __future__ import annotations

import httpx
import pytest

from assistent.config import STANDARD, _mischen
from assistent.werkzeuge import Werkzeuge

PNG = b"\x89PNG" + b"0" * 100
IM_NETZ = {"a.test", "b.test"}          # alles andere gilt als Gerät im Heimnetz
SEARX = "http://searx.lan:8888/searxng"


@pytest.fixture
def bauen(tmp_path):
    def f(antworten: dict):
        cfg = _mischen(STANDARD, {"websuche": {"anbieter": "searxng", "searxng_url": SEARX}})
        cfg["daten_ordner"] = tmp_path
        w = Werkzeuge(cfg, ansage=lambda t: None)
        w._oeffentlich = lambda host: host in IM_NETZ
        geladen = []

        def http(req):
            geladen.append(req)
            a = antworten[str(req.url)]
            return httpx.Response(302, headers={"location": a}) if isinstance(a, str) else a
        w.http = httpx.Client(transport=httpx.MockTransport(http), follow_redirects=True)
        return w, geladen
    return f


def _bild(w, url, max_bytes=1000):
    return w._bild_bytes(url, max_bytes, float("inf"))


HEIM = "http://192.168.1.51:8123/geheim"


@pytest.mark.parametrize("laden, leer", [(_bild, b""), (lambda w, url: w._seitenanfang(url), "")], ids=["bild", "seite"])
@pytest.mark.parametrize("wege", [
    {"https://a.test/": HEIM},                                      # gleich ins Heimnetz
    {"https://a.test/": "https://b.test/", "https://b.test/": HEIM},        # erst beim zweiten Sprung
    {"https://a.test/": "file:///etc/passwd"},
    {"https://a.test/": "//192.168.1.1/"},
    {"https://a.test/": "/x", "https://a.test/x": "/"},             # im Kreis
])
def test_weiterleitung_ins_heimnetz_wird_nie_geladen(bauen, laden, leer, wege):
    w, geladen = bauen({**wege, HEIM: httpx.Response(200, html="geheim")})
    assert laden(w, "https://a.test/") == leer
    assert {r.url.host for r in geladen} <= IM_NETZ and len(geladen) <= 4


@pytest.mark.parametrize("url", [HEIM, "ftp://a.test/x", "https:///x", "", "http://searx.lan:8888/admin"])
def test_direkt_ins_heimnetz_oder_unsinn_wird_nicht_geladen(bauen, url):
    w, geladen = bauen({})
    assert _bild(w, url) == b"" and w._seitenanfang(url) == "" and not geladen


def test_bild_vom_eigenen_searxng_aber_nicht_von_dort_weiter(bauen):
    """Der Bild-Proxy läuft im Heimnetz und ist die einzige Ausnahme, nur für Bilder und nur für seine eigene Adresse."""
    w, geladen = bauen({f"{SEARX}/image_proxy?u=1": httpx.Response(200, content=PNG), f"{SEARX}/image_proxy?u=2": HEIM})
    assert _bild(w, f"{SEARX}/image_proxy?u=1") == PNG
    assert _bild(w, f"{SEARX}/image_proxy?u=2") == b""
    assert w._seitenanfang(f"{SEARX}/image_proxy?u=1") == ""
    assert len(geladen) == 2


def test_weiterleitung_im_netz_groesse_und_kennung(bauen):
    w, geladen = bauen({"https://a.test/": "https://b.test/x", "https://b.test/x": httpx.Response(200, html="ä" * 300_000)})
    seite = w._seitenanfang("https://a.test/")
    assert seite == "ä" * 150_000                               # abgeschnitten
    assert _bild(w, "https://a.test/") == b""                   # zu groß: gar nichts statt ein halbes Bild
    assert _bild(w, "https://a.test/", 10**7) == ("ä" * 300_000).encode()
    assert {r.headers["user-agent"] for r in geladen} == {"Mozilla/5.0 (X11; Linux aarch64) local-smarthome"}
    assert [r.headers.get("accept-language") for r in geladen] == ["de-DE,de;q=0.9,en;q=0.5"] * 2 + [None] * 4
    assert geladen[2].extensions["timeout"]["read"] == 4


def test_fehlerseite(bauen):
    w, _ = bauen({"https://a.test/": httpx.Response(404, html="weg"), "https://b.test/": httpx.Response(200, json={})})
    assert w._seitenanfang("https://a.test/") == w._seitenanfang("https://b.test/") == ""
    with pytest.raises(httpx.HTTPStatusError):
        _bild(w, "https://a.test/")
