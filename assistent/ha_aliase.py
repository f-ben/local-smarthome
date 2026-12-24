"""Zweitnamen (Aliase) aus Home Assistant lesen: für Geräte, Bereiche und Etagen, so wie sie dort unter „Aliase“ eingetragen sind.

Über die normale Schnittstelle gibt Home Assistant sie nicht heraus, nur über WebSocket. Es gehen ausschließlich die Befehle
aus LESEBEFEHLE hinaus, deshalb gilt der Trockenmodus hier von selbst."""
from __future__ import annotations

import json

LESEBEFEHLE = ("config/area_registry/list", "config/floor_registry/list", "config/entity_registry/get_entries")


def _verbinden(adresse: str, ssl_pruefen: bool):
    import ssl

    from websockets.sync.client import connect      # erst hier: braucht nur, wer Home Assistant hat

    mehr = {}
    if adresse.startswith("wss"):
        mehr["ssl"] = ssl.create_default_context() if ssl_pruefen else ssl._create_unverified_context()
    return connect(adresse, open_timeout=3, close_timeout=1, max_size=2 ** 24, **mehr)


def _texte(eintrag: dict | None) -> list[str]:
    return [a.strip() for a in (eintrag or {}).get("aliases") or [] if isinstance(a, str) and a.strip()]


def aliase_lesen(url: str, token: str, entity_ids: list[str], ssl_pruefen: bool = True, verbinden=_verbinden) -> dict:
    """→ {"geraete": {entity_id: [Alias, …]}, "bereiche": {Name: […]}, "etagen": {Name: […]}}, nur Einträge mit Alias."""
    adresse = "ws" + url.rstrip("/").removeprefix("http") + "/api/websocket"
    with verbinden(adresse, ssl_pruefen) as ws:
        ws.recv(3)      # auth_required
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        if json.loads(ws.recv(3)).get("type") != "auth_ok":
            raise PermissionError("Home Assistant nimmt das Token nicht an")

        def frage(nr: int, **mehr):
            ws.send(json.dumps({"id": nr, "type": LESEBEFEHLE[nr - 1], **mehr}))
            while True:
                antwort = json.loads(ws.recv(5))
                if antwort.get("id") == nr:
                    return antwort.get("result") or {} if antwort.get("success") else {}
        bereiche, etagen, geraete = frage(1), frage(2), frage(3, entity_ids=entity_ids)
    return {"geraete": {e: _texte(g) for e, g in dict(geraete).items() if _texte(g)},
            "bereiche": {b["name"]: _texte(b) for b in bereiche if _texte(b)},
            "etagen": {f["name"]: _texte(f) for f in etagen if _texte(f)}}
