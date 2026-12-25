# Plan: Internetradio und eigener Reiter „Musik“

Stand: 25.12.2026. **Schritt 1 bis 4 sind umgesetzt**, getestet mit nachgebautem mpv (die App im Emulator), noch
nicht mit einem echten Sender. Von Schritt 5 ist die Doku fertig, die Probe auf dem Pi ist offen. Die Bilder sind Entwürfe, die Senderadressen darin nur Beispiele.

## So soll es aussehen

### Webinterface

![Entwurf: neuer Reiter „Musik“ im Webinterface](web/mockup_musik.png)

- Neuer Reiter an zweiter Stelle: Übersicht – **Musik** – Schnellzugriff – Werkzeuge – Einstellungen – …
- Reihenfolge darin: **Radiostationen** (neu), dann „Musik vom NAS“ und „Musik“, beide unverändert aus den
  Einstellungen verschoben. Dort verschwinden sie.
- Gespeichert wird wie überall mit dem Knopf „Speichern“ unten. Für Sender ist kein Neustart nötig.

### Handy-App

![Entwurf: Reiter „Musik“ der App mit Schalter Radio / Sammlung](android/mockup_radio.png)

- Wo heute das Suchfeld ist, sitzt der Schalter **Radio / Sammlung**. Die Karte mit dem laufenden Titel bleibt darüber.
- **Radio**: alle Sender. Antippen spielt, der Stift bearbeitet Name und Adresse, der Kreis mit ✕ löscht nach einer
  kurzen Rückfrage.
- **Sammlung**: Suchfeld, Treffer und „Zufall“ wie heute.
- Die App merkt sich die letzte Stellung des Schalters.

### Von mir ergänzt, nicht von Ben verlangt

- „Sender hinzufügen“ auch in der App (derselbe Dialog wie beim Stift).
- ▶ neben jedem Sender im Webinterface: spielt ihn im Wohnzimmer, um die Adresse zu prüfen.

## Sprachbefehle

| Gesagt | passiert |
|---|---|
| „Spiel SWR3“, „Mach 1LIVE an“ | dieser Sender |
| „Mach das Radio an“ | der zuletzt gehörte Sender, sonst der erste der Liste |
| „Nächster Sender“, „vorheriger Sender“ | einen Sender weiter oder zurück in der Liste |
| „Radio aus“, „Stopp“, „Pause“, „lauter“, „Radio auf 30 Prozent“ | wie bei Musik |
| „Was läuft gerade?“ | Sender, dazu Titel und Interpret, falls der Sender sie mitschickt |
| „Welche Sender kennst du?“ | zählt die Liste auf |
| „Mach um 7 Uhr das Radio an“, „Radio in 30 Minuten aus“ | geplante Aktion, das kann der Assistent mit Musik schon |

- **Der Sendername entscheidet, nicht das Modell.** Ruft das Modell `musik_abspielen` mit „SWR3“ auf, sieht der Code
  zuerst in der Senderliste nach und erst dann in der Sammlung. So klappt es auch mit kleinen Modellen. Ein eigenes
  Werkzeug braucht es nicht, `musik_abspielen` bekommt nur die Art `radio` dazu.
- **Schreibweisen der Spracherkennung**: „SWR drei“, „S W R 3“ und „eins live“ müssen den richtigen Sender treffen.
  Verglichen wird ohne Leerzeichen, Groß-/Kleinschreibung und Umlaute, Zahlwörter gelten als Ziffern.
- „Spiel Musik“ bleibt Zufall aus der Sammlung. Nur wenn keine Sammlung eingerichtet ist, startet das Radio.
- „Mach das Radio im Bad an“ meint ein anderes Gerät und darf das Internetradio nicht starten.

## Technik

**Senderliste**: `daten/radio.json` mit `id`, `name`, `url`, nicht in `config.yaml`. Gründe: Änderungen gelten sofort,
Web und App bearbeiten dieselbe Liste, und ein Update überschreibt sie nicht. Nur das Webinterface schreibt (auch die App
geht darüber), der Assistent liest neu, sobald sich die Datei ändert. Die feste `id` verhindert, dass Handy und Browser
sich gegenseitig den falschen Eintrag ändern.

**Prüfung beim Speichern**: Name 1–40 Zeichen und nicht doppelt, Adresse nur `http://` oder `https://`, höchstens
500 Zeichen und 50 Sender. Andere Adressarten sind gesperrt, weil mpv sonst auch lokale Dateien öffnen würde.

**Was am Abspieler (`assistent/musik.py`) anders werden muss:**

| Heute | Problem beim Radio | Lösung |
|---|---|---|
| Musik gibt es nur mit NAS oder Sammlung (`musik_moeglich`) | Radio ginge ohne NAS nicht | ein eingetragener Sender reicht |
| mpv läuft mit `--cache=no` | Aussetzer bei schwankendem Internet | Puffer nur fürs Radio an, Obergrenze bleibt bei wenigen MB |
| laufender Titel = Platz in der Abspielliste | Senderadressen sind oft selbst Listen (`.m3u`, `.pls`), der Platz passt dann nicht | eigener Zustand „Radio“ mit dem Sender |
| Pause hält die Stelle | nach langer Pause käme altes Programm oder ein Abbruch | nach mehr als 10 s neu verbinden, also wieder live |
| ein Start gilt als gelungen | toter Sender: „läuft“, aber es bleibt still | kurz prüfen, sonst „Den Sender erreiche ich gerade nicht.“ |
| bricht der Strom ab, ist die Liste zu Ende | Radio verstummt | automatisch neu verbinden, nach einigen Versuchen aufgeben |

Radio und Sammlung teilen sich mpv: Eins ersetzt das andere, und Lautstärke, Pausieren beim Sprechen und
„Alexa, Stopp“ gelten für beide. „Mischen“ und „nochmal von vorn“ gibt es beim Radio nicht, der Fortschrittsbalken
entfällt.

**Schnittstellen**

| Aufruf | Zweck |
|---|---|
| `GET /api/radio`, `GET /api/app/radio` | Senderliste |
| `POST /api/radio` | ganze Liste speichern (Webinterface) |
| `POST /api/app/radio` | einen Sender anlegen, ändern oder löschen (App) |
| `POST /api/musik`, `POST /api/app/musik` mit `radio: <id>` | Sender abspielen |
| `GET /api/app/musik` | zusätzlich `art` (`radio` oder `sammlung`) und `sender`; ältere Apps zeigen den Sender als Titel |

## Schritte

Nach jedem Schritt anhalten, Ben probiert aus und entscheidet.

1. **Abspielen und Senderliste** (erledigt) – neue Datei `assistent/radio.py` (nur Standardbibliothek), `musik.py`, `steuerung.py`,
   `web/server.py`. Tests mit dem nachgebauten mpv: starten, wechseln, toter Sender, Abbruch, lange Pause, Radio ohne NAS,
   Wechsel zwischen Radio und Sammlung.
2. **Webinterface** (erledigt) – `seite.html`: Reiter, Radiokarte, die zwei Gruppen verschieben. Dabei mitziehen: „Speichern“ und
   Fehlermeldungen der Musik-Regler, die Fortschrittsanzeige beim Einlesen und alle Hinweise auf „Einstellungen → Musik“
   (App, `steuerung.py`, `musik_einrichten.sh`, Doku). Danach ist Radio im Browser benutzbar.
3. **Sprache** (erledigt) – `werkzeuge.py` und `gehirn.py`: Art `radio`, Regeln im großen und kleinen Systemprompt, Stichwörter
   („Radio“, „Sender“ und die Sendernamen), Notweg für kleine Modelle. Gemessen mit den produktiven Modellen Ornith und
   Nemotron gegen das nachgebaute Haus; geschaltet wird dabei nichts Echtes.
   Nachmessen: `python tests/messen_radio.py`.
4. **App** (erledigt) – `Musik.kt`, `MusikBildschirm.kt`, `Api.kt`, neues Symbol `ic_stift`. Der Hinweis „nicht eingerichtet“ gilt nur
   noch für die Sammlung. Tests in `RadioTest.kt` und `UnterhaltungTest.kt`.
   **Dazu (Bens Wunsch, 24.12.2026):** Langes Tippen auf eine Nachricht im Chat kopiert ihren Text in die
   Zwischenablage, wie Strg+C am PC (`UnterhaltungBildschirm.kt`).
5. **Doku** (erledigt) **und Probe auf dem Pi** (offen) – Anleitung: [MUSIK.md](MUSIK.md#internetradio). Auf dem Pi
   prüfen: echte Sender (auch `.m3u`, ein toter Sender, WLAN kurz weg), RAM bei laufendem Radio, Ton über die Box, Wake Word bei laufendem Radio.

mpv muss auf dem Pi installiert sein. Das erledigt weiterhin `musik_einrichten.sh`, auch wenn jemand nur Radio und kein
NAS nutzt.

## Nicht dabei

- Sendersuche in einem Verzeichnis: Name und Adresse werden von Hand eingetragen, wie gewünscht.
- Radio auf dem Handy hören: Der Ton kommt wie bei der Musik immer aus dem Wohnzimmer (Punkt 26 in
  [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md)).
