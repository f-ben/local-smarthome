# Musik und Radio

Der Assistent spielt MP3, OGG und andere Audiodateien von einer Netzwerkfreigabe (SMB, also Windows-Freigabe oder
NAS) und [Internetradio](#internetradio). Beides läuft über dieselbe Ausgabe wie die Stimme, also über USB oder eine
Bluetooth-Box. Gesteuert wird es per Sprache, im Reiter „Musik“ der Handy-App oder im Webinterface.
Man kann eins ohne das andere nutzen: Radio geht ohne NAS, die Sammlung ohne eingetragene Sender.

YouTube und Spotify sind (noch) nicht eingebaut, siehe [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md).

## Einrichten

Nur Radio? Dann reicht Schritt 1, weiter geht es unter [Internetradio](#internetradio).

1. Einmalig auf dem Pi (per SSH, im Projektordner):

   ```bash
   bash musik_einrichten.sh
   ```

   Das installiert `mpv` (Abspieler) und `cifs-utils` (Freigaben einhängen). Außerdem legt es den Einhäng-Helfer
   `/usr/local/sbin/local-smarthome-musik-einhaengen` an und eine sudo-Regel, die dem Webinterface genau diesen Helfer
   erlaubt. Das Skript lässt sich gefahrlos mehrfach ausführen, z. B. nach einem Update des Helfers.
2. Im Webinterface unter **Musik → Musik vom NAS**:
   - **Freigabe**: z. B. `\\192.168.1.250\public\Musik`. Die Windows-Schreibweise geht, `//server/…` auch.
   - **Benutzer und Passwort**: leer lassen, wenn die Freigabe für Gäste offen ist. Ein leeres Passwortfeld behält
     beim erneuten Verbinden das bisherige.
   - **Verbinden**: hängt die Freigabe nur lesend nach `/mnt/local_smarthome_musik` ein und liest die Sammlung ein. Beim ersten Mal
     dauert das je nach Größe ein paar Minuten. Der Fortschritt steht unter dem Knopf.
3. Fertig. Ein Neustart des Assistenten ist nicht nötig.

Die Freigabe wird über systemd-Automount eingehängt (`mnt-local_smarthome_musik.automount`). Sie kommt nach einem Neustart von selbst
wieder und blockiert den Start nicht, wenn das NAS aus ist.

## Sprachbefehle

| Gesagt | passiert |
|---|---|
| „Spiel Queen“, „Spiel was von den Ärzten“ | alle Titel des Künstlers, gemischt |
| „Spiel das Album Planet Punk“ | das Album in der richtigen Reihenfolge |
| „Spiel Bohemian Rhapsody“ | der Titel, danach weitere vom selben Künstler |
| „Spiel die Playlist Party“ | eine `.m3u`-Datei aus der Freigabe |
| „Spiel irgendwas“, „Spiel Musik“, „Mach Musik an“ | Zufall aus der ganzen Sammlung, ohne Rückfrage |
| „Spiel die Hörspiele“ | passende Ordnernamen gehen auch |
| „Nächstes Lied“, „weiter“ | nächster Titel |
| „Das letzte Lied nochmal“, „zurück“ | vorheriger Titel |
| „Nochmal von vorn“ | laufender Titel von vorn |
| „Pause“, „weiter“, „Stopp“ | wie gesagt; auch ein bloßes „Alexa, Stopp“ (halt, Ruhe, hör auf) hält die Musik an. „Alexa … nichts“ oder „danke“ lässt sie weiterlaufen |
| „Musik aus“, „halt die Musik an“ | geht immer an die eigene Musik, nicht an Home Assistant (außer ein anderes Gerät ist genannt) |
| „Lauter“, „leiser“, „Musik auf 30 Prozent“, „Lautstärke 50 %“ | Musiklautstärke: Läuft Musik (auch pausiert), gilt jede Lautstärke-Angabe der Musik; die Sprachausgabe lässt sich erst wieder ändern, wenn die Musik gestoppt ist |
| „Misch die Lieder“ | die kommenden Titel neu mischen |
| „Was läuft gerade?“ | Titel, Künstler, Album |
| „Mach die Musik in 30 Minuten aus“ | geplante Aktion (Einschlaf-Timer) |

Die Befehle fürs Radio stehen unter [Internetradio](#internetradio).

Kleine Modelle (Kompaktmodus, z. B. Nemotron E4B) bekommen eine kurze Musik-Regel; sagen sie nur „ich spiele …“,
ohne das Werkzeug aufzurufen, werden sie erinnert, und notfalls spielt der Assistent selbst (Notweg, siehe
[GEHIRN_UND_WEBSUCHE.md](GEHIRN_UND_WEBSUCHE.md#andere-und-kleine-modelle)).

Steuerbefehle wie „nächstes Lied“ bestätigt der Assistent nur mit dem kurzen Ton, so wie beim Licht. Bei
`homeassistant.bestaetigung: sprache` („Bestätigungen aussprechen“ im Webinterface) antwortet er stattdessen kurz in Worten.

Hört der Assistent zu oder spricht er, pausiert die Musik und läuft danach weiter. Mit `musik.beim_sprechen: leiser`
wird sie stattdessen nur leiser. Sagt man „Pause“, bleibt sie natürlich pausiert. Klingelt ein Timer, pausiert sie
ebenfalls. „Stop“ meint dann das Klingeln, die Musik läuft danach weiter.

Hört er das Wake Word bei laufender Musik schlecht: `musik.mono` und `audio.kanal: 1`, beides als Schalter im Webinterface
(siehe [FEHLERSUCHE.md](FEHLERSUCHE.md#wake-word-und-aufnahme)). `musik.mono` gilt für Sammlung und Radio, nicht für Musik vom Handy.

## Handy-App: Reiter „Musik“

![Entwurf des Reiters: Radio, Sender bearbeiten, Sammlung](android/mockup_radio.png)

**Oben** steht zentriert, was gerade läuft: Titel, Künstler, Album, „Titel 3 von 12“. Beim Radio sind es der
Sender mit der Marke „LIVE“ und der laufende Titel, falls der Sender ihn mitschickt. Darunter liegen
15 Sekunden zurück, Zurück, Stopp, Abspielen/Pause, Mischen, Weiter und 15 Sekunden vor, dann zwei gleich lange Balken:
der Fortschritt (links die vergangene, rechts die verbleibende Zeit) und die Lautstärke. Beim Radio
wechseln Zurück und Weiter den Sender. Mischen ist dort aus. Hat ein Befehl geklappt, gibt es
keine Meldung – das zeigt die Anzeige; nur was nicht ging, steht als Text da.

**Spulen:** Den Fortschrittsbalken ziehen oder antippen springt an diese Stelle, die beiden runden Pfeile mit der 15
springen 15 Sekunden zurück oder vor (mehrfach antippen zählt mehrfach). Pausierte Musik bleibt dabei pausiert. Über das
Ende hinaus geht es bis zur letzten Sekunde, dann folgt der nächste Titel. Beim Radio gibt es das nicht, es ist live.

**Der Schalter Radio / Sammlung** darunter wählt, was man aussucht; die laufende Musik stört er nicht. Die App merkt
sich die Stellung.

- **Radio:** alle Sender. Antippen spielt, der Stift ändert Name und Adresse, der rote Kreis mit ✕ löscht nach einer
  Rückfrage, „Sender hinzufügen“ legt einen neuen an. Es ist dieselbe Liste wie im Webinterface, Änderungen von dort
  erscheinen nach etwa 10 Sekunden. Radio lässt sich auch ohne NAS bedienen.
- **Sammlung:** Über das Suchfeld findet man Künstler, Alben, Playlists und Titel; Antippen spielt sie ab. Ohne
  Suchbegriff gibt es „Zufall aus der ganzen Sammlung“.

Die Anzeige aktualisiert sich alle 2 Sekunden, solange der Reiter offen ist, so sieht man auch, was per Sprache
gesteuert wurde. Der Ton kommt immer aus dem Wohnzimmer, nicht aus dem Handy. Offline (außerhalb des Heimnetzes ohne
Tunnel) gehen Musik und Radio nicht.

## Webinterface: Reiter „Musik“

Die erste Gruppe **Musiksteuerung** zeigt und kann dasselbe wie der obere Teil des App-Reiters. Sie aktualisiert sich alle
2 Sekunden, solange der Reiter offen ist. Gibt es eine Sammlung, steht darunter ein Textfeld:

- **Tippen** zeigt passende Titel, Künstler, Alben und Playlists; Antippen spielt genau diesen Treffer.
- **„Spielen“** oder die Eingabetaste nimmt das Passendste, so wie „Alexa, spiel …“.
- **„Zufall“** spielt gemischt aus der ganzen Sammlung.

## Sammlung und Suche

- Eingelesen werden `.mp3 .ogg .oga .opus .flac .m4a .aac .wav .wma` und Playlists `.m3u .m3u8`. Ordner, die mit
  `.` oder `@` beginnen (z. B. `@eaDir` von Synology), sowie `#recycle` und `#snapshot` werden übersprungen. Andere Ordner mit `#`
  („# Breakbeat“) zählen seit dem 30.12.2026 mit; nach dem Update liest der Pi sie innerhalb von `musik.einlesen_stunden` von selbst ein.
- Künstler, Album, Titel und Nummer kommen aus den Tags (tinytag). Fehlen sie, gilt der Dateiname
  `Künstler - Titel.mp3` (auch mit Nummer davor, z. B. `07 - Queen - Bohemian Rhapsody.mp3`; getrennt wird nur an
  „ - “ mit Leerzeichen), sonst der Pfad `Künstler/Album/01 Titel.mp3`. Ein Titel-Tag „Police - So Lonely“ ohne
  Künstler-Tag wird genauso aufgeteilt.
- Ändert sich diese Auswertung mit einem Update, liest der Pi die ganze Sammlung einmal von selbst neu ein
  (innerhalb einer Minute nach dem Start, bei 365 Titeln etwa 4 Minuten).
- Das Verzeichnis liegt in `daten/musik.db` (SQLite). Neu eingelesen wird alle `musik.einlesen_stunden` (Standard 1),
  dabei werden nur neue oder geänderte Dateien gelesen. Sofort geht es mit **Jetzt einlesen** im Webinterface.
- Die Suche vergleicht Wortanfänge ohne Groß-/Kleinschreibung und Umlaute („aerzte“ findet „Ärzte“). Füllwörter wie
  „das Album“ oder „von“ werden notfalls weggelassen.

## Internetradio

**Noch nicht mit echten Sendern auf dem Pi geprüft**, bisher nur mit nachgebautem Abspieler (offener Teil von Schritt 5,
[PLAN_RADIO.md](PLAN_RADIO.md)).

### Sender eintragen

1. Falls noch nicht geschehen, `mpv` auf dem Pi installieren: `bash musik_einrichten.sh`. Das ist auch ohne NAS nötig.
2. Im Webinterface unter **Musik → Radiostationen** auf „+ Sender hinzufügen“, Name und Adresse eintragen, unten
   „Speichern“. Oder in der App unter **Musik → Radio → Sender hinzufügen**. Beides gilt sofort, ohne Neustart.
3. Ausprobieren: im Webinterface mit ▶ (■ stoppt), in der App durch Antippen. Der Ton kommt aus dem Wohnzimmer.

- **Adresse:** gemeint ist die Adresse des Tonstroms, nicht die Webseite des Senders. Viele Sender nennen sie auf ihrer
  Hilfeseite unter „Livestream“ oder „Webradio“; oft endet sie auf `.mp3`, `.aac`, `.m3u` oder `.pls`. Sie muss mit
  `http://` oder `https://` beginnen, alles andere ist gesperrt.
- **Name:** so eintragen, wie man ihn sagt. Jeder Name geht nur einmal.
- Höchstens 50 Sender, Name bis 40 und Adresse bis 500 Zeichen. Die Reihenfolge gilt auch für „nächster Sender“.
- Gespeichert wird in `daten/radio.json` (Schnittstellen: [API.md](API.md)). Ein Update rührt die Datei nicht an.
- Ändern Webinterface und App gleichzeitig, überschreibt das Webinterface nichts, sondern bietet Neuladen an.

### Per Sprache

| Gesagt | passiert |
|---|---|
| „Spiel SWR3“, „Mach Deutschlandfunk an“ | der Sender. „SWR drei“ und „Eins Live“ treffen auch SWR3 und 1LIVE |
| „Mach das Radio an“ | der zuletzt gehörte Sender, sonst der erste der Liste |
| „Nächster Sender“, „vorheriger Sender“ | der nächste bzw. vorige der Liste, am Ende wieder von vorn |
| „Radio aus“, „Pause“, „weiter“, „Alexa, Stopp“ | wie bei der Musik |
| „Lauter“, „Radio auf 30 Prozent“ | dieselbe Lautstärke wie für die Musik |
| „Mach um 7 Uhr das Radio an“ | geplante Aktion |
| „Was läuft gerade?“ | Sender und Titel, falls er ihn mitschickt |
| „Welche Sender kennst du?“ | die eingetragenen Sender |

- Passt ein Name auf mehrere Sender, fragt der Assistent nach. Einen unbekannten nennt er und zählt die
  eingetragenen auf.
- Steht ein Name in der Senderliste, hat er Vorrang vor der Sammlung, außer bei „Album …“ oder einem Künstler.
- „Spiel Musik“ bleibt Zufall aus der Sammlung. Ohne Sammlung startet das Radio.
- Nennt ein Satz nur einen Sender, nur „Radio“ oder nur „Musik“, startet das Programm sofort, ohne das Sprachmodell zu
  fragen (nicht, wenn Claude das Gehirn ist). „Erreiche ich gerade nicht“ und „kenne ich nicht“ sagt es selbst.
- „Mischen“ und „nochmal von vorn“ gibt es beim Radio nicht.
- Kleine Modelle können sich bei „Radio in 30 Minuten aus“ vertun, siehe Punkt 38 in [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md).

### So verhält es sich

- Radio und Sammlung ersetzen sich gegenseitig. Lautstärke, Pausieren beim Sprechen und „Alexa, Stopp“ gelten für beide.
- Meldet sich ein Sender nicht innerhalb von 8 Sekunden, gilt er als nicht erreichbar. Was vorher lief, ist dann aus.
- Bricht der Strom später ab, verbindet der Assistent von selbst neu, mit wachsendem Abstand (5 Sekunden bis 1 Minute).
  Nach 8 vergeblichen Versuchen gibt er auf.
- Nach einer Pause von mehr als 10 Sekunden wird neu verbunden, damit wieder das laufende Programm kommt.

## Technik

- `assistent/musik.py`: startet `mpv` erst beim ersten Abspielen als eigenen Prozess und steuert ihn über den
  JSON-IPC-Socket `daten/mpv.sock`. Die Abspielliste geht als `daten/warteschlange.m3u` an mpv. Bei „Stopp“ wird mpv
  beendet und belegt keinen RAM mehr (sonst etwa 30 MB). Ist die Liste zu Ende, beendet es sich nach 5 Minuten.
  „Weiter“ nach „Stopp“ startet am selben Titel. Die zuletzt gewählte Lautstärke und der zuletzt gehörte Sender stehen in `daten/musik.json`.
  Die Prozent rechnet der Pi mit derselben Kurve wie die Stimme um (mpv selbst rechnet kubisch, dort wären 40 %
  nur −24 dB). mpv schreibt sein Log nach `daten/mpv.log` (je Start neu); 2 Sekunden nach dem Start steht im
  Assistenten-Log „Musik spielt über pipewire …“ oder eine Warnung, falls mpv keine Audioausgabe öffnen konnte.
- `assistent/bibliothek.py`: Einlesen und Suche.
- `assistent/radio.py`: Senderliste (`daten/radio.json`) und das Erkennen gesprochener Sendernamen.
- `musik_einhaengen.sh`: der Einhäng-Helfer. Er prüft die Eingaben streng, legt das Passwort in
  `/etc/local-smarthome/musik-zugang` ab (nur root lesbar) und schreibt `mnt-local_smarthome_musik.mount` und `mnt-local_smarthome_musik.automount`.
- `assistent/web/musikquelle.py`: ruft den Helfer per `sudo -n` auf. Das Passwort geht nur über stdin hinein.
- Die Musik braucht PipeWire (`audio.system: pipewire`), damit Stimme und Musik gleichzeitig auf die Ausgabe dürfen.

## Fehlersuche

| Meldung / Problem | Ursache, Abhilfe |
|---|---|
| „Erst auf dem Pi einmal ausführen: bash musik_einrichten.sh“ | Helfer oder sudo-Regel fehlt |
| „Zugriff verweigert …“ | Benutzer/Passwort falsch oder Gastzugang auf dem NAS aus |
| „Freigabe oder Ordner gibt es nicht“ | Schreibweise prüfen, z. B. `public` statt `Public` |
| „Der Server ist nicht erreichbar“ | NAS aus oder andere Adresse |
| „alte SMB-Version“ | unter „Optionen für alte NAS“ `vers=1.0` eintragen |
| „mpv ist nicht installiert“ | `bash musik_einrichten.sh` |
| Musik zu leise/laut im Vergleich zur Stimme | „Musik auf 30 Prozent“ oder Regler in der App; die Stimme ist getrennt (`audio.lautstaerke`). Radio ist bei gleicher Prozentzahl rund 8 dB lauter als die Stimme |
| Musik geht nicht lauter als 40 % | Gewollt: `musik.max_prozent`, im Webinterface unter Musik „Höchste Lautstärke der Musik“ |
| „Den Sender … erreiche ich gerade nicht.“ | Adresse falsch oder veraltet, Sender gestört oder kein Internet. Die Adresse am PC im Browser oder in VLC öffnen; `daten/mpv.log` nennt den Grund |
| „Es ist noch kein Radiosender eingetragen.“ | Sender im Webinterface oder in der App eintragen |
| Radio verstummt | Der Assistent verbindet von selbst neu; nach 8 vergeblichen Versuchen gibt er auf, im Log steht „bleibt weg – aufgegeben“. „Mach das Radio an“ startet neu |
| App: „Die Senderliste ist nicht abrufbar.“ | Auf dem Pi läuft ein älterer Stand ohne Radio: Update einspielen |
| Musik „spielt“, aber kein Ton | im Log nach „Musik spielt über“ bzw. „keine Audioausgabe“ suchen, `daten/mpv.log` ansehen; `wpctl status` muss unter Streams „mpv“ zeigen |
| Wake Word bei laufender Musik schlecht erkannt | leiser drehen; sonst Punkt 23 in [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md) (Echounterdrückung) |

Von Hand prüfen: `sudo local-smarthome-musik-einhaengen status`, `systemctl status mnt-local_smarthome_musik.mount`, `ls /mnt/local_smarthome_musik`.
Abmelden/Trennen: Knopf **Trennen** im Webinterface oder `sudo local-smarthome-musik-einhaengen aushaengen`.
