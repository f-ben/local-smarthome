# Mikrofon-Mitschnitt: die besten Einstellungen finden

Der Pi nimmt tagelang auf, was das Mikrofon hört, und legt es auf dem NAS ab. Danach spielt der PC den Ton mit vielen
Einstellungen durch dieselbe Wake-Word-Erkennung und zählt, wie oft er dich gehört hätte und wie oft er fälschlich
angesprungen wäre. Ab Werk ist das aus.

## Einschalten

1. Einmal auf dem Pi, damit der Einhäng-Helfer den neuen Ordner kennt: `bash musik_einrichten.sh`
2. Die Musik-Freigabe muss verbunden sein (`docs/MUSIK.md`). Der Mitschnitt benutzt dieselbe Anmeldung und legt neben dem
   Musikordner den Ordner `local-smarthome-mikrofon` an, wenn kein anderer Speicherort eingestellt ist. Der NAS-Benutzer der Musik muss dort **schreiben** dürfen.
3. Webinterface → Einstellungen → „Mikrofon-Mitschnitt“ → „Mitschneiden“ einschalten, speichern, neu starten.

Den Stand zeigt die Übersicht: läuft bis wann, wie viel GB, oder welcher Fehler. Er läuft, bis du ihn ausschaltest (Ben, 01.01.2027).
Mit `tage` über 0 hört er danach von selbst auf; Aus- und wieder Einschalten (jeweils speichern) beginnt die Tage neu.

| Schlüssel (`mikro_messung:`) | Standard | Bedeutung |
|---|---|---|
| `aktiv` | false | Mitschnitt an |
| `tage` | 0 | 0 = ohne Ende. Sonst so lange, ab dem ersten Start, auch über Neustarts hinweg |
| `von_uhr`, `bis_uhr` | 7, 19 | nur in dieser Zeit |
| `max_gb` | 0 | 0 = keine Grenze. Sonst kommt nicht mehr Ton in den Ordner, nur noch Messwerte; alte Aufnahmen darin zählen mit |
| `ordner` | leer | Speicherort. Leer = NAS, `local-smarthome-mikrofon` neben der Musik. Oder ein anderer NAS-Ordner (`\\server\freigabe\ordner`), oder ein Pfad am Pi, z. B. ein USB-Laufwerk (`/mnt/usb/mikrofon`) |

**Speicherort:** im Webinterface unter „Mikrofon-Mitschnitt“, gilt nach dem Neustart. NAS-Ordner werden angelegt; angemeldet wird
immer wie bei der Musik. Im Musikordner selbst geht nicht, sonst landeten die Aufnahmen in der Sammlung. Bei einem Pfad am Pi muss der
Ordner darüber schon da sein, und 1 GB bleibt immer frei.

**Platz:** beide Kanäle brauchen 0,23 GB je Stunde, bei 12 Stunden am Tag 2,8 GB, im Jahr rund 1 TB. Gelöscht wird nie etwas von selbst. Sind auf dem NAS
weniger als 10 GB frei, hält der Mitschnitt an, und die Übersicht zeigt den Fehler. Ist wieder Platz, läuft er weiter.

## Wenn er dich nicht gehört hat

Das sind die wichtigsten Stellen, und nur du kennst sie:

- **Im Raum:** Sobald er wieder reagiert, „Hey Jarvis, du hast mich nicht gehört“. Markiert wird die Minute davor; er bestätigt
  mit einem Ton. Auch „Er hat mich nicht gehört“ oder „Warum hast du mich nicht gehört?“ geht, aber nur als ganzer Satz.
- **In der Android-App:** Unterhaltung, oben das Ausrufezeichen links neben „Neue Unterhaltung“. Gemeint ist immer das Gerät im
  Raum, nicht die App. Nur zu sehen, solange der Mitschnitt läuft; markiert die letzten 2 Minuten.
- **Am PC:** Übersicht → „Er hat mich nicht gehört“. Markiert die letzten 2 Minuten.

## Auswerten (am PC)

```powershell
python tests/auswerten_mikro.py \\192.168.1.250\public\local-smarthome-mikrofon rechnen
python tests/auswerten_mikro.py \\192.168.1.250\public\local-smarthome-mikrofon anhoeren
python tests/auswerten_mikro.py \\192.168.1.250\public\local-smarthome-mikrofon ergebnis
```

1. **rechnen**: beide Kanäle, Verstärkung 1, 2, 3 und 5 (und die am Pi benutzten). Für eine Woche am besten über Nacht: Ein
   Ryzen 3600 schafft mit 6 Prozessen rund das 140-Fache der Echtzeit, stille Stellen werden übersprungen. Abbrechen geht,
   Fertiges bleibt. Beim ersten Mal lädt openWakeWord fehlende Modelle nach.
2. **anhoeren**: spielt jede Stelle vor, an der es bei irgendeiner Einstellung angeschlagen hat. `j` = du hast gerufen,
   `n` = nicht. Klare Fälle (ohne Musik erkannt, danach kam eine Frage) sind schon abgehakt. Bei den Markierungen tippst du
   ein, wie oft du vergeblich gerufen hast.
3. **ergebnis**: die eingestellten Werte im Vergleich zu den besten, getrennt nach Ruhe und Musik.

Geprüft werden `audio.kanal`, `audio.mikro_verstaerkung`, `wakeword.schwelle` und `wakeword.vad_schwelle`. **Nicht** im
Nachhinein prüfbar ist, was die Aufnahme selbst verändert: Musik in Mono oder Stereo, Musiklautstärke, Standort des Mikrofons.
Unter 20 Rufen (je Ruhe und Musik) sagt der Bericht dazu, dass das Ergebnis wacklig ist.

## Technik

- `assistent/mikro_messung.py`: `Mikrofon.abgriff` liefert jeden Block unverändert, vor Verstärkung und Kanalwahl. Ein eigener
  Thread schreibt; hängt das NAS, warten 2 Minuten Ton im RAM (8 MB), danach fehlt Ton, der Assistent merkt davon nichts.
- Ist der NAS-Ordner nicht eingehängt, wird nichts geschrieben – der Ton landet dann nie auf dem Speicher des Pi. Neuer Versuch jede Minute.
- `musik_einhaengen.sh mikro-einhaengen [//server/freigabe/ordner]` hängt nur diesen Ordner beschreibbar ein (nach
  `/mnt/local_smarthome_mikro`), die Musik bleibt nur lesend.
  Nichts Dauerhaftes: Nach einem Neustart ruft der Assistent es wieder auf, am Ende hängt er es aus.
- Ist die Musik selbst die Freigabe, liegt der Ordner darin; die Sammlung überspringt ihn.

| Datei je Tag | Inhalt |
|---|---|
| `13-00-00.wav` | 10 Minuten, 16 kHz, 16 bit, links = Kanal 0, rechts = Kanal 1 |
| `werte.csv` | je Sekunde: Zeit, Pegel beider Kanäle, höchster Score, Zustand, spricht, Musik, Musiklautstärke |
| `ereignisse.jsonl` | Einstellungen bei jedem Start (Wake Word, Mikrofon, alles unter `aufnahme:`), Dateien mit genauem Beginn, erkannte Wake Words, je Aufnahme Dauer, Sprache und warum sie endete, Fragen, zweite Versuche der Spracherkennung, „nicht gehört“ |

| Fehler in der Übersicht | Ursache |
|---|---|
| „Der Einhäng-Helfer ist alt oder fehlt“ | auf dem Pi `bash musik_einrichten.sh` |
| „Der NAS-Benutzer der Musik darf … nicht schreiben“ | am NAS Schreibrechte geben, oder den Ordner dort selbst anlegen |
| „erst im Webinterface … die Freigabe verbinden“ | Reiter Musik → Verbinden |
