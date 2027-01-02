# Home Assistant

## Anbindung

1. In HA: Profil → Sicherheit → **Langlebiges Zugriffstoken** erstellen → in `.env` als `HA_TOKEN`.
2. `config.yaml`:
   ```yaml
   homeassistant:
     url: http://192.168.1.51:8123
     assist_agent: conversation.home_assistant
     ssl_pruefen: true          # false nur bei https mit selbst signiertem Zertifikat
   ```
3. Prüfen: `.venv/bin/python -m assistent --test-ha` (API, Anzahl Geräte, Bereiche, ein Assist-Test).

Ohne `url` und Token sind alle Smart-Home-Werkzeuge ausgeblendet.

## Trockenmodus (ausgeliefert: an)

```yaml
homeassistant:
  trockenmodus: true           # nur lesen; false = wirklich schalten
```

Solange er an ist, ändert der Assistent an Home Assistant nichts. Er liest Geräte und Zustände, plant alles wie im Ernstfall
und sagt dann „Trockenmodus: Ich würde jetzt …“. Die Sperre sitzt an der einen Stelle, durch die jeder Aufruf geht
(`Werkzeuge._ha`). Gesperrt sind damit auch **Schreiben auf die Einkaufsliste in Home Assistant** und die Schalter in der App.
Diese Meldung sagt immer das Programm, wörtlich; die KI formuliert sie nicht um.
Im Log steht bei jedem gesperrten Aufruf `Trockenmodus: … nicht gesendet`.

**Raum für Raum freigeben:** Mit `trockenmodus_ausser` wird in einzelnen Räumen schon wirklich geschaltet, überall sonst bleibt es
beim Trockenmodus:

```yaml
homeassistant:
  trockenmodus: true
  trockenmodus_ausser: [Büro]  # Name wie der Bereich in Home Assistant
```

- Es zählt der Bereich in Home Assistant. Bei Gruppen müssen auch alle Mitglieder in dem Raum liegen.
- Betrifft ein Satz auch etwas außerhalb („Licht im Büro und im Flur aus“), wird gar nichts geschaltet.
- Szenen und Skripte bleiben gesperrt, weil nicht zu sehen ist, was sie alles schalten. Die Einkaufsliste auch.
- Die Zeile löschen und neu starten: Der Trockenmodus gilt wieder überall.

## Freigaben: was der Assistent darf

**Alles ist gesperrt, bis du es freigibst**, im Webinterface unter **Freigaben**. Das Programm prüft das bei jedem Befehl, das
Sprachmodell kann es nicht umgehen.

| Stufe | Schalten | Abfragen und „wenn …, dann …“ |
|---|---|---|
| **Erlaubt** | ja | ja |
| **Nur lesen** (gilt für alles ohne Einstellung) | nein | ja |
| **Verboten** | nein | nein |

- Einstellen lassen sich ganze Integrationen, einzelne Geräte und einzelne Entitäten. **Die genauere Einstellung gewinnt.** Beispiel:
  Philips Hue erlaubt, darin eine Lampe nur lesen; Tasmota nicht eingestellt, darin nur der Fernseher erlaubt.
- Ein neues Gerät bekommt die Stufe seiner Integration.
- **Gesperrtes, das du nennst**, sagt der Assistent an: „Die Umwälzpumpe ist nicht freigegeben.“ Der Rest des Befehls wird ausgeführt.
  Gesperrtes, das nur in einem Raum mit dabei wäre („Wohnzimmer auf 50 %“), lässt er still aus. Es steht im Log und in der App unter
  der Antwort.
- **Gruppen und Hue-Räume** schaltet er als Ganzes, wenn alles darin erlaubt ist, sonst die erlaubten Mitglieder einzeln. Eine
  **Szene** läuft nur, wenn alles darin erlaubt ist.
- **Skripte, Vorlagen und Szenen ohne erkennbaren Inhalt** gibst du einzeln frei, denn was sie schalten, ist nicht zu sehen.
- **Kacheln der App** halten sich daran. Tippst du auf eine gesperrte, erscheint kurz der Grund.
- **Geplante Aktionen** prüft er beim Planen und noch einmal beim Ausführen.
- **Immer der aktuelle Stand:** Vor jedem Schalten liest er Geräte, Räume und Freigaben neu, unmittelbar vor dem Senden noch einmal.
  Antwortet Home Assistant nicht, wird nichts geschaltet.
- **Schlösser, Alarmanlagen und Automationen** kann er nie schalten. Möglich sind nur `light`, `switch`, `cover`, `climate`, `fan`,
  `media_player`, `scene` und `script`. Die frühere Einstellung `erlaubte_domains` gibt es nicht mehr.

**Was das nicht kann:** Schaltet eine Automation in Home Assistant die Pumpe, sobald das Licht ausgeht, merkt der Assistent davon
nichts. Der Zugangsschlüssel hat weiter volle Rechte, die Sperre sitzt im Assistenten. Den Stromzähler, der unter `strom` eingetragen
ist, liest er für diese Funktion auch dann, wenn er verboten ist.

Gespeichert wird in `daten/freigaben.json`. Ist die Datei beschädigt, wird nichts geschaltet und nichts im Haus abgefragt.

## Schalten

`smarthome_schalten` bekommt den Auftrag als ganzen Satz. Danach:

1. **Absicht:** Ein kurzer KI-Schritt mit eigenem Prompt (`SCHALT_PROMPT` in `schalten.py`) macht daraus Aktionen: Geräteart,
   Dienst, Räume, Geräte, Ausnahmen, Werte. Geht es im Satz nur ums Schalten, kommt dieser Schritt sofort, ohne den großen
   Prompt mit allen Werkzeugen.
2. **Geräte suchen:** Das macht das Programm, mit den Namen und Räumen aus Home Assistant. Abkürzungen, Zusammenschreibung und
   Tippfehler im Gerätenamen stören nicht. Nur wenn ein Name unklar ist, darf die KI aus den echten Geräten auswählen.
   - **Skripte und Schalter aus Vorlagen** („Staubsauger wischen“) erkennt man nicht am Namen. Deshalb bekommt die KI die Namen der
     freigegebenen genannt, höchstens 40, und übergibt sie unverändert. Nach einer Änderung der Freigaben gelten die neuen Namen ab der
     nächsten Frage. Hält die KI ein Skript für einen Schalter oder umgekehrt, findet das Programm es trotzdem, aber nur zum Starten
     und nur, wenn der ganze Name passt. Ein gleichnamiges Gerät geht vor.
3. **Prüfen:** erlaubte Geräteart, erlaubter Dienst, Wertgrenzen (Heizung 5 bis 30 Grad) und ob Richtung, Räume, Zahlen, Namen und
   Ausnahmen zum gesprochenen Satz passen. Auch umgekehrt: Fehlt ein genannter Raum oder bei mehreren Wünschen eine Geräteart
   („Kaffeemaschine und Küchenlicht aus“, aber nur die Kaffeemaschine kam an), gilt das als Fehler. Passt etwas nicht, bekommt die KI den Grund und **einen** zweiten Versuch. Passt es
   dann immer noch nicht, wird nichts geschaltet, auch nicht ein Teil davon.
4. **Nachfragen**, wenn es heikel ist: ab 8 Geräten (`rueckfrage_ab`), bei der Heizung (`rueckfrage_arten`), bei Toren, bei „alle
   Schalter“ und beim Ausschalten von PC, Server, Router, Gefrier- und Kühlschrank (`rueckfrage_namen`). Das Mikrofon bleibt für die Antwort einmal offen, auch bei `nachfrage_modus: aus`. Nur ein klares „Ja“ schaltet;
   „Ja, aber nicht im Bad“ ist ein neuer Auftrag. Nach 60 Sekunden, „Stopp“ oder einer anderen Frage verfällt der Plan.
5. **Schalten**, ein Aufruf je Dienst. Direkt davor liest das Programm den Stand jedes einzelnen Geräts frisch aus Home Assistant und
   schreibt ihn ins Log (`Stand vorher: DeckeWohn an 50 %, …`). Gesendet wird immer, auch wenn angeblich schon alles stimmt.
6. **Nachprüfen** (`nachpruefen.py`): Home Assistant bestätigt nur, dass der Befehl angekommen ist. Deshalb liest das Programm danach
   den Zustand der einzelnen Geräte, bis sie das Ziel melden, höchstens 4 Sekunden (`nachpruefen_s`), Rollos und Heizung doppelt so
   lange. Erst dann kommt der Bestätigungston oder die Antwort. Sonst sagt das Programm, wörtlich, was fehlt: „Fire TV hat nicht
   reagiert. Der Rest ist erledigt.“
   - Es zählt das Ziel, nicht die Änderung: Ein Licht, das schon an war, ist „an“.
   - Standen bei „Licht auf 50 Prozent“ alle Lampen schon vorher so, sagt der Assistent „Die Lichter waren schon auf 50 Prozent.“ statt
     des Tons. Brennt das Licht sichtbar anders, stimmt der Stand in Home Assistant nicht. Geplante Aktionen bleiben dabei still.
   - Helligkeit und Farbe haben etwas Spielraum. Kann eine Lampe keine Farben, wird das gesagt.
   - Rollos müssen nur losfahren. Bei der Heizung zählt die eingestellte Temperatur.
   - Geprüft werden die Lampen, nicht ihre Gruppe: Eine Hue-Gruppe steht auch dann auf „an“, wenn ihre Lampe stromlos ist.
   - Szenen und Skripte lassen sich nicht nachweisen; Home Assistant meldet nur, dass sie gestartet sind.
   - Manche Integrationen melden den neuen Zustand, ohne dass das Gerät ihn bestätigt hat. Das kann das Programm nicht erkennen.
   - Die Kacheln in der App prüfen nicht nach, das gilt nur für gesprochene und geschriebene Aufträge und für geplante Aktionen.

Jeder Vorgang hat im Log eine Nummer: `Schalten 3f9a1c: 'Licht im Büro aus' → … → light.turn_off light.buero`.

**Farben:** „Licht im Bad auf gelb, grün und weiß“ verteilt die Farben in dieser Reihenfolge auf die Lampen (nach Namen sortiert). Gibt
es mehr Farben als Lampen, sagt der Assistent, welche übrig ist. Einzeln geht auch: „Badstrip1 gelb und Badstrip2 grün“. Vergisst die
KI eine genannte Farbe, wird nicht einfach nur eingeschaltet. Kann eine Lampe keine Farben, sagt der Assistent das nach dem Schalten.

Sind die Farben verteilt, bleiben diese Lampen für den Rest der Antwort so; die KI kann sie nicht für eine übrige Farbe umstellen.

**Erst nachsehen, dann handeln:** So steht es in der eingebauten Vorlage des Systemprompts, und das Programm sichert es ab: Verlangt die KI in einem Schritt etwas zum Nachsehen (Wetter, Websuche, Bildersuche, Gerätestatus …)
und eine Aktion (Schalten, Timer, Einkaufsliste, Musik …), läuft zuerst nur das Nachsehen. Die Aktion ruft sie danach mit dem Ergebnis
neu auf. Vergisst sie das, wird sie einmal erinnert; danach führt das Programm die Aktion so aus, wie sie zuerst verlangt war. „Licht aus und wie wird das Wetter?“ dauert dadurch 1 bis 2 Sekunden
länger, reine Schaltbefehle sind so schnell wie zuvor. Welche Werkzeuge dazugehören: `HANDELN` und `NACHSEHEN` in `werkzeuge.py`.

**„Wenn …, dann …“:** Bei „wenn“ oder „falls“ läuft immer nur ein Werkzeug nach dem anderen, das Nachsehen im Haus zuerst: „Wenn in der
Küche das Licht an ist, dann such im Internet ein Kuchenrezept“. Ist die Bedingung nicht erfüllt, erzwingt das Programm nichts, auch
keine Websuche. Lässt sich der Zustand nicht abfragen, tut der Assistent nichts und fragt nach. Geprüft wird sofort und einmal; auf ein späteres Ereignis wartet der Assistent nicht.

**Zustandsfragen** („Ist das Licht im Büro an?“) beantwortet zuerst die eigene Geräteliste, dieselbe wie beim Schalten. Nur wenn dort
nichts eindeutig passt, und bei Messwerten wie Temperaturen, geht die Frage an Assist. Assist kennt nur Geräte, die in Home Assistant
für Sprachassistenten freigegeben sind.

**Bilder aus der Suche** (nur App): „Such ein Bild von einem Papagei und stell das Badlicht auf die Farben ein“ – kommt nach dem Bild noch
ein Auftrag, bekommt die KI das erste Bild zu sehen. Das braucht ein Modell mit Bildverständnis und `app.anhaenge_bilder: true`; der
Kompaktmodus kleiner Modelle bekommt keine Bilder. Lehnt der Server das Bild ab, geht es ohne weiter.

**Szenen und Stimmungen:** „Stell das Bad auf Entspannung“ schaltet die Szene „Badezimmer Entspannen“. Hält die KI so ein Wort für
eine Farbe oder eine Lampe, sucht das Programm unter den Szenen des Raums. Ohne Raum fragt es nach, welche Szene gemeint ist.

**Nichts geschaltet:** Klappt ein Schaltauftrag nicht, sagt die Antwort das, notfalls ergänzt es das Programm. Klang der Satz wie
eine Frage (auch durch einen Hörfehler), ist nach dem zweiten Versuch Schluss.

**Gruppen:** Hue-Räume sind Gruppen. Bei „alles aus außer der Stehlampe“ schaltet das Programm die übrigen Lampen einzeln,
damit die Stehlampe nicht über die Gruppe mit ausgeht.

**Keine Geräte im Code:** Geräte, Räume, Abkürzungen („WoZi“ in einem Haus mit Wohnzimmer) und Hersteller-Vorsilben („Shelly …“)
liest das Programm bei jedem Schalten aus Home Assistant. Fest eingebaut ist nur allgemeines Deutsch, etwa Lampe = Licht = Leuchte.

**Zweitnamen legst du in Home Assistant an**, als **Alias** am Gerät, Bereich oder an der Etage. „Stube“ als Alias von „Wohnzimmer“
reicht, dann geht beides, ab dem nächsten Befehl.

**Räume pflegen lohnt sich:** Geräte ohne Bereich findet der Assistent nur über ihren Namen.

**Umschalten:** „Licht im Büro umschalten“ und „schalte die Stehlampe um“ sehen nach dem echten Zustand: Ist davon noch etwas an,
geht alles aus, sonst alles an. Mehrere genannte Geräte („Kaffeemaschine und Weihnachtsbaum umschalten“) zählen jedes für sich. Das
entscheidet das Programm, nicht die KI. Rollos lassen sich so nicht umschalten, und „Büro um und Flur aus“ muss man einzeln sagen.

**Zeitversetzt:** `aktion_planen` prüft den Auftrag sofort und führt ihn später **ohne Rückfrage** aus.

## Nachschauen

`smarthome_frage` schickt eine Frage („Wie warm ist es im Bad?“) an Assist (`/api/conversation/process`). Was Assist sehen darf,
legst du in Home Assistant fest: **Einstellungen → Sprachassistenten → Entitäten freigeben**. Assist kennt die Freigaben des
Assistenten nicht und schaltet sofort, deshalb gehen **nur Fragen** dorthin und nie ein Auftrag. Es muss eine einzelne, einfache
Frage sein: „Was ist los, entriegle das Schloss“ geht nicht hinaus, auch nicht im Trockenmodus. `smarthome_geraete` listet Geräte mit
Raum und Zustand auf. Was unter Freigaben **verboten** ist, fehlt in der Liste; Fragen danach und Antworten, die es nennen, hält das
Programm zurück.

## Einkaufsliste

```yaml
einkaufsliste:
  quelle: auto                 # auto = HA, wenn eingerichtet, sonst daten/einkaufsliste.json
  entity: todo.einkaufsliste   # die To-do-Liste in HA (Name prüfen: Entwicklerwerkzeuge → Zustände)
```

Nutzt die `todo`-Dienste (`get_items` mit `return_response`, `add_item`, `update_item`, `remove_item`). Damit ist
die Liste auch in der **HA Companion-App** am Handy und lässt sich im Laden abhaken. Doppelte Artikel werden erkannt,
auch mit Mengenangabe („Äpfel“ steht als „Äpfel (säuerlich) (700 g)“ schon drauf). Links (z. B. zum Rezept) dürfen als
eigener Eintrag auf die Liste. Entfernen findet auch ungefähre Namen.

**Abhaken löscht nicht:** „Streich Milch“, Abhaken in der Handy-App oder im Widget setzt den Eintrag auf
*erledigt* (`completed`) – wie in der HA-App, dort steht er unter „Erledigt“. „Leere die Einkaufsliste“ hakt alles ab.
Wird ein erledigter Artikel wieder hinzugefügt, holt der Assistent ihn zurück, statt ihn doppelt anzulegen. Ganz
gelöscht (`remove_item`) wird nur über die Handy-App (✕ bei „Erledigte anzeigen“, „Alle löschen“) oder in HA selbst.
Die lokale Liste (`daten/einkaufsliste.json`) verhält sich genauso. Gibt HA einen Fehler zurück, steht der HA-Text im Log
(z. B. 500 bei falscher Entity).

## „Kann ich jetzt Wäsche waschen?“ (Stromüberschuss)

Das Werkzeug `strom_ueberschuss_pruefen` beantwortet auch **„Wie viel Strom verbrauchen wir gerade?“** bzw.
„Speisen wir gerade ein?“: Ruft die KI es ohne `geraet` auf, liest es nur `zaehler_sensor` (in beiden Modi, ohne
Wetter) und liefert `netz_w` (+ Bezug, − Einspeisung), `bezug_w`, `einspeisung_w` und einen fertigen Satz
(„Gerade werden 850 Watt aus dem Netz bezogen.“). Ist `erzeugung_sensor` gesetzt, kommen `erzeugung_w` und
`hausverbrauch_w` (Bezug + Erzeugung) dazu – der Zähler allein zeigt nur den Saldo, nicht den Verbrauch im Haus.

Für die Frage nach einem Gerät gibt es zwei Modi:

**`modus: schwelle`** – exakte Portierung des früheren Alexa-Skills (HA-Template):

```yaml
strom:
  modus: schwelle
  zaehler_sensor: sensor.zahler_411_kpl_leistung       # Leistung am Netzzähler in W (auch im Webinterface)
  vorzeichen: bezug_positiv                            # + = Bezug, − = Einspeisung
  wetter_entity: weather.forecast_home_2               # mit Stundenvorhersage
  schwelle_entity: input_number.waesche_schwelle_watt  # Schwelle in W, in HA änderbar
```

Logik: Einspeisung ≥ Schwelle → „Ja, gerade werden X Watt eingespeist“ + Warnung, falls in den nächsten zwei
Stunden Wolken/Regen kommen. Sonst „noch nicht“ mit Zeitpunkt, wann es laut Vorhersage besser wird, oder
„nein“ (Sonne weg, Wetter schlecht). Der Satz kommt fertig zurück (`antwort`) und wird fast wörtlich vorgelesen.

**`modus: prognose`** – rechnet mit Open-Meteo-Einstrahlung, den Dachflächen (`flaechen`) und dem Lastprofil
des Geräts (`geraete`: kWh, Laufzeit, Spitzenleistung), wann es heute oder morgen am besten passt.

Eigene Geräte unter `strom.geraete` ergänzen (`text`, `schwelle_w`, `kwh`, `stunden`, `spitze_w`).

## Bestätigungston statt Antwort

Im Webinterface: Einstellungen → Stimme → „Bestätigungen aussprechen“ (Ja = `sprache`, Nein = `ton`).

Bei `ton` spielt das Gerät nur einen kurzen Ton, wenn Home Assistant etwas geschaltet hat. Das Sprachmodell wird dafür nicht ein
zweites Mal gefragt, das spart Zeit und Tokens. Gesprochen wird weiterhin, wenn etwas nicht geklappt hat, wenn auch
etwas gefragt war („… und sag mir, wie warm es ist“), wenn andere Werkzeuge beteiligt waren (Timer, Wetter …) und
beim Planen für später. Die Einkaufsliste antwortet ebenfalls wie bisher.

Sagt das Modell trotzdem etwas („Ich schalte das Licht ein.“ vor dem Aufruf, „Beides ist an.“ danach), fällt das weg: Bei
Sätzen, die nach einem Smarthome-Befehl klingen, wartet der Text, bis feststeht, ob der Ton reicht (`TonPuffer` in
`gehirn_basis.py`). Alle anderen Antworten kommen weiter stückweise. Handy-App und Webinterface zeigen immer Text.

```yaml
homeassistant:
  bestaetigung: ton        # sprache = wie früher eine gesprochene Bestätigung
```
