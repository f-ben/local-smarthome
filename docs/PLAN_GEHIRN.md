# Plan: `gehirn.py` aufteilen

Stand: 26.12.2026. **Schritte 1 bis 4 sind umgesetzt, 5 bis 7 noch nicht.** Danach entscheidet Ben neu. Das ist Entscheidung E aus
[PLAN_AUFRAEUMEN.md](PLAN_AUFRAEUMEN.md). Zeilennummern gelten für den Commit `2b62e28`, also für die alte, ungeteilte `gehirn.py`. Vor
Schritt 5 müssen sie neu bestimmt werden.

### Was bei der Umsetzung anders kam als geplant

- **1.2 b:** Bei großen Modellen zählt ein Aufruf nur als erledigt, wenn er geklappt hat und nicht bloß zurückgestellt war. Sonst wäre ein
  zurückgestellter Eintrag für die Einkaufsliste verloren gegangen.
- **Dritter Fehler, mit behoben:** Bei kleinen Modellen galt auch ein nur zurückgestellter Schaltauftrag als „schon ausgeführt“ („Wenn …,
  mach das Licht im Büro und im Bad an“).
- **1.2 a:** Der Satz am Ende nennt, was erledigt ist, auch bei Notiz, geplanter Aktion und Einkaufsliste. Das stumme Ende nach 8
  Schritten gab es bei Claude genauso; es ist dort mit behoben (`_stummes_ende`).
- **Schritt 2:** Alle Tests stehen in `tests/test_gehirn_ablauf.py`. In `fragen` (beide), `_strom` und `_anfragen` gibt es keine Zeile
  mehr ohne Test.
- **Schritt 3:** 162 Blöcke, jeder wörtlich mit dem Original verglichen. Vor Schritt 4 bestanden alle Tests ohne Änderung an den Tests.

## Kurzfassung

- `gehirn.py` hat 3151 Zeilen. Daraus werden acht Dateien, jede mit einer Aufgabe. Die Funktion `GehirnLokal.fragen` (281 Zeilen, bis
  zu 8 Ebenen tief verschachtelt) wird in benannte Schritte zerlegt.
- **Das Verschieben ist ausprobiert:** In einer Kopie außerhalb des Projekts habe ich die Datei aufgeteilt. Alle 1577 Tests bestehen
  dort unverändert, einer wird wie bisher übersprungen.
- **Das Zerlegen von `fragen` ist nicht ausprobiert**, nur Zeile für Zeile geplant. Dort liegt das Risiko.
- **Zwei Fehler** sind beim Lesen und Ausprobieren aufgefallen und mit einem nachgebauten Server nachgestellt (Schritt 1). Ob sie im
  Alltag schon vorkamen, habe ich nicht geprüft.
- Nach Schritt 4 kann man aufhören: Dann sind die Dateien geteilt, und an den Abläufen ist nichts geändert.

## Damit nichts kaputt geht

1. Ein Schritt = ein Commit. Nach jedem Schritt laufen alle Tests, dann wird angehalten.
2. Fehler beheben, verschieben und umbauen werden nie in einem Schritt vermischt.
3. Texte an das Modell, Suchmuster und die Reihenfolge der Prüfungen bleiben wörtlich gleich. Sie sind durch Messungen entstanden.
4. Bevor eine Funktion zerlegt wird, bekommen ihre ungetesteten Stellen Tests (Schritt 2).
5. **Alt gegen neu:** Bei den Schritten 5 bis 7 bekommen die alte und die neue Fassung dieselben zufälligen Fragen und dieselben
   Antworten eines nachgebauten Servers. Verglichen werden die gesprochenen Stücke, der Verlauf, die ausgeführten Werkzeuge, der Ton
   und **jede Anfrage an die KI, Zeichen für Zeichen**.
6. Nach Schritt 7 wird mit Nemotron und Ornith gemessen (`tests/messen_schalten.py`, `tests/messen_radio.py`). Beide schalten und
   spielen nichts Echtes.

## Reihenfolge

| Schritt | Inhalt | Risiko |
|---|---|---|
| 1 ✔ | Zwei Fehler beheben, mit Regressionstests | klein |
| 2 ✔ | Tests für Stellen, die bisher keiner prüft | keins, nur Tests |
| 3 ✔ | Code unverändert in acht Dateien verschieben | klein, ausprobiert |
| 4 ✔ | Alle holen sich die Namen aus der richtigen Datei | klein |
| 5 | Gemeinsames Ende beider Gehirne, `Gehirn.fragen` zerlegen | mittel |
| 6 | `_strom` und `_anfragen` zerlegen | mittel |
| 7 | `GehirnLokal.fragen` zerlegen, danach messen | **groß** |

### Verhältnis zu den Sperrlisten

[PLAN_SPERRLISTE.md](PLAN_SPERRLISTE.md) ändert ebenfalls `gehirn.py`, `werkzeuge.py` und `schalten.py`. **Nie beides gleichzeitig.** Was
als Zweites kommt, liest den Code neu ein und passt seinen Plan an.

---

## Schritt 1: Zwei Fehler

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 1.1 | Zeile 2793:<br>`argumente = json.loads(a["function"]["arguments"] or "{}")`<br>`except json.JSONDecodeError:` | `argumente = json_dict(a["function"]["arguments"] or "{}")`<br>`if argumente is None:` → derselbe Fehlertext ans Modell wie heute | Schickt das Modell gültiges JSON, das kein Objekt ist (`null`, `[]` oder doppelt verpackten Text), bricht die ganze Frage ab: `'NoneType' object has no attribute 'values'`. Nachgestellt mit allen drei Fällen. Künftig bekommt das Modell die Fehlermeldung und kann es noch einmal versuchen. |
| 1.2 a | Zeile 2764: `if nur_wiederholt: break`<br>und das Ende der Schleife nach `MAX_SCHRITTE` | Wurde bis dahin nichts gesagt: das Ergebnis von Timer oder Musik vorlesen, sonst „Damit bin ich leider nicht fertig geworden.“ Der Satz kommt auch in den Verlauf. | Ruft das Modell immer wieder dasselbe auf, endet die Frage **stumm** und fehlt im Verlauf. Nachgestellt mit „Merk dir, dass Ben Tee mag“ und „Stell einen Timer auf 5 Minuten“: bei kleinen Modellen nach 3 Anfragen, bei großen nach 8. |
| 1.2 b | Zeile 2753: Nur `if aufrufe and self.kompakt():` erkennt Wiederholungen (`ausgefuehrt`) | Bei großen Modellen dieselbe Prüfung, aber nur für `timer_stellen`, `notiz_merken`, `aktion_planen` und `einkaufsliste_hinzufuegen` | Aus einem gewünschten Timer wurden im Versuch **acht** („Tee“, „Tee 5 Minuten“, „Tee 5 Minuten 2“ …). Für „lauter“ oder „nächstes Lied“ darf die Prüfung nicht gelten, dort ist zweimal dasselbe manchmal gewollt. **Ben entscheidet, siehe unten.** |

## Schritt 2: Tests für ungeprüfte Stellen

Gemessen mit den 27 Testdateien, in denen „gehirn“ vorkommt: 95 % der Zeilen von `gehirn.py` laufen in einem Test, 98 Zeilen nicht. Davon liegen 30
in den vier Funktionen, die zerlegt werden sollen. Diese bekommen vorher Tests:

| Nr. | Alter Code (ohne Test) | Neuer Code | Erklärung |
|---|---|---|---|
| 2.1 | `GehirnLokal.fragen` 2637, 2653, 2672; `_strom` 3024–3025; `Gehirn.fragen` 1013–1014, 1041 | Tests für „Stopp“ an jeder dieser Stellen | Nach „Stopp“ darf nichts mehr ausgeführt werden, und die Frage kommt nicht in den Verlauf. |
| 2.2 | `fragen` 2681–2683: Musik selbst starten | Test mit „Mach doch mal bitte SWR3 an, ich bin noch so müde“ | Die Stelle ist erreichbar, das habe ich geprüft. |
| 2.3 | `fragen` 2765, 2775, 2794–2795 | Tests: nur Wiederholungen, mehrere Schaltaufträge auf einmal, kaputtes JSON | 2765 und 2794 hängen mit Schritt 1 zusammen. |
| 2.4 | `_anfragen` 2947, 2970–2976 | Test: Der Server lehnt die Felder für die Denkphase ab | Danach muss dieselbe Anfrage ohne diese Felder kommen, und die Angaben aus `lokal.extra` müssen erhalten bleiben. |
| 2.5 | `_strom` 3033–3034 | Test: unlesbare Zeile im Datenstrom | Sie wird übersprungen. |
| 2.6 | `Gehirn.fragen` 1060–1061, 1069–1070, 1073 | Tests mit nachgebautem Claude: nur Ton, nur Bilder, `pause_turn` | Schritt 5 legt genau diese Stellen mit dem lokalen Gehirn zusammen. |

Die übrigen 68 Zeilen werden nur verschoben. Es sind meist Fehlerfälle; sie bekommen Tests, wenn dort etwas geändert wird.

## Schritt 3: In acht Dateien verschieben

Kein Zeichen in den Funktionen ändert sich. Die Reihenfolge innerhalb einer Datei bleibt die heutige.

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 3.1 | Texte an das Modell, vor allem 30–163, 220–271, 1987–2016, 2063–2079 | `gehirn_texte.py`, etwa 215 Zeilen: `SYSTEM_VORLAGE`, alle `…_HINWEIS`, `KOMPAKT_…`, `BILD_WERKZEUG`, `VIDEO_WERKZEUG`, Vorlagen laden und füllen | Alles, was am Prompt hängt, an einer Stelle. Braucht keine andere Projektdatei. |
| 3.2 | Sätze verstehen: vor allem 132–198, 1430–1522, 1598–1612, 1764–1819, 2019–2049, 2172–2179 | `gehirn_saetze.py`, etwa 280 Zeilen: `AUFTRAEGE`, `faktenfrage`, `einwand`, `nur_frage`, `bedingt`, `sender_auftrag`, `notweg_aufruf` | Hier landet man, wenn ein Satz falsch verstanden wird. |
| 3.3 | Antworten des Modells lesen: 209–211, 1090–1424, 1827–1980 | `gehirn_aufrufe.py`, etwa 510 Zeilen: `DenkFilter`, `AufrufFilter`, `aufrufe_aus_text`, `argumente_pruefen`, `werkzeugwahl_…` | Aufrufe aus Text herauslesen und gegen das Schema prüfen. |
| 3.4 | Angaben ergänzen und berichtigen: 1523–1595, 1615–1761, 2101–2169 | `gehirn_angaben.py`, etwa 295 Zeilen: Links, Videos, Platzhalter, Ort beim Wetter, Uhrzeit beim Timer | Arbeitet mit dem Gesagten und dem Verlauf, ohne KI. |
| 3.5 | `GehirnBasis` 278–932, dazu `ServerFehler`, `MAX_SCHRITTE`, `_sagen` und drei weitere Helfer | `gehirn_basis.py`, etwa 700 Zeilen | Was beide Gehirne gemeinsam haben. |
| 3.6 | `Gehirn` 935–1085 | `gehirn_claude.py`, etwa 170 Zeilen | Claude. Das Paket `anthropic` wird weiter erst bei Bedarf geladen. |
| 3.7 | `GehirnLokal`, `GehirnOpenAI` 2182–3142, dazu `kompakt_fuer` und `modell_groesse` (2051–2057, 2082–2097) | `gehirn_lokal.py`, etwa 1010 Zeilen | Schrumpft in den Schritten 6 und 7 nicht, wird aber lesbar. |
| 3.8 | `gehirn_erstellen` 3145–3151 | `gehirn.py`: `gehirn_erstellen` und vorerst alle Namen aus den anderen Dateien | So bleiben alle Tests und Aufrufer unverändert. Nur dann beweisen die Tests etwas. |
| 3.9 | Zeile 1521: `_RUECKBEZUG` steht bei den Video-Funktionen | nach `gehirn_saetze.py` | Sonst brauchen sich `gehirn_saetze` und `gehirn_angaben` gegenseitig und das Programm startet nicht. Das kam im Versuch heraus. |
| 3.10 | `log = logging.getLogger(__name__)` | in jeder neuen Datei `log = logging.getLogger("assistent.gehirn")` | Die Zeilen im Log sehen aus wie bisher, alte und neue Logs bleiben vergleichbar. |

Wer wen benutzt, ohne Kreis:

```
gehirn_texte    gehirn_aufrufe    gehirn_saetze ◄── gehirn_angaben
        └──────────────┴────────┬───────┴─────────────────┘
                          gehirn_basis
                      ┌─────────┴─────────┐
               gehirn_claude         gehirn_lokal
                      └─────────┬─────────┘
                             gehirn
```

**Warum kein Ordner `gehirn/`?** Beim Einspielen eines Updates werden alte Dateien nicht gelöscht. Nachgestellt mit dem echten
`einspielen`: Geht man nach dem Umbau auf ein älteres Paket zurück, liegt der Ordner noch da, und Python nimmt **ihn** statt der alten
`gehirn.py`. Der Weg zurück wäre versperrt. Mit Dateien nebeneinander klappt er.

## Schritt 4: Namen aus der richtigen Datei holen

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 4.1 | `werkzeuge.py` 1911: `from .gehirn import BILD_WERKZEUG, VIDEO_WERKZEUG` mitten in der Funktion | `from .gehirn_texte import …` | Lädt dafür nicht mehr das ganze Gehirn. |
| 4.2 | `__main__.py` 397, 411, 652, 682: `from .gehirn import ServerFehler`, `PLATZHALTER`, `SYSTEM_VORLAGE` … | aus `gehirn_basis` und `gehirn_texte` | `gehirn_erstellen` kommt weiter aus `gehirn`. |
| 4.3 | Rund 20 Testdateien, `tests/conftest.py`, `messen_radio.py`, `messen_schalten.py` | jeweils aus der passenden Datei | Nur die `import`-Zeilen, keine Prüfung ändert sich. |
| 4.4 | Weitergereichte Namen in `gehirn.py` (aus 3.8) | weg, es bleiben `gehirn_erstellen` und die drei Klassen | Sonst wüsste man nie, wo etwas wirklich steht. |
| 4.5 | `gehirn.py` in `CLAUDE.md`, `ARCHITEKTUR.md`, `ENTWICKLUNG.md`, `FEHLERSUCHE.md`, `GEHIRN_UND_WEBSUCHE.md` | die passende neue Datei | Doku. |

## Schritt 5: Gemeinsames Ende, `Gehirn.fragen`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 5.1 | Zweimal derselbe Ablauf nach den Werkzeugen, 1059–1070 und 2819–2843: Ton? → fester Satz? → Trockenmodus ansagen → nur Bilder? | `GehirnBasis._runde_fertig(aufrufe, runde, gesamt, bei_text, offen=False) -> bool` | `offen=True` heißt: Es wurden Aufrufe weggelassen (nur lokal), dann gibt es weder Ton noch festen Satz. **Achtung:** `_quittung_pruefen` muss trotzdem laufen, es zählt mit. |
| 5.2 | Lokal steht zwischen „Trockenmodus“ und „nur Bilder“ das Anhängen des gefundenen Bilds (2835–2840) | danach | Ergibt dasselbe: Ein Bild zum Ansehen gibt es nur, wenn noch etwas zu tun ist, und dann ist „nur Bilder“ nie wahr. Der Vergleich alt gegen neu prüft es. |
| 5.3 | `Gehirn.fragen` 1004–1028 | `_strom_lesen(runde, gesamt, bei_text, abbruch)` → Nachricht oder `None` bei „Stopp“ | Ein Aufruf bei Claude. |
| 5.4 | `Gehirn.fragen` 1034–1058 | `_aufrufe_ausfuehren(nachricht, …)` → Ergebnisse oder `None` | `fragen` ist danach nur noch die Schleife, etwa 40 Zeilen. |
| 5.5 | `self._frage` (803) und `self._frage_jetzt` (910) | nur `_frage_jetzt` | Beide enthalten dieselbe Frage. Ein Test ruft `_quittung_beginnen` direkt auf und muss `_frage_jetzt` setzen. |
| 5.6 | 15 Merker stehen mit Startwert in `__init__` **und** in `_quittung_beginnen`; `_geschaltet` und `_ton_moeglich` fehlen in `__init__` | `__init__` ruft `_quittung_beginnen("")` auf, die Erklärungen wandern dorthin | Ein neuer Merker kann dann nicht mehr an einer Stelle vergessen werden. **Achtung:** `_quittung_beginnen` liest die Einstellung für den Ton; sie muss in `__init__` schon da sein. |

## Schritt 6: `_strom` und `_anfragen`

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 6.1 | `_strom` 2990–3015: drei innere Funktionen, die mit `nonlocal` äußere Variablen ändern | kleine Klasse `Ausgabe` mit `sagen`, `verwerfen`, `freigeben` | Hält Text zurück oder gibt ihn weiter. Lässt sich dann einzeln testen. |
| 6.2 | 3017–3039: Zeilen lesen, `[DONE]`, Fehler des Servers | `_stuecke(antwort)` liefert nacheinander die lesbaren Stücke | **Achtung:** „Stopp“ wird heute vor jeder Zeile geprüft, auch vor leeren. Das muss so bleiben. |
| 6.3 | 3046–3065: Aufruf aus Teilen zusammensetzen | `_aufruf_ergaenzen(aufrufe, teil)` | Der Name kommt im ersten Teil, die Argumente oft in vielen. |
| 6.4 | 3070–3088: Aufrufe, die als Text kamen | `_aufrufe_aus_antwort(filter, erlaubt)` | `erlaubt` wird danach noch einmal gebraucht (3101) und bleibt deshalb in `_strom`. |
| 6.5 | 3089–3100: Doppelte weg, höchstens sechs | `aufrufe_begrenzen(liste)` → Liste und Zahl der weggelassenen, in `gehirn_aufrufe.py` | Reine Rechnung ohne Gehirn, leicht zu testen. |
| 6.6 | `_anfragen` 2928–2937: Denken an oder aus | `_denkphase(ohne_denken)` → `(ohne, mit)` | Vier Einstellungen und zwei Merker an einer Stelle. |
| 6.7 | `_anfragen` 2952–2964: Felder ergänzen und merken, welche | `_denkfelder_setzen(anfrage, felder)` → Liste der ergänzten | Die Reihenfolge der Felder in der Anfrage bleibt gleich. |

## Schritt 7: `GehirnLokal.fragen`

Heute teilen sich 281 Zeilen rund 20 Variablen. Künftig gibt es zwei kleine Datenklassen:

- **`Ablauf`**: alles, was für die ganze Frage gilt, also `text`, `runde`, `gesamt`, `offen`, `kandidaten`, `aufgerufen`, `ausgefuehrt`,
  `zurueck`, `wenn_dann`, `timer_saetze` und die „schon einmal erinnert“-Merker.
- **`Antwort`**: was das Modell in dieser Runde geliefert hat, also `text`, `aufrufe`, `gehalten`.

Jeder Schritt gibt `WEITER` (leer), `NOCHMAL` (das Modell erneut fragen) oder `FERTIG` zurück. `fragen` liest sich dann so:

```python
a = self._ablauf_beginnen(text, bei_text, abbruch, anhang)
for a.schritt in range(MAX_SCHRITTE):
    antwort = self._modell_fragen(a)
    if antwort is None:                     # „Stopp“
        return "".join(a.gesamt)
    wie = self._ohne_aufruf(a, antwort) or self._ein_werkzeug_pro_runde(a, antwort)
    if wie == NOCHMAL: continue
    if wie == FERTIG: break
    ...                                     # ausführen, bewerten
return self._abschliessen(a)
```

| Nr. | Alter Code | Neuer Code | Erklärung |
|---|---|---|---|
| 7.1 | 2586–2634: 20 Variablen vorbereiten | `_ablauf_beginnen` mit `_offene_auftraege(text)` und `_prompt_waehlen(…)` | **Achtung, Reihenfolge:** Prompt bauen, Kurs oder Suche vorab, dann `_quittung_beginnen`, dann der direkte Weg für Musik und Schalten. |
| 7.2 | 2636–2677: Modell fragen, bei leerer Antwort noch einmal ohne Denken | `_modell_fragen(a)` | Die lange Bedingung für `halten=` steht heute zweimal wörtlich da, künftig einmal. |
| 7.3 | 2678–2752: Das Modell hat nichts aufgerufen. Sieben Fälle in einer Kette. | `_ohne_aufruf(a, antwort)`, darunter je Fall eine Methode: Musik selbst starten · an die Bedingung erinnern · Zurückgestelltes nachholen · Rückfrage durchlassen · Werkzeugwahl · an den Auftrag erinnern · Notweg | Alle Fälle setzen `not aufrufe` voraus, deshalb reicht eine Prüfung am Anfang. **Die Reihenfolge der Fälle bleibt genau so.** |
| 7.4 | Viermal `runde.append(…)` mit dem Gesagten oder „…“ und `runde.append(… "[Hinweis vom System: …")` | `_hinweis(a, gesagt, text)` | Die Texte bleiben an ihrer Stelle und wörtlich gleich. |
| 7.5 | Viermal `_sagen(gehalten, gesamt, bei_text)` und `text_teil = gehalten` | `_durchlassen(a, antwort)` | Zurückgehaltenen Text doch sprechen. |
| 7.6 | 2753–2777: kleine Modelle, ein Werkzeug pro Runde | `_ein_werkzeug_pro_runde(a, antwort)` | Enthält auch die Prüfung auf Wiederholungen aus 1.2. |
| 7.7 | 2778–2816: ausführen und Ergebnisse merken | `_aufrufe_ausfuehren(a, antwort)` → Ergebnisse oder `None` bei „Stopp“ | |
| 7.8 | 2817–2843: Ist die Antwort fertig? | wenige Zeilen in `fragen` und `_runde_fertig` aus 5.1 | |
| 7.9 | 2845–2858: Verlauf und Platzhalter | `_abschliessen(a)` | Nur vollständige Runden kommen in den Verlauf. |

**Messung danach**, alte und neue Fassung abwechselnd: Schalten und Radio, mit Nemotron und Ornith. Erwartet wird kein Unterschied über den
Zufall hinaus. Basalt nehme ich nur zum Ausprobieren.

---

## Entscheidungen für Ben

| Nr. | Frage | Vorschlag |
|---|---|---|
| **A** | Zuerst diese Aufteilung oder zuerst die Sperrlisten? | **Zuerst die Aufteilung**, wenn die Sperrlisten nicht eilen: Dann entstehen sie gleich im aufgeräumten Code. Eilen sie, geht es auch andersherum. |
| **B** | Wann anfangen? | **Erst das neue Paket einspielen und ein paar Tage benutzen.** Auf dem Pi lief zuletzt der Stand `0e28629`. Klemmt dann etwas, ist klar, dass es nicht von diesem Umbau kommt. Schritt 1 kann vorher kommen. |
| **C** | Wie weit? Nach Schritt 4 aufhören oder alles? | **Alles, aber nach Schritt 4 neu entscheiden.** Die Schritte 5 bis 7 bringen den größten Gewinn an Lesbarkeit und haben das größte Risiko. |
| **D** | Fehler 1.2 b: Sollen große Modelle denselben Timer, dieselbe Notiz oder denselben Listeneintrag in einer Antwort nur einmal anlegen dürfen? | **Ja.** Zwei gleiche Timer mit gleichem Namen in einem Satz will praktisch niemand. |

## Bewusst nicht ändern

| Stelle | Grund |
|---|---|
| `GehirnBasis._schalten` (59 Zeilen) | Genau dort greifen die Sperrlisten ein. Erst danach lohnt sich ein Blick. |
| `AufrufFilter._weiter` (73 Zeilen) | Liest Zeichen für Zeichen mit und hängt an vielen Eigenheiten kleiner Modelle. Gut getestet, Zerlegen macht es nicht klarer. |
| Vier Stellen, die „ohne Denken“ setzen (`_ki_json`, `_werkzeug_waehlen`, `_kurz_anfragen`, `_anfragen`) | Überholt: seit dem 28.12.2026 zusammengelegt in `_mit_denkfeldern`, weil nur eine der vier mit einer Ablehnung richtig umging. Dabei geändert: `_werkzeug_waehlen` schickt jetzt auch `reasoning_effort`. `_ki_json` und `_werkzeug_waehlen` überstimmen `enable_thinking` aus `lokal.extra` weiterhin. |
| Bilder und Videos in `GehirnBasis` (rund 150 Zeilen) | Teilen sich fünf Merker mit dem Rest. Herauslösen verteilt den Zusammenhang nur auf zwei Dateien. |
| Texte an das Modell, `AUFTRAEGE`, alle Suchmuster | Durch Messungen entstanden. |

## Was geprüft wurde

- `GehirnBasis`, `Gehirn`, `GehirnLokal` und die Werkzeugwahl ganz gelesen, von den übrigen Funktionen die Abhängigkeiten ausgewertet.
- Probeweise Aufteilung in einer Kopie: 1577 Tests bestanden, 1 übersprungen, keine gegenseitigen Abhängigkeiten.
- Ladezeit am PC, ohne `werkzeuge.py`: vorher 172–175 ms, nachher 176–181 ms. Speicher praktisch gleich. Auf dem Pi nicht gemessen.
- Welche Zeilen Tests erreichen, Zurückgehen auf ein altes Paket, beide Fehler aus Schritt 1.
- Am Projekt selbst wurde kein Code geändert, und es wurde nichts Echtes geschaltet.
