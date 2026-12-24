"""Zweites nachgebautes Haus, mit Absicht ganz anders als haus_nachbau.py: Wohnung ohne Gruppen und Etagen, andere Abkürzungen
(„ArbZi“, „AZ“), andere Hersteller-Vorsilben („Shelly“, „Zigbee“), echte Ventilatoren, viele Heizungen und Aliase aus
Home Assistant. Zeigt, ob das Schalten nur auf ein Haus zugeschnitten ist."""
from __future__ import annotations

try:
    from .haus_nachbau import Haus, auf
except ImportError:     # aus messen_schalten.py, ohne Paket
    from haus_nachbau import Haus, auf

_LISTE = [  # entity_id, Name, Bereich, Aliase des Geräts
    ("light.a1", "Shelly ArbZi Regal", "Arbeitszimmer", ()), ("light.a2", "Shelly ArbZi Decke", "Arbeitszimmer", ()),
    ("light.s1", "Papierball", "Stube", ("Mondlampe",)), ("light.s2", "Leseecke", "Stube", ()), ("light.s3", "Decke", "Stube", ()),
    ("light.d1", "Shelly Diele Spots", "Diele", ()), ("light.k1", "Unterschrank", "Kochnische", ()),
    ("light.k2", "Dunsthaube Licht", "Kochnische", ()), ("light.b1", "Balkon Girlande", "Balkon", ()),
    ("light.g1", "GäZi Bettlicht", "Gästezimmer", ()),
    ("switch.p1", "Zigbee Aquarium", "Stube", ()), ("switch.p2", "Zigbee Drucker", "Arbeitszimmer", ()),
    ("switch.p3", "Zigbee Luftentfeuchter", "Vorratsraum", ()), ("switch.p4", "Zigbee Waschtrockner", "Vorratsraum", ()),
    ("switch.p5", "Zigbee Router", "Diele", ()), ("switch.p6", "Teekocher", "Kochnische", ()),
    ("fan.f1", "Turmlüfter", "Gästezimmer", ()), ("fan.f2", "Standventilator", "Arbeitszimmer", ()),
    ("media_player.m1", "Leinwand Beamer", "Stube", ("Kino",)), ("media_player.m2", "Lautsprecher Kochnische", "Kochnische", ()),
    ("media_player.m3", "Lautsprecher Stube", "Stube", ()),
    ("cover.c1", "Markise", "Balkon", ()), ("cover.c2", "Stube Jalousie Süd", "Stube", ()), ("cover.c3", "Stube Jalousie West", "Stube", ()),
    ("cover.c4", "AZ Rollo", "Arbeitszimmer", ()), ("cover.c5", "Gästezimmer Rollo", "Gästezimmer", ()),
    ("climate.h1", "Heizkörper Stube", "Stube", ()), ("climate.h2", "Heizkörper Arbeitszimmer", "Arbeitszimmer", ()),
    ("climate.h3", "Heizkörper Gästezimmer", "Gästezimmer", ()),
    ("scene.z1", "Filmabend", "Stube", ()), ("scene.z2", "Gemütlich", "Stube", ()),
]
RAUM_ALIASE = {"Stube": ["Wohnzimmer"], "Kochnische": ["Küche"], "Vorratsraum": ["Kammer"]}


class HausZwei(Haus):
    GERAETE = [{"entity_id": e, "name": n, "zustand": "", "bereich": b, "etage": "", "mitglieder": [], "klasse": "",
                "aliase": list(a), "bereich_aliase": RAUM_ALIASE.get(b, [])} for e, n, b, a in _LISTE]
    NAMEN = {g["entity_id"]: g["name"] for g in GERAETE}
    RAUM = {g["entity_id"]: g["bereich"] for g in GERAETE}
    MITGLIEDER, WEG = {}, set()


def im(art, *raeume, ausser=()):
    return [e for e, r in HausZwei.RAUM.items() if e.startswith(art + ".") and e not in ausser and (not raeume or r in raeume)]


ZWEI = [    # festgelegt, bevor der Code von Listen auf echte Namen umgestellt wurde; es zählt der erste Lauf
    ("einfach", "Licht im Arbeitszimmer aus", auf("off", *im("light", "Arbeitszimmer"))),
    ("einfach", "Mach in der Diele das Licht an", auf("on", "light.d1")),
    ("einfach", "Aquarium aus", auf("off", "switch.p1")),
    ("einfach", "Schalte den Luftentfeuchter ein", auf("on", "switch.p3")),
    ("einfach", "Fahr die Markise raus", auf("open", "cover.c1")),
    ("einfach", "Rollo im Gästezimmer runter", auf("closed", "cover.c5")),
    ("einfach", "Drucker an", auf("on", "switch.p2")),
    ("einfach", "Dimm die Leseecke auf 25 Prozent", auf("25", "light.s2")),
    ("einfach", "Mach den Turmlüfter an", auf("on", "fan.f1")),
    ("einfach", "Teekocher ausschalten", auf("off", "switch.p6")),
    ("einfach", "Aktiviere die Szene Filmabend", auf("on", "scene.z1")),
    ("name", "Mach das Regallicht im Arbeitszimmer aus", auf("off", "light.a1")),
    ("name", "Schalte das Deckenlicht in der Stube aus", auf("off", "light.s3")),
    ("name", "Mach die westliche Jalousie in der Stube zu", auf("closed", "cover.c3")),
    ("name", "Bettlicht im Gästezimmer an", auf("on", "light.g1")),
    ("name", "Beamer aus", auf("off", "media_player.m1")),
    ("alias", "Mach die Mondlampe aus", auf("off", "light.s1")),
    ("alias", "Licht im Wohnzimmer aus", auf("off", *im("light", "Stube"))),
    ("alias", "Kino ausschalten", auf("off", "media_player.m1")),
    ("alias", "Mach in der Küche das Licht an", auf("on", *im("light", "Kochnische"))),
    ("alias", "Alle Jalousien im Wohnzimmer hoch", auf("open", "cover.c2", "cover.c3")),
    ("ausnahme", "Alle Lichter in der Stube aus, außer der Leseecke", auf("off", *im("light", "Stube", ausser=["light.s2"]))),
    ("ausnahme", "Im Wohnzimmer alle Lampen aus, nur die Mondlampe nicht", auf("off", *im("light", "Stube", ausser=["light.s1"]))),
    ("ausnahme", "Mach im Arbeitszimmer das Licht aus, aber lass das Regal an", auf("off", "light.a2")),
    ("mehrere", "Drucker aus und Licht in der Diele an", {**auf("off", "switch.p2"), **auf("on", "light.d1")}),
    ("mehrere", "Aquarium und Teekocher aus", auf("off", "switch.p1", "switch.p6")),
    ("mehrere", "Mach die Markise rein und die Girlande an", {**auf("closed", "cover.c1"), **auf("on", "light.b1")}),
    ("heikel", "Stell die Heizung im Arbeitszimmer auf 20 Grad", {"?": "", **auf("20", "climate.h2")}),
    ("heikel", "Alle Lichter in der Wohnung aus", {"?": "", **auf("off", *im("light"))}),
    ("nichts", "Lass den Beamer an", {}),
]
