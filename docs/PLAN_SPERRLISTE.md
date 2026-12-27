# Plan: Freigaben – was der Assistent schalten und abfragen darf

Stand: 27.12.2026. **Schritte 0 bis 5 umgesetzt, Schritt 6 (echtes Haus) offen.** Anleitung: [HOME_ASSISTANT.md](HOME_ASSISTANT.md). Gehört zu Todo 5 in [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md). Anlass: Die Heizung soll nicht über die KI steuerbar sein.
Ersetzt den ersten Entwurf mit zwei Sperrlisten; nur der Dateiname ist geblieben.

## Ergebnis

**Alles ist gesperrt, außer Ben gibt es frei.** Er pflegt das im Webinterface. Das **Programm** prüft es bei jedem Befehl, die KI kann es
weder ändern noch umgehen. Liste und Prüfung arbeiten immer mit dem **aktuellen Stand** aus Home Assistant, nie mit einem gemerkten.

| Stufe | Schalten | Abfragen und „wenn …, dann …“ |
|---|---|---|
| **Erlaubt** | ja | ja |
| **Nur lesen** (gilt für alles ohne Einstellung) | nein | ja |
| **Verboten** | nein | nein, die KI bekommt Namen und Werte gar nicht erst |

Einstellen lässt sich jede Ebene. **Die genauere gewinnt**, in beide Richtungen:

| Rang | Ebene | Beispiel |
|---|---|---|
| 1 | Entität | `switch.automation_flur_oben_an` nur lesen, obwohl Hue erlaubt ist |
| 2 | Gerät | Tasmota_TV erlaubt, obwohl Tasmota es nicht ist |
| 3 | Integration | Philips Hue erlaubt |
| 4 | Grundregel | nur lesen |

Ein neues Gerät bekommt die Stufe seiner Integration: Eine neue Hue-Lampe geht sofort, eine neue Tasmota-Steckdose bleibt gesperrt.

**`homeassistant.erlaubte_domains` fällt weg** (Ben, 27.12.2026). Zwei Stellen für dieselbe Frage würden sich widersprechen: Auf der
Webseite stünde „Erlaubt“, und geschaltet würde trotzdem nicht. Schlösser und Alarmanlagen bleiben auch ohne die Einstellung tabu, denn
das Programm hat für sie gar keinen Schaltbefehl. Schaltbar ist nur, was fest in `schalten.DIENSTE` steht: Licht, Schalter, Ventilator,
Rollo, Heizung, Lautsprecher, Szene, Skript.

## Immer der aktuelle Stand

### Was heute gemerkt wird

| Was | Heute | Künftig |
|---|---|---|
| Schaltbare Geräte, Zustand, Raum | bei jedem Befehl frisch | bleibt so |
| Zweitnamen (Aliase) | bis zu **10 Minuten** alt | bei jedem Befehl frisch |
| Raumliste für den Prompt der KI | bis zu **10 Minuten** alt | ändert sich mit Home Assistant |
| Freigabe von Räumen im Trockenmodus (`trockenmodus_ausser`) | bis zu 10 Sekunden alt | frisch |
| Plan nach „Soll ich wirklich …?“ | der alte Plan wird ausgeführt | nach dem „Ja“ neu geprüft |
| Integration und Gerät einer Entität | gar nicht bekannt | bei jedem Befehl frisch |

### So wird es gemacht

Zwei Wege, die nicht voneinander abhängen:

1. **Vor dem Schalten wird immer nachgefragt**, zweimal: beim Planen und noch einmal unmittelbar vor dem Senden. Dazwischen kann die KI
   einige Sekunden brauchen, etwa um zwischen zwei Lampen zu wählen, oder Ben überlegt vor dem „Ja“. Beides zählt dadurch nicht.
   Antwortet Home Assistant nicht, wird nichts geschaltet. Auf einen gemerkten Stand wird nie zurückgegriffen.
2. **Home Assistant meldet Änderungen von selbst** über eine ständig offene Verbindung (WebSocket). Damit aktualisiert sich die offene
   Webseite ohne Neuladen. Ist diese Verbindung unterbrochen, leidet nur die Anzeige, nicht die Prüfung aus 1.

**Was die Webseite live zeigt:** neue, gelöschte, umbenannte und in einen anderen Raum verschobene Geräte, neue und entfernte
Integrationen, an/aus und „nicht erreichbar“. Auch eine Freigabe, die in einem anderen Browser geändert wurde.

**Umbenennen schadet nicht:** Gespeichert wird die feste Kennung aus Home Assistant, nicht der Name. Eine umbenannte oder verschobene
Entität behält ihre Einstellung.

### Gemessen am 27.12.2026

An Bens Home Assistant 2026.12.3, nur gelesen, vom PC aus. Mit dem fertigen Programm dauert das Lesen aller 231 Geräte samt Freigabe
31 ms (Median). Auf dem Pi ist es noch zu messen; die Dauer steht dort bei jedem Schaltbefehl im Log („231 Geräte aus Home Assistant
gelesen in … ms“). Die einzelnen Abfragen:

| Abfrage | Dauer (Median) |
|---|---|
| Geräteliste wie heute, 231 schaltbare Entitäten | 19 ms |
| dazu Kennung, Gerät, Integration und Zweitnamen für alle 231 | 7 ms |
| Kontrolle unmittelbar vor dem Senden, eine Entität | 1 ms |
| Verbindung neu aufbauen, falls sie weg ist | 15 ms |

Die Prüfung kostet also rund 10 ms je Befehl, das merkt man nicht. Home Assistant nahm alle nötigen Live-Meldungen an: Entitäten,
Geräte, Bereiche, Etagen und Integrationen. Ankommende Zustandsmeldungen schwankten nur um 2 ms. Eine echte Änderung an Geräten oder
Integrationen habe ich nicht ausgelöst, das kommt in Schritt 6.

### Was „sofort“ nicht heißt

- Zwischen der letzten Kontrolle und dem Schalten liegen wenige Millisekunden. Was schon gesendet ist, lässt sich nicht zurückholen.
- **„Wenn es im Bad unter 18 Grad hat, mach das Licht an“:** Die Temperatur ist im Moment des Lesens aktuell. Danach formuliert die KI
  den Schaltbefehl, das dauert ein paar Sekunden. Die Freigabe wird danach noch einmal geprüft, die Temperatur nicht.
- Auf ein späteres Ereignis wartet der Assistent weiterhin nicht. „Sobald es unter 18 Grad hat“ gehört in eine Automation.

## Bens Haus

231 schaltbare Entitäten in 12 Integrationen, ausgelesen am 27.12.2026. Vorschlag für den Anfang:

| Integration | Schaltbar | Vorschlag |
|---|---|---|
| Philips Hue | 115 | erlaubt, „Hue Bridge“ nur lesen |
| Homematic IP | 22 | erlaubt, „Taster Alarmanlage“ nur lesen |
| Shelly | 1 | erlaubt |
| Tasmota | 10 | nur Tasmota_TV erlaubt und was Ben sonst braucht |
| Nibe (Wärmepumpe S320) | 1 | nicht eingestellt, also nur lesen |
| Alexa, Reolink, Roborock | 40, 11, 5 | nicht eingestellt |
| Homematic (die ältere Anbindung) | 22 | nicht eingestellt, alle nicht erreichbar, vermutlich Altlasten |
| Gruppe, Vorlagen, Skript | 1, 2, 1 | siehe unten |

Die Heizung ist damit ohne eigenen Eintrag geschützt. Thermostate (`climate`) hat Ben keine.

## Beispiele

Mit den Einstellungen von oben, zusätzlich **verboten:** die Integration Reolink.

### Einzelne Befehle und Fragen

| Gesagt | Was passiert | Antwort |
|---|---|---|
| „Fernseher aus“ | wird geschaltet | wie bisher |
| „Umwälzpumpe aus“ | nichts, auch keine Rückfrage | „Die Umwälzpumpe ist nicht freigegeben.“ |
| „Ist die Umwälzpumpe an?“ | wird gelesen | wie bisher |
| „Klingeltaste stumm“ (Reolink) | nichts | „Darauf habe ich keinen Zugriff.“ |
| „Welche Geräte sind an?“ | Liste ohne Reolink | wie bisher |

### Verkettete Befehle

| Gesagt | Was passiert | Antwort |
|---|---|---|
| „Fernseher und Umwälzpumpe aus“ | Fernseher aus | „Erledigt. Die Umwälzpumpe ist nicht freigegeben.“ |
| „Umwälzpumpe aus und wie wird das Wetter?“ | nur das Wetter | „Die Umwälzpumpe ist nicht freigegeben. Morgen wird es …“ |
| „Um 22 Uhr Licht und Umwälzpumpe aus“ | nur das Licht wird geplant | „Geplant … Die Umwälzpumpe ist nicht freigegeben.“ |

### Ganze Räume

| Gesagt | Was passiert | Antwort |
|---|---|---|
| „Wohnzimmer auf 50 %“ | erlaubte Lichter und Rollos auf 50 % | Ton, denn ein gesperrtes Gerät war nicht genannt |
| „Mach alle Schalter aus“ | Rückfrage, dann nur die erlaubten | „Soll ich wirklich …?“ nur mit den erlaubten |
| „Im Hauswirtschaftsraum alle Schalter aus“ | nichts | „Da ist nichts freigegeben.“ |

Was still übersprungen wurde, steht im Log und in der App unter der Antwort. Verbotenes steht nur im Log.

### Wenn …, dann …

| Gesagt | Was passiert | Antwort |
|---|---|---|
| „Wenn die Umwälzpumpe läuft, mach das Flurlicht an“ | Pumpe wird gelesen, dann Licht | wie bisher |
| „Wenn der Fernseher aus ist, mach die Umwälzpumpe aus“ | höchstens gelesen, nichts geschaltet | „Die Umwälzpumpe ist nicht freigegeben.“ |
| „Wenn die Kamera aufzeichnet, mach das Flurlicht an“ | nichts, auch das Licht bleibt | „Darauf habe ich keinen Zugriff, deshalb habe ich nichts geschaltet.“ |

### Währenddessen ändert sich etwas

| Was passiert | Folge |
|---|---|
| Ben sperrt den Fernseher, während „Soll ich wirklich …?“ offen ist | Nach dem „Ja“ bleibt der Fernseher an, mit Ansage |
| Während der Rückfrage kommt eine Lampe in den Hue-Raum dazu | Es wären mehr Geräte als angesagt, deshalb fragt der Assistent noch einmal |
| Eine Aktion ist für 22 Uhr geplant, um 21 Uhr wird das Gerät gesperrt | Um 22 Uhr bleibt es unberührt, mit Ansage |
| Eine Entität wird in Home Assistant einem anderen Gerät zugeordnet | Ab dem nächsten Befehl gilt die Stufe des neuen Geräts |
| Ein Gerät wird gelöscht und neu angelegt | Für Home Assistant ist es ein neues Gerät: Es gilt die Stufe der Integration, und die Webseite meldet die verwaiste Einstellung |

### Gruppen, Szenen, Vorlagen und Skripte

- **Gruppe und Hue-Raum:** wird als Ganzes geschaltet, wenn sie selbst und alle Mitglieder erlaubt sind. Sonst schaltet der Assistent die
  erlaubten Mitglieder einzeln. Wer einen Hue-Raum sperrt, sperrt nicht dessen Lampen; die Webseite weist darauf hin und bietet es an.
- **Szene:** läuft nur, wenn alles darin erlaubt ist, denn teilen lässt sie sich nicht. Hue-Szenen nennen ihre Lampen nicht selbst, sie
  gehören aber zum selben Gerät wie ihr Hue-Raum, und der nennt sie. Das klappt bei 61 von Bens 62 Szenen. Bei der letzten sind keine
  Lampen zu finden. Solche Szenen gibt Ben einzeln frei, wie Skripte.
- **Vorlage und Skript:** Der Inhalt ist nicht sicher zu erkennen; bei „Staubsauger saugen“ und „Wäsche-Check“ nannte Home Assistant
  keine Geräte. Deshalb werden sie einzeln freigegeben.

## Wo geprüft wird

```
Schalten:  Satz → KI: Absicht → frisch lesen → [1] planen(): Gesperrtes herausnehmen, passende Antwort
                → Rückfrage; nach „Ja“ frisch lesen und [1] noch einmal
                → frisch lesen → [2] Werkzeuge._ha(): letzte Kontrolle → Home Assistant
Abfragen:  Satz → [3] Verbotenes genannt? → eigene Geräteliste ohne Verbotenes, sonst Assist → [3] Antwort prüfen → KI
```

1. **Beim Planen** (`schalten.py`): Hier ist bekannt, was genannt war, deshalb entsteht hier die Antwort. Gesperrte Geräte bleiben im
   Programm bekannt und werden markiert. Würden sie fehlen, hieße es „finde ich nicht“, oder die KI wählte ein ähnlich heißendes anderes
   Gerät. Geprüft wird **vor** den Werten, sonst verhindert ein unpassender Wert für ein gesperrtes Gerät den ganzen Befehl.
2. **Beim Senden** (`Werkzeuge._ha`): Durch diese Stelle geht jeder Aufruf, auch geplante Aktionen und die Kacheln der App. Ist etwas
   darin nicht erlaubt, geht er nicht hinaus, auch wenn [1] einen Fehler hat. Aufrufe für ganze Bereiche oder für „alle“ werden
   abgelehnt. Ausgenommen ist nur die Einkaufsliste (`todo`) mit der Liste aus `config.yaml`.
3. **Beim Abfragen**, nur für „Verboten“: `smarthome_geraete` und die eigene Zustandsabfrage lassen Verbotenes weg. Fragen an Assist, den
   eingebauten Sprachassistenten von Home Assistant, werden vorher auf verbotene Namen geprüft. Nennt die Antwort ein verbotenes Gerät,
   wird sie verworfen.

Eine Ablehnung ist endgültig: Die KI bekommt keinen zweiten Versuch, und den Satz spricht das Programm wörtlich.

**Stromüberschuss:** Zähler und andere Sensoren, die Ben in `config.yaml` unter `strom` eingetragen hat, liest diese Funktion weiter,
auch wenn sie verboten sind. Die Webseite weist darauf hin.

## Technik

| Teil | Aufgabe |
|---|---|
| `assistent/freigaben.py` (neu) | Einstellungen laden und speichern, Stufe einer Entität bestimmen. Reine Logik, ohne Netz |
| `assistent/ha_live.py` (neu) | die offene Verbindung: Anfragen, Live-Meldungen, Lebenszeichen alle 30 s, neu verbinden. Ersetzt `ha_aliase.py` und erlaubt wie dieses nur Lesebefehle aus einer festen Liste |
| `werkzeuge.py`, `schalten.py` | Prüfstellen 1 bis 3; die drei Zwischenspeicher für Zweitnamen, Räume und Geräteliste fallen weg |
| `config.py`, `config.example.yaml` | `erlaubte_domains` entfernen, siehe unten |
| `gehirn_basis.py` | nach dem „Ja“ neu planen statt den alten Plan auszuführen |
| `steuerung.py`, `web/` | die Webseite bekommt die Änderungen über den Assistenten (Port 8866), wie heute schon das laufende Log |

- **Nur eine Verbindung**, sie liegt im Assistenten. Das Webinterface bleibt bei der Standardbibliothek und spricht nicht selbst mit Home
  Assistant.
- **Arbeitsspeicher:** Die ganze Geräteliste (1000 aktive Entitäten) braucht beim Einlesen kurz rund 10 MB. Sie wird nur geladen, solange
  die Seite offen ist. Zum Schalten werden nur die schaltbaren Entitäten gelesen.
- **Integration bestimmen:** über das Feld `platform` in der Registrierung. Die Vorlagen-Schnittstelle allein kennt sie bei älteren
  Integrationen nicht, bei Ben fehlte sie für 22 Einträge.
- **`erlaubte_domains` ersetzen:** Schaltbar ist, was in `schalten.DIENSTE` steht. In der Geräteliste der KI stehen wie heute dazu `sensor`
  und `binary_sensor`, fest im Programm. Steht die alte Einstellung noch in einer `config.yaml`, wird sie übergangen und das einmal ins
  Log geschrieben. Dadurch wird nichts frei: Wer dort `climate` herausgenommen hatte, findet die Heizung nach dem Update auf „Nur lesen“.
- **Viele Meldungen auf einmal**, etwa beim Neustart von Home Assistant, werden zu einer Aktualisierung zusammengefasst (0,2 s).

**Gespeichert** wird in `daten/freigaben.json`, wie die Radiosender: gilt mit dem Speichern, ohne Neustart, und bleibt bei Updates
erhalten. Hat inzwischen jemand anders gespeichert, lehnt das Programm ab, statt es zu überschreiben. Ändern kann es nur, wer im
Webinterface angemeldet ist. Es gibt dafür kein Werkzeug und keinen Zugang über die App.

- **Datei fehlt** (nach dem ersten Update): Alles steht auf „Nur lesen“. Der Assistent sagt beim ersten Schaltversuch: „Es ist noch nichts
  freigegeben. Das geht im Webinterface unter Freigaben.“
- **Datei beschädigt:** Es wird nichts geschaltet und nichts im Haus abgefragt, mit Ansage und Hinweis auf der Webseite.

## Webinterface

Neuer Reiter **Freigaben**, von Ben am 27.12.2026 für gut befunden: [mockup_freigaben.html](web/mockup_freigaben.html). Gegenüber der
Vorschau kommt dazu:

- eine Zeile „Live, verbunden mit Home Assistant“. Bei Unterbrechung: „Verbindung unterbrochen, Stand von 14:32 Uhr“. Ein alter Stand
  wird nie als aktuell ausgegeben,
- an/aus und „nicht erreichbar“ je Gerät, live,
- ein Hinweis auf Einstellungen, zu denen es in Home Assistant nichts mehr gibt,
- die ältere Homematic-Anbindung mit ihren 22 Einträgen.

Über der Auswahlliste steht der Hinweis (Ben, 27.12.2026; in der Vorschau schon zu sehen):

> Schlösser und Alarmanlagen kann der Assistent aus Sicherheitsgründen nicht schalten. Sie lassen sich hier auch nicht freigeben.

Kommt eine Meldung herein, während Ben etwas ändert, bleiben seine ungespeicherten Änderungen stehen, und nichts springt beim Scrollen.

## Umsetzung (27.12.2026)

Abweichungen vom Plan und was dabei auffiel:

- **„Nur lesen“-Geräte** bekommt die KI bei der Auswahl unter ähnlichen Namen weiter angeboten, nur Verbotenes fehlt. Sonst nähme sie ein
  ähnlich heißendes freigegebenes Gerät.
- **Artikel:** „Die Umwälzpumpe …“ sagt das Programm nur, wenn der Artikel im Satz stand, sonst „Umwälzpumpe ist nicht freigegeben.“ Das
  Geschlecht wäre geraten.
- **Kacheln mit einem Satz:** Der interne Hinweis an die KI („kommt von einer Taste“) galt als zweiter, noch offener Wunsch. Dadurch durfte
  die KI nach einer fertigen Antwort noch etwas anhängen. Behoben.
- **Messung ohne Modell:** Der Server mit Nemotron und Ornith lief nicht. Der Prompt zum Schalten ist Zeichen für Zeichen gleich geblieben,
  und 4429 aufgezeichnete Antworten aus früheren Messungen liefen durch altes und neues Programm: je 3781 richtig, davon Nemotron 572 von
  607 und Ornith 2153 von 2331, vorher wie nachher. Zwei Fehler fielen dabei auf und sind behoben.
- **Trockenlauf mit Bens echten Geräten** (nur gelesen): Mit dem Vorschlag oben sind 137 der 231 Entitäten erlaubt. „Mach alle Schalter
  aus“ nähme den „Taster Alarmanlage“ mit, wenn Homematic IP erlaubt ist und er nicht eigens auf „Nur lesen“ steht.

## Was die Freigaben nicht können

- **Automationen in Home Assistant:** Schaltet eine Automation die Pumpe, sobald das Licht ausgeht, merkt der Assistent davon nichts.
- **Assist** kennt die Freigaben nicht, das Programm prüft davor und danach. Als zweite Sicherung lässt sich Verbotenes in Home Assistant
  unter „Sprachassistenten“ abwählen. Was nur gelesen werden darf, muss dort freigegeben bleiben.
- **Rückschlüsse:** Ist ein Sensor verboten, ein anderer mit demselben Wert aber nicht, ist der Wert weiter abfragbar.
- **Der Zugangsschlüssel** zu Home Assistant hat weiter volle Rechte. Die Sperre sitzt im Assistenten, nicht in Home Assistant.

## Schritte

Nicht gleichzeitig mit [PLAN_GEHIRN.md](PLAN_GEHIRN.md), beide ändern
dieselben Dateien.

| Schritt | Was | Fertig, wenn |
|---|---|---|
| 0 | **Neu einlesen:** `git status`, `git log`, alle Dateien aus „Technik“ und ihre Tests. Plan anpassen | Abweichungen sind Ben genannt |
| 1 | **Live-Verbindung:** `ha_live.py`, die Zwischenspeicher fallen weg. Am Verhalten ändert sich sonst nichts | Ein geänderter Zweitname oder Raum gilt beim nächsten Befehl; Abbruch, Neustart von Home Assistant und falsches Token sind getestet; Dauer und Speicher auf dem Pi gemessen |
| 2 | **Sperre im Kern:** `freigaben.py`, Prüfstellen 1 und 2, neu prüfen nach dem „Ja“, Gruppen, Szenen, Vorlagen, Skripte. `erlaubte_domains` entfällt | Kein Weg schaltet Gesperrtes: Sprache, geplante Aktion, Kachel, Rückfrage, Ausfall der Verbindung |
| 3 | **Lesesperre und Antworten:** Prüfstelle 3, „wenn …, dann …“, verkettete Befehle | Jede Zeile der Beispieltabellen hat einen Test |
| 4 | **Webinterface:** Reiter mit Live-Anzeige, Auswahl der Kacheln in der App | Eine Änderung erscheint in unter 1 Sekunde, ohne Neuladen |
| 5 | **Messen und Doku:** `tests/messen_schalten.py` mit Nemotron und Ornith. `HOME_ASSISTANT.md`, `WEBINTERFACE.md`, `SICHERHEIT.md`, `ARCHITEKTUR.md`, `GESCHWINDIGKEIT.md`, `PLAN_SKILLS.md`, `OFFENE_PUNKTE.md` | Die alten Sätze sind nicht schlechter geworden |
| 6 | **Am echten Haus:** erst im Trockenmodus. Ben benennt etwas um, verschiebt es in einen anderen Raum und fügt etwas hinzu | Alles gilt sofort. Danach ein echter Schaltversuch, wenn Ben ihn freigibt |

**Schritte 2 bis 4 kommen zusammen auf den Pi.** Nach Schritt 2 allein wäre alles gesperrt, und ohne die Webseite ließe sich nichts
freigeben.

In Schritt 2 wird ein Fehler an derselben Stelle mit behoben: Nennt die KI eine Geräteart, die es im Raum nicht gibt, scheitert heute der
ganze Befehl. „Mach im Wohnzimmer alles aus“ endete im nachgebauten Haus mit „keine Ventilatoren“.

Die vorhandenen Tests gehen davon aus, dass alles schaltbar ist. Ihr nachgebautes Haus bekommt deshalb eine Freigabe für alles.

## Entscheidungen

Von Ben entschieden: drei Stufen, alles gesperrt außer Freigegebenem, Einstellung je Integration, Gerät und Entität, Aufbau der Seite,
immer der aktuelle Stand, `erlaubte_domains` fällt weg (26. und 27.12.2026).

Ebenfalls von Ben entschieden (27.12.2026):

| Frage | Entscheidung |
|---|---|
| Kacheln der App | halten sich an die Freigaben. Tippt man auf eine gesperrte Kachel, erscheint in der App ein kurzer Hinweis |
| Verketteter Befehl mit etwas Gesperrtem | Rest ausführen, Gesperrtes ansagen |
| Gesperrtes war nicht genannt („Wohnzimmer auf 50 %“) | still überspringen, steht im Log und in der App |
| Freigabe auf der Webseite ändern | gilt mit „Speichern“ |
| Hinweis zu Schlössern und Alarmanlagen | bleibt im Wortlaut, auch wenn der „Taster Alarmanlage“ für Home Assistant ein Schalter ist und sich freigeben lässt |
| Umsetzung | alle Schritte. Am echten Haus wird erst geschaltet, wenn Ben es für den Versuch sagt |
