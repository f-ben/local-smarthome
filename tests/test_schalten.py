"""Schalten in Version 2, Programmteil ohne KI: Namen auflösen, Gruppen, Ausnahmen, prüfen (assistent/schalten.py)."""
from __future__ import annotations

import pytest

from assistent import schalten
from assistent.schalten import SchaltFehler, nur_schalten, planen

from .haus_nachbau import FRISCH, NEU, UEBEN, Haus

AUS, AN, ZU, HOCH = "turn_off", "turn_on", "close_cover", "open_cover"


def A(domain, dienst, bereiche=(), geraete=(), alle=False, ausser=(), **werte):
    return {"domain": domain, "dienst": dienst, "bereiche": list(bereiche), "geraete": list(geraete), "alle": alle,
            "ausser": list(ausser), "werte": werte}


# Satz → was eine gute KI liefern soll. Namen so wie gesagt, nicht wie im Haus.
IDEAL = {
    "Licht im Büro aus": [A("light", AUS, ["Büro"], alle=True)],
    "Mach das Licht im Flur an": [A("light", AN, ["Flur"], alle=True)],
    "Dimme die Stehlampe auf 30 Prozent": [A("light", AN, geraete=["Stehlampe"], brightness_pct=30)],
    "Schalte die Kaffeemaschine aus": [A("switch", AUS, geraete=["Kaffeemaschine"])],
    "Mach die Rollos im Wohnzimmer zu": [A("cover", ZU, ["Wohnzimmer"], alle=True)],
    "Stell die Heizung im Bad auf 21 Grad": [A("climate", "set_temperature", ["Bad"], alle=True, temperature=21)],
    "Schalte im Badezimmer alle Lampen aus, aber lass die kleine Spiegellampe an.":
        [A("light", AUS, ["Badezimmer"], alle=True, ausser=["kleine Spiegellampe"])],
    "Mach im Wohnzimmer alle Lichter aus außer der Stehlampe": [A("light", AUS, ["Wohnzimmer"], alle=True, ausser=["Stehlampe"])],
    "Mach alle Lichter im ganzen Haus aus, nur im Büro nicht": [A("light", AUS, alle=True, ausser=["Büro"])],
    "Mach im Schlafzimmer das Licht aus, aber lass die linke Nachttischlampe an":
        [A("light", AUS, ["Schlafzimmer"], alle=True, ausser=["linke Nachttischlampe"])],
    "Mach das Licht im Flur und in der Küche aus": [A("light", AUS, ["Flur", "Küche"], alle=True)],
    "Schalte im Wohnzimmer die Stehlampe und den Weihnachtsbaum aus": [A("light", AUS, ["Wohnzimmer"], ["Stehlampe", "Weihnachtsbaum"])],
    "Licht im Bad aus und im Büro an": [A("light", AUS, ["Badezimmer"], alle=True), A("light", AN, ["Büro"], alle=True)],
    "Kaffeemaschine und Küchenlicht aus": [A("switch", AUS, geraete=["Kaffeemaschine"]), A("light", AUS, geraete=["Küchenlicht"])],
    "Mach in der Küche das Licht an": [A("light", AN, ["Küche"], alle=True)],
    "Rollo im Bad runter": [A("cover", ZU, ["Badezimmer"], ["Rollo"])],
    "Fernseher aus": [A("media_player", AUS, geraete=["Fernseher"])],
    "Mach mal den Ventilator an": [A("fan", AN, geraete=["Ventilator"])],
    "Schalt den PC im Büro aus": [A("switch", AUS, ["Büro"], ["PC"])],
    "Licht im Esszimmer auf 40 Prozent": [A("light", AN, ["Esszimmer"], alle=True, brightness_pct=40)],
    "Öffne die Rollläden im Schlafzimmer": [A("cover", HOCH, ["Schlafzimmer"], alle=True)],
    "Knips die Schreibtischlampe aus": [A("light", AUS, geraete=["Schreibtischlampe"])],
    "Aktiviere die Szene Entspannen im Wohnzimmer": [A("scene", AN, ["Wohnzimmer"], ["Entspannen"])],
    "Spülmaschine ausschalten": [A("switch", AUS, geraete=["Spülmaschine"])],
    "Fahr das Rollo im Gästeklo hoch": [A("cover", HOCH, ["Gästeklo"], alle=True)],
    "Mach die Rollos in der Küche halb zu": [A("cover", "set_cover_position", ["Küche"], alle=True, position=50)],
    "Schalte den Gartenbrunnen ein": [A("switch", AN, geraete=["Gartenbrunnen"])],
    "Mach das Wohnzimmerlicht blau": [A("light", AN, ["Wohnzimmer"], alle=True, color_name="blau")],
    "Mach die Deckenlampe im Wohnzimmer aus": [A("light", AUS, ["Wohnzimmer"], ["Deckenlampe"])],
    "Schalte die Sofalampen aus": [A("light", AUS, geraete=["Sofalampen"])],
    "Mach das linke Rollo im Wohnzimmer zu": [A("cover", ZU, ["Wohnzimmer"], ["linkes Rollo"])],
    "Das hintere Licht oben im Flur bitte aus": [A("light", AUS, ["Flur oben"], ["hinteres Licht"])],
    "Schalte die rechte Lampe über dem Esstisch aus": [A("light", AUS, geraete=["rechte Lampe über dem Esstisch"])],
    "Mach im Wohnzimmer das Licht aus, bloß die Sofalampen nicht": [A("light", AUS, ["Wohnzimmer"], alle=True, ausser=["Sofalampen"])],
    "Alle Rollos im Obergeschoss runter, außer im Bad": [A("cover", ZU, ["Obergeschoss"], alle=True, ausser=["Badezimmer"])],
    "Im Büro soll nur die Schreibtischlampe an bleiben, den Rest vom Licht ausmachen":
        [A("light", AUS, ["Büro"], alle=True, ausser=["Schreibtischlampe"])],
    "Alles Licht im Haus aus bis auf die Stehlampe": [A("light", AUS, alle=True, ausser=["Stehlampe"])],
    "Schließ die Rollos im Wohnzimmer, aber das mittlere soll offen bleiben":
        [A("cover", ZU, ["Wohnzimmer"], alle=True, ausser=["das mittlere"])],
    "Im Bad Licht aus, aber der Spiegel bleibt an": [A("light", AUS, ["Badezimmer"], alle=True, ausser=["Spiegel"])],
    "Mach das Licht im Schlafzimmer aus und die Rollos runter":
        [A("light", AUS, ["Schlafzimmer"], alle=True), A("cover", ZU, ["Schlafzimmer"], alle=True)],
    "Fernseher und Weihnachtsbaum aus": [A("switch", AUS, geraete=["Fernseher", "Weihnachtsbaum"])],
    "Licht in beiden Kinderzimmern aus": [A("light", AUS, ["Kinderzimmer 1", "Kinderzimmer 2"], alle=True)],
    "Rollos in Küche und Büro hoch": [A("cover", HOCH, ["Küche", "Büro"], alle=True)],
    "Mach im Bad das Licht aus und stell es im Flur auf 20 Prozent":
        [A("light", AUS, ["Bad"], alle=True), A("light", AN, ["Flur"], alle=True, brightness_pct=20)],
    "Stehlampe an, Deckenlampe im Wohnzimmer aus": [A("light", AN, geraete=["Stehlampe"]), A("light", AUS, ["Wohnzimmer"], ["Deckenlampe"])],
    "Mach alle Rollos zu": [A("cover", ZU, alle=True)],
    "Mach das Garagentor auf": [A("cover", HOCH, geraete=["Garagentor"])],
}
FRAGT_DIE_KI = {"Schalte die rechte Lampe über dem Esstisch aus": ["light.deckeessrechts"]}    # „Esstisch“ steht in keinem Namen


def plane(haus, aktionen, satz="", auswahl=None, **kw):
    return planen(aktionen, haus.geraete(), satz, auswahl, **kw)


def ausfuehren(haus, plan):
    for s in plan.schritte:
        haus.dienst(s.domain, s.dienst, {**s.werte, "entity_id": s.ids})


@pytest.mark.parametrize("gruppe, satz, erwartet", [f for f in UEBEN + NEU if f[1] in IDEAL], ids=lambda x: x if isinstance(x, str) else "")
def test_jeder_satz_schaltet_genau_die_richtigen_geraete(gruppe, satz, erwartet):
    haus, gefragt = Haus(erwartet), []

    def auswahl(wunsch, kandidaten):
        gefragt.append(wunsch)
        return FRAGT_DIE_KI.get(satz, [])
    plan = plane(haus, IDEAL[satz], satz, auswahl)
    assert bool(plan.frage) == ("?" in erwartet), plan.frage
    assert bool(gefragt) == (satz in FRAGT_DIE_KI), gefragt
    ausfuehren(haus, plan)
    assert haus.ergebnis(erwartet) == (True, True), {e: z for e, z in haus.stand.items() if z != haus.anfang[e]}


def test_ideal_deckt_alle_schaltsaetze_ab():
    assert {s for _, s, e in UEBEN + NEU if e} == set(IDEAL)


# ---------------------------------------------------------------- Fehler der Modelle, die das Programm abfängt (24.12.2026)

@pytest.mark.parametrize("satz, aktion, grund", [
    ("Mach die Deckenlampe im Wohnzimmer aus", A("light", AUS, ["Wohnzimmer"], alle=True), "Deckenlampe"),         # Ornith
    ("Mach das linke Rollo im Wohnzimmer zu", A("cover", ZU, ["Wohnzimmer"], alle=True), "linke"),                 # Ornith
    ("Schalte die Stehlampe aus", A("light", AUS, alle=True), "Stehlampe"),       # heißt im Haus „WoZi Stehpampe“
    ("Mach die Rollos in der Küche zu", A("cover", "set_cover_position", ["Küche"], alle=True, position=50), "kein Wert"),
    ("Licht im Büro aus", A("light", AUS, ["Badezimmer"], alle=True), "kommt in"),
    ("Mach unten alle Rollos zu", A("cover", ZU, alle=True), "Etage"),
    ("Licht im Büro aus", A("light", AUS, alle=True), "Büro"),                    # wären alle Lampen im Haus (28.12.2026)
    ("Licht im Büro aus", A("light", AUS, ["ganzes Haus"], alle=True), "Büro"),
    ("Licht im Büro aus", {"domain": "light", "dienst": AUS, "ort": ["Büro"], "alle": True}, "Büro"),
])
def test_erfundenes_und_vergessenes_wird_abgelehnt_und_neu_versucht(satz, aktion, grund):
    with pytest.raises(SchaltFehler, match=grund) as e:
        plane(Haus(), [aktion], satz)
    assert not e.value.endgueltig


@pytest.mark.parametrize("felder", [
    {"bereich": ["Büro"]}, {"bereich": "Büro"}, {"Bereiche": ["Büro"]}, {"raum": "Büro"}, {"Räume": ["Büro"]}, {"raeume": ["Büro"]},
    {"bereiche": [], "bereich": ["Büro"]}, {"bereiche": ["Büro"], "raum": "Büro"}])
def test_falsch_geschriebenes_feld_schaltet_nicht_das_ganze_haus(felder):
    """Nemotron schrieb "bereich" statt "bereiche": „Soll ich wirklich 12 Lampen ausschalten?“ (28.12.2026)"""
    plan = plane(Haus(), [{"domain": "light", "dienst": AUS, "alle": True, **felder}], "Licht im Büro aus")
    assert set(plan.betroffen) == {"light.buro_deckenlampe", "light.schreibtisch"} and not plan.frage


def test_feldnamen_angleichen():
    richtig = A("light", AUS, ["Büro"], ["Lampe"], ausser=["Spiegel"], brightness_pct=5)
    assert schalten.felder_angleichen(richtig) == [richtig] and schalten.felder_angleichen(None) == []
    assert schalten.felder_angleichen([{"gerät": "Lampe", "außer": "Spiegel"}, "x"]) == [{"geraete": ["Lampe"], "ausser": ["Spiegel"]}, "x"]
    schalten.gesagt_pruefen("Licht im Bad aus außer dem Spiegel", [{"domain": "light", "dienst": AUS, "außer": ["Spiegel"]}])


def test_ganzes_haus_neben_einem_geraet_in_einem_raum():
    """Die Schreibtischlampe steht im Büro, der Raum muss dafür nicht extra in bereiche stehen."""
    plan = plane(Haus(), [A("light", AUS, geraete=["Schreibtischlampe"]), A("cover", ZU, alle=True)],
                 "Schreibtischlampe im Büro aus und alle Rollos zu")
    assert {s.dienst for s in plan.schritte} == {AUS, ZU}


@pytest.mark.parametrize("satz, aktion, wort", [
    ("Kaffeemaschine und Küchenlicht aus", A("switch", AUS, geraete=["Kaffeemaschine"]), "Küchenlicht"),            # Nemotron
    ("Kaffeemaschine und Küchenlicht aus", A("switch", AUS, ["Küche"], ["Kaffeemaschine"]), "Küchenlicht"),
    ("Mach das Licht im Flur und in der Küche aus", A("light", AUS, ["Flur"], alle=True), "Küche"),
    ("Licht im Bad aus und im Büro an", A("light", AUS, ["Badezimmer"], alle=True), "Büro"),
    ("Mach das Licht im Schlafzimmer aus und die Rollos runter", A("light", AUS, ["Schlafzimmer"], alle=True), "Rollos"),
    ("Licht im Büro aus, Heizung auf 21 Grad", A("light", AUS, ["Büro"], alle=True), "Heizung"),
])
def test_halber_auftrag_wird_nicht_als_erledigt_gemeldet(satz, aktion, wort):
    """Die KI ließ einen Raum oder eine Geräteart weg, der Rest wurde geschaltet, und es kam der Erledigt-Ton (24.12.2026)."""
    with pytest.raises(SchaltFehler, match=f"„{wort}“, dafür fehlt") as e:
        plane(Haus(), [aktion], satz)
    assert not e.value.endgueltig


def _farben(plan):
    return {e: s.werte.get("color_name") or s.werte.get("color_temp_kelvin") for s in plan.schritte for e in s.ids}


BAD = "Licht im Badezimmer auf gelb, grün und weiß einstellen, passend zum Bild"


@pytest.mark.parametrize("farbe", ["gelb", "weiß", "gelb, grün, weiß", ["gelb", "grün"], None])        # das schrieben die Modelle
def test_mehrere_farben_werden_auf_die_lampen_verteilt(farbe):
    plan = plane(Haus(), [A("light", AN, ["Badezimmer"], alle=True, **({"color_name": farbe} if farbe else {}))], BAD)
    assert _farben(plan) == {"light.badstrip1": "yellow", "light.badstrip2": "green", "light.spiegel": "white"} and not plan.hinweis
    assert plan.text() == ("Badstrip1 auf Gelb stellen und Badstrip2 auf Grün stellen und Kleine Spiegellampe auf Weiß stellen")


def test_mehr_farben_als_lampen_wird_gesagt():
    aktion = A("light", AN, ["Badezimmer"], alle=True, ausser=["Spiegellampe"], color_name="gelb", brightness_pct=40)
    plan = plane(Haus(), [aktion], "Licht im Bad auf gelb, grün und weiß mit 40 Prozent, außer der Spiegellampe")
    assert _farben(plan) == {"light.badstrip1": "yellow", "light.badstrip2": "green"}
    assert plan.hinweis == "Für Weiß ist keine Lampe übrig." and "auf Gelb und 40 Prozent stellen" in plan.text()


def test_mehr_lampen_als_farben_wiederholt_sich():
    plan = plane(Haus(), [A("light", AN, ["Badezimmer"], alle=True, color_name="rot")], "Licht im Bad rot und blau")
    assert sorted(_farben(plan).values()) == ["blue", "red", "red"]


@pytest.mark.parametrize("satz, aktionen", [
    ("Badstrip1 gelb und Badstrip2 grün", [A("light", AN, geraete=["Badstrip1"], color_name="gelb"), A("light", AN, geraete=["Badstrip2"], color_name="grün")]),
    ("Licht im Büro gelb und grün im Flur", [A("light", AN, ["Büro"], alle=True, color_name="gelb"), A("light", AN, ["Flur"], alle=True, color_name="grün")]),
    ("Mach das gelbe Licht im Büro grün", [A("light", AN, ["Büro"], alle=True, color_name="grün")]),
    ("Licht im Büro warmweiß", [A("light", AN, ["Büro"], alle=True, color_name="warmweiß")]),
])
def test_farben_mit_eigenem_platz_bleiben(satz, aktionen):
    plan = plane(Haus(), aktionen, satz)
    assert [s.werte for s in plan.schritte] == [schalten._werte("light", AN, a["werte"]) for a in aktionen] and not plan.hinweis


@pytest.mark.parametrize("farbe, satz, bereich, szene", [
    ("entspannt", "stell die Farben im Bad auf etwas entspanntes ein", "Badezimmer", "scene.bad_entspannen"),       # Ornith
    ("Entspannung", "stell die Farben auf Entspannung im Bad ein", "Badezimmer", "scene.bad_entspannen"),
    ("etwas Entspanntes", "Licht im Wohnzimmer auf etwas Entspanntes", "Wohnzimmer", "scene.wz_entspannen"),
    ("Nachtlicht", "Farben im Flur auf Nachtlicht", "Flur", "scene.flur_nachtlicht"),
])
def test_unbekannte_farbe_ist_eine_szene(farbe, satz, bereich, szene):
    """In Home Assistant heißt sie „Badezimmer Entspannen“; das Programm suchte nur nach einer Farbe (24.12.2026)."""
    plan = plane(Haus(), [{"domain": "light", "dienst": AN, "bereiche": [bereich], "werte": {"color_name": farbe}}], satz)
    assert [(s.domain, s.dienst, s.ids, s.werte) for s in plan.schritte] == [("scene", AN, [szene], {})]


def test_nordlichter_ist_eine_szene_und_kein_raum():
    """„Schalte Nordlichter im Wohnzimmer an“ → „finde ich nicht“, mit „Szene Nordlichter“ ging es (24.12.2026)."""
    geraete = [*Haus().geraete(), *({"entity_id": f"scene.{r}_nordlichter", "name": f"{b} Nordlichter", "zustand": "", "bereich": b, "etage": "",
                                     "klasse": "", "mitglieder": []} for r, b in (("wz", "Wohnzimmer"), ("bad", "Badezimmer"), ("flur", "Flur")))]
    for aktion in (A("light", AN, ["Wohnzimmer"], ["Nordlichter"]), A("light", AN, ["Wohnzimmer"], alle=True, color_name="Nordlichter")):
        plan = planen([aktion], geraete, "Schalte Nordlichter im Wohnzimmer an")
        assert [s.ids for s in plan.schritte] == [["scene.wz_nordlichter"]]


@pytest.mark.parametrize("name", ["Wohnzimmerlampen", "Wohnzimmerlicht", "Lampen"])
def test_raum_mit_licht_ist_keine_szene(name):
    plan = plane(Haus(), [A("light", AN, ["Wohnzimmer"], [name])], f"Mach die {name} im Wohnzimmer an")
    assert {s.domain for s in plan.schritte} == {"light"}


def test_szene_als_geraet_genannt_schaltet_keine_geratene_lampe():
    plan = plane(Haus(), [A("light", AN, ["Badezimmer"], ["Entspannung"])], "stell die Farben auf Entspannung im Bad ein",
                 lambda wunsch, kandidaten: [kandidaten[0]["entity_id"]])
    assert [s.ids for s in plan.schritte] == [["scene.bad_entspannen"]]


@pytest.mark.parametrize("farbe", ["Papageifarben", "Badezimmer", "Tropendämmerung"])
def test_keine_passende_szene_bleibt_ein_fehler(farbe):
    with pytest.raises(SchaltFehler):
        plane(Haus(), [A("light", AN, ["Badezimmer"], alle=True, color_name=farbe)], f"Licht im Bad auf {farbe}")


def test_szene_ohne_raum_fragt_welche():
    with pytest.raises(SchaltFehler, match="Meinst du"):
        plane(Haus(), [A("light", AN, alle=True, color_name="Entspannung")], "Stell das Licht auf Entspannung")


@pytest.mark.parametrize("satz, ja", [
    ("Badstrip1 gelb und Badstrip2 grün", True), ("Licht im Bad gelb", True), ("Stehlampe warmweiß", True),
    ("Mein Auto ist rot", False), ("Ich mag blau", False), ("Ist die Lampe rot?", False), ("Soweit ich weiß", False),
])
def test_farbe_ohne_verb_ist_ein_schaltsatz(satz, ja):
    assert nur_schalten(satz) is ja


@pytest.mark.parametrize("frage, saetze, offen", [
    (BAD, [BAD], ""), ("Licht im Büro aus und wie spät ist es?", ["Licht im Büro aus"], "wie spät ist es"),
    ("Mach das Licht im Bad passend zum Bild, danke", ["Licht im Bad gelb"], ""),
    ("Licht im Büro aus und spiel Musik", ["Schalte das Licht im Büro aus"], "spiel Musik"),
])
def test_was_neben_dem_schalten_noch_gefragt_ist(frage, saetze, offen):
    assert schalten.noch_offen(frage, saetze) == offen


@pytest.mark.parametrize("satz", ["Licht im Büro aus und wie spät ist es?", "Licht im Büro aus, wer war Goethe?"])
def test_angehaengte_frage_geht_nicht_verloren(satz):
    assert not nur_schalten(satz)


def test_vergessene_farbe_faellt_auf():
    for werte in ({}, {"color_name": "rot"}):
        with pytest.raises(SchaltFehler, match="Farbe „blau“") as e:
            plane(Haus(), [A("light", AN, ["Büro"], alle=True, **werte)], "Mach das Licht im Büro blau")
        assert not e.value.endgueltig


@pytest.mark.parametrize("satz, aktion", [
    ("Mach in der Küche die Kaffeemaschine aus", A("switch", AUS, geraete=["Kaffeemaschine"])),       # Raum steckt im Gerät
    ("Licht am Weihnachtsbaum und an der Stehlampe aus", A("light", AUS, geraete=["Weihnachtsbaum", "Stehlampe"])),
    ("Mach alle Lichter im ganzen Haus aus, nur im Büro nicht", A("light", AUS, alle=True, ausser=["Büro"])),
])
def test_vollstaendiger_auftrag_wird_nicht_beanstandet(satz, aktion):
    assert plane(Haus(), [aktion], satz).schritte


@pytest.mark.parametrize("satz, aktion", [
    ("Mach die Deckenlampe im Wohnzimmer aus", A("light", AUS, ["Wohnzimmer"], alle=True, ausser=["Deckenlampe"])),
    ("Mach im Wohnzimmer das Licht aus, bloß die Stehlampe nicht", A("light", AUS, ["Wohnzimmer"], alle=True)),
    ("Mach das Licht im Büro an", A("light", AUS, ["Büro"], alle=True)),
])
def test_gegen_den_gesprochenen_satz(satz, aktion):
    with pytest.raises(SchaltFehler):
        schalten.gesagt_pruefen(satz, [aktion])


@pytest.mark.parametrize("satz, bleibt", [
    ("Lass das Licht im Wohnzimmer ruhig an", True), ("Mach das Licht im Bad lieber nicht aus", True),
    ("Lass die Rollos im Bad runter", False), ("Mach das Licht im Bad an, aber nicht zu hell", False),
])
def test_was_bleiben_soll_wie_es_ist(satz, bleibt):
    aktion = A("cover", ZU, ["Bad"], alle=True) if "Rollos" in satz else A("light", AN, ["Bad"], alle=True)
    if bleibt:
        with pytest.raises(SchaltFehler, match="Okay, ich schalte nichts"):
            schalten.gesagt_pruefen(satz, [aktion])
    else:
        schalten.gesagt_pruefen(satz, [aktion])


def test_verschriebener_name_wird_zurueckgeholt():
    plan = plane(Haus(), [A("light", AUS, geraete=["Sopalampen"])], "Schalte die Sofalampen aus")      # Nemotron
    assert plan.betroffen == ["light.sofa1", "light.sofa2"]


def test_fernseher_aus_trifft_nicht_jeden_lautsprecher():
    plan = plane(Haus(), [A("media_player", AUS, alle=True)], "Fernseher aus")
    assert [s.ids for s in plan.schritte] == [["switch.tasmota_1"]]


def test_etage_statt_aufgezaehlter_raeume():
    satz = "Alle Rollos im Obergeschoss runter, außer im Bad"
    plan = plane(Haus(), [A("cover", ZU, ["Flur oben", "Badezimmer", "Schlafzimmer"], alle=True, ausser=["Badezimmer"])], satz)
    assert plan.betroffen == plane(Haus(), IDEAL[satz], satz).betroffen


def test_raumliste_nennt_die_etage():
    assert "Obergeschoss" in schalten.raumliste(Haus().geraete()) and "Büro" in schalten.raumliste(Haus().geraete())


def test_genauer_name_geht_vor_aehnlichem_in_der_erwarteten_geraeteart():
    fire = {"entity_id": "media_player.fire", "name": "Fire TV", "zustand": "on", "bereich": "", "etage": "", "klasse": "",
            "mitglieder": []}
    plan = planen([A("media_player", AUS, geraete=["Fernseher"])], [*Haus().geraete(), fire], "Fernseher aus")
    assert plan.betroffen == ["switch.tasmota_1"]
    plan = planen([A("media_player", AUS, geraete=["Fire TV"])], [*Haus().geraete(), fire], "Fire TV aus")
    assert plan.betroffen == ["media_player.fire"]


@pytest.mark.parametrize("satz, name, erwartet", [
    ("Mach das Rollo an der Bürotür zu", "Rollo an der Bürotür", ["cover.eg_buro_tur"]),
    ("Mach das Bürofenster-Rollo zu", "Bürofenster-Rollo", ["cover.eg_buro_fenster"]),
])
def test_raum_und_geraet_in_einem_wort(satz, name, erwartet):
    assert plane(Haus(), [A("cover", ZU, geraete=[name])], satz).betroffen == erwartet
    assert plane(Haus(), [A("cover", ZU, ["Büro"], [name])], satz).betroffen == erwartet
    with pytest.raises(SchaltFehler):       # den Namen weggelassen: nicht beide schließen
        plane(Haus(), [A("cover", ZU, ["Büro"], alle=True)], satz)


# ---------------------------------------------------------------- Umschalten (26.12.2026)

@pytest.mark.parametrize("satz, ja", [
    ("Licht im Büro umschalten", True), ("Schalte das Licht im Büro um", True), ("Kannst du die Stehlampe bitte umschalten?", True),
    ("Schalt die Kaffeemaschine um, bitte", True), ("Licht auf der Terrasse umschalten", True),
    ("Schalte um 8 Uhr das Licht an", False), ("Mach das Licht an", False), ("Fahr das Rollo um die Hälfte runter", False),
    ("Umschalter aus", False)])
def test_umschalten_erkannt(satz, ja):
    assert schalten.umschalten(satz) is ja
    assert not ja or schalten.schaltsatz(satz)


@pytest.mark.parametrize("satz", ["Schalte auf SWR3 um", "Schalte den Sender auf die ARD um"])
def test_auf_etwas_umschalten_ist_kein_schaltsatz(satz):
    assert not schalten.schaltsatz(satz)


@pytest.mark.parametrize("von_der_ki", [AN, AUS, "toggle"])
@pytest.mark.parametrize("stand, danach", [("on", "off"), ("off", "on")])
def test_umschalten_richtet_sich_nach_dem_zustand_nicht_nach_der_ki(stand, danach, von_der_ki):
    """Aus „Licht im Büro umschalten“ machte Nemotron immer turn_on: Eine brennende Lampe ging nie aus (Log 26.12.2026)."""
    haus = Haus()
    lampen = ("light.buro_deckenlampe", "light.schreibtisch")
    haus.stand.update(dict.fromkeys(lampen, stand))
    plan = plane(haus, [A("light", von_der_ki, ["Büro"], alle=True)], "Schalte das Licht im Büro um")
    ausfuehren(haus, plan)
    assert plan.umgeschaltet and [haus.stand[e] for e in lampen] == [danach, danach]
    assert plan.text().endswith("ausschalten" if danach == "off" else "einschalten")


def test_umschalten_gemischt_geht_alles_aus_einzeln_genannte_jedes_fuer_sich():
    haus = Haus()
    haus.stand["light.schreibtisch"] = "off"
    ausfuehren(haus, plane(haus, [A("light", AN, ["Büro"], alle=True)], "Licht im Büro umschalten"))
    assert haus.stand["light.schreibtisch"] == haus.stand["light.buro_deckenlampe"] == "off"
    haus = Haus()
    haus.stand["switch.kaffee"] = "off"
    ausfuehren(haus, plane(haus, [A("switch", AN, geraete=["Kaffeemaschine", "Weihnachtsbaum"])],
                           "Kaffeemaschine und Weihnachtsbaum umschalten"))
    assert (haus.stand["switch.kaffee"], haus.stand["switch.weihnachtsbaum"]) == ("on", "off")
    assert haus.beruehrt == {"switch.kaffee", "switch.weihnachtsbaum"}


@pytest.mark.parametrize("satz, aktion, grund", [
    ("Schalte die Rollos im Büro um", A("cover", ZU, ["Büro"], alle=True), "Rollos kann ich nicht umschalten"),
    ("Schalte das Licht im Büro um und im Flur aus", A("light", AN, ["Büro", "Flur"], alle=True), "einzeln"),
    ("Schalte den Fernseher auf HDMI um", A("media_player", AN, geraete=["Fernseher"]), "Auf etwas anderes"),
    ("Schalte das Licht im Büro um", A("light", AN, ["Büro"], alle=True), "nicht erreichbar"),
])
def test_umschalten_schaltet_im_zweifel_nichts(satz, aktion, grund):
    haus = Haus()
    geraete = haus.geraete() + [{"entity_id": "media_player.b", "name": "Beamer Fernseher", "zustand": "on", "bereich": ""}]
    if "erreichbar" in grund:
        for g in geraete:       # der Wandschalter ist aus: Die Gruppe meldet noch „an“, die Lampen sind weg
            if g["entity_id"] in ("light.buro_deckenlampe", "light.schreibtisch"):
                g["zustand"] = "unavailable"
    with pytest.raises(SchaltFehler, match=grund) as e:
        planen([aktion], geraete, satz)
    assert e.value.endgueltig


def test_umschalten_mit_wert_ist_ein_einschalten():
    haus = Haus()
    plan = plane(haus, [A("light", AN, ["Büro"], alle=True, color_name="rot")], "Schalte das Licht im Büro auf Rot um")
    assert [s.dienst for s in plan.schritte] == [AN] and plan.schritte[0].werte == {"color_name": "red"}


@pytest.mark.parametrize("zustand, richtig", [("on", True), ("100", True), ("30", False), ("off", False)])
def test_messung_laesst_bei_hell_beide_deutungen_gelten(zustand, richtig):
    """„Mach es im Flur hell“: Nemotron stellt 100 % ein, gezählt wurde nur bloßes Einschalten (26.12.2026)."""
    erwartet = next(e for _, satz, e in FRISCH if satz == "Mach es im Flur hell")
    haus = Haus(erwartet)
    assert haus.stand["light.flur_eg"] == "off"
    haus.stand["light.flur_eg"] = zustand
    assert haus.ergebnis(erwartet)[0] is richtig
    haus.stand["light.deckekuche"] = "off"          # ein anderes Gerät dazu bleibt falsch
    assert not haus.ergebnis(erwartet)[0]


def test_alles_ausgenommen_heisst_nicht_gesperrt():
    """Alles freigegeben, nur bleibt nach der Ausnahme nichts übrig: Es hieß „Da ist nichts freigegeben“ (Nachspielen am 27.12.2026)."""
    with pytest.raises(SchaltFehler, match="Da bleibt nichts zu schalten übrig") as e:
        plane(Haus(), [A("light", AUS, ["Badezimmer"], ["Spiegellampe"], ausser=["Spiegellampe"])], "Im Bad Licht aus, aber die Spiegellampe bleibt an")
    assert not isinstance(e.value, schalten.Gesperrt)


def test_unpassender_wert_kommt_vor_unbekanntem_geraet():
    """Qwen3.5-2B erfand zu den Rollos einen Lautsprecher mit „percentage“. Auf den falschen Wert bekommt die KI einen zweiten Versuch,
    „finde ich nicht“ wäre das Ende gewesen (Nachspielen am 27.12.2026)."""
    rollos = A("cover", "set_cover_position", ["Küche"], alle=True, position=50)
    with pytest.raises(SchaltFehler) as e:
        plane(Haus(), [rollos, A("media_player", AN, ["Küche"], ["Lautsprecher"], percentage=50)], "Mach die Rollos in der Küche halb zu")
    assert "finde ich nicht" not in str(e.value) and not e.value.endgueltig
