# Plan: Mikrofon-Satelliten – Testaufbau

Stand: 02.01.2027. **Noch nichts umgesetzt.** Ben setzt den Plan in einer eigenen Sitzung um. Nach jedem Schritt anhalten und Ben
entscheiden lassen.

Alles hier ist aus dem Programm (Stand Commit `b2326cd`) und aus Bens Angaben zusammengestellt. Was nicht geprüft ist, steht dabei.

## Kurz

- **Problem:** Das Hauptgerät (XVF3800) hört in großen Räumen und neben einem laufenden Fernseher nicht gut genug.
- **Idee (Ben):** In den vier Ecken des Raums steht je ein Satellit, der nur Ton aufnimmt und ans Hauptgerät schickt. Erkennt **einer** das
  Wake Word, nimmt das Hauptgerät den Ton von **allen** und kombiniert ihn. So kann man sich beim Reden frei bewegen. Alles andere
  bleibt, wie es ist.
- **Der Test:** mit vorhandenen Geräten, ohne Einkauf. Zwei Raspberry Pis mit dem Tascam und dem HyperX spielen Satellit, dazu läuft das
  Hauptgerät mit. Alle nehmen **gleichzeitig dieselben Sätze** auf. Am PC wird danach ausgerechnet, was das Kombinieren bringt.
- **Am Assistenten wird dafür zuerst nichts geändert.** Umgebaut wird erst, wenn die Messung zeigt, dass es sich lohnt.

Die Fragen, die der Test beantworten soll:

1. Hören zusätzliche Mikrofone im Raum Ben öfter als der XVF allein, vor allem neben dem Fernseher?
2. Reicht es, das beste Mikrofon auszuwählen, oder bringt Kombinieren mehr?
3. Wie viele Fehlauslösungen kommen dazu?
4. Schafft das CM4 mit 1 GB mehrere Tonströme gleichzeitig?

## Regeln für die Umsetzung

- **Aufnahmen bleiben am PC.** Ben hat am 02.01.2027 die Auswertung des Mikrofon-Mitschnitts gestoppt, nachdem klar war, dass alles, was
  Claude liest, an Anthropic geht. Für diesen Test gilt deshalb: Die Skripte geben **nur Zahlen** aus, nie erkannte Sätze. Claude öffnet
  weder Tondateien noch die Datei mit den erkannten Texten. Der alte Mitschnitt auf dem NAS wird nicht benutzt.
- Aufnahmen und Ergebnisse liegen in `daten/satelliten_test/` (`/daten/` steht in `.gitignore` und kommt nicht ins Pi-Paket).
- **Befehle auf den Pis führt Ben aus**, Claude gibt sie ihm einzeln zum Kopieren.
- Sprachserver (Port 8090): mitbenutzen ja, nichts daran ändern. Höchstens 2 Anfragen gleichzeitig.
- Das Repo ist öffentlich: hier nur Beispieladressen (`192.168.1.x`). Echte Adressen als Parameter übergeben, nie in Skripte, Tests oder Doku
  schreiben.
- Jedes neue Skript mit Tests (nachgebaute Aufnahme und Verbindung, keine Hardware). Nur die betroffenen Tests laufen lassen.

## Geräte

| Rolle | Rechner | Mikrofon | Hinweise |
|---|---|---|---|
| Hauptgerät | CM4 mit 1 GB (läuft schon) | reSpeaker XVF3800 | 16 kHz, 2 Kanäle. Kanal 1 ist der für die Spracherkennung, so läuft es heute |
| Satellit A | Raspberry Pi | Tascam DR-05X per USB | ALSA-Karte `Series`, Stereo, hört rundum, keine Echounterdrückung |
| Satellit B | Raspberry Pi | Kingston HyperX per USB | gerichtet. Genaues Modell und Kartenname unbekannt |
| Sammler | Bens PC (Windows) | – | verbindet sich mit allen dreien, speichert, wertet aus |

**Tascam:** Beim Anstecken am Gerät den Audio-Interface-Modus wählen, sonst meldet es sich nicht als Mikrofon. Aufnahmepegel von Hand einstellen,
automatische Pegelregelung und Filter aus. Volle Batterien oder gutes Netzteil am Pi.

**HyperX:** Hat es einen Drehschalter für die Richtung (QuadCast), dann auf **Niere** (Herzform) stellen: hört nach vorn, kaum nach
hinten. Den Regler für die Empfindlichkeit einmal einstellen und nicht mehr anfassen. Die Stummschaltung oben darf nicht an sein.
**Die Rückseite zum Fernseher drehen**, das ist der eigentliche Vorteil dieses Mikrofons.

**Raspberry Pi:** Jedes Modell mit USB und LAN oder WLAN reicht, es wird nur Ton weitergereicht. Ein Pi Zero braucht einen Adapter von Micro-USB auf
USB-A. Außerdem nötig: je eine SD-Karte und ein Netzteil.

**Vorher von Ben klären:**

- [ ] Welche Raspberry-Modelle sind da, mit SD-Karten und Netzteilen?
- [ ] Welches HyperX ist es (steht unten am Gerät)?
- [ ] Wie groß ist der Testraum, wo stehen Hauptgerät, Fernseher und Stammplatz? Eine Skizze reicht.
- [ ] Steht der PC im selben Raum? Wenn nicht, ist ein Laptop oder ein Helfer nötig, damit man die Signaltöne hört.

## Aufbau im Raum

```
 Satellit A (Tascam) ┌───────────────────────────┐
                     │ A                     TV  │
                     │                           │
                     │        Hauptgerät         │
                     │          (XVF)            │
                     │                           │
                     │ Stammplatz             B  │
                     └───────────────────────────┘ Satellit B (HyperX), Rückseite zum Fernseher
```

Nur ein Beispiel, der echte Raum zählt. Wichtig ist:

- Die Satelliten stehen in **gegenüberliegenden Ecken**, auf etwa 1 bis 1,5 m Höhe und 30 bis 50 cm von den Wänden weg. Direkt in der Ecke
  dröhnt es.
- Keiner steht direkt neben dem Fernseher.
- Das Hauptgerät bleibt möglichst mittig: In einem Raum von 5 × 5 m ist die Mitte von jeder Ecke 3,5 m entfernt, dort helfen Satelliten
  am wenigsten.
- Während der ganzen Messung wird nichts verrückt und kein Regler verstellt. Standorte fotografieren oder abmessen.

## Wie der Ton zum PC kommt

Auf jedem der drei Pis läuft dasselbe kleine Skript. **Der PC verbindet sich mit den Pis**, nicht umgekehrt: So muss an der
Windows-Firewall nichts geöffnet werden.

### `tests/satellit.py` (auf den Pis, neu)

- Nur Python-Standardbibliothek und `arecord` (Paket `alsa-utils`). Es muss dort nichts weiter installiert werden.
- Startet `arecord -D <gerät> -f S16_LE -r <rate> -c <kanäle> -t raw` und reicht die Daten über TCP weiter, Port **8870** (im Projekt bisher frei).
- Aufnahme mit der Rate des Mikrofons (Tascam und HyperX vermutlich 48 000 Hz, am Gerät prüfen). Auf 16 kHz umgerechnet wird erst am PC,
  das ist sauberer als die Umrechnung von ALSA.
- Ablauf einer Verbindung:
  1. PC schickt eine Zeile mit dem Code.
  2. Satellit antwortet mit einer JSON-Zeile: `{"name": "A", "rate": 48000, "kanaele": 2, "format": "S16_LE", "zeit": 1767350000.0}`.
  3. Danach folgen nur noch rohe Tondaten, bis einer die Verbindung schließt.
- **Schutz:** Wer den Port erreicht, könnte mithören. Deshalb nimmt das Skript nur die mit `--erlaubt` angegebene Adresse an, verlangt den
  Code und lässt nur eine Verbindung zu. Der Code steht in einer Datei, nicht in der Befehlszeile. Kein Dienst, kein Autostart: Nach
  dem Test mit Strg+C beenden.
- Meldet `arecord` verlorenen Ton („overrun“), gibt das Skript das sofort aus. Solche Blöcke wiederholen.
- Parameter: `--name`, `--geraet`, `--rate`, `--kanaele`, `--port`, `--erlaubt`, `--code-datei`.

### `tests/messen_satelliten.py` (am PC, neu)

| Aufruf | Aufgabe |
|---|---|
| `pegel` | zeigt von allen Geräten laufend den Pegel, zum Einstellen und Prüfen |
| `aufnehmen` | führt durch die Blöcke, gibt je Satz einen Signalton, speichert je Gerät eine WAV und eine `plan.json` mit den Zeiten |
| `auswerten` | rechnet alles durch und gibt **nur Zahlen** aus. Erkannte Texte nur nach `texte.json`, nie auf den Bildschirm |
| `anhoeren` | spielt Ben einen Satz von einem Mikrofon vor, zum Selbstprüfen |

- Geräte über `--quelle NAME=ADRESSE`, mehrfach. Keine Adressen im Skript.
- Der Ton wird so gespeichert, wie er ankommt. 48 kHz Stereo sind rund 0,7 GB je Stunde und Gerät.
- Ein Gerät fällt aus: laut melden und den Block abbrechen, nicht still ohne weitermachen.

## Die Pis vorbereiten

1. Mit dem Raspberry Pi Imager **Raspberry Pi OS Lite** aufspielen. Dort gleich WLAN, Nutzer und SSH einstellen, Namen `satellit-a` und
   `satellit-b`.
2. Prüfen, ob das Mikrofon da ist. Der Name in eckigen Klammern ist der Kartenname:

   ```bash
   cat /proc/asound/cards
   ```

3. Mögliche Rate und Kanäle ansehen (`Series` durch den eigenen Namen ersetzen):

   ```bash
   arecord -D hw:CARD=Series,DEV=0 --dump-hw-params -d 1 /dev/null
   ```

4. Pegel einstellen: `alsamixer`, mit F6 die Karte und mit F4 die Aufnahme wählen. Automatische Regelung („Auto Gain“) aus, falls vorhanden.
   Bei lauter Stimme nah am Mikrofon darf nichts übersteuern.
5. `tests/satellit.py` und die Code-Datei mit `scp` in den Heimordner kopieren.
6. Starten, auf A zum Beispiel:

   ```bash
   python3 satellit.py --name A --geraet hw:CARD=Series,DEV=0 --rate 48000 --kanaele 2 --erlaubt 192.168.1.30 --code-datei code.txt
   ```

**Auf dem Hauptgerät** hält der Assistent das Mikrofon. Deshalb für die Messung anhalten:

```bash
sudo systemctl stop local-smarthome
```

Dann dort starten mit `--name XVF --geraet default --rate 16000 --kanaele 2`. `default` geht über PipeWire, wie bei `tests/messen_mikro.py`. Mit
angehaltenem Assistenten wird während der Messung auch nichts geschaltet, obwohl die Testsätze echte Befehle sind. **Danach wieder starten:**

```bash
sudo systemctl start local-smarthome
```

## Die Messung

### Die zehn Sätze

Jeder beginnt mit „Hey Jarvis“, ohne Pause weitergesprochen. Zahlen kommen absichtlich nicht vor, weil die Spracherkennung sie mal als
Ziffer und mal als Wort schreibt.

1. Hey Jarvis, mach das Licht im Büro an.
2. Hey Jarvis, wie wird das Wetter morgen?
3. Hey Jarvis, setz Milch und Butter auf die Einkaufsliste.
4. Hey Jarvis, spiel ein bisschen Musik.
5. Hey Jarvis, stell den Timer wieder aus.
6. Hey Jarvis, fahr die Jalousie im Wohnzimmer runter.
7. Hey Jarvis, ist das Fenster in der Küche offen?
8. Hey Jarvis, wie viel Strom verbrauchen wir gerade?
9. Hey Jarvis, schalte die Steckdose am Schreibtisch aus.
10. Hey Jarvis, was läuft heute Abend im Fernsehen?

Satz 1 bis 5 zum Hauptgerät hin gesprochen, 6 bis 10 mit dem **Rücken** zum Hauptgerät. Normale Lautstärke, nicht extra deutlich.
Ausdrucken oder aufs Handy legen.

### Die Blöcke

| Block | Wo | Fernseher | Sätze |
|---|---|---|---|
| 0 | alle drei Mikrofone **nebeneinander**, Ben 1 m davor | aus | 10 |
| 1 | Stammplatz | aus | 10 |
| 2 | Raummitte | aus | 10 |
| 3 | Platz, der vom Hauptgerät am weitesten weg ist | aus | 10 |
| 4 | beim Reden durch den Raum gehen | aus | 10 |
| 5–8 | wie 1–4 | **an**, übliche Lautstärke | 40 |
| 9 | niemand redet | **an** | 30 min laufen lassen |

- **Block 0 ist wichtig:** Die drei Mikrofone sind verschieden gut. Nur nebeneinander sieht man, was am Mikrofon liegt und was am Standort. Aus
  ihm kommt auch die feste Verstärkung je Mikrofon. Danach die Geräte an ihre Plätze stellen.
- Je Satz 9 Sekunden: Signalton, kurz warten, sprechen. Zusammen sind das knapp 14 Minuten Reden, dazu Umbau und Block 9.
- **Am Anfang und Ende jedes Blocks dreimal klatschen.** Damit lassen sich die Aufnahmen zeitlich übereinanderlegen.
- Versprochen oder gestört: Satz wiederholen, das Skript bietet dafür eine Taste an.
- Musik vom Hauptgerät gehört nicht zu diesem Test. Siehe „Bekannte Grenzen“.

## Die Auswertung

Alles läuft am PC. Vorhandenes benutzen:

- Wake Word: `openwakeword.model.Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")`, Blöcke von 1280 Werten bei 16 kHz. Vor
  jedem Satz `reset()` und mindestens 3 s Vorlauf geben. Je Mikrofon ein eigenes `Model`.
- Spracherkennung: `stt_erstellen(config.laden())` aus `assistent/hoeren.py`, dann `transkribieren(pcm)`. Nimmt Adresse und Modell aus Bens
  `config.yaml` und setzt wie im Betrieb 0,5 s Stille davor. **Achtung:** Sie schreibt den Text ins Log, also Logging vorher abschalten.
- Wake Word aus dem Text nehmen: `wakeword_entfernen(text, "hey_jarvis")` aus `assistent/__main__.py`.
- `verstaerken` und `ausschnitt` aus `tests/auswerten_mikro.py`, Umrechnen auf 16 kHz mit `scipy.signal.resample_poly`.

Verglichen wird der erkannte Text mit dem vorgegebenen Satz, klein geschrieben und ohne Satzzeichen: Anteil falscher Wörter und ob der
ganze Befehl stimmt.

**Diese Wege werden verglichen:**

| Weg | Was passiert | Wofür |
|---|---|---|
| XVF allein | wie heute: Kanal 1, Bens Verstärkung und Schwelle | Vergleichswert |
| A allein, B allein | jedes Mikrofon für sich | Was bringt Mikrofon und Standort? |
| **Bester Score** | Das Mikrofon mit dem höchsten Wake-Word-Wert liefert den ganzen Satz | einfachste Lösung |
| **Texte vergleichen** | Alle werden verschriftet; es gewinnt der Text, der den anderen am ähnlichsten ist, bei Gleichstand der mit dem höheren Score | erster Favorit |
| **Mitwandern** | Alle halben Sekunden gewinnt das Mikrofon mit dem größten Abstand zwischen Stimme und Hintergrund, weich übergeblendet | zweiter Schritt, wichtig für Block 4 und 8 |
| Überlagern | zeitlich ausrichten (Kreuzkorrelation je Satz, ±50 ms) und addieren | nur zum Vergleich |
| Obergrenze | je Satz nachträglich das beste Mikrofon | Mehr ist mit Auswählen nicht zu holen |

- **Nie das lauteste Mikrofon nehmen:** Das wäre oft das neben dem Fernseher.
- Überlagern bringt bei drei gleich guten Mikrofonen höchstens knapp 5 dB, bei vier 6 dB. Ist eines viel näher, verschlechtern die anderen es
  oft. Außerdem laufen die Uhren der Geräte leicht auseinander, deshalb wird je Satz neu ausgerichtet.
- „Wake Word erkannt“ heißt beim Kombinieren: **mindestens ein** Mikrofon liegt über der Schwelle. Zusätzlich ausrechnen: ab 0,3, wenn ein zweites
  Mikrofon innerhalb einer halben Sekunde auch über 0,3 liegt. Das soll Fehlauslösungen senken.
- Schwellen 0,3 / 0,5 / 0,65, jeweils ohne Sprachfilter. Der Filter (`vad_schwelle`) hat im Dauerbetrieb schon gute Rufe verworfen.

**Ausgabe:** je Weg und Block: Wake Word erkannt von 10, Befehl richtig von 10, Anteil falscher Wörter. Aus Block 9: Fehlauslösungen in 30 Minuten. Dazu
je Weg im Vergleich zum XVF allein: wie viele Sätze nur der neue Weg schafft und wie viele nur der XVF.

## Wann lohnt es sich?

Vor der Messung festgelegt, damit das Ergebnis nicht schöngerechnet wird. Ben kann es vorher ändern.

| Ergebnis | Folge |
|---|---|
| Ein Weg schafft mit Fernseher (40 Sätze) **mindestens 8 Sätze mehr** als der XVF allein, ist ohne Fernseher nicht schlechter und löst in Block 9 höchstens zweimal öfter falsch aus | weiter mit Schritt 6 |
| Zwischen 3 und 7 Sätze mehr | unentschieden: Blöcke 5–8 an einem anderen Tag wiederholen |
| Auch die Obergrenze ist kaum besser als der XVF | **aufhören**, mehr Mikrofone helfen hier nicht |
| A oder B **allein** ist schon fast so gut wie alle zusammen | dann genügt ein besserer Standort oder ein anderes Mikrofon, ganz ohne Satelliten |
| „Bester Score“ ist fast so gut wie „Texte vergleichen“ | das Einfachere nehmen |

Zehn Sätze je Block sind wenig. Einzelne Blöcke nicht überbewerten, die Summe zählt.

## Schafft das CM4 das?

Unabhängig vom Raumtest, geht auch vorher. Neues Skript `tests/messen_last.py`, läuft auf dem Hauptgerät bei angehaltenem Assistenten:

- 1 bis 5 Exemplare von `WakeWord` laden und je 60 s lang alle 80 ms mit einem Block Rauschen füttern.
- Ausgeben: Rechenzeit je Runde (Mittel und die langsamsten 1 %), Arbeitsspeicher je Exemplar, freier Speicher, Temperatur.
- **Ziel:** Eine Runde für alle Mikrofone dauert im Mittel unter 40 ms und selten über 60 ms (es kommen alle 80 ms neue Daten), und es
  bleiben mindestens 150 MB frei.
- Reicht es nicht: Die Satelliten prüfen das Wake Word selbst und melden nur den Wert. Mit Raspberry Pis geht dasselbe Modell, für
  ESP32 gibt es microWakeWord mit eigenen Modellen (vorher ausprobieren, die Werte sind nicht vergleichbar).

## Reihenfolge

| Schritt | Was | Wer | Fertig, wenn |
|---|---|---|---|
| 1 | Offene Fragen oben klären | Ben | alles beantwortet |
| 2 | `tests/satellit.py` und `tests/messen_satelliten.py` mit Tests schreiben | Claude | Tests grün, ein Probelauf am PC mit drei nachgebauten Satelliten klappt |
| 3 | Pis vorbereiten, Pegel einstellen, Probe mit 3 Sätzen | Ben mit Claude | alle drei liefern Ton ohne „overrun“, nichts übersteuert |
| 4 | Messung: Blöcke 0 bis 9 | Ben | alle Blöcke gespeichert |
| 5 | Auswerten und nach der Tabelle oben entscheiden | Claude, nur Zahlen | Ergebnis steht in diesem Dokument |
| 6 | `tests/messen_last.py` auf dem CM4 | Ben startet | Werte stehen in diesem Dokument |
| 7 | Live-Test: Einbau in den Assistenten, nur wenn 5 und 6 gut sind | Claude | siehe nächster Abschnitt |
| 8 | Kleine Satelliten mit ESP32 | später | eigener Plan |

## Schritt 7: Einbau in den Assistenten (Entwurf)

Nur nach gutem Ergebnis, und erst nach Bens Ja.

- **Neue Datei `assistent/satelliten.py`:** verbindet sich mit den Satelliten, rechnet auf 16 kHz um und stellt je Satellit dasselbe bereit wie
  `audio.Mikrofon`: `lesen()` mit 1280 Werten int16 (80 ms), `leeren()`, `stumm`. Bricht die Verbindung ab, neu verbinden; der Assistent
  läuft mit den übrigen weiter.
- **Hauptschleife** (`assistent/__main__.py`, `while self.laeuft`): heute ein `self.mikro`, ein `self.wakeword` und ein Vorlauf `letzte`
  (`VORLAUF_FRAMES` = 15 Blöcke, 1,2 s). Davon braucht es je Quelle eines. Die Sperre von 1,5 s nach einem Treffer muss für alle
  gemeinsam gelten, sonst löst ein Ruf mehrfach aus.
- **Aufnahme:** Nach dem Wake Word von **allen** Quellen Vorlauf und Ton sammeln. Das Satzende bestimmt die Quelle mit dem besten Score, sonst
  hält der Fernseher neben einem anderen Satelliten die Aufnahme offen.
- **Verstehen:** `_durchgang` ruft heute `self.stt.transkribieren(pcm)` einmal auf. Beim Textvergleich laufen mehrere Anfragen gleichzeitig. Auch
  die Vorab-Erkennung (`_vorab_pruefen`) bedenken. Messen, wie viel später die Antwort kommt.
- **Eigene Stimme:** Der XVF hat eine Echounterdrückung, die Satelliten nicht. Sie müssen taub sein, solange der Assistent spricht (wie
  `halbduplex`, aber nur für die Satelliten). Unterbrechen mit „Hey Jarvis“ geht dann weiter nur über den XVF.
- **Mikrofon aus** (Webinterface, App) muss die Satelliten mit abschalten, am besten durch Trennen der Verbindung.
- **Sicherheit:** Der Ton läuft dauernd durchs Heimnetz. Für den Dauerbetrieb Verschlüsselung und einen Schlüssel je Satellit vorsehen und in
  `docs/SICHERHEIT.md` beschreiben.
- **Einstellungen:** Abschnitt `satelliten:` mit einer Liste aus Name, Adresse, Kanal und Verstärkung, ab Werk leer. Ist er leer, verhält sich alles
  genau wie heute. Eintragen in `config.py`, `config.example.yaml` und `docs/KONFIGURATION.md`.
- **Dienst auf den Satelliten:** eigenes Installationsskript, mehrfach ausführbar, dazu Übersicht in `oneclickinstall.sh`, `docs/INSTALLATION.md` und
  `tests/test_installer.py`.
- **Tests:** mit nachgebauten Quellen: einer erkennt, alle liefern; zwei erkennen gleichzeitig; ein Satellit fällt mitten im Satz aus; Mikrofon aus;
  keine Satelliten eingestellt.

## Bekannte Grenzen

- **Musik:** Die Satelliten hören den Lautsprecher mit, ohne Echounterdrückung. Bei laufender Musik dürfte weiter vor allem der XVF helfen. Das
  prüft dieser Test nicht.
- **Andere Mikrofone als später:** Tascam und HyperX sind vermutlich besser als ein kleines Mikrofon am ESP32. Ein gutes Ergebnis zeigt, dass
  das Prinzip funktioniert, nicht dass es mit billiger Hardware genauso gut wird.
- **Zwei statt vier:** Der Test zeigt die Richtung. Vier Satelliten decken den Raum besser ab, bringen aber auch mehr Fehlauslösungen und mehr
  Rechenlast.

## Danach: kleine Satelliten (Ausblick)

Erst nach einem guten Ergebnis und einem Live-Test. Nichts davon ist getestet, vor einem Kauf prüfen:

- **ESP32-S3 mit INMP441** (Mikrofon über I²S): klein und günstig. INMP441 waren laut [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md) schon bestellt.
- **reSpeaker Lite** von Seeed, auch mit ESP32-S3: filtert Geräusche schon selbst.
- 16 kHz, 16 Bit, ein Kanal sind 32 KB je Sekunde und Satellit, das schafft jedes WLAN.
- Zuerst **einen** bauen und mit demselben Testablauf gegen Tascam und HyperX stellen.

## Ergebnisse

*Noch keine. Hier nach Schritt 5 und 6 nur Zahlen eintragen, keine Sätze aus den Aufnahmen.*
