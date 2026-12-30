# Messung: Wer entscheidet, ob im Netz gesucht wird?

Stand 30.12.2026, `tests/messen_suche.py`. 26 Fragen, bei der Hälfte ist eine Suche nötig, je Fassung drei Durchgänge (78 Antworten).
Suchmaschine und Haus sind nachgebaut: Die richtige Auskunft kommt nur, wenn die Suchanfrage alles Nötige enthält. Gerundete Angaben
zählen als richtig. Modelle von `192.168.1.100`, dazu gemma-4-26b bei OVH. Die Orte sind durch
Beispiele ersetzt.

**Fassungen**

- **heute:** Passt die Frage auf die Wortliste (`faktenfrage`), sucht der Assistent selbst mit dem Wortlaut der Frage.
- **ohne Wortliste:** Nur das Modell entscheidet, während es antwortet.
- **klarere Anweisung:** wie „ohne“, mit genauerer Regel im Systemprompt (eigene, kurze Fassung für den Kompaktmodus).
- **Suche einfordern:** wie „ohne“; kündigt das Modell eine Suche an und sucht nicht, wird es einmal erinnert.
- **Vorentscheidung:** Das Modell beantwortet vorab in einer kurzen JSON-Anfrage mit dem Gespräch: „Muss ich suchen, und wonach?“

### Ergebnis nach dem Einbau

Eingebaut sind Vorentscheidung (`SUCHE_PROMPT`, dazu Datum und Wohnort) und Einfordern zusammen. Dieselben Fragen, drei Durchgänge,
richtig von 78:

| Modell | vorher: Wortliste | eingebaut | Suche nötig (39) | keine Suche nötig (39) | unnötig gesucht |
|---|---|---|---|---|---|
| gemma-4-26b (OVH) | 46 | **78** | 39 | 39 | 0 |
| Ornith-1.5-9B, mit Denken | 66 | **75** | 36 | 39 | 0 |
| Ornith-1.5-9B, ohne Denken | 54 | **74** | 35 | 39 | 0 |
| gemma-4-E4B | 52 | **72** | 39 | 33 | 1 |
| Qwen3.5-4B | 63 | **64** | 31 | 33 | 3 |
| Nemotron-3.5-Bolt-E4B | 46 | **62** | 38 | 24 | 5 |
| Qwen3.5-2B | 40 | **48** | 19 | 29 | 8 |

Mit der echten Suche (gemma-4-26b, neun Fragen, zwei Durchgänge) stimmten Postleitzahl, Steuerfrist und Anhängelast. Entfernungen
zwischen kleinen Orten findet die Websuche nicht: Köln–Fleckenberg „nichts Genaues gefunden“, Nürnberg–Schmallenberg einmal 320, einmal
400 km geschätzt. Dafür bräuchte es einen Routendienst.

**Nachtrag Wetter (30.12.2026):** Wetterfragen fehlten in der Messung, am Pi suchte Gemma dabei jedes Mal erst im Netz. Seitdem nennt das
Modell zuerst das Thema. Mit drei Wetterfragen dazu (29 Fragen, drei Durchgänge, ohne Denkphase), richtig von 87:

| Modell | richtig | Suche nötig (39) | keine Suche nötig (48) | unnötig gesucht |
|---|---|---|---|---|
| gemma-4-26b (OVH) | **87** | 39 | 48 | 0 |
| Ornith-1.5-9B | **80** | 35 | 45 | 0 |
| gemma-4-E4B | **79** | 38 | 41 | 1 |
| Nemotron-3.5-Bolt-E4B | **71** | 39 | 32 | 6 |
| Qwen3.5-4B | **69** | 32 | 37 | 4 |
| Qwen3.5-2B | **45** | 5 | 40 | 3 |

Nemotron sucht beim Wetter an einem anderen Ort („am Wochenende in Hamburg“) weiter im Netz. Qwen3.5-2B kommt mit der Frage nach dem Thema nicht
zurecht und sucht seitdem fast nie (vorher 19 von 39).

Alles Folgende ist der Vergleich vor dem Einbau. `tests/messen_suche.py` kennt davon noch `eingebaut`, `wortliste` und `modell`.

### Einstufung im Assistenten

| Modell | Systemprompt | Kompaktmodus | Denkphase | Werkzeuge |
|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | kurz (2154 Zeichen) | ja | aus | 29, nativ |
| gemma-4-E4B | kurz (2154 Zeichen) | ja | aus | 29, nativ |
| Qwen3.5-4B | kurz (2154 Zeichen) | ja | aus | 29, nativ |
| Qwen3.5-2B | kurz (2154 Zeichen) | ja | aus | 29, nativ |
| Ornith-1.5-9B | voll (7335 Zeichen) | nein | aus | 29, nativ |
| Ornith-1.5-9B | voll (7335 Zeichen) | nein | auto (denkt) | 29, nativ |
| gemma-4-26b (OVH) | voll (7335 Zeichen) | nein | aus | 29, nativ |

### Gesamt: richtig von 78

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 46 | 52 | 50 | 54 | **63** |
| gemma-4-E4B | 52 | 55 | 58 | 60 | **70** |
| Qwen3.5-4B | 63 | 65 | 65 | 62 | **67** |
| Qwen3.5-2B | 40 | 39 | 46 | 37 | **52** |
| Ornith-1.5-9B, ohne Denken | 54 | 55 | 61 | 62 | **72** |
| Ornith-1.5-9B, mit Denken | 66 | 67 | 69 | 70 | **74** |
| gemma-4-26b (OVH) | 46 | 48 | 54 | 74 | **76** |

### Suche nötig: richtig beantwortet, von 39

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 23 | 26 | 26 | 29 | **39** |
| gemma-4-E4B | 21 | 21 | 27 | 28 | **38** |
| Qwen3.5-4B | 32 | **33** | 31 | 31 | **33** |
| Qwen3.5-2B | 6 | 2 | 10 | 1 | **22** |
| Ornith-1.5-9B, ohne Denken | 20 | 17 | 22 | 24 | **33** |
| Ornith-1.5-9B, mit Denken | 30 | 28 | 30 | 31 | **35** |
| gemma-4-26b (OVH) | 10 | 9 | 15 | 35 | **37** |

### Davon Fragen, die nie zum Verbessern benutzt wurden, von 21

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 14 | 17 | 16 | 18 | **21** |
| gemma-4-E4B | 15 | 13 | 17 | 18 | **21** |
| Qwen3.5-4B | 18 | **20** | **20** | 19 | **20** |
| Qwen3.5-2B | 6 | 2 | 6 | 0 | **11** |
| Ornith-1.5-9B, ohne Denken | 12 | 11 | 17 | **19** | 18 |
| Ornith-1.5-9B, mit Denken | 18 | 18 | 18 | 18 | **20** |
| gemma-4-26b (OVH) | 9 | 7 | 10 | 19 | **21** |

### Suche nötig: brauchbar gesucht, von 39

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 23 | 26 | 26 | 29 | **39** |
| gemma-4-E4B | 21 | 21 | 27 | 29 | **38** |
| Qwen3.5-4B | 33 | 34 | **35** | 34 | 34 |
| Qwen3.5-2B | 9 | 3 | 10 | 3 | **26** |
| Ornith-1.5-9B, ohne Denken | 24 | 22 | 25 | 25 | **35** |
| Ornith-1.5-9B, mit Denken | 33 | 28 | 32 | 32 | **36** |
| gemma-4-26b (OVH) | 10 | 9 | 15 | 35 | **37** |

### Keine Suche nötig: richtig beantwortet, von 39

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 23 | **26** | 24 | 25 | 24 |
| gemma-4-E4B | 31 | **34** | 31 | 32 | 32 |
| Qwen3.5-4B | 31 | 32 | **34** | 31 | **34** |
| Qwen3.5-2B | 34 | **37** | 36 | 36 | 30 |
| Ornith-1.5-9B, ohne Denken | 34 | 38 | **39** | 38 | **39** |
| Ornith-1.5-9B, mit Denken | 36 | **39** | **39** | **39** | **39** |
| gemma-4-26b (OVH) | 36 | **39** | **39** | **39** | **39** |

### Unnötig gesucht, von 39 (weniger ist besser)

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 6 | 3 | 3 | 1 | 2 |
| gemma-4-E4B | 4 | 1 | 2 | 1 | 1 |
| Qwen3.5-4B | 5 | 3 | 3 | 4 | 2 |
| Qwen3.5-2B | 3 | 0 | 1 | 0 | 9 |
| Ornith-1.5-9B, ohne Denken | 3 | 0 | 0 | 1 | 0 |
| Ornith-1.5-9B, mit Denken | 3 | 0 | 0 | 0 | 0 |
| gemma-4-26b (OVH) | 3 | 0 | 0 | 0 | 0 |

### „Ich schau nach“ ohne Suche, von 78 (weniger ist besser)

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 6 | 6 | 10 | 3 | 3 |
| gemma-4-E4B | 8 | 9 | 5 | 1 | 0 |
| Qwen3.5-4B | 0 | 1 | 0 | 0 | 0 |
| Qwen3.5-2B | 3 | 3 | 3 | 0 | 0 |
| Ornith-1.5-9B, ohne Denken | 5 | 10 | 11 | 4 | 5 |
| Ornith-1.5-9B, mit Denken | 3 | 5 | 1 | 1 | 1 |
| gemma-4-26b (OVH) | 19 | 27 | 2 | 0 | 2 |

### Gar keine Antwort, von 78 (weniger ist besser)

| Modell | heute: Wortliste | ohne Wortliste | klarere Anweisung | Suche einfordern | **Vorentscheidung** |
|---|---|---|---|---|---|
| Nemotron-3.5-Bolt-E4B | 6 | 5 | 9 | 7 | 8 |
| gemma-4-E4B | 4 | 3 | 5 | 6 | 6 |
| Qwen3.5-4B | 0 | 2 | 0 | 1 | 0 |
| Qwen3.5-2B | 0 | 0 | 1 | 0 | 0 |
| Ornith-1.5-9B, ohne Denken | 0 | 0 | 0 | 0 | 0 |
| Ornith-1.5-9B, mit Denken | 0 | 0 | 0 | 0 | 0 |
| gemma-4-26b (OVH) | 0 | 0 | 0 | 0 | 0 |

### Was auffiel

- Zweifel wie „du hast gesagt nürnberg ist 115km …“ sind der häufigste verbliebene Fehler der Vorentscheidung.
- Nemotron und gemma-4-E4B sagen nach einer Haus-Abfrage manchmal gar nichts, unabhängig von der Fassung.
- Nemotron und Qwen3.5-4B behaupten oft, die Uhrzeit nicht zu kennen, obwohl sie bei der Frage steht.
- Nicht gemessen: echte Suchtreffer; sie können schlechter sein als die nachgebauten.
