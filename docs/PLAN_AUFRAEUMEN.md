# Plan: Code aufräumen

Stand: 26.12.2026, geprüft am Commit `c7039cc`. **Alle acht Schritte sind umgesetzt.** Offen ist nur Entscheidung E.

## Kurzfassung

- Der Code ist in gutem Zustand: wenig toter Code, viele Tests. Ausgangswert vor dem Aufräumen: 1436 Tests bestanden,
  1 übersprungen.
- **Zwei echte Fehler** sind dabei aufgefallen, beide nachgestellt (Schritt 1). Die Korrekturen habe ich
  probeweise nur im Speicher eingespielt: Sie wirken, und die 315 Tests der vier betroffenen Testdateien bestehen.
- Das Hauptproblem sind **Kopien**: derselbe Ablauf steht mehrmals da, vor allem in `web/modelle.py`, `web/server.py`,
  `gehirn.py`, `werkzeuge.py` und in der App.
- Fünf Punkte muss Ben entscheiden, sie stehen unter [Entscheidungen](#entscheidungen-für-ben).

## Damit nichts kaputt geht

1. Ein Schritt = ein Commit. Nach jedem Schritt laufen alle Tests; erst bei „alles grün“ geht es weiter. Jeder Schritt lässt
   sich einzeln zurücknehmen.
2. Fehler (Schritt 1) und Umbau (ab Schritt 2) werden nie vermischt. Der Umbau soll nichts am Verhalten ändern; wo sich doch
   etwas ändert, steht es in der Tabelle hinter **Achtung**.
3. Vor jedem Zusammenlegen bekommt der alte Zustand einen Test, falls es noch keinen gibt.
4. Texte an das Modell und Suchmuster bleiben wörtlich gleich, sie sind durch Messungen entstanden. Einzige Ausnahme ist
   Fehler 1.2.
5. Es wird nichts am echten Home Assistant geschaltet und nichts auf dem Pi oder dem Sprachserver geändert.

## Reihenfolge

| Schritt | Inhalt | Risiko |
|---|---|---|
| 1 | ✓ Zwei Fehler beheben, mit Regressionstests | klein |
| 2 | ✓ Toten Code entfernen (Python, App, Tests, Webseite) | sehr klein |
| 3 | ✓ Gemeinsame Helfer in `assistent/hilfen.py`, Kopien ersetzen | klein |
| 4 | ✓ Webinterface: `web/server.py`, `web/modelle.py`, `seite.html` | mittel |
| 5 | ✓ Sprache, Audio, Musik, Bluetooth, Start, Steuerung | klein |
| 6 | ✓ Gehirn, Werkzeuge, Schalten | mittel |
| 7 | ✓ Handy-App | mittel, eigene Tests mit Gradle |
| 8 | ✓ Skripte, Hardware, Tests, Doku | klein |

Die Tabellen sind nach Funktion geordnet. In Klammern steht bei jeder Nummer der Schritt.

---

## 1. Die zwei Fehler

### `assistent/gehirn.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 1.1 (1) | Zeile 1510: `_WORT = re.compile(r"[a-zäöüß0-9]{3,}", …)`<br>Zeile 1667: `_WORT = re.compile(r"\w{4,}")` | `_WORT_VIDEO = re.compile(r"[a-zäöüß0-9]{3,}", …)` für `video_aus_verlauf`, `_WORT` bleibt für `platzhalter_fuellen` | Der Name ist doppelt vergeben, die zweite Zeile überschreibt die erste. Wörter mit drei Buchstaben zählen bei Videos deshalb nicht. Nachgestellt: „Poste das Video von der ISS hier rein“ liefert das Katzenvideo statt des ISS-Videos. |
| 1.1 b (1) | `- {"video", "videos", "doku", "das", "dem", …}` | dieselbe Liste, ergänzt um kurze Füllwörter: `"und", "ein", "eine", "vom", "zum", "mit", "für", "auf", "noch", "zeig", "bitte", "www", "com"` | Muss zusammen mit 1.1 kommen. Sonst passt „Zeig mir noch was **und** dann Musik“ plötzlich zu „Katzen **und** Hunde“, das ist ebenfalls nachgestellt. |
| 1.2 (1) | `WERKZEUGE_ALS_TEXT.replace("{liste}", liste)`<br>`.replace("{{", "{").replace("}}", "}")` | In der Vorlage einfache Klammern schreiben, dann nur noch `WERKZEUGE_ALS_TEXT.replace("{liste}", liste)` | Die Klammern werden erst nach dem Einsetzen der Werkzeugliste gekürzt, also auch in der Liste selbst. Aus `}}}}` wird `}}`: Das Modell bekommt ungültiges JSON (nachgestellt). Betrifft nur Server, die Werkzeuge nicht selbst verstehen (`werkzeuge: text`). **Achtung:** Der Prompt ändert sich dort; danach einmal mit einem solchen Modell messen. |

### Ergebnis (26.12.2026)

Beide Fehler sind behoben. Dazu kamen fünf Regressionstests; alle 1441 Tests bestehen, einer wird wie bisher übersprungen.

Gemessen wurde Fehler 1.2 mit erzwungenem `werkzeuge: text`, alte und neue Fassung abwechselnd. Es wurde nichts Echtes
geschaltet. „Schalten“ sind Sätze aus `messen_schalten.py --ohne_direkt`, „Werkzeuge“ sind Timer, Listen, Notizen, Wetter und
geplante Aktionen.

| Modell | Aufgabe | vorher richtig | nachher richtig |
|---|---|---|---|
| alle drei | Werkzeugbeschreibungen, die gültiges JSON sind | 0 von 27 | 27 von 27 |
| Nemotron-3.5-Bolt-E4B | Schalten | 102 von 102 | 102 von 102 |
| Nemotron-3.5-Bolt-E4B | Werkzeuge | 120 von 120 | 120 von 120 |
| Ornith-1.5-9B | Schalten | 100 von 102 | 101 von 102 |
| Ornith-1.5-9B | Werkzeuge | 159 von 168 | 161 von 168 |
| Qwen3.5-2B | Schalten | 129 von 306 | 127 von 306 |
| Qwen3.5-2B | Werkzeuge | 136 von 168 | **120 von 168** |

Für Ornith und Qwen sind die „Werkzeuge“ und für Qwen auch das „Schalten“ die Zahlen der zweiten, größeren Messung. In der
ersten lagen beide Modelle nachher etwas niedriger; bei Ornith hat sich das nicht bestätigt.

- **Besser wird durch das gültige JSON kein Modell.** Nemotron und Ornith kommen mit beiden Fassungen gleich gut zurecht.
- **Qwen3.5-2B wird im Textmodus vermutlich schlechter**, vor allem bei geplanten Aktionen („Mach um 22 Uhr die Rollos
  runter“). Der Unterschied liegt an der Grenze zum Zufall (p = 0,05).
- **Im Alltag betrifft das keins der drei:** Mit `werkzeuge: auto` wählen alle den direkten Weg (`nativ`), nicht den Text.

### Ergebnis von Schritt 2 (26.12.2026)

Alle mit (2) markierten Änderungen sind umgesetzt, außer 7.25 (siehe dort). Außerdem heißt die Grenze aus 3.3 `MAX_SCHRITTE`,
weil es in `config.yaml` schon `max_runden` mit anderer Bedeutung gibt. Tests: 1441 in Python und 133 in der App bestehen, einer
wird wie bisher übersprungen.

### Ergebnis von Schritt 3 (26.12.2026)

`assistent/hilfen.py` ist da, alle mit (3) markierten Kopien sind ersetzt. Vor dem Ersetzen entstanden 16 Tests (`test_hilfen.py`).
Alte und neue Fassung lieferten bei 40.000 zufälligen Eingaben (Texte, Adressen, Gesprächsverläufe) dasselbe Ergebnis.
Einziger sichtbarer Unterschied: Die Nebendatei der lokalen Einkaufsliste endet beim Schreiben auf `.json.neu` statt `.tmp`.
Tests: 1457 in Python bestehen, einer wird wie bisher übersprungen.

### Ergebnis von Schritt 4 (26.12.2026)

Alle mit (4) markierten Änderungen sind umgesetzt, dazu Entscheidung B: `/api/musik/suche` gibt es nicht mehr.

- **Zuerst Tests:** 22 neue Tests hielten das alte Verhalten fest, vor allem die Meldungen der vier Stimmentests. Sie bestanden
  am alten und am neuen Code. Zwei weitere prüfen die gewollten Änderungen.
- **`config.yaml`:** 201.500 Schreibvorgänge an zufälligen Beispieldateien und an `config.example.yaml` lieferten alt und neu dasselbe.
- **Im Browser** am PC mit nachgebauten Geräten durchgeklickt: alle neun Reiter, beide Prompt-Karten, Koppeln mit Aussetzer,
  Stimmentest mit Fehler, Unterhaltung. Keine Skriptfehler.
- **Gewollte Unterschiede:** Lehnt der Assistent eine Anfrage ab, steht sein Grund da statt „nicht erreichbar (HTTPError)“. Beim
  Koppeln fragt die Seite nur noch einmal je fünf Sekunden ab.

Tests: 1481 in Python bestehen, einer wird wie bisher übersprungen.

### Ergebnis von Schritt 5 (26.12.2026)

Alle mit (5) markierten Änderungen sind umgesetzt, das Verhalten bleibt gleich. 17 neue Tests hielten es vorher am alten Code fest,
unter anderem leere und fehlerhafte Antworten der Cloud-Stimmen, Meldungen mitten in der Bluetooth-Liste und Kacheln, deren neuen
Zustand Home Assistant noch nicht gemeldet hat. 5.000 zufällige Musiksuchen und 8.000 Bluetooth-Abläufe (samt aller Befehle und
Zeitgrenzen) lieferten alt und neu dasselbe. Nicht geprüft: echter Ton, echte Boxen, Musik auf dem Pi.

Tests: 1498 in Python bestehen, einer wird wie bisher übersprungen.

### Ergebnis von Schritt 6 (26.12.2026)

Alle mit (6) markierten Änderungen sind umgesetzt.

- **Zuerst Tests:** 44 neue Tests hielten das alte Verhalten am alten Code fest. `test_heimnetz.py` prüft, dass weder eine
  Adresse noch eine Weiterleitung ins Heimnetz geladen wird, `test_kleinigkeiten.py` Einheiten, Ja/Nein-Wörter, Platzhalter und Anzahl.
- **Alt gegen neu:** 12.000 zufällige Schaltwünsche in zwei nachgebauten Häusern und 624 zufällige Fragen an beide Gehirne (eigener
  Server und Claude, KI und Internet nachgebaut) lieferten dasselbe, samt aller Anfragen an die KI.
- **Mit Nemotron am nachgebauten Haus:** Schalten 122 von 123, wie vorher. Radio und Musik alt und neu 120 von 126.
- **Gewollter Unterschied:** `kompakt` versteht auch „on“ und „off“ in Anführungszeichen.

Nicht geprüft: das echte Haus und der Pi. Tests: 1570 in Python bestehen, einer wird wie bisher übersprungen.

### Ergebnis von Schritt 7 (26.12.2026)

Alle mit (7) markierten Änderungen sind umgesetzt, vier davon anders als zuerst geplant (8.2, 8.7, 8.11, 8.13). Dazu kamen fünf weitere
ausgeschriebene Klassennamen und vertauschte Kommentare in `Api.kt`.

- **Zuerst Tests:** `SchnittstelleTest.kt` hielt am alten Code jede Anfrage an den Pi fest, samt Antwort, Fehlern und Abbrechen.
- **Alt gegen neu im Emulator** (nachgebauter Pi am PC): Die alte und die fertige verkleinerte App wurden gleich durchgeklickt: Liste,
  Befehle, Einstellungen, Unterhaltung, Musik und die drei Widgets. Texte und Anfragen sind gleich, es gab keine Abstürze.
- **Gewollter Unterschied:** „Verbindung testen“ zeigt auch „spricht gerade“.

Nicht geprüft: ein echtes Handy, WireGuard und die Spracheingabe. Tests: 141 in der App bestehen.

### Ergebnis von Schritt 8 (26.12.2026)

Alle mit (8) markierten Änderungen sind umgesetzt. Ben hat A und C entschieden: Die alten Bluetooth-Skripte und die Prüfung auf den
Vorgänger sind weg.

- **Zuerst Tests:** Vier neue Tests prüfen, wie `pipewire_einrichten.sh` die `config.yaml` ändert. Sie bestanden vor und nach dem Umbau.
  Neu ist nur, dass Kommentare hinter den geänderten Werten stehen bleiben.
- **Gehäuse:** `hardware/pruefen.py` meldet für alle 20 Druckteile „ALLE OK“, mit denselben Werten wie die drei alten Dateien. Auch
  `passung.py` liefert dasselbe. Die STL-Dateien sind unverändert.
- **Dabei gefunden:** In `hardware/requirements.txt` fehlte `rtree`, ohne das die Prüfung abbricht. `hardware/README.md` nannte für die
  Skripte einen falschen Ordner. Beides ist behoben.

Nicht geprüft: die Skripte auf einem echten Pi und neue Vorschaubilder. Tests: 1577 in Python bestehen, einer wird wie bisher übersprungen.

---

## 2. Neue Datei für gemeinsame Helfer

### `assistent/hilfen.py` (neu, nur Standardbibliothek, wenig RAM)

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 2.1 (3) | Dreimal `for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")): t = t.replace(a, b)` | `def umlaute(text: str) -> str` | Ersetzt die Kopien in `audioweg.py`, `einkauf.py` und `bibliothek.py`. `schalten.py` bleibt, dort wird bewusst anders ersetzt (`ä` → `a`). |
| 2.2 (3) | Dreimal `subprocess.run(…, capture_output=True, text=True, …)` mit demselben `except` | `def befehl_ausfuehren(befehl, timeout=20.0, eingabe=None) -> tuple[int, str]` | Ersetzt `bt._ausfuehren`, `web/system.ausfuehren` und `web/musikquelle.mit_eingabe`. Die Funktionen bleiben von außen einsetzbar, damit die Tests sie nachbauen können. |
| 2.3 (3) | Dreimal Ordner anlegen, Nebendatei schreiben, umbenennen | `def json_schreiben(datei, daten, rechte=None)` | Ersetzt die Kopien in `einkauf.py`, `radio.py` und `web/geraete.py`. Die Datei wird weiter in einem Zug ersetzt. |
| 2.4 (3) | Siebenmal `try: d = json.loads(…) except ValueError: …` und `if not isinstance(d, dict)` | `def json_dict(text) -> dict \| None` | Für `gehirn.py`. Liefert `None`, wenn es kein JSON-Objekt ist. |

---

## 3. Gehirn (KI)

### `assistent/gehirn.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 3.1 (6) | `name in ("timer_stellen", "timer_auflisten", "timer_loeschen")` in Zeile 369 und 2820 | `name in TIMER_WERKZEUGE` | Die Konstante gibt es schon in `timerliste.py`, sie wird aber nirgends benutzt. |
| 3.2 (6) | `def notweg_name(auftrag): return {"smarthome_schalten": "smarthome_schalten", "websuche": "websuche", …}.get(auftrag[0], "")` | `NOTWEG = {"smarthome_schalten", "websuche", "bild_suchen", "video_zeigen"}`<br>`return auftrag[0] if auftrag[0] in NOTWEG else ""` | Das Wörterbuch bildet jeden Namen auf sich selbst ab. |
| 3.3 (2) | `for schritt in range(8):` in `Gehirn.fragen` | `for _ in range(MAX_SCHRITTE):` | `schritt` wird dort nie gelesen. Die `8` steht zweimal und bekommt einen Namen; in `GehirnLokal.fragen` bleibt `schritt`. |
| 3.4 (6) | `getattr(self, "kompakt", lambda: False)()` in Zeile 688 und 740 | `self.kompakt()`, dazu in `GehirnBasis`: `def kompakt(self): return False` | Einfacher zu lesen, gleiches Ergebnis. |
| 3.5 (3) | JSON lesen in `_rezept_beilegen`, `_videos_aus_websuche`, `_video_zur_seite`, `videos_im_verlauf`, `letzter_link`, `_treffer_aus`, `_letzter_link` | `d = json_dict(ausgabe)` | Siehe 2.4. |
| 3.6 (6) | Zweimal `try: anzahl = int(eingabe.get("anzahl") or 3) except (TypeError, ValueError): anzahl = 3` | `anzahl = _ganzzahl(eingabe.get("anzahl"), 3)` | Bei Bildern ist der Ersatzwert 8. |
| 3.7 (6) | Dreimal `r = self.http.post(self.url, json=anfrage)`, `r.raise_for_status()`, `r.json()["choices"][0]["message"].get("content") or ""` | `inhalt = self._inhalt_holen(anfrage)` | In `_ki_json`, `_werkzeug_waehlen`, `_artikel_ermitteln`. Die Fehlermeldungen bleiben beim Aufrufer, sie sind verschieden. |
| 3.8 (6) | Sechsmal `{"id": …, "type": "function", "function": {"name": …, "arguments": json.dumps(…, ensure_ascii=False)}}` | `_aufruf(id, name, argumente)` | Zeilen 2290, 2334, 2680, 2721, 2748, 3095. |
| 3.9 (6) | `gesamt.append(fester_satz)`<br>`bei_text(fester_satz)` | `_sagen(fester_satz, gesamt, bei_text)` | Immer dasselbe Paar, mehrfach vorhanden. |
| 3.10 (6) | Anfang von `Gehirn.fragen` und `GehirnLokal.fragen`: vier Zuweisungen, Verlauf vorbereiten, Rückfrage beantworten | `antwort = self._frage_beginnen(text, bei_text, bei_bildern, bei_videos, handy_timer)` in `GehirnBasis` | Gleicher Ablauf. Nur die Reihenfolge von `_frage_jetzt` und `_verlauf_vorbereiten` ist vertauscht; das ist egal, weil der Verlauf die Frage nicht liest. |
| 3.11 (6) | Ja/Nein-Wörter dreimal in leicht anderen Listen: `("aus", "false", "nein", "0", "off", …)` | `_JA = {"ja", "true", "an", "1", "on"}`, `_NEIN = {"nein", "false", "aus", "0", "off"}` | **Achtung:** `kompakt` versteht dann zusätzlich „on“ und „off“. |
| 3.12 (6) | `kleiner_prompt`: eigene Schleife mit `text.replace("{" + k + "}", str(wert))` | `vorlage_fuellen(text, werte, PLATZHALTER_KLEIN)` | `vorlage_fuellen` macht dasselbe und bekommt die Namen als dritten Wert. |
| 3.13 (2) | `self._frage_jetzt = ""` in `GehirnLokal.__init__` | entfällt | Wird schon in der Basisklasse gesetzt. |
| 3.14 (2) | Kommentar „Zweiter Versuch nach einer leeren Antwort …“ über „Was "denken" an den Server schickt“ (Zeile 2180) | die beiden Kommentare trennen, jeder zu seiner Konstante | Die Zeilen sind verrutscht und lesen sich als ein Satz. |

`GehirnLokal.fragen` ist mit rund 300 Zeilen die unübersichtlichste Stelle im Projekt, siehe [Entscheidung E](#entscheidungen-für-ben).

### `assistent/pruefstand.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 3.15 (6) | `getattr(gehirn, "kompakt", lambda: False)()` | `gehirn.kompakt()` | Folgt aus 3.4. |

### `assistent/timerliste.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 3.16 (6) | `TIMER_WERKZEUGE = (…)`, bisher unbenutzt | bleibt, wird durch 3.1 benutzt | Verwenden statt löschen: eine Liste statt drei. |

---

## 4. Werkzeuge, Strom und Einkauf

### `assistent/werkzeuge.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 4.1 (6) | `_suche_bei`, `_bilder_bei`, `_videos_bei`: dreimal Adresse bauen, `self.http.get(basis + "/search", params=…)`, `raise_for_status`, `.get("results", [])` | `treffer = self._searxng(anfrage, categories="images", safesearch=1)` | Eine Funktion für alle Anfragen an SearXNG. |
| 4.2 (6) | Zweimal `absolut = lambda u: urljoin(basis + "/", u) if u else ""   # noqa: E731` | `self._searxng_adresse(u)` | Die unterdrückte Warnung entfällt mit. |
| 4.3 (6) | Dreimal `"Mozilla/5.0 (X11; Linux aarch64) local-smarthome"` | `BROWSER_KENNUNG = "…"`, dazu `SPRACHEN = "de-DE,…"` | Ein Text, eine Stelle. Die bevorzugte Sprache stand zweimal da. |
| 4.4 (6) | `_bild_bytes` und `_seitenanfang`: dieselbe Schleife „Adresse prüfen, öffnen, Weiterleitung folgen“ | `with self._oeffentlich_oeffnen(url, kopf, erlaubt=…) as r:` | **Achtung, Sicherheit:** Jede Weiterleitung muss weiter einzeln geprüft werden. Test für eine Weiterleitung ins Heimnetz zuerst. Die verschiedenen Größenregeln (Bild: leer, Seite: abschneiden) bleiben beim Aufrufer. |
| 4.5 (6) | `_netz_w` und `_ha_leistung_mittel`: `…get("unit_of_measurement", "W")).lower() == "kw"` | `strom.watt_faktor(zustand)` | Umrechnung kW → W an einer Stelle, auch für 6.4. |
| 4.6 (6) | `_aufrufen(…, roh=False)` und `ausfuehren` wandeln beide in JSON um | `_als_text(ergebnis)` für beide | `isinstance(…, str) … else json.dumps(…)` steht sonst zweimal da. |
| 4.7 (3) | `def _http_adresse(wert)` mit sechs Zeilen | `from .videos import http_adresse` | Wort für Wort gleich mit `videos._sicher`. |
| 4.8 (6) | `getattr(self, "_aliase", (None, {}))`, `getattr(self, "_raeume", (None, []))` | als Standardwerte an der Klasse: `_aliase = (None, {})`, `_raeume = (None, [])` | An der Klasse statt in `__init__`, weil Tests Objekte ohne `__init__` anlegen. Die Werte werden nie verändert, nur ersetzt. |
| 4.9 (6) | Zweimal `[artikel] if isinstance(artikel, str) else artikel` | `_als_liste(artikel)` | Kleine Kopie. |
| 4.10 (2) | `if bool(w.web_anbieter):` | `if w.web_anbieter:` | `bool()` ist überflüssig. |
| 4.11 (2) | `ziel = ziel + _EIN_TAG` mit `_EIN_TAG = timedelta(days=1)` | `ziel += timedelta(days=1)` | Die Konstante wird nur einmal benutzt und steht 1100 Zeilen weiter unten. |
| 4.12 (2) | `text.startswith(("Fehler", "Unbekanntes Werkzeug", "Domain '"))` | `text.startswith(("Fehler", "Unbekanntes Werkzeug"))` | Eine Meldung, die mit `Domain '` beginnt, erzeugt der Code nirgends mehr. |

### `assistent/videos.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 4.13 (3) | `def _sicher(wert)` | `def http_adresse(wert)` | Wird das gemeinsame Original für 4.7. |

### `assistent/strom.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 4.14 (6) | Die Umrechnung steht an drei Stellen: zweimal in `werkzeuge.py`, einmal in `steuerung.py` | `def watt_faktor(zustand: dict) -> float: …  # 1000.0 bei kW, sonst 1.0` | Für 4.5 und 6.4. |

### `assistent/einkauf.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 4.15 (3) | `_norm`: eigene Umlaut-Schleife | `t = umlaute(text.lower().strip())` | Siehe 2.1. |
| 4.16 (3) | `_speichern`: Nebendatei und Umbenennen von Hand | `json_schreiben(self.datei, liste)` | Siehe 2.3. |
| 4.17 (2) | Zweimal `re.match(r"(?i)^([a-z][a-z0-9+.-]*://\|www\.)", …)` | `_LINK = re.compile(…)` | Dasselbe Muster an zwei Stellen. |

---

## 5. Schalten (Home Assistant)

### `assistent/schalten.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 5.1 (2) | `nicht_erreichbar: list[str] = field(default_factory=list)` in `Plan` | entfällt | Wird nie gesetzt und nie gelesen. |
| 5.2 (2) | `_geraet(…, domain, dienst, …, satz, auswahl)`, `_ausnahme(wunsch, ids, haus, satz, auswahl)`, `_szene_statt_farbe(a, haus, erlaubt, satz)` | ohne `dienst`/`satz` bei `_geraet`, ohne `satz` bei den beiden anderen | Diese Werte werden übergeben, aber nie benutzt. Aufrufe in Zeile 848, 858 und 1099 mit anpassen. |
| 5.3 (6) | Dreimal `_basen(set().union(*haus.raum_weit.values(), *haus.etage.values()))` (632, 745, 1064) | `haus.raumwoerter`, einmal in `_Haus.__init__` berechnet | Gleiches Ergebnis, weil sich beide Tabellen danach nicht mehr ändern. Spart auch Rechenzeit. |
| 5.4 (6) | Sechsmal `{"og", "eg", "ug"}` | `_ETAGEN = {"og", "eg", "ug"}` | Ein Name statt sechs Kopien. |
| 5.5 (6) | Zweimal `… for a in aktionen for k in ("geraete", "ausser", "bereiche") for x in _liste(a.get(k))` (634, 696) | `for x in _genannte_namen(aktionen)` | Gleiche verschachtelte Schleife. |
| 5.6 (6) | Zweimal `set().union(*(haus.im_raum(b, tuple(andere)) for b in bereiche)) if bereiche else set(haus.art(*andere))` (882, 888) | einmal vorab als `dort` berechnen | Danach mit `dort \| {…}` arbeiten, nicht mit `\|=`, sonst verändert die zweite Stelle die erste. |
| 5.7 (6) | Zweimal `", ".join(namen[:-1]) + " und " + namen[-1]` in `_schritt_text` | `_und(namen)` | Kopie im selben Absatz. |
| 5.8 (2) | `if len(weg := staende.pop("nicht erreichbar", [])) > 0:` | `if weg := staende.pop("nicht erreichbar", []):` | Eine leere Liste gilt ohnehin als „nein“. |
| 5.9 (2) | `gegen.setdefault(e, (s.dienst, tuple(s.werte.items()))) != (s.dienst, tuple(s.werte.items()))` | `was = (s.dienst, tuple(s.werte.items()))`<br>`if gegen.setdefault(e, was) != was:` | Nicht zweimal dasselbe berechnen. |

---

## 6. Start, Steuerung, Sprache und Musik

### `assistent/__main__.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.1 (5) | Zeile 560 und 632: `tts = tts_erstellen(cfg)`, `audio.Lautsprecher(cfg["audio"]["ausgang"], …)` | `tts, ls = _sprachausgabe(cfg)` | Auch in `Assistent.__init__` (Zeile 143) verwendbar, dort steht dasselbe ein drittes Mal. |
| 6.2 (5) | Dreimal `getattr(getattr(self, "werkzeuge", None), "_musik", None)` (265, 273, 544) | `self._musik_objekt()` | Der doppelte `getattr` bleibt darin: Tests legen Objekte ohne `__init__` an. |
| 6.3 (2) | `for laut in ("httpx", "httpcore", …)`; zweimal `logging.getLogger().setLevel(logging.WARNING)` mit gleichem Kommentar | Name `gespraechig`; einmal `if args.werkzeuge or args.systemprompt_vorlage:` | `laut` bedeutet sonst im Projekt „laut vorlesen“. |

### `assistent/steuerung.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.4 (6) | `strom_kw`: `if (… or "W").strip().lower() != "kw": wert /= 1000` | `if strom.watt_faktor(z) == 1: wert /= 1000` | Siehe 4.5. Der Rest bleibt eigenständig, weil er bei „nicht verfügbar“ bewusst einen Fehler wirft: Der letzte Wert bleibt dann stehen. |
| 6.5 (2) | `import time` in `StromCache.__init__` und `app_status` | entfällt | Ist oben schon importiert. |
| 6.6 (2) | `from .anhaenge import MAX_KOERPER_BYTES  # noqa: E402` mitten in den Konstanten; zweimal `from urllib.parse import parse_qs, urlparse` in `do_GET` | alles oben in die Importe | Kein RAM-Nachteil, beides wird immer gebraucht. |
| 6.7 (5) | Zweimal `{"zustand": "off" if dienst == "turn_off" else "on", "helligkeit": None}` | einmal vorab als `erwartet` | Kopie innerhalb von `umschalten`. |

### `assistent/sprechen.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.8 (5) | `Gradium._anfragen` und `ElevenLabs._anfragen`: Status prüfen, gerade Länge, leer?, `np.frombuffer(…) / 32768` | `ton = _pcm_lesen(r)` | Fünf gleiche Zeilen. **Achtung:** Bei ElevenLabs bleibt die Zeile mit den Credits erhalten. |
| 6.9 (5) | Viermal `if r.status_code >= 400: raise RuntimeError(f"{r.status_code}: {r.text[:200]}")` | `_pruefen(r)` | Im Stromfall muss vorher weiter `r.read()` stehen. |
| 6.10 (5) | Viermal `np.zeros(int(self.rate * 0.12), dtype=np.float32)` | `_pause(self.rate)` mit `SATZPAUSE_S = 0.12` | Eine Stelle, um die Pause zu ändern. |
| 6.11 (5) | Viermal `Piper(cfg["stimmen_ordner"], t["stimme"], t["tempo"])` in `tts_erstellen` | `def piper(): return Piper(…)` darin, übergeben als `piper` | `Piper` muss weiter erst beim Aufruf nachgeschlagen werden, fünf Tests ersetzen es. |
| 6.12 (2) | `def __init__(self, tts: Piper, …)` in `Stimme` | `tts` ohne diese Angabe | Stimmt nicht: Es kann jede Sprachausgabe sein. |

### `assistent/hoeren.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.13 (5) | Dreimal `log.info("STT %s: %.1fs für %.1fs Ton: %r", …, len(pcm) / 16000, text)` und `return bereinigen(text)` | `return self._ergebnis(text, pcm, t)` | Gemeinsame Oberklasse `_Erkenner`. |
| 6.14 (2) | `16000` an vier Stellen (275, 296, 317, 326) | `RATE_IN` | Die Konstante ist in der Datei schon importiert. |

### `assistent/audio.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.15 (2) | `def ton_fehler(rate)` | entfällt | Wird nirgends aufgerufen, auch nicht in Tests. |
| 6.16 (2) | `def _erledigt(self, sprache: bool = True)` | `def _erledigt(self, sprache: bool)` | Der Standardwert wird nie benutzt. |

### `assistent/audioweg.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.17 (3) | `_woerter`: eigene Umlaut-Schleife | `t = umlaute(text.lower())` | Siehe 2.1. |
| 6.18 (5) | `bt_geraete` und `boxen_suchen`: `teile = z.strip().split(" ", 2)`, `if len(teile) < 2 or teile[0] != "Device" or not MAC.match(teile[1])` | `for mac, name in bt.geraete_lesen(aus):` | Dieselbe Prüfung steht ein drittes Mal in `bt.py`. |
| 6.19 (5) | Mehrmals `re.search(r"^\s*Paired:\s*yes", info, re.MULTILINE)` | `bt.ja(info, "Paired")` | Gibt es in `bt.py` und in `_diagnose` schon als innere Funktion. |
| 6.20 (5) | Zweimal `next((a for a in … if (a.get("mac") or "").upper() == mac.upper()), None)` | `self._knoten(mac)` | „Ausgabe zu dieser Box suchen“. |
| 6.21 (2) | `rc, aus = getattr(self, "_letzter_connect", (1, ""))` | Klassenwert `_letzter_connect = (1, "")`, dann `_, aus = self._letzter_connect` | `rc` wird nie gelesen. An der Klasse, weil ein Test ohne `__init__` arbeitet. |

### `assistent/bt.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.22 (3) | `def _ausfuehren(befehl, timeout=10.0)` | `befehl_ausfuehren` aus `hilfen.py` | **Achtung:** `verfuegbar()` prüft `self._run is _ausfuehren`; der Vergleich muss auf die neue Funktion zeigen. |
| 6.23 (5) | Zerlegen der Geräteliste in `geraete()` | `geraete_lesen(aus)` und `ja(info, feld)` als Funktionen der Datei | Original für 6.18 und 6.19. |

### `assistent/musik.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.24 (2) | `for i in range(pos + 1, len(neu)):` | `for _ in range(pos + 1, len(neu)):` | `i` wird nicht gelesen. |
| 6.25 (5) | Dreimal `self.mpv.setzen("volume", mpv_lautstaerke(…))` | `self._lautstaerke_anwenden()` | Gleicher Aufruf; der Wert kommt immer aus `_ziel_lautstaerke()`. |
| 6.26 (5) | `self._log_pfad = daten / "mpv.log"` neben `log_pfad=daten / "mpv.log"` | `log_pfad = daten / "mpv.log"` einmal bilden | Der Pfad steht zweimal da. `self._log_pfad` bleibt, weil `mpv` auch von außen übergeben werden kann. |

### `assistent/bibliothek.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.27 (3) | `normalisieren`: Umlaute und Akzente in einer Schleife | `umlaute(t)`, danach nur noch die Akzente und `&` | Siehe 2.1. |
| 6.28 (2) | `if not zeilen and art in ("auto",):` | `if not zeilen and art == "auto":` | Liste mit nur einem Eintrag. |
| 6.29 (2) | `art == "alles" or (not normalisieren(suche) and art in ("auto", "alles"))` | `art == "alles" or (art == "auto" and not normalisieren(suche))` | „alles“ ist vorn schon abgedeckt. |
| 6.30 (5) | Viermal `all(f" {w}" in f" {feld} " for w in woerter)`, dazu `in_feld` (Zeile 313) mit demselben Inhalt | `_enthaelt(feld, woerter)` | Die Stelle in Zeile 330 benutzt `any` und bleibt. |

`schliessen()` benutzen nur die Tests. Es bleibt: Unter Windows lässt sich die Testdatenbank sonst nicht löschen.

### `assistent/radio.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.31 (3) | `_schreiben`: Nebendatei und Umbenennen von Hand | `json_schreiben(self.datei, liste)` | Siehe 2.3. Das `except OSError` mit der Meldung bleibt. |

---

## 7. Webinterface

### `assistent/web/server.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.1 (2) | `from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer` | ohne `ThreadingHTTPServer` | Unbenutzt, der Server kommt aus `steuerung.RuhigerServer`. |
| 7.2 (2) | `code, einlesen = …` (348), `code, e = …` (1040, 1042), `code, e["musik"] = …` (327) | `code, _ = …` bzw. `_, e = …` | Nie gelesene Werte. In Zeile 348 wird `code` gebraucht, `einlesen` nicht. |
| 7.3 (4) | Fünfmal `port = int(….get("port", 8866))` und `urllib.request.Request(f"http://127.0.0.1:{port}…")` | `app.steuerung_request(pfad, daten, roh, art)` | In `_steuerung`, `steuerung_anfrage`, `steuerung_roh`, `_app_fragen`, `_app_sprechen_strom`. |
| 7.4 (4) | `_steuerung` mit eigenem Ablauf | `return self.steuerung_anfrage(pfad, daten, timeout=5)[1]` | **Achtung:** Antwortet der Assistent mit einem Fehler, erscheint dann sein Text statt „nicht erreichbar (HTTPError)“. Das ist besser, aber anders. |
| 7.5 (4) | Fünfmal `{"fehler": f"Assistent nicht erreichbar ({e.__class__.__name__})"}` | `nicht_erreichbar(e)` | Ein Text, eine Stelle. |
| 7.6 (4) | `systemprompt_vorlage` und `werkzeuge`: letzte JSON-Zeile einer Ausgabe suchen | `json_zeile(aus)` | Gleiche Schleife. |
| 7.7 (4) | `_app_fragen` und `_logs_live`: sechs gleiche Zeilen Kopfdaten für `text/event-stream` | `self._sse_beginnen()` | Wörtlich gleich. |
| 7.8 (4) | Elfmal `return self._json(400 if "fehler" in e else 200, e)` | `return self._ergebnis(e)` | Kürzer, gleiche Antwort. |
| 7.9 (4) | Dreimal `self._json(200 if rc == 0 else 500, {"ok": rc == 0, "ausgabe": aus.strip()[:500]})` | `self._befehl_ergebnis(rc, aus)` | Zeile 985 kürzt auf 300 statt 500 Zeichen, das wird als Wert übergeben. |
| 7.10 (4) | `/api/musik/suche` und `/api/app/musik/suche` mit denselben zwei Zeilen | die erste fällt weg | Entscheidung B: entfernt am 26.12.2026. |
| 7.11 (2) | `def musik_einstellungen(self, mit_status: bool = True)` | ohne `mit_status` | Der einzige Aufruf nutzt immer den Standardwert. |
| 7.12 (2) | `from ..anhaenge import … # noqa: E402` in Zeile 42; zweimal `from ..config import STANDARD`, einmal `laden` in Funktionen | oben in die Importe | `config` ist ohnehin schon geladen. |

### `assistent/web/modelle.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.13 (4) | In `_phonon_starten`, `_server_starten`, `_gradium_starten`, `_elevenlabs_starten`, `_vosk_starten`, `laden_starten`: Sperre, „Es läuft schon ein Download.“, `self.auftrag = {…}`, Thread starten | `return self._auftrag_starten("stimme", wid, "Teste Gradium …", self._gradium_testen, stimme, anwenden)` | Die größte Kopie im Projekt. Prüfen und Setzen bleiben unter derselben Sperre. |
| 7.14 (4) | `_phonon_testen`, `_server_testen`, `_gradium_testen`, `_elevenlabs_testen`: gleiches `try`, `except`, `self.auftrag.update(fertig=True, **ergebnis)` | `self._testen("Gradium-Test", "Gradium antwortet.", lauf, uebernehmen, anwenden)` | Der Zusatztext von Phonon zur Rechenzeit bleibt in dessen eigener Funktion. |
| 7.15 (4) | `_gradium_anfrage` und `_elevenlabs_anfrage`: gleiche 14 Zeilen für Senden und Fehler | `return self._wav_holen("Gradium", url, {"x-api-key": schluessel}, daten)` | Verschieden sind nur Adresse, Kopfzeile und Inhalt. Die Meldungen bleiben wörtlich gleich. |
| 7.16 (4) | Fünfmal `(text or "").strip()[:200] or "Hallo, so klinge ich. Was kann ich für dich tun?"` in `probe` | einmal am Anfang von `probe`, dazu `PROBESATZ = "…"` | Auch `_phonon_testen` benutzt den Satz. |
| 7.17 (4) | Neunmal `{"User-Agent": "local-smarthome"}` | `KENNUNG = {"User-Agent": "local-smarthome"}`, sonst `{**KENNUNG, …}` | Eine Stelle. |
| 7.18 (4) | `yaml_wert_setzen`: Anfang, Ende und Einrückung eines Abschnitts suchen | `_abschnitt(zeilen, name) -> (kopf, ende)` und `_einrueckung(zeilen, kopf, ende)` | Wörtlich gleich in `schnellzugriff.befehle_setzen`. **Achtung:** Hier wird Bens `config.yaml` geschrieben. 15 Teststellen decken das ab, sie bleiben unverändert. |

### `assistent/web/schnellzugriff.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.19 (4) | `kopf = next(…)`, `ende = next(…)`, `einr = next(…)` | die beiden Funktionen aus 7.18 | Sie kommen in eine kleine Datei `web/yaml_text.py`, damit `modelle.py` und `schnellzugriff.py` sich nicht gegenseitig importieren. |

### `assistent/web/system.py`, `assistent/web/musikquelle.py`, `assistent/web/geraete.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.20 (3) | `system.ausfuehren` | `from ..hilfen import befehl_ausfuehren as ausfuehren` | Der Name bleibt, `server.py` importiert ihn von dort. |
| 7.21 (2) | `def dienst(self, aktion: str, dienst: str = DIENST)` in `system.py` | `def dienst(self, aktion: str)` | Der zweite Wert wird nie übergeben. |
| 7.22 (3) | `musikquelle.mit_eingabe(befehl, eingabe, timeout=60)` | `befehl_ausfuehren(befehl, timeout=60, eingabe=eingabe)` | Siehe 2.2. Das Passwort geht weiter nur über die Eingabe, nie über die Befehlszeile. |
| 7.23 (3) | `geraete._speichern`: Nebendatei, `chmod(0o600)`, Umbenennen | `json_schreiben(self.datei, self._geraete, rechte=0o600)` | **Achtung:** Die Rechte müssen vor dem Umbenennen gesetzt sein, wie heute. |

### `assistent/web/__main__.py`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| – | `logging.basicConfig(…)` wie in `assistent/__main__.py` | bleibt | Zwei Programme, drei Zeilen. Ein gemeinsamer Helfer bringt hier nichts. |

### `assistent/web/seite.html`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.24 (2) | `let dienstLaeuft = true, configGeladen = null;` und `dienstLaeuft = an;` | `let configGeladen = null;` | Wird gesetzt, aber nie gelesen. |
| 7.25 (2) | `id="karte-musik"` | bleibt | War ein Irrtum: `test_radio.py` braucht die Kennung, um die Reihenfolge im Reiter „Musik“ zu prüfen. |
| 7.26 (4) | `serverAdresse()` und Zeile 1363: `….value.trim().replace(/\/+$/, "")` | `urlOhneStrich($("lokalurl").value)` | Die Funktion gibt es schon, sie muss nur weiter nach oben. |
| 7.27 (4) | 13-mal `$("…").className = "meldung"` | `meldungWeg("…")` | Eine Funktion mit klarem Namen. |
| 7.28 (4) | `ladePrompt` und `ladeKlein`: Vorlage, Sperre, Quelle und Platzhalter setzen | `vorlageZeigen(stand, "prompt", j)` für Vorlage, Sperre und Platzhalter | Nur der gleiche Teil. Quelle und Hinweise zum Kompaktmodus sind verschieden und bleiben getrennt. |
| 7.29 (4) | `ladeBtListe`: fragt `/api/bt` ab und ruft dann `ladeBt()` auf, das noch einmal fragt | `zeigeBt(j)` mit der schon geholten Antwort, bei einem Aussetzer bleibt die Liste stehen | Spart eine doppelte Anfrage alle fünf Sekunden während des Koppelns. |

Die Markierungen `CHAT-LOGIK-ANFANG` und `CHAT-LOGIK-ENDE` bleiben, ein Test liest den Teil dazwischen.

---

## 8. Handy-App

Pfad: `android/app/src/main/java/de/wohnzimmer/assistent/`

### `AppModell.kt`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 8.1 (7) | `hinzufuegen`, `abhaken`, `loeschen`: starten, Sperre, `api.einkaufAendern(…)`, Zwischenspeicher, Widget, `catch` | `einkaufSenden(senden = { api.einkaufAendern(…) }, erfolg = …, offline = …, fehler = …)` | Dreimal derselbe Ablauf. Die drei verschiedenen Reaktionen auf Fehler bleiben als Übergabe. |
| 8.2 (7) | `befehlAusfuehren` und `umschalten`: eigene Auswertung mit `when (e) { is FrageEreignis.Stueck -> …` | `KachelAusfuehrung.ausfuehren(api, b, …)` | Das gibt es schon für das Widget, mit denselben Zeilen, auch für direkt geschaltete Geräte. Den neuen Zustand für die Kacheln liefert `Ergebnis.geraet`. |
| 8.3 (7) | Dreimal `java.text.SimpleDateFormat("HH:mm", java.util.Locale.GERMANY).format(java.util.Date())` | `BefehleLogik.uhrzeit()` | Eine vierte Kopie steht in `SchnellzugriffWidget.kt`. |
| 8.4 (7) | `private fun zustandText(z: String, spricht: Boolean)` | `BefehleLogik.zustandText(it)` | Dieselbe Übersetzung gibt es schon. **Achtung:** „Verbindung testen“ zeigt dann auch „spricht gerade“ an. |
| 8.5 (7) | Dreimal `de.wohnzimmer.assistent.widget.SchnellzugriffWidget.aktualisieren(…)` | normaler `import` | Lesbarer. |

### `daten/Api.kt`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 8.6 (7) | `fragen` und `sprechen`: `callbackFlow`, `launch(Dispatchers.IO)`, `catch (e: ApiFehler)`, `catch (e: IOException)`, `awaitClose` | `private fun <A, T> strom(pfad, art, daten, lesenS, schreibenS, lesen): Flow<T>` | Gleicher Rahmen, nur das Lesen ist verschieden. **Achtung:** Abbrechen und die Unterscheidung „schon gesendet“ müssen erhalten bleiben, dafür gibt es Tests in `ApiTest.kt`. |
| 8.7 (7) | 17-mal `json.decodeFromString(X.serializer(), get(…))` | `holen(pfad, X.serializer())` und `senden(pfad, A.serializer(), daten, X.serializer())` | Weniger Klammern, gleiche Wirkung. Anders als zuerst geplant bleiben die Serializer ausgeschrieben: So hängt nichts davon ab, was R8 in der fertigen App weglässt. |
| 8.8 (2) | `@SerialName("letzte_frage") val letzteFrage` | entfällt | Wird nie gelesen. Unbekannte Felder vom Pi werden schon übergangen (`ignoreUnknownKeys`). |

`einkauf()` und die Felder `hinzugefuegt` und `geloescht` benutzen nur die Tests. Sie bleiben, sie prüfen die Schnittstelle.

### Übrige Dateien

| Nr. | Datei | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|---|
| 8.9 (2) | `daten/Speicher.kt` | `suspend fun einkaufCache()` | entfällt | Nie aufgerufen, die App nutzt `einkaufCacheGanz()`. |
| 8.10 (7) | `daten/Speicher.kt` | Mehrmals `try { Api.json.decodeFromString(…) } catch (e: Exception) { emptyList() }` | `jsonOderNull(p[K.X], Y.serializer())?.artikel ?: emptyList()` | Eine Funktion für „gespeichertes JSON lesen, sonst leer“. |
| 8.11 (7) | `daten/Musik.kt` | Siebenmal `catch (e: CancellationException) { throw e }` vor `catch (e: ApiFehler) { … }` | entfällt | Ohne Wirkung: Abbrechen ist kein `ApiFehler` und wird von selbst weitergereicht. Eine eigene Funktion braucht es deshalb nicht. |
| 8.12 (2) | `ui/Thema.kt` | `Gruen`, `GruenHell`, `Bernstein`, `Papier`, `Papier2`, `Linie`, `Tinte`, `Tinte2`, `Tinte3` | entfallen | Unbenutzt. `BernsteinHell` und `Offline` bleiben. |
| 8.13 (7) | `ui/Bilder.kt`, `ui/Videos.kt` | `RunderKnopf` = `Knopf`, `oeffnen` = `extern` | `KnopfAufBild` in `ui/Bausteine.kt`, `imBrowserOeffnen` in `ui/Links.kt` | Wörtlich gleich bis auf den Namen. Neue Namen, weil `ui/MusikBildschirm.kt` einen anderen `RunderKnopf` hat. |
| 8.14 (7) | `widget/EinkaufWidget.kt`, `widget/SchnellzugriffWidget.kt` | `PAPIER`, `WEISS`, `TINTE`, `TINTE2`, `ROT` doppelt | `widget/WidgetFarben.kt` | Gleiche Farbwerte. |
| 8.15 (7) | `ui/BefehleBildschirm.kt`, `widget/SchnellzugriffWidget.kt` | Zuordnung `"licht" to R.drawable.ic_licht, …` doppelt | `SYMBOLE` und `befehlSymbol` in `ui/Symbole.kt` | Ein neues Symbol muss sonst an zwei Stellen eingetragen werden. |
| 8.16 (2) | `ui/Anhaenge.kt` | Importe `getValue`, `setValue`, `mutableStateOf`, `remember`, `LocalContext` | entfallen | Unbenutzt. |
| 8.17 (2) | `ui/Hauptbildschirm.kt` | Importe `Arrangement`, `Alignment`, `TextAlign`, `dp` | entfallen | Unbenutzt. |
| 8.18 (2) | `ui/MusikBildschirm.kt`, `ui/UnterhaltungBildschirm.kt` | Importe `widthIn` bzw. `Switch`, `SwitchDefaults` | entfallen | Unbenutzt. |

---

## 9. Skripte, Hardware, Tests und Doku

### Shell-Skripte

| Nr. | Datei | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|---|
| 9.1 (8) | `pipewire_einrichten.sh` | eigenes `def setzen(s, block, schluessel, wert)` im eingebetteten Python | `from assistent.web.modelle import yaml_wert_setzen` | Zwei Programme zum Ändern von `config.yaml` sind eins zu viel. **Achtung:** `empfaenger` muss dann `True` heißen, nicht `"true"`. Vorher prüfen, dass das Skript an dieser Stelle die `.venv` hat. |
| 9.2 (8) | `bluetooth.sh`, `bt_empfaenger.sh` | überholte Skripte | entfallen | Entscheidung A. `pipewire_einrichten.sh` kann alles davon. |
| 9.3 (8) | `oneclickinstall.sh` | Abbruch bei `assistent.service` | entfällt | Entscheidung C. |

### Hardware

| Nr. | Datei | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|---|
| 9.4 (8) | `gehaeuse_cm4/d118/passung.py`, `gehaeuse_cm4/d131/passung.py`, `gehaeuse_pi5/passung.py` | `import numpy as np` | entfällt | Unbenutzt. |
| 9.5 (8) | `gehaeuse_cm4/render/bilder.py`, `gehaeuse_pi5/render/bilder.py` | `auge = (255, -330, 215)`, bei CM4 auch `ziel` | entfallen | Nie gelesen. Beim Pi 5 wird `ziel` gebraucht und bleibt. |
| 9.6 (8) | `gehaeuse_cm4/render/bilder.py` | `titel="local-smarthome flach  ·  Ø 131 × 87 mm"` | `f"… Ø {2 * G.R:.0f} × 87 mm"` | Das Skript zeichnet als Standard Ø 118, schreibt aber Ø 131 darüber. |
| 9.7 (8) | `gehaeuse_cm4/d118/`, `gehaeuse_cm4/d131/`, `gehaeuse_pi5/` | je ein `pruefen.py`, alle drei wörtlich gleich | eine Datei `hardware/pruefen.py`, ohne Angabe für alle Gehäuse | Ein Ordner ohne STL-Dateien ist jetzt ein Fehler, vorher hieß es auch dann „ALLE OK“. `hardware/README.md`, die Anleitungen und `CLAUDE.md` mit anpassen. |

### Tests

| Nr. | Datei | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|---|
| 9.8 (2) | `test_schalten.py` | Importe `auswahl_lesen`, `ist_ja`, `ist_nein`, `schalt_prompt`, `schaltsatz`, `NAMEN` | entfallen | Unbenutzt. |
| 9.9 (2) | `test_tempo.py`, `test_anhaenge.py` | Importe `pytest` bzw. `FakeGehirn` | entfallen | Unbenutzt. |
| 9.10 (8) | 13 Testdateien | fast gleiche `cfg`-Vorbereitung in jeder Datei | eine in `conftest.py`, die Abweichungen stehen als `CFG` in der Testdatei | Zuerst waren nur sechs Dateien gezählt. |

### Doku

| Nr. | Datei | Alter Text | Neuer Text | Erklärung |
|---|---|---|---|---|
| 9.11 (8) | `CLAUDE.md` | „~145, ca. 1 min“ | „rund 1580, etwa 9 min“ | Gezählt nach Schritt 8. |
| 9.12 (8) | `CLAUDE.md` | `/mnt/musik`, `/usr/local/sbin/assistent-musik-einhaengen` | `/mnt/local_smarthome_musik`, `/usr/local/sbin/local-smarthome-musik-einhaengen` | So heißen sie im Code. |
| 9.13 (8) | `docs/ENTWICKLUNG.md` | – | Absatz zu `hilfen.py` und `web/yaml_text.py` | Damit neue Kopien gar nicht erst entstehen. |

---

## Entscheidungen für Ben

| | Frage | Empfehlung |
|---|---|---|
| **A** ✓ | `bluetooth.sh` und `bt_empfaenger.sh` löschen? Die Doku nennt sie „überholt“ und „nur noch für Sonderfälle“. `bt_empfaenger.sh` ruft außerdem `bluetoothctl` direkt nach dem Neustart des Dienstes auf, was laut `CLAUDE.md` abstürzen kann. | **Löschen**, samt der Verweise in Doku, `config.py`, `bt.py` und `test_web.py`. In Git bleiben sie auffindbar. |
| **B** ✓ | Adresse `GET /api/musik/suche` entfernen? Die Webseite benutzt sie nicht, die App hat eine eigene. Sie steht aber in `docs/API.md`. | **Entfernen**, außer du rufst sie selbst irgendwo auf. |
| **C** ✓ | Prüfung auf den Vorgänger (`assistent.service`) in `oneclickinstall.sh` entfernen? | **Entfernen**, den alten Assistenten gibt es nicht mehr. |
| **D** | Fehler 1.2 ändert den Prompt für Modelle ohne eigene Werkzeugunterstützung. Vorher und nachher messen? | **Ja**, mit `tests/messen_schalten.py`; das schaltet nichts Echtes. |
| **E** | `GehirnLokal.fragen` (rund 300 Zeilen) in benannte Schritte zerlegen und `gehirn.py` (3161 Zeilen) aufteilen? | **Erst nach Schritt 8** als eigener Plan: [PLAN_GEHIRN.md](PLAN_GEHIRN.md). Das ist der größte Gewinn an Lesbarkeit, aber auch das größte Risiko, denn die Reihenfolge darin ist durch Messungen entstanden. |

---

## Bewusst nicht ändern

| Stelle | Grund |
|---|---|
| `stt_server/server.py` und `stt_server/tts_server.py`: gleiche Teile (`_darf`, `do_GET`, `_json`) | Beide werden einzeln auf einen anderen Rechner kopiert. Eine dritte, gemeinsame Datei müsste überall mit; fehlt sie, startet die Sprache nicht. Das ist die rund 35 Zeilen nicht wert. |
| Parameter `threads` bei `vosk` und `prompt` bei `erkennen` in `stt_server/server.py` | Unbenutzt, aber alle Erkenner haben dieselbe Form. |
| `gehaeuse.py` in `d118/` und `d131/` | `d131` ist laut `LIESMICH.md` ein gesicherter alter Entwurf. Gemeinsamer Code könnte ihn unbemerkt verändern. |
| `env_setzen` und `systemprompt_speichern` in `web/server.py` | Sie schreiben auch über eine Nebendatei, haben aber eigene Regeln. Die `.env` enthält Schlüssel. |
| WAV lesen und schreiben in `hoeren.py`, `steuerung.py`, `sprechen.py`, `web/probe.py`, `web/modelle.py` | Je zwei bis fünf Zeilen mit verschiedenen Formaten. `probe.py` läuft als eigener Prozess, und das Webinterface soll die Sprachpakete nicht laden. |
| Methoden `_w_…` in `werkzeuge.py` | Sehen unbenutzt aus, werden aber über ihren Namen aufgerufen. |
| Texte an die Modelle, Muster mit Datum im Kommentar | Durch Messungen entstanden. |
| „westliche Jalousie“ und „Wohnung“ in der Schaltprüfung | Von Ben zurückgestellt. |

## Was geprüft wurde

- **Zeile für Zeile gelesen:** der Python-Code in `assistent/` und `stt_server/` (in `web/regler.py` ohne die Tabelle der
  Einstellungen), das Skript in `seite.html` und die Shell-Skripte. Alle zehn Skripte bestehen `bash -n`.
- **Teils gelesen, teils mit Prüfskript:** die Handy-App. `AppModell.kt` und `Api.kt` größtenteils, die übrigen Dateien nur
  an den gemeldeten Stellen. Dort können noch kleinere Kopien stecken.
- **Nur mit Prüfskript:** HTML und CSS der Webseite, die Tests, die Gehäuse-Skripte.
- **Gegenprobe:** Toter Python-Code wurde im ganzen Projekt gesucht, auch in Tests und Doku. Die 133 App-Tests (Gradle)
  bestehen vor und nach Schritt 2.
- **Dateien ohne Befund:** in `assistent/` `anhaenge.py`, `config.py`, `einrichten.py`, `ha_aliase.py`, `leds.py`,
  `nachpruefen.py`, `protokoll.py`, `rezept.py`, `waehrung.py`; in `assistent/web/` `aktualisieren.py`, `netz.py`, `qr.py`,
  `probe.py`, `regler.py`; dazu `install.sh`, `web_einrichten.sh`, `musik_einrichten.sh`, `musik_einhaengen.sh`,
  `searxng_einrichten.sh`, `stt_server/einrichten_debian.sh` und `stt_server/starten.ps1` (höchstens Kleinigkeiten, bei denen Umbauen mehr Risiko als Nutzen bringt).
