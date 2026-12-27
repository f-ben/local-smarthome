"""Was die Webseite „Freigaben“ zeigt: alle Integrationen, Geräte und Entitäten aus Home Assistant, laufend aktuell.

Läuft nur, solange die Seite offen ist (GET /freigaben/live, steuerung.py). Home Assistant meldet Änderungen von selbst, siehe
ha_live.py. Hier wird nur gelesen; ob etwas geschaltet werden darf, prüfen schalten.py und Werkzeuge._ha unabhängig davon."""
from __future__ import annotations

import json
import logging
import queue
import re
import time
from typing import Callable

from . import schalten
from .freigaben import inhalt_unbekannt
from .ha_live import REGISTER_MELDUNGEN

log = logging.getLogger("assistent.freigaben_live")

ZUSTAENDE = {"type": "subscribe_events", "event_type": "state_changed"}
SAMMELN_S = 0.2         # so lange nach der letzten Meldung warten, damit viele auf einmal nur eine Aktualisierung geben
HOECHSTENS_S = 0.6      # aber nie länger
BLICK_S = 0.5           # so oft nachsehen, ob jemand anders die Freigaben geändert hat
LEBENSZEICHEN_S = 15
NOCHMAL_S = 3           # Home Assistant antwortet nicht: danach neu versuchen

_ZUSTAND_TEMPLATE = (
    "{%- set ns = namespace(l=[]) -%}{%- for s in states -%}{%- set ns.l = ns.l + [{'entity_id': s.entity_id, 'name': s.name, "
    "'zustand': s.state, 'mitglieder': s.attributes.entity_id | default([], true) | list if s.domain in DOMAINS else []}] -%}"
    "{%- endfor -%}{{ ns.l | to_json }}")


def liste(w) -> dict:
    """→ {"integrationen": {domain: {"name", "geraete": [{"id", "name", "raum", "entitaeten": [{"k": feste Kennung, "e": entity_id,
    "n": Name, "z": Zustand, "m": Mitglieder, "u": Inhalt unbekannt}]}]}}, "strom": [entity_id, …]}"""
    daten = w._ha("POST", "/api/template", json={"template": _ZUSTAND_TEMPLATE.replace("DOMAINS", json.dumps(list(schalten.DIENSTE)))})
    daten = json.loads(daten) if isinstance(daten, str) else daten
    eintraege, geraete, bereiche, namen = w.live().fragen(*({"type": t} for t in (
        "config/entity_registry/list", "config/device_registry/list", "config/area_registry/list", "manifest/list")))
    reg = {e["entity_id"]: e for e in eintraege}
    geraet = {g["id"]: g for g in geraete}
    raum = {b["area_id"]: b["name"] for b in bereiche}
    name = {m["domain"]: m["name"] for m in namen if m.get("domain") and m.get("name")}
    alle, lampen = [], {}
    for d in daten:
        r = reg.get(d["entity_id"], {})
        d.update(kennung=r.get("id") or "", geraet=r.get("device_id") or "", integration=r.get("platform") or "", raum=r.get("area_id") or "")
        if d["entity_id"].startswith("light.") and d["geraet"]:
            lampen.setdefault(d["geraet"], []).append(d["entity_id"])
        alle.append(d)
    aus: dict[str, dict] = {}
    for d in alle:
        if d["entity_id"].startswith("scene.") and not d["mitglieder"]:
            d["inhalt"] = lampen.get(d["geraet"], [])
        # Ohne Eintrag in der Registrierung (YAML) gibt es keine Integration, eine einzelne Einstellung geht trotzdem
        ziel = aus.setdefault(d["integration"], {"name": name.get(d["integration"], d["integration"]) or "Ohne Integration", "geraete": {}})
        g = geraet.get(d["geraet"], {})
        eintrag = ziel["geraete"].setdefault(d["geraet"], {
            "id": d["geraet"], "name": g.get("name_by_user") or g.get("name") or "", "raum": raum.get(g.get("area_id"), ""), "entitaeten": []})
        e = {"k": d["kennung"] or d["entity_id"], "e": d["entity_id"], "n": d["name"], "z": d["zustand"]}
        if raum.get(d["raum"]) and raum.get(d["raum"]) != eintrag["raum"]:
            e["r"] = raum[d["raum"]]
        if d["mitglieder"]:
            e["m"] = d["mitglieder"]
        if d["entity_id"].startswith(("scene.", "script.")) or d["integration"] == "template":
            if inhalt_unbekannt(d):
                e["u"] = 1
        eintrag["entitaeten"].append(e)
    for ziel in aus.values():
        ziel["geraete"] = sorted(ziel["geraete"].values(), key=lambda g: (not g["id"], g["name"].casefold()))
        for g in ziel["geraete"]:
            g["entitaeten"].sort(key=lambda e: e["n"].casefold())
    return {"integrationen": aus, "arten": list(schalten.DIENSTE), "strom": _strom_sensoren(w.cfg.get("strom") or {})}


def _strom_sensoren(c: dict) -> list[str]:
    """Liest der Stromüberschuss immer, auch wenn sie auf „Verboten“ stehen."""
    return sorted({v for v in c.values() if isinstance(v, str) and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", v)})


def mitlesen(w, senden: Callable[[str, dict], None], uhr: Callable[[], float] = time.monotonic) -> None:
    """Schickt Ereignisse, bis senden() eine Ausnahme wirft (Seite geschlossen): „einstellungen“ (freigaben.json), „liste“,
    „zustand“ ({entity_id: Zustand}), „verbindung“ ({"verbunden": …}) und „ping“."""
    post: queue.SimpleQueue = queue.SimpleQueue()
    namen: dict[str, str] = {}
    neu: dict[str, str] = {}                # geänderte Zustände, noch nicht geschickt
    start = uhr()
    liste_ab: float | None = None           # wann die Liste neu gelesen wird
    liste_spaetestens = neu_seit = letztes = start
    stand, verbunden = None, None

    def verbindung(ja: bool):
        nonlocal verbunden
        if verbunden is not ja:
            verbunden = ja
            senden("verbindung", {"verbunden": ja})

    aufhoeren = w.live().mithoeren((*REGISTER_MELDUNGEN, ZUSTAENDE), post.put)
    try:
        while True:
            u = w.freigaben.uebersicht()
            if u["stand"] != stand:
                stand = u["stand"]
                senden("einstellungen", u)
            jetzt = uhr()
            faellig = [t for t in (min(liste_ab, liste_spaetestens) if liste_ab is not None else None, neu_seit + SAMMELN_S if neu else None) if t is not None]
            try:
                m = post.get(timeout=max(0.001, min([BLICK_S, *(t - jetzt for t in faellig)])))
            except queue.Empty:
                m = None
            jetzt, war_leer = uhr(), not neu
            if m and m["art"] == "getrennt":
                verbindung(False)
            elif m and _braucht_liste(m, namen, neu):
                if liste_ab is None:
                    liste_spaetestens = jetzt + HOECHSTENS_S
                liste_ab = jetzt if m["art"] == "verbunden" else jetzt + SAMMELN_S
            if war_leer:
                neu_seit = jetzt
            if liste_ab is not None and jetzt >= min(liste_ab, liste_spaetestens):
                liste_ab = None
                try:
                    daten = liste(w)
                except Exception as e:  # noqa: BLE001 – Home Assistant startet gerade neu
                    log.info("Geräteliste für die Freigaben nicht lesbar: %s", e)
                    verbindung(False)
                    liste_ab = liste_spaetestens = uhr() + NOCHMAL_S
                else:
                    namen = {e["e"]: e["n"] for i in daten["integrationen"].values() for g in i["geraete"] for e in g["entitaeten"]}
                    neu.clear()
                    senden("liste", daten)
                    verbindung(True)
            elif neu and jetzt >= neu_seit + SAMMELN_S:
                senden("zustand", dict(neu))
                neu.clear()
            if verbunden is None and jetzt > start + NOCHMAL_S:
                verbindung(False)
            if jetzt - letztes > LEBENSZEICHEN_S:       # merkt auch, wenn die Seite zu ist
                letztes = jetzt
                senden("ping", {})
    finally:
        aufhoeren()


def _braucht_liste(m: dict, namen: dict[str, str], neu: dict[str, str]) -> bool:
    """Bei Zustandsmeldungen reicht meist der neue Zustand (kommt nach neu). Neue, gelöschte und umbenannte Entitäten brauchen
    die ganze Liste."""
    d = m.get("daten") if m["art"] == "meldung" else None
    if isinstance(d, list) and all(isinstance(x, dict) and x.get("type") is None for x in d):
        return False        # config_entries/subscribe schickt beim Anmelden einmal alles, was es schon gibt
    if not isinstance(d, dict) or d.get("event_type") != "state_changed":
        return True
    d = d.get("data") or {}
    e, alt, jetzt = d.get("entity_id"), d.get("old_state"), d.get("new_state")
    if not alt or not jetzt or e not in namen:
        return True
    if (jetzt.get("attributes") or {}).get("friendly_name", namen[e]) != namen[e]:
        return True
    if alt.get("state") != jetzt.get("state"):
        neu[e] = jetzt.get("state")
    return False
