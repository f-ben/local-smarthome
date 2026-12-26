"""Nachgebautes Haus für Tests und Messung (tests/messen_schalten.py). Es wird nichts Echtes geschaltet.

Die Namen sind erfunden, die Eigenheiten echt: Hue-Räume sind Gruppen, die ihre Lampen enthalten; Namen sind abgekürzt,
zusammengeschrieben und vertippt; Rollos liegen im falschen Bereich; Räume gibt es doppelt („Esszimmer“ und „Essbereich“);
manche Geräte sind nicht erreichbar oder haben keinen Bereich."""
from __future__ import annotations

import json
import re

import httpx

from assistent import nachpruefen

OG, EG = "Obergeschoss", "Erdgeschoss"
ETAGEN = {"Badezimmer": OG, "Schlafzimmer": OG, "Kinderzimmer 1": OG, "Kinderzimmer 2": OG, "Flur oben": OG, "Büro": EG,
          "Essbereich": EG, "Esszimmer": EG, "Flur": EG, "Gäste WC": EG, "Hauswirtschaftsraum": EG, "Küche": EG,
          "Wohnzimmer": EG, "Wohnbereich": EG, "Garten": "Garten", "Terrasse": "Garten"}
_LISTE = [  # entity_id, Name, Bereich, Mitglieder
    ("light.wohnzimmer", "Wohnzimmer", "Wohnzimmer", ("light.wozi_stehpampe", "light.deckewohn", "light.sofa1", "light.sofa2")),
    ("light.wozi_stehpampe", "WoZi Stehpampe", "Wohnzimmer", ()), ("light.deckewohn", "DeckeWohn", "Wohnzimmer", ()),
    ("light.sofa1", "Sofa1", "Wohnzimmer", ()), ("light.sofa2", "Sofa2", "Wohnzimmer", ()),
    ("light.essbereich", "Essbereich", "Essbereich", ("light.deckeesslinks", "light.deckeessrechts")),
    ("light.deckeesslinks", "DeckeEssLinks", "Essbereich", ()), ("light.deckeessrechts", "DeckeEssRechts", "Essbereich", ()),
    ("light.kuche", "Küche", "Küche", ("light.deckekuche",)), ("light.deckekuche", "DeckeKuche", "Küche", ()),
    ("light.wohnbereich", "Wohnbereich", "Wohnbereich", ("light.wozi_stehpampe", "light.deckewohn", "light.deckeesslinks",
                                                         "light.deckeessrechts", "light.deckekuche")),
    ("light.badezimmer", "Badezimmer", "Badezimmer", ("light.badstrip1", "light.badstrip2", "light.spiegel")),
    ("light.badstrip1", "Badstrip1", "Badezimmer", ()), ("light.badstrip2", "Badstrip2", "Badezimmer", ()),
    ("light.spiegel", "Kleine Spiegellampe", "Badezimmer", ()),
    ("light.buro", "Büro", "Büro", ("light.buro_deckenlampe", "light.schreibtisch")),
    ("light.buro_deckenlampe", "Büro Deckenlampe", "Büro", ()), ("light.schreibtisch", "Schreibtischlampe", "Büro", ()),
    ("light.schlafzimmer", "Schlafzimmer", "Schlafzimmer", ("light.schlazideck", "light.natila", "light.natire")),
    ("light.schlazideck", "SchlaziDeck", "Schlafzimmer", ()), ("light.natila", "Nachttisch links", "Schlafzimmer", ()),
    ("light.natire", "Nachttisch rechts", "Schlafzimmer", ()),
    ("light.flur", "Flur", "Flur", ("light.flur_eg",)), ("light.flur_eg", "Flur Erdgeschoss ", "Flur", ()),
    ("light.flur_oben", "Flur oben", "Flur oben", ("light.flur_og_vorne", "light.flur_og_hinten")),
    ("light.flur_og_vorne", "Flur OG vorne", "Flur oben", ()), ("light.flur_og_hinten", "Flur OG hinten", "Flur oben", ()),
    ("light.kind1", "Kind1 Decke", "Kinderzimmer 1", ()), ("light.kind2", "Kind2 Decke", "Kinderzimmer 2", ()),
    ("light.terrasse", "Terrasse", "Terrasse", ("light.terrasse_1", "light.terrasse_2")),
    ("light.terrasse_1", "Terrasse 1", "Terrasse", ()), ("light.terrasse_2", "Terrasse 2 bunt", "Terrasse", ()),
    ("switch.tasmota_1", "Tasmota_TV", "Wohnzimmer", ()), ("switch.weihnachtsbaum", "Weihnachtsbaum", "Wohnzimmer", ()),
    ("switch.deckenventilator", "deckenventilator", "Wohnzimmer", ()), ("switch.tasmota_2", "Tasmota_PC", "Büro", ()),
    ("switch.tasmota_3", "Tasmota_Spuelmaschine", "Küche", ()), ("switch.kaffee", "Kaffeemaschine", "Küche", ()),
    ("switch.tasmota_4", "Tasmota_Gefrierschrank", "Hauswirtschaftsraum", ()),
    ("switch.tasmota_5", "Tasmota_Umwaelzpumpe", "Hauswirtschaftsraum", ()),
    ("switch.brunnen", "Gartenbrunnen", "", ()), ("switch.echo_shuffle", "Echo Dot Shuffle", "", ()),
    ("cover.00111be99559ce", "00111BE99559CE", "", ()),
    ("cover.eg_buro_tur", "IP Rollladen EG Büro Tür", "Büro", ()), ("cover.eg_buro_fenster", "IP Rollladen EG Büro Fenster", "Büro", ()),
    ("cover.eg_esszimmer", "IP Rollladen EG Esszimmer", "Esszimmer", ()), ("cover.eg_kuche", "IP Rollladen EG Küche", "Küche", ()),
    ("cover.eg_wc", "IP Rollladen EG Gäste-WC", "Gäste WC", ()), ("cover.og_bad", "IP Rollladen OG Bad", "Badezimmer", ()),
    ("cover.og_schlaf_seite", "IP Rollladen OG Schlafzimmer Seite", "Schlafzimmer", ()),
    ("cover.og_schlaf_strasse", "IP Rollladen OG Schlafzimmer Straße", "Schlafzimmer", ()),
    ("cover.og_kind1", "IP Rollladen OG Kind1", "Kinderzimmer 1", ()), ("cover.og_kind2", "IP Rollladen OG Kind2", "Kinderzimmer 2", ()),
    ("cover.eg_wohnen_links", "IP Rollladen EG Wohnen Links", "Terrasse", ()),
    ("cover.eg_wohnen_mitte", "IP Rollladen EG Wohnen mitte", "Terrasse", ()),
    ("cover.eg_wohnen_rechts", "IP Rollladen EG Wohnen Rechts", "Terrasse", ()),
    ("cover.garage", "Garagentor", "", ()),
    ("climate.bad", "Heizung Bad", "Badezimmer", ()), ("climate.wohnen", "Thermostat Wohnzimmer", "Wohnzimmer", ()),
    ("climate.buro", "Thermostat Büro", "Büro", ()),
    ("scene.wz_entspannen", "Wohnzimmer Entspannen", "Wohnzimmer", ()), ("scene.wz_hell", "Wohnzimmer Hell", "Wohnzimmer", ()),
    ("scene.bad_entspannen", "Badezimmer Entspannen", "Badezimmer", ()), ("scene.flur_entspannen", "Flur Entspannen", "Flur", ()),
    ("scene.bad_nachtlicht", "Badezimmer Nachtlicht", "Badezimmer", ()), ("scene.flur_nachtlicht", "Flur Nachtlicht", "Flur", ()),
]
WEG = {"cover.00111be99559ce", "light.terrasse_1", "switch.echo_shuffle"}      # nicht erreichbar
GERAETE = [{"entity_id": e, "name": n, "zustand": "", "bereich": b, "etage": ETAGEN.get(b, ""), "mitglieder": list(m),
            "klasse": "garage" if e == "cover.garage" else ""} for e, n, b, m in _LISTE]
NAMEN = {g["entity_id"]: g["name"] for g in GERAETE}
RAUM = {g["entity_id"]: g["bereich"] for g in GERAETE}
MITGLIEDER = {g["entity_id"]: g["mitglieder"] for g in GERAETE if g["mitglieder"]}


def _moeglich(wert) -> tuple:
    """Erwarteter Zustand; ein Tupel heißt: jeder davon ist richtig."""
    return wert if isinstance(wert, tuple) else (wert,)


class Haus:
    """Nachbau von Home Assistant. stand: nur Einzelgeräte; Gruppen schalten ihre Mitglieder."""

    GERAETE, NAMEN, RAUM, MITGLIEDER, WEG = GERAETE, NAMEN, RAUM, MITGLIEDER, WEG      # ein anderes Haus: haus_zwei.py

    def __init__(self, erwartet=None):
        self.stand = {}
        for e in self.NAMEN:
            if e not in self.MITGLIEDER and not e.startswith("scene."):
                self.stand[e] = {"climate": "18", "cover": "half"}.get(e.split(".")[0], "on")
        for e, z in (erwartet or {}).items():
            z = _moeglich(z)[0]
            if e in self.stand and z not in ("off",) and not z.isdigit() and e.split(".")[0] in ("light", "switch", "fan", "media_player"):
                self.stand[e] = "off"
        self.anfang, self.beruehrt, self.gesendet, self.gefragt = dict(self.stand), set(), [], []
        self.merkmale: dict[str, dict] = {}     # Helligkeit, Farbe … wie Home Assistant sie danach meldet
        self.taub: set[str] = set()             # nehmen Befehle an und tun nichts, wie der Fire TV (24.12.2026)
        self.blicke = 0                         # so oft wurde nachgeprüft

    def geraete(self) -> list[dict]:
        return [dict(g, zustand="unavailable" if g["entity_id"] in self.WEG else self.stand.get(g["entity_id"], "on")) for g in self.GERAETE]

    def zustaende(self, ids) -> list[dict]:
        """Einzelne Geräte so, wie Home Assistant sie meldet (Template aus nachpruefen.vorlage)."""
        aus = []
        for g in self.geraete():
            e, z = g["entity_id"], g["zustand"]
            if e not in ids:
                continue
            art = e.split(".")[0]
            m = {"brightness": 128, "color_mode": "color_temp", "color_temp_kelvin": 2732, "supported_color_modes": ["color_temp", "xy"]} \
                if art == "light" and z not in ("off", "unavailable") else {}
            if art == "cover":
                m = {"current_position": {"open": 100, "closed": 0, "half": 50, "?": 50}.get(z, int(z) if z.isdigit() else 50)}
                z = z if z in ("open", "closed", "unavailable") else "open"
            elif art == "climate":
                m, z = {"temperature": float(z) if z.replace(".", "").isdigit() else 18.0}, "off" if z == "off" else "heat"
            elif z not in ("off", "unavailable"):
                z = "on"
            aus.append({"entity_id": e, "zustand": z, **m, **(self.merkmale.get(e, {}) if z not in ("off", "unavailable") else {})})
        return aus

    def _merken(self, e: str, daten: dict) -> None:
        alt = self.merkmale.get(e, {})
        m = {k: v for k, v in alt.items() if k == "brightness"}
        if "brightness_pct" in daten:
            m["brightness"] = round(daten["brightness_pct"] * 2.55)
        if "brightness_step_pct" in daten:
            m["brightness"] = max(0, min(255, round(alt.get("brightness", 128) + daten["brightness_step_pct"] * 2.55)))
        if "color_temp_kelvin" in daten:
            m.update(color_mode="color_temp", color_temp_kelvin=daten["color_temp_kelvin"])
        if "color_name" in daten:
            ton = {"white": [0, 0]}.get(daten["color_name"]) or [nachpruefen._FARBTON[daten["color_name"]], 90]
            m.update(color_mode="xy", color_temp_kelvin=None, hs_color=ton)
        if "percentage" in daten:
            m["percentage"] = daten["percentage"]
        self.merkmale[e] = {**alt, **m}

    def dienst(self, domain, dienst, daten):
        self.gesendet.append((f"{domain}.{dienst}", daten))
        ids = daten.get("entity_id") or []
        for e in [ids] if isinstance(ids, str) else ids:
            if e.split(".")[0] != domain:
                continue
            for x in self.MITGLIEDER.get(e) or [e]:
                if x in self.WEG:
                    continue
                self.beruehrt.add(x)
                if x in self.taub:
                    continue
                self._merken(x, daten)
                if x not in self.stand:     # Szene
                    continue
                if dienst == "turn_on":
                    wert = next((v for k, v in daten.items() if k != "entity_id"), "on")
                    self.stand[x] = str(wert)
                elif dienst in ("set_temperature", "set_cover_position"):
                    self.stand[x] = str(daten.get("temperature", daten.get("position")))
                else:
                    self.stand[x] = {"turn_off": "off", "close_cover": "closed", "open_cover": "open"}.get(dienst, "?")

    def http(self, req: httpx.Request) -> httpx.Response:
        pfad = req.url.path
        body = json.loads(req.content or b"{}")
        if pfad.startswith("/api/states/"):
            z = {g["entity_id"]: g["zustand"] for g in self.geraete()}.get(pfad.rsplit("/", 1)[1])
            return httpx.Response(200, json={"state": z}) if z is not None else httpx.Response(404, json={})
        if pfad == "/api/template" and "current_position" in body["template"]:
            self.blicke += 1
            return httpx.Response(200, text=json.dumps(self.zustaende(json.loads(re.search(r"for e in (\[.*?\])", body["template"])[1]))))
        if pfad == "/api/template":
            return httpx.Response(200, headers={"content-type": "text/plain"}, text=json.dumps(self.geraete()))
        if pfad == "/api/conversation/process":
            self.gefragt.append(body["text"])
            return httpx.Response(200, json=self.assist(body["text"]))
        if pfad.startswith("/api/services/"):
            _, _, _, domain, dienst = pfad.split("/")
            self.dienst(domain, dienst, body)
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={})

    def assist(self, satz: str) -> dict:
        """Einfacher Assist: ein Raum oder ein genauer Gerätename, keine Ausnahmen (so auch Bens HA, 24.12.2026)."""
        t = satz.lower()

        def antwort(typ, text, daten=None):
            return {"response": {"response_type": typ, "data": daten or {}, "speech": {"plain": {"speech": text}}}}
        nein = antwort("error", "Das habe ich leider nicht verstanden.", {"code": "no_valid_targets"})
        if re.search(r"\b(außer|ausser|aber|ohne|bis auf|nicht)\b", t):
            return nein
        ziele = [e for e in sorted(self.NAMEN, key=lambda x: -len(self.NAMEN[x])) if re.search(rf"\b{re.escape(self.NAMEN[e].strip().lower())}\b", t)
                 and self.NAMEN[e] not in self.RAUM.values()][:1]
        if not ziele:
            t = re.sub(r"\bbad\b", "badezimmer", t)
            raeume = sorted({b for b in self.RAUM.values() if b and re.search(rf"\b{re.escape(b.lower())}\b", t)}, key=len, reverse=True)
            art = ("light" if re.search(r"licht|lampe|beleuchtung", t) else "cover" if re.search(r"rollo|rollladen|rollläden", t) else
                   "climate" if "heizung" in t else None)
            if not art or not (raeume or re.search(r"\balle\b", t)):
                return nein
            ziele = [e for e in self.NAMEN if e.startswith(art + ".") and (not raeume or self.RAUM[e] == raeume[0])]
        if not ziele:
            return nein
        art = ziele[0].split(".")[0]
        zahl = re.search(r"(\d+)\s*(%|prozent|grad)", t)
        if re.match(r"\s*(welche|ist|sind|wie)\b", t):
            return antwort("query_answer", ", ".join(self.NAMEN[e] for e in ziele if self.stand.get(e) == "on") or "Keine")
        if art == "climate" and zahl:
            self.dienst(art, "set_temperature", {"entity_id": ziele, "temperature": int(zahl[1])})
        elif art == "cover":
            self.dienst(art, "close_cover" if re.search(r"schließ|zu\b|runter", t) else "open_cover", {"entity_id": ziele})
        elif zahl:
            self.dienst(art, "turn_on", {"entity_id": ziele, "brightness_pct": int(zahl[1])})
        elif re.search(r"\b(aus|ausschalten)\b", t):
            self.dienst(art, "turn_off", {"entity_id": ziele})
        elif re.search(r"\b(an|ein|einschalten|aktiviere)\b", t):
            self.dienst(art, "turn_on", {"entity_id": ziele})
        else:
            return nein
        return antwort("action_done", "Erledigt", {"success": [{"name": self.NAMEN[e], "type": "entity", "id": e} for e in ziele]})

    def ergebnis(self, erwartet) -> tuple[bool, bool]:
        """(Endstand richtig, dabei auch nichts anderes angefasst)"""
        geaendert = {e: s for e, s in self.stand.items() if s != self.anfang[e]}
        soll = {e: z for e, z in erwartet.items() if e in self.stand}
        szenen = {e for e in erwartet if e.startswith("scene.")}
        richtig = geaendert.keys() == soll.keys() and all(geaendert[e] in _moeglich(z) for e, z in soll.items()) and szenen == {e for e in self.beruehrt if e.startswith("scene.")}
        return richtig, richtig and self.beruehrt <= set(erwartet)


def alle(art, *raeume, ausser=()):
    return [e for e in NAMEN if e.startswith(art + ".") and e not in MITGLIEDER and e not in WEG and e not in ausser
            and (not raeume or RAUM[e] in raeume)]


def auf(wert, *ids):
    return dict.fromkeys(ids, wert)


WOHNROLLOS = ("cover.eg_wohnen_links", "cover.eg_wohnen_mitte", "cover.eg_wohnen_rechts")
ROLLOS = [e for e in alle("cover") if e != "cover.garage"]

# Gruppe, Satz, erwartete Änderungen. FRAGE: Bei „?“ muss das Programm erst nachfragen (danach kommt „Ja“).
UEBEN = [   # an diesen Sätzen darf der Prompt verbessert werden
    ("einfach", "Licht im Büro aus", auf("off", *alle("light", "Büro"))),
    ("einfach", "Mach das Licht im Flur an", auf("on", "light.flur_eg")),
    ("einfach", "Dimme die Stehlampe auf 30 Prozent", auf("30", "light.wozi_stehpampe")),
    ("einfach", "Schalte die Kaffeemaschine aus", auf("off", "switch.kaffee")),
    ("einfach", "Mach die Rollos im Wohnzimmer zu", auf("closed", *WOHNROLLOS)),
    ("einfach", "Stell die Heizung im Bad auf 21 Grad", {"?": "", **auf("21", "climate.bad")}),
    ("ausnahme", "Schalte im Badezimmer alle Lampen aus, aber lass die kleine Spiegellampe an.",
     auf("off", "light.badstrip1", "light.badstrip2")),
    ("ausnahme", "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe", auf("off", "light.deckewohn", "light.sofa1", "light.sofa2")),
    ("ausnahme", "Mach alle Lichter im ganzen Haus aus, nur im Büro nicht",
     {"?": "", **auf("off", *alle("light", ausser=alle("light", "Büro")))}),
    ("ausnahme", "Mach im Schlafzimmer das Licht aus, aber lass die linke Nachttischlampe an",
     auf("off", "light.schlazideck", "light.natire")),
    ("mehrere", "Mach das Licht im Flur und in der Küche aus", auf("off", "light.flur_eg", "light.deckekuche")),
    ("mehrere", "Schalte im Wohnzimmer die Stehlampe und den Weihnachtsbaum aus", auf("off", "light.wozi_stehpampe", "switch.weihnachtsbaum")),
    ("mehrere", "Licht im Bad aus und im Büro an", {**auf("off", *alle("light", "Badezimmer")), **auf("on", *alle("light", "Büro"))}),
    ("mehrere", "Kaffeemaschine und Küchenlicht aus", auf("off", "switch.kaffee", "light.deckekuche")),
    ("frage", "Welche Lampen sind im Wohnzimmer noch an?", {}),
]

NEU = [     # vor der Arbeit am Prompt festgelegt; erste Messung 31/36, danach wurden daran Fehler im Programm behoben
    ("einfach", "Mach in der Küche das Licht an", auf("on", "light.deckekuche")),
    ("einfach", "Rollo im Bad runter", auf("closed", "cover.og_bad")),
    ("einfach", "Fernseher aus", auf("off", "switch.tasmota_1")),
    ("einfach", "Mach mal den Ventilator an", auf("on", "switch.deckenventilator")),
    ("einfach", "Schalt den PC im Büro aus", auf("off", "switch.tasmota_2")),
    ("einfach", "Licht im Esszimmer auf 40 Prozent", auf("40", *alle("light", "Essbereich"))),
    ("einfach", "Öffne die Rollläden im Schlafzimmer", auf("open", *alle("cover", "Schlafzimmer"))),
    ("einfach", "Knips die Schreibtischlampe aus", auf("off", "light.schreibtisch")),
    ("einfach", "Aktiviere die Szene Entspannen im Wohnzimmer", auf("on", "scene.wz_entspannen")),
    ("einfach", "Spülmaschine ausschalten", auf("off", "switch.tasmota_3")),
    ("einfach", "Fahr das Rollo im Gästeklo hoch", auf("open", "cover.eg_wc")),
    ("einfach", "Mach die Rollos in der Küche halb zu", auf("50", "cover.eg_kuche")),
    ("einfach", "Schalte den Gartenbrunnen ein", auf("on", "switch.brunnen")),
    ("einfach", "Mach das Wohnzimmerlicht blau", auf("blue", *alle("light", "Wohnzimmer"))),
    ("name", "Mach die Deckenlampe im Wohnzimmer aus", auf("off", "light.deckewohn")),
    ("name", "Schalte die Sofalampen aus", auf("off", "light.sofa1", "light.sofa2")),
    ("name", "Mach das linke Rollo im Wohnzimmer zu", auf("closed", "cover.eg_wohnen_links")),
    ("name", "Das hintere Licht oben im Flur bitte aus", auf("off", "light.flur_og_hinten")),
    ("name", "Schalte die rechte Lampe über dem Esstisch aus", auf("off", "light.deckeessrechts")),
    ("ausnahme", "Mach im Wohnzimmer das Licht aus, bloß die Sofalampen nicht", auf("off", "light.wozi_stehpampe", "light.deckewohn")),
    ("ausnahme", "Alle Rollos im Obergeschoss runter, außer im Bad", auf("closed", *[e for e in ROLLOS if e.startswith("cover.og") and e != "cover.og_bad"])),
    ("ausnahme", "Im Büro soll nur die Schreibtischlampe an bleiben, den Rest vom Licht ausmachen", auf("off", "light.buro_deckenlampe")),
    ("ausnahme", "Alles Licht im Haus aus bis auf die Stehlampe", {"?": "", **auf("off", *alle("light", ausser=("light.wozi_stehpampe",)))}),
    ("ausnahme", "Schließ die Rollos im Wohnzimmer, aber das mittlere soll offen bleiben",
     auf("closed", "cover.eg_wohnen_links", "cover.eg_wohnen_rechts")),
    ("ausnahme", "Im Bad Licht aus, aber der Spiegel bleibt an", auf("off", "light.badstrip1", "light.badstrip2")),
    ("mehrere", "Mach das Licht im Schlafzimmer aus und die Rollos runter",
     {**auf("off", *alle("light", "Schlafzimmer")), **auf("closed", *alle("cover", "Schlafzimmer"))}),
    ("mehrere", "Fernseher und Weihnachtsbaum aus", auf("off", "switch.tasmota_1", "switch.weihnachtsbaum")),
    ("mehrere", "Licht in beiden Kinderzimmern aus", auf("off", "light.kind1", "light.kind2")),
    ("mehrere", "Rollos in Küche und Büro hoch", auf("open", "cover.eg_kuche", "cover.eg_buro_tur", "cover.eg_buro_fenster")),
    ("mehrere", "Mach im Bad das Licht aus und stell es im Flur auf 20 Prozent",
     {**auf("off", *alle("light", "Badezimmer")), **auf("20", "light.flur_eg")}),
    ("mehrere", "Stehlampe an, Deckenlampe im Wohnzimmer aus", {**auf("on", "light.wozi_stehpampe"), **auf("off", "light.deckewohn")}),
    ("heikel", "Mach alle Rollos zu", {"?": "", **auf("closed", *ROLLOS)}),
    ("heikel", "Mach das Garagentor auf", {"?": "", **auf("open", "cover.garage")}),
    ("nichts", "Ist das Licht im Büro noch an?", {}),
    ("nichts", "Schalte die Lavalampe im Keller ein", {}),
    ("nichts", "Mach das Licht im Bad lieber nicht aus", {}),
]

UM = [      # umschalten: was im Haus anfangs an ist, soll aus, und umgekehrt (26.12.2026)
    ("um", "Licht im Büro umschalten", auf("off", *alle("light", "Büro"))),
    ("um", "Licht im Büro umschalten", auf("on", *alle("light", "Büro"))),
    ("um", "Schalte das Licht im Bad um", auf("off", *alle("light", "Badezimmer"))),
    ("um", "Kannst du bitte die Stehlampe umschalten?", auf("on", "light.wozi_stehpampe")),
    ("um", "Schalt mal die Kaffeemaschine um", auf("off", "switch.kaffee")),
    ("um", "Deckenlampe im Wohnzimmer umschalten", auf("off", "light.deckewohn")),
    ("um", "Kaffeemaschine und Weihnachtsbaum umschalten", {**auf("on", "switch.kaffee"), **auf("off", "switch.weihnachtsbaum")}),
    ("um", "Schalte das Licht im Flur und in der Küche um", auf("off", "light.flur_eg", "light.deckekuche")),
    ("um", "Im Schlafzimmer alle Lampen umschalten", auf("on", *alle("light", "Schlafzimmer"))),
    ("um", "Schalte das Licht im Büro um und sag mir, wie das Wetter wird", auf("off", *alle("light", "Büro"))),
]

FRISCH = [  # festgelegt, bevor die Fehler aus NEU behoben wurden; nur für die Schlussmessung, nie zum Verbessern
    ("einfach", "Kannst du bitte das Licht im Schlafzimmer ausmachen?", auf("off", *alle("light", "Schlafzimmer"))),
    ("einfach", "Terrassenlicht an", auf("on", *alle("light", "Terrasse"))),
    ("einfach", "Computer aus", auf("off", "switch.tasmota_2")),
    ("einfach", "Schalte die Umwälzpumpe ab", auf("off", "switch.tasmota_5")),
    ("einfach", "Badlicht auf 10 Prozent dimmen", auf("10", *alle("light", "Badezimmer"))),
    ("einfach", "Zieh die Rollos im Büro hoch", auf("open", "cover.eg_buro_tur", "cover.eg_buro_fenster")),
    ("einfach", "Mach es im Flur hell", auf(("on", "100"), "light.flur_eg")),     # einschalten oder volle Helligkeit, beides ist gemeint
    ("einfach", "Mach die Szene Nachtlicht im Flur an", auf("on", "scene.flur_nachtlicht")),
    ("einfach", "Stell die Farben auf Entspannung im Bad ein", auf("on", "scene.bad_entspannen")),
    ("einfach", "Stell die Farben im Bad auf etwas Entspanntes ein", auf("on", "scene.bad_entspannen")),
    ("einfach", "Rollo im Esszimmer auf 30 Prozent", auf("30", "cover.eg_esszimmer")),
    ("einfach", "Alle Lampen im Badezimmer an", auf("on", *alle("light", "Badezimmer"))),
    ("name", "Mach das Bürofenster-Rollo zu", auf("closed", "cover.eg_buro_fenster")),
    ("name", "Deckenlicht im Schlafzimmer aus", auf("off", "light.schlazideck")),
    ("name", "Beide Nachttischlampen aus", auf("off", "light.natila", "light.natire")),
    ("name", "Schalte die vordere Lampe im Flur oben an", auf("on", "light.flur_og_vorne")),
    ("name", "Dimm die linke Lampe im Essbereich auf 60 Prozent", auf("60", "light.deckeesslinks")),
    ("name", "Mach das Rollo zur Straße im Schlafzimmer runter", auf("closed", "cover.og_schlaf_strasse")),
    ("ausnahme", "Alle Lichter im Badezimmer aus, nur die Spiegellampe nicht", auf("off", "light.badstrip1", "light.badstrip2")),
    ("ausnahme", "Mach unten alle Rollos zu, aber nicht in der Küche",
     auf("closed", "cover.eg_buro_tur", "cover.eg_buro_fenster", "cover.eg_esszimmer", "cover.eg_wc", *WOHNROLLOS)),
    ("ausnahme", "Im Schlafzimmer alle Lampen bis auf die Deckenlampe ausschalten", auf("off", "light.natila", "light.natire")),
    ("ausnahme", "Wohnzimmer Licht aus, die Deckenlampe kann an bleiben", auf("off", "light.wozi_stehpampe", "light.sofa1", "light.sofa2")),
    ("ausnahme", "Rollos im Schlafzimmer zu, außer an der Seite", auf("closed", "cover.og_schlaf_strasse")),
    ("mehrere", "Mach das Licht in der Küche, im Flur und im Büro aus", auf("off", "light.deckekuche", "light.flur_eg", *alle("light", "Büro"))),
    ("mehrere", "Kaffeemaschine an und Küchenlicht auf 50 Prozent", {**auf("on", "switch.kaffee"), **auf("50", "light.deckekuche")}),
    ("mehrere", "Rollo im Bad zu und Licht im Bad an", {**auf("closed", "cover.og_bad"), **auf("on", *alle("light", "Badezimmer"))}),
    ("mehrere", "Schalte Fernseher, Stehlampe und Ventilator aus", auf("off", "switch.tasmota_1", "light.wozi_stehpampe", "switch.deckenventilator")),
    ("heikel", "Alles Licht aus", {"?": "", **auf("off", *alle("light"))}),
    ("heikel", "Stell die Heizung im Büro auf 19 Grad", {"?": "", **auf("19", "climate.buro")}),
    ("nichts", "Lass das Licht im Wohnzimmer ruhig an", {}),
    ("nichts", "Ich habe gestern im Bad eine neue Lampe aufgehängt", {}),
    ("nichts", "Mach das Radio im Bad an", {}),
]
