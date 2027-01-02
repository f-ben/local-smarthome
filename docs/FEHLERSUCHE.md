# Fehlersuche

Erster Blick immer: `journalctl -u local-smarthome -f` (oder Webinterface → Logs). Mehr Details: `--debug`.
Ohne SSH, z. B. vom PC oder per VPN von unterwegs: mit dem Schlüssel eines gekoppelten Handys `GET /api/app/logs` bzw. `/api/app/logs/live` abrufen (siehe [API](API.md#endpunkte)).

## Start und Dienst

| Symptom | Ursache / Lösung |
|---|---|
| `Unit local-smarthome.service not found` | Dienst nie eingerichtet → `./install.sh` erneut (oder Schritt „Autostart“ daraus) |
| Startet nicht nach Neustart | `systemctl is-enabled local-smarthome` muss `enabled` sein: `sudo systemctl enable local-smarthome` |
| `Stimme fehlt: …onnx` | Stimme nicht in `stimmen/` → im Webinterface laden oder `STIMME=… ./install.sh` |
| `config.yaml: 'assistent' steht doppelt` | zwei Blöcke gleichen Namens → zu einem zusammenfassen |
| Installer: „Zu wenig Arbeitsspeicher“ | Dienst auf einem anderen Rechner installieren: `bash oneclickinstall.sh --nur spracherkennung`, dann die Adresse eintragen ([INSTALLATION.md](INSTALLATION.md#4-dienste-auf-einem-anderen-server)) |
| Installer: „nicht alles hat geklappt“ | das am Ende genannte Skript einzeln wiederholen |
| `pip: command not found` | nicht das System-pip nehmen: `.venv/bin/pip install …` |

## Wake Word und Aufnahme

| Symptom | Ursache / Lösung |
|---|---|
| Reagiert gar nicht, Übersicht zeigt „Mikrofon ist aus“ | Das Mikrofon wurde in der Übersicht oder in der App ausgeschaltet, das gilt auch nach einem Neustart. Dort wieder einschalten. Im Log: `Mikrofon ausgeschaltet …` bzw. beim Start `Mikrofon ist noch ausgeschaltet` |
| Niedrige Scores, reagiert schlecht | Resampler: `~/.asoundrc` mit `speexrate_medium` (install.sh) bzw. PipeWire; Pegel in `--test-mikro` prüfen, ggf. `mikro_verstaerkung` |
| Hört das Wake Word nicht, solange Musik läuft (XVF3800) | Im Webinterface „Mikrofon-Kanal 1 benutzen“ und „Musik in Mono“ einschalten, dann neu starten. Gemessen am 31.12.2026 bei 100 % Lautstärke: Kanal 0 erkannte 0 von 4, Kanal 1 mit Mono 3 von 4, Kanal 1 mit Stereo 0 von 4. Nachmessen: `tests/messen_mikro.py` |
| Fehlauslösungen (TV) | `wakeword.schwelle` hoch (0.8), `vad_schwelle: 0.5` |
| Erste Wörter nach dem Wake Word fehlen | behoben: Vorlauf 1,2 s, Signaltöne machen im Halbduplex nicht taub. Tritt es wieder auf: Log `STT: '…'` ansehen |
| Er hört sich selbst / antwortet sich | Mikro ohne AEC → `audio.halbduplex: true` |
| „Nur Geräusch, keine Sprache – verworfen“ | unter 400 ms Sprache; lauter/näher sprechen |

## Antworten

| Symptom | Ursache / Lösung |
|---|---|
| Assistent schweigt, im Log `Gehirn … erstes Wort nach –` | ältere Fassung: Fehler des KI-Servers im Datenstrom wurde übergangen. Jetzt steht `KI-Server meldet einen Fehler: …` im Log und er sagt es an |
| `KI-Server meldet einen Fehler: RAM low (… free < 2048 MiB guard)` | Basalt bricht ab, wenn der PC unter 2 GB RAM frei hat → Programme auf dem KI-PC schließen (z. B. Android-Emulator, Gradle: `gradlew --stop`) |
| „Achtung: Ich habe gerade nichts geschaltet.“ | Das Modell hat ein Schalten behauptet, aber keinen Schaltbefehl gegeben. Im Log steht `Schalten nur behauptet …`. Den Befehl kurz und einzeln wiederholen („Licht im Büro aus“); passiert es oft, ist das Modell für Werkzeuge zu schwach |
| „Mein KI-Server hat die Anfrage abgelehnt, deshalb habe ich nichts geschaltet.“ | Grund im Log bei `JSON-Anfrage nicht möglich: …`: 401/403 Schlüssel, 404 Modellname, 429 zu viele Anfragen, 400 ein Feld, das der Server nicht kennt (dann `lokal.extra` prüfen) |
| `Server lehnt chat_template_kwargs ab (…) – ab jetzt ohne` | kein Fehler: Der Server (z. B. OVH) kennt das Feld für die Denkphase nicht, der Assistent lässt es bis zum Neustart weg |
| `Leere Antwort auf die JSON-Anfrage – frage einmal mit mehr Platz nach` | Das Modell denkt, obwohl es nicht soll, und hat dabei alle Tokens verbraucht. Schalten dauert dann länger → anderes Modell nehmen |
| „Damit bin ich leider nicht fertig geworden.“ | Das Modell hat 8-mal Werkzeuge aufgerufen oder nur noch dasselbe wiederholt, ohne zu antworten. Welche, steht im Log darüber, am Ende `Keine Antwort nach … Nachrichten` |
| Wake Word steht noch in der Frage („herr jahres …“) | Nach dem Wake Word werden die ersten 1–3 Wörter entfernt, wenn sie ihm zu mindestens 50 % ähneln (`UNSCHARF_AB`), im Log `Wake Word als '…' erkannt und entfernt`. Feste Schreibweisen: `WAKEWORD_VARIANTEN` in `assistent/__main__.py` |
| Falsche Fakten, keine Suche im Log | Steht dort `Suche nötig? nein`, hat das Modell falsch entschieden → `SUCHE_PROMPT` in `gehirn_texte.py`, danach `python tests/messen_suche.py`. Steht dort nichts, ist `websuche.vorab` aus |
| `Nachschauen nur angekündigt (…) – fordere es ein` | kein Fehler: Das Modell sagte „ich schau nach“, ohne zu suchen, und wurde erinnert. Die Antwort dauert dann etwas länger |
| `Websuche über searxng: keine Treffer, Google sperrt gerade wegen zu vieler Anfragen` | Die Suchmaschine hat SearXNG vorübergehend gesperrt, der Assistent sagt das auch. Abwarten, oder Webinterface → Einstellungen → Websuche → „SearXNG, sonst DuckDuckGo“: Dann fragt er selbst bei anderen Suchmaschinen nach |
| `Ob gesucht werden muss, ließ sich nicht klären` | Das Modell gab keine brauchbare Auskunft, es gilt die Wortliste. Kommt das oft, ist das Modell zu schwach |
| `Vorab-Suche …: 0 Treffer` / „konnte nicht nachschauen“ | DuckDuckGo gedrosselt oder kein Internet → SearXNG einrichten |
| Zahlen falsch vorgelesen („achtundzwanzig Uhr“) | Modell soll Ziffern schreiben (Systemprompt); eigene `systemprompt.txt` ist veraltet → anpassen |
| Anglizismen („Showbiz“) | `tts.aussprache` oder `zusatz_regeln` |
| `zusatz_regeln` scheinen ignoriert | mit `--systemprompt` prüfen, ob sie ankommen; YAML: `|` für mehrere Zeilen, kein doppelter `assistent:`-Block |
| HA: 500 bei `todo.get_items` | falsche Entity → `einkaufsliste.entity` (z. B. `todo.einkaufsliste`) |

## Langsam

- Steht im Log `Denkphase: wie vom Server vorgegeben` oder `Denkphase: an` und dauert jede `Gehirn …`-Zeile 7 bis 11 s: Das Modell denkt vor
  jeder Antwort nach. Webinterface → Einstellungen → KI-Agent → Denkphase auf „aus“ (seit 30.12.2026 der Standard).
- `Vorab-Suche (3.0s)`: SearXNG wartet auf eine Suchmaschine, die nicht antwortet. Seit 30.12.2026 höchstens 1,5 s (`SEARXNG_WARTEN_S`).

Zuerst die Zeile `Zeiten: erster Ton …s nach Ende der Aufnahme – …` ansehen: Sie zerlegt die Wartezeit in
Spracherkennung, Gehirn bis zum ersten Wort, bis der erste Satz komplett war, und Sprachausgabe. Davor kommt noch
`aufnahme.stille_ende_ms` (Standard 0,6 s), so lange wird nach dem letzten Wort auf Stille gewartet.

Was schon gegen Wartezeit getan wird (alles abschaltbar, Regler im Webinterface):

- **Spracherkennung in der Sprechpause** (`aufnahme.vorab_erkennung_ms`, 300): Im Log `Ergebnis aus der Sprechpause
  genutzt`, in der `Zeiten:`-Zeile `(vorab in der Sprechpause gestartet)`. Nur mit Server/Cloud.
- **Stimme als Strom** (`tts.server_strom`): Im Log `Sprachausgabe …(Strom): erster Ton nach 0.2s, fertig nach …`.
  Steht dort kein `(Strom)`, läuft auf dem Debian-Server noch die alte Fassung (neu kopieren, Skript laufen lassen).
  Hakt es mitten im Satz, schafft der Server die Stimme nicht schneller als Echtzeit → abschalten.
- **„Verstanden“-Ton** (`aufnahme.verstanden_ton`) und **Füllsatz** bei Websuchen (`tts.fuellsatz`,
  im Log `Füllsatz nach …`).

Die erste Frage nach einem Neustart war früher deutlich langsamer (KI-Server liest Systemprompt und Werkzeuge erst
ein). Deshalb wärmt der Assistent beim Start auf: `Gehirn … aufgewärmt in …s`. Fehlt die Zeile, steht dort warum.

Außerdem stehen im Log diese Messwerte:

- `Aufnahme fertig nach Xs: …s Ton (davon …s vor der Erkennung), …s als Sprache erkannt, Ende durch … · Grundgeräusch … dB, lauteste
  Stelle … dB` – liegt „als
  Sprache erkannt“ weit über der echten Sprechzeit, hält etwas die Aufnahme offen: Stimmen im Raum oder Fernseher, oder es gilt
  der einfache Filter (`Einstellung Aufnahme: … Sprache erkennen: einfach`) → `aufnahme.sprachpruefung: genau`. Endet sie durch die Höchstdauer, erst recht. Dann steht dort auch `Vermutlich Dauergeräusch: …`.
- `Gehirn Eigener Server → …: Xs, erstes Wort nach Ys, …` – Y ≈ X heißt: Modell denkt still nach (`reasoning_effort`) oder Server puffert.
- `Sprachausgabe <Engine>: As gerechnet für Bs Ton` – A muss kleiner als B sein. Liegt A knapp darunter (CM4 mit `medium`),
  können bei langen Antworten Pausen zwischen Sätzen entstehen → `low`-Stimme oder kürzere Antworten. Sonst: **keine `high`-Stimme**
  (auf dem CM4 3–4× langsamer als Echtzeit), Temperatur/Drosselung prüfen (`vcgencmd get_throttled`), RAM (`free -m`).

## Was im Log steht

Beginnt das Log erst beim letzten Neustart, wird es nicht dauerhaft gespeichert: einmal `bash log_einrichten.sh` auf dem Pi ausführen
(siehe [INSTALLATION.md](INSTALLATION.md#log_einrichtensh)). Danach zeigt `journalctl -u local-smarthome -b -1` das Log vor dem letzten Neustart.

Seit 31.12.2026 ausführlicher. Der Ton selbst wird nie gespeichert, nur seine Lautstärke (0 dB = Vollausschlag, −90 dB = nichts).

| Zeile | Bedeutung |
|---|---|
| `Mikrofon: Grundgeräusch jetzt −30 dB (vorher −50 dB)` | Im Raum ist es dauerhaft lauter geworden, seit dieser Uhrzeit. Geprüft wird jede Minute, gemeldet ab 6 dB Unterschied |
| `Mikrofon liefert seit 5 s keinen Ton` | Mikrofon abgezogen oder Tonsystem hängt |
| `Vermutlich Dauergeräusch: 10.6s als Sprache erkannt, verstanden nur '…'` | Ein Geräusch hielt die Aufnahme offen: Quelle abstellen, `aufnahme.sprachpruefung: genau` (Standard) oder `aufnahme.sprache_ab` höher |
| `Genaue Spracherkennung fürs Satzende geht nicht …` | Das Modell `silero_vad.onnx` fehlt, es gilt der einfache Filter. `./install.sh` lädt es nach |
| `Spracherkennung: 'Alexa.' passt nicht zu 2.2s Sprache, zweiter Versuch …` | Der Sprachserver hat nichts oder Englisch verstanden, dieselbe Aufnahme ging noch einmal hin |
| `Wake Word fast erkannt (Score 0.66, nötig 0.75)` | Zu leise, zu weit weg oder Schwelle zu hoch (höchstens alle 5 s) |
| `Nichts gesagt …`, `Nichts verstanden …`, `Nur das Wake Word verstanden …` | Warum auf ein Wake Word keine Antwort kam |
| `Höre ohne Wake Word weiter zu …`, `Bereit – warte auf das Wake Word` | Nachfrage-Fenster offen, Gespräch zu Ende |
| `Schnellbefehl: …` | Ohne die große Modellrunde erledigt: Stoppwort, klarer Musikwunsch oder Schaltbefehl |
| `App, Schnellbefehl: …` | Taste in der Handy-App; ohne den Zusatz getippt oder gesprochen |
| `Einordnung: …` | Klarer Auftrag, deshalb keine Zeile `Suche nötig?` |
| `Zeiten (App): …` | Wartezeit einer Anfrage aus App, Web-Chat oder Windows-App |
| `Radio: verbinde mit …`, `Musik: jetzt …`, `Musik pausiert …`, `Musik gestoppt: …, lief seit …` | Was wann spielte und warum es anhielt (Befehl, Gespräch, Stoppwort, Programmende) |

## Audio und Bluetooth

| Symptom | Ursache / Lösung |
|---|---|
| Kein Ton nach PipeWire-Umstieg | `wpctl status` – Standard-Ausgabe (`*`)? Drop-in mit `XDG_RUNTIME_DIR` aktiv? `systemctl --user status pipewire` |
| Webinterface zeigt keine „Ausgabe“-Karte | `audio.system: pipewire` fehlt in `config.yaml` (Schritt 7 von pipewire_einrichten.sh lief nicht) |
| `pipewire_einrichten.sh` bricht still ab | Version prüfen – ältere Fassungen brachen an der Tascam-Erkennung (`pipefail`) oder an einem `bluetoothctl`-Segfault ab; beides behoben |
| „Die Box antwortet nicht“, nach F5 aber da | Verbindung brauchte > 10 s; jetzt 20 s Wartezeit + genauere Meldung |
| Box lässt sich nicht verbinden | ein Handy ist mit der Box verbunden → dort trennen; Box aus/an |
| Aussetzer bei Bluetooth | WLAN auf 5 GHz stellen; Abstand |
| Musik vom Handy pausiert nicht | `bluetooth.musik_pausieren`, Handy muss AVRCP können |

## Webinterface

| Symptom | Ursache / Lösung |
|---|---|
| „Nicht erreichbar“ in der Übersicht | Assistent läuft nicht oder Steuer-Port belegt; Log ansehen |
| `BrokenPipeError` in `steuerung.py` im Journal | Webinterface hat aufgegeben, während der Pi mit Sprache ausgelastet war – harmlos, wird jetzt nicht mehr als Traceback geloggt |
| Neustart-Knopf ohne Wirkung | sudo-Regel fehlt → `./web_einrichten.sh` |
| Passwort vergessen | `.venv/bin/python -m assistent.web --passwort` |
| Update abgelehnt | ZIP muss Ordner `local-smarthome/` mit `assistent/__main__.py` enthalten, < 50 MB |

## Nützliche Befehle

```bash
cat /proc/asound/cards; arecord -l; aplay -l
.venv/bin/python -m assistent --geraete
vcgencmd get_throttled; vcgencmd measure_temp; free -m
wpctl status; journalctl --user -u wireplumber -n 50
bluetoothctl devices; bluetoothctl info <MAC>
nmcli dev wifi list; nmcli con show
```
