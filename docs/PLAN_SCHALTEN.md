# Plan: Schalten über Home Assistant in Version 2

Stand: 24.12.2026. **Schritte 1 bis 6 sind umgesetzt**, ausgeliefert ist der Trockenmodus an. Schritt 7 (echt schalten) läuft: Mit
`trockenmodus_ausser: [Büro]` schaltet nur das Büro, das hat Ben als ersten Raum gewählt. Erster echter Versuch am 24.12.2026 vom PC aus: „Bürolicht aus“ und „Bürolicht an“ (eine Lampe)
haben geklappt, sonst hat sich nichts geändert. Danach hat Ben entschieden, den
Trockenmodus bei sich im ganzen Haus auszuschalten. Die Probe über einige Tage steht noch aus. Schritt 8 (Pi) ist offen. Wie es jetzt funktioniert, steht in [HOME_ASSISTANT.md](HOME_ASSISTANT.md). „Heute“ meint den Vorgänger,
der auf dem Pi läuft und an dem sich nichts ändert. Grundlage ist der Vorschlag in
[GEPLANTER_ABLAUF_FUER_VERSION2.md](../GEPLANTER_ABLAUF_FUER_VERSION2.md), verglichen mit dem heutigen Code und mit
echten Modellen gemessen (Home Assistant war dabei nachgebaut).

## Ergebnis

Den Vorschlag nicht eins zu eins übernehmen, sondern als **Mischform**: ein KI-Schritt mit fester Struktur, danach sucht
und prüft das Programm die Geräte. Den zweiten KI-Schritt aus dem Vorschlag gibt es nur, wenn ein Name nicht eindeutig ist.

| | Heute | Vorschlag | Mischform |
|---|---|---|---|
| Absicht | KI schickt meist einen deutschen Satz an Assist | eigener KI-Schritt, JSON | ein KI-Schritt, Liste von Aktionen |
| Geräte und Räume suchen | Assist | Programm | Programm |
| Geräte auswählen | Assist oder KI | zweiter KI-Schritt | Programm, KI nur bei Unklarheit |
| Prüfen | Geräteart, Gerät vorhanden, Sperrwörter | jedes Gerät gegen die Kandidatenliste | wie Vorschlag |
| Bestätigen | Regel im Prompt | SEND je Aktion | Rückfrage nur bei Heiklem |

## Messung vom 23.12.2026

20 Sätze (einfach, mit Ausnahme, mehrere Aktionen, eine Frage), je zweimal. „Sauber“ = Endstand richtig und kein anderes
Gerät zwischendurch geschaltet. Dahinter die mittlere Zeit.

| Modell | Heute | Vorschlag | Mischform |
|---|---|---|---|
| Qwen4-35B | 30/40 · 1,6 s | 32/40 · 1,8 s | **38/40** · 0,7 s |
| Nemotron-3.5-Bolt-E4B | 31/40 · 0,7 s | 32/40 · 1,0 s | **36/40** · 0,5 s |
| Ornith-1.5-9B | 33/40 · 0,8 s | 31/40 · 1,2 s | 29/40 · 0,4 s |
| Qwen3.5-2B | 17/40 · 0,4 s | 13/40 · 0,5 s | 15/40 · 0,3 s |

- **Vorschlag:** stark bei Ausnahmen (Qwen4 8/8), aber das Format kennt nur eine Geräteart, einen Dienst und einen Raum.
  „Licht im Bad aus und im Büro an“ passt nicht hinein (mehrere Aktionen bei Qwen4: 0/6).
- **Heute:** Bei „alle außer …“ geht oft erst alles aus und die Ausnahme dann wieder an.
- **Qwen3.5-2B** verdreht Befehle („Rollos zu“ → „Öffne die Rollos“) und ist zum Schalten ungeeignet.

**Der Prompt entscheidet viel.** Ornith hängte in 10 von 60 Antworten ungefragt Aktionen an (Lampen aus → auch Schalter,
Heizung und Rollos). Wahrscheinlicher Auslöser war der Satz „Je Dienst oder Geräteart eine eigene Aktion“. Gegenprobe mit
je 60 Durchgängen (Denkphase: 20):

| Mischform mit … | Ornith | Nemotron |
|---|---|---|
| Prompt wie vorher | 48/60 | 52/60 |
| **besserem Prompt** (siehe unten) | **55/60** | **57/60** |
| besserem Prompt + Aufräumregeln im Programm | 51/60 | 58/60 |
| Denkphase an, alter Prompt | 18/20, 1,5 s statt 0,4 s | – |

**Grenzen der Messung**
- Assist war nachgebaut. Dass es keine Ausnahmen („außer“) versteht, hat Bens Home Assistant am 24.12.2026 bestätigt:
  „Schalte alle Lichter aus außer im Büro“ → `no_valid_targets`. Der Umweg über die Geräteliste dauerte 16 s.
- Die Mischform lief mit kurzem Prompt ohne die übrigen Werkzeuge. Im echten Betrieb wird sie langsamer sein.
- Dasselbe Modell schwankt zwischen zwei Läufen um mehrere Punkte; kleine Abstände sagen wenig.
- Qwen4 lief im Ablauf „Heute“ noch ohne die Korrekturen vom selben Tag (Commit `130dd36`).
- Prompt und Namenssuche wurden an denselben Sätzen verbessert, an denen gemessen wurde.
- Bei den Aufräumregeln kamen von Ornith 5 leere Antworten; ob Modell oder Regeln schuld waren, ist offen.

## Messung der fertigen Umsetzung, 24.12.2026

Nachgebautes Haus mit den Eigenheiten des echten (Gruppen, Abkürzungen, Tippfehler, Geräte ohne Raum), 81 Sätze in drei Teilen,
ganzer Ablauf mit allen Werkzeugen. Die 30 Sätze „frisch“ standen fest, bevor der Prompt und das Programm fertig waren. Hier zählt
der **erste** Lauf, „sauber“ wie oben:

| Modell | Version 2 | Heutiger Assistent |
|---|---|---|
| Nemotron-3.5-Bolt-E4B | **56/60** · 0,3 s | 11/30 · 0,6 s |
| gemma-4-E4B | **28/30** · 0,2 s | nicht gemessen |
| Ornith-1.5-9B | **25/30** · 0,3 s | nicht gemessen |
| Qwen4-35B | nicht gemessen, Server war aus | nicht gemessen |

- Danach wurden auch die Fehler aus „frisch“ behoben (Nemotron jetzt 29/30, die 51 übrigen Sätze alle richtig). Diese Zahlen sind
  zu schön: Prompt und Programm kennen die Sätze nun.
- **Der Vergleich ist hart zum heutigen Assistenten:** Der schickt Sätze an Assist, und Assist war hier nur einfach nachgebaut. Das
  echte versteht mehr, etwa Zweitnamen. Die Richtung stimmt, der Abstand ist im echten Haus vermutlich kleiner.
- **Prompt:** Nemotron, 15 Übungssätze, je zweimal: ohne Beispiele 29/30, mit Beispielen und leeren Feldern 27/30, mit
  Beispielen ohne leere Felder 30/30. Ein Muster mit `"alle": false` schrieb das Modell einfach ab.
- **Am meisten brachte die Prüfung gegen den gesprochenen Satz.** Ornith vergaß oft den Gerätenamen und schaltete dann den ganzen
  Raum (27/36). Mit Prüfung und einem zweiten Versuch waren es 34/36; die übrigen beiden schalten nichts, statt falsch zu schalten.
- Ohne den kurzen Weg: 77/81 statt 80/81 und doppelt so lang.
- Mit der echten Geräteliste (nur gelesen, Trockenmodus) wurden 9 Beispiele durchgespielt.

**Zweites Haus** (`tests/haus_zwei.py`), damit nichts auf ein einziges Haus zugeschnitten ist: Wohnung ohne Gruppen und Etagen, andere
Abkürzungen und Hersteller, Aliase. Die 30 Sätze standen fest, bevor feste Wörter aus dem Code flogen und Aliase dazukamen. Nemotron,
erster Lauf: 24/30 vorher (davon ein Fehler des Nachbaus, die übrigen betrafen Aliase), **30/30** nachher, in der Wiederholung 29/30. Das erste Haus blieb bei 80/81.
Auch dieses Haus ist erfunden; wie gut es bei fremden Leuten klappt, zeigt erst deren Haus.

**Nachprüfung am 24.12.2026** (Nemotron, beide Häuser, alle 111 Sätze): erst 108/111. Bei „Kaffeemaschine und Küchenlicht aus“ ließ das
Modell das Licht weg, geschaltet wurde nur die Hälfte, und es klang nach „erledigt“. Seitdem prüft das Programm auch, ob jeder
genannte Raum und jede genannte Geräteart vorkommt (`_nichts_vergessen`). Danach zwei Läufe: 220/222; die zwei übrigen sind
„Mach es im Flur hell“ mit einer anderen Helligkeit als erwartet. Nicht erkannt wird, wenn von „beiden Kinderzimmern“ eines fehlt.

### Alle Modelle, 24.12.2026 abends

Nach allen Korrekturen dieses Tages, beide Häuser, 113 Sätze je zweimal, „sauber“ wie oben:

| Modell | gesamt | Übung und „neu“ | „frisch“ und zweites Haus | falsch geschaltet | ohne kurzen Weg (ein Lauf) |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | **224/226** · 0,2 s | 102/102 | 122/124 | 2 | 111/113 · 0,6 s |
| gemma-4-E4B | 219/226 · 0,2 s | 101/102 | 118/124 | 2 | 106/113 · 0,4 s |
| Ornith-1.5-9B | 218/226 · 0,3 s | 101/102 | 117/124 | **0** | 100/113 · 1,0 s |
| Qwen3.5-4B | 207/226 · 0,3 s | 93/102 | 114/124 | 9 | 101/113 · 0,6 s |
| Qwen3.5-2B | 123/226 · 0,4 s | 54/102 | 69/124 | 17 | 47/113 · 0,6 s |

- **Die Zahlen sind eher zu gut:** Die Fehler aus „frisch“ und dem zweiten Haus wurden inzwischen behoben, das Programm kennt also
  auch diese Sätze. Verbessert wurde vor allem mit Nemotron, das kann ihm einen Vorsprung geben.
- **Falsch geschaltet** heißt: etwas anderes als gewünscht. Bei Nemotron und Gemma ist es nur „Mach es im Flur hell“ (andere
  Helligkeit als erwartet). Qwen3.5-4B löschte statt des hinteren Lichts oben das Licht im falschen Flur, überhörte einmal „bloß die
  Sofalampen nicht“ und schaltete bei „Alle Lichter in der Wohnung aus“ nur einen Teil.
- **Ornith** scheiterte achtmal und schaltete dabei nie etwas, z. B. bei „Computer aus“ und „Schalte Fernseher, Stehlampe und
  Ventilator aus“ (beide in beiden Läufen). Zwei weitere Läufe: 223/226, wieder nichts Falsches. Vier Läufe nach der
  [Zutaten-Regel](GEHIRN_UND_WEBSUCHE.md#websuche-eigener-server-und-openai): 440/452, davon 3 falsch geschaltet. An der Regel liegt es nicht:
  „Mach die westliche Jalousie in der Stube zu“ schloss je 50-mal wiederholt 10-mal mit und 13-mal ohne Regel beide Jalousien, die
  Anfrage ans Modell ist dabei dieselbe.
- **Qwen3.5-2B** bleibt zum Schalten ungeeignet: Ausnahmen 3 von 36.
- Der kurze Weg ist bei allen schneller und bei allen treffsicherer, am deutlichsten bei Qwen3.5-2B und Ornith.

**Umschalten, 26.12.2026:** Aus „Licht im Büro umschalten“ machte Nemotron immer `turn_on` und meldete trotzdem „umgeschaltet“. Jetzt
tauscht das Programm die Richtung nach dem echten Zustand, der Prompt blieb gleich. Nemotron, 10 Sätze (`--teil um`): vorher 2/10,
nachher 20/20 in zwei Läufen. Die 113 übrigen Sätze danach in einem Lauf: 112 („Mach es im Flur hell“ wie bisher).

**„Mach es im Flur hell“, seit 26.12.2026:** Die Messung zählt Einschalten und 100 % Helligkeit als richtig. Vorher galt nur bloßes
Einschalten; die Zahlen oben sind noch so gezählt. Am Assistenten wurde dafür nichts geändert.

Nachmessen: `python tests/messen_schalten.py` (schaltet nichts Echtes).

## Das neue Werkzeug `smarthome_schalten`

Umgesetzt mit einer Änderung: Das Modell übergibt dem Werkzeug nur den ganzen Satz. Das JSON unten entsteht in einem eigenen
kurzen KI-Schritt. So bleibt die Werkzeugliste klein, und der Prompt zum Schalten steht an einer Stelle.

```json
{"aktionen": [{"domain": "light", "dienst": "turn_off", "bereiche": ["Badezimmer"],
               "geraete": [], "alle": true, "ausser": ["kleine Spiegellampe"], "werte": {}}]}
```

- **`alle` muss ausdrücklich dastehen.** In der Messung hieß eine leere Geräteliste „alle“; eine überflüssige Aktion
  schaltete dadurch den ganzen Raum. Künftig gilt: weder `geraete` noch `alle` → nichts schalten.
- Ganzes Haus = leere `bereiche`. Modelle schreiben auch „ganzes Haus“ oder „alle“; das Programm nimmt beides an.
- Fast richtige Feldnamen (`bereich`, `raum`, `gerät`, `außer` …) rückt `felder_angleichen` zurecht. Nennt der Satz einen Raum, der in
  einer Aktion fürs ganze Haus nicht vorkommt, wird nichts geschaltet und einmal neu gefragt. Nemotron schrieb bei „Licht im Büro aus“
  `bereich`, und nur die Rückfrage hielt 12 Lampen auf (28.12.2026).
- Der bessere Satz im Prompt: „Meist reicht eine Aktion; eine zweite nur, wenn der Satz wirklich zwei verschiedene Dinge
  verlangt. Was nur so bleiben soll, wie es ist, steht in "ausser" und bekommt keine Aktion.“

## Was das Programm macht

1. **Kandidaten suchen:** Geräteart und Räume, mit der vorhandenen Abfrage hinter `smarthome_geraete` (liefert die Räume schon).
2. **Namen auflösen:** Wortstämme vergleichen („linke Nachttischlampe“ = „Nachttischlampe links“). Bei an/aus auch in der
   anderen Geräteart suchen: Der Weihnachtsbaum ist ein Schalter, die Modelle halten ihn für eine Lampe.
3. **Unklar** (kein oder mehrere Treffer, obwohl einer gemeint ist): zweiter KI-Schritt nur mit den Kandidaten, sonst nachfragen.
4. **Prüfen:** nur Geräte aus der eigenen Kandidatenliste, erlaubte Dienste je Geräteart, Wertgrenzen (z. B. Heizung). Passt
   etwas nicht, wird nichts geschaltet.
5. **Richtung prüfen:** „auf/zu“ und „an/aus“ gegen den gesprochenen Satz, auch bei mehreren Aktionen. Heute gibt es das nur
   für an/aus bei einer einzelnen Aktion (dort `befehl_pruefen`).
6. **`request_id`** vergeben und im Log durch alle Schritte mitführen.
7. **Schalten** in einem Aufruf je Dienst, danach Bestätigungston wie heute.

**Nachfragen** nur bei vielen Geräten, Heizung oder Toren. SEND je Gerät taugt nicht für Sprache. Nach der Rückfrage muss das
Mikrofon einmal offen bleiben, auch bei `nachfrage_modus: aus`. In der App lässt sich die Geräteliste anzeigen.

**Assist beantwortet nur noch Fragen.** Szenen gehen über `smarthome_schalten`.

## Vorher in Home Assistant

Räume nachtragen: 50 von 52 Lampen haben einen, aber nur 35 von 67 Schaltern und 19 von 38 Rollos. Geräte ohne Raum findet
die Mischform nur über den Namen.

## Reihenfolge

Version 2 ist ein eigenes Projekt und heißt `local-smarthome`. Der heutige Assistent bleibt, wie er ist, und bekommt nichts davon eingebaut. Nach jedem
Schritt wird angehalten; Ben entscheidet, ob es weitergeht.

| Schritt | Inhalt | Fertig, wenn … |
|---|---|---|
| 1. Projekt | eigener Ordner, eigenes Git, eigene Namen und Ports | die Tests laufen wie beim heutigen Assistenten |
| 2. Trockenmodus | echtes Home Assistant nur lesen und anzeigen, was geschaltet würde | nachweislich kein Schaltbefehl hinausgeht |
| 3. Messung | Vergleichsskript mit nachgebautem Haus, dazu mindestens 30 **neue** Sätze | die Zahlen oben ungefähr wiederkommen |
| 4. Programmteil | Namen auflösen, prüfen, Richtung, `request_id` – ohne KI, mit Tests | alle Sätze mit vorgegebenem JSON richtig schalten |
| 5. Werkzeug | `smarthome_schalten` ersetzt in Version 2 die alten Schaltwerkzeuge | Qwen4 und Nemotron auf den neuen Sätzen besser sind als der heutige Assistent |
| 6. Rückfrage | bei Heiklem, Mikrofon einmal offen, Liste in der App | „Alles aus“ nachfragt und ein „Ja“ versteht |
| 7. Echt schalten | vom PC aus, zuerst nur ein Raum, erst nach Bens Freigabe | es einige Tage fehlerfrei lief |
| 8. Pi | ob und wann, entscheidet Ben; am besten zweite SD-Karte oder zweiter Pi | – |

Ornith taugt mit den Prüfungen zum Schalten. Nemotron liegt knapp davor, gemma gleichauf; dafür schaltet Ornith im Zweifel meist gar nichts.
