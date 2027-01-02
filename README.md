# local-smarthome

Ein selbstgebauter Sprachassistent für zu Hause – Ersatz für Echo Dot oder Google Home, aber **ohne feste
Befehle**: Man redet normal, ein kleines Sprachmodell versteht und antwortet. Er steuert Home Assistant, stellt
Timer, sucht im Netz, führt eine Einkaufsliste, sagt, ob gerade genug Sonnenstrom für die Waschmaschine da ist,
und ist nebenbei Bluetooth-Lautsprecher fürs Handy.

Läuft auf einem Raspberry Pi (getestet: **Compute Module 4 mit 1 GB auf Waveshare CM4-NANO**). Der Schwerpunkt
liegt auf dem **eigenen Netzwerk**: Das „Gehirn“, die Spracherkennung, die Sprachausgabe und die Websuche laufen
auf einem **eigenen Server im Heimnetz** (OpenAI-kompatible Schnittstelle, z. B. Basalt, llama.cpp, Ollama, vLLM;
SearXNG als Suchmaschine). Cloud-Dienste wie Groq oder Claude sind nur die *Alternative*, falls man sie möchte.

## Warum es dieses Projekt gibt: Smarthome ohne Cloud

Dieses Projekt ist entstanden, weil Sprachassistenten fürs Smarthome fast immer bedeuten: Jedes Wort wandert
zu Amazon, Google oder Apple, ohne Internet und Konto geht nichts, und was morgen noch funktioniert, entscheidet
ein Konzern. local-smarthome dreht das um: **Das Zuhause wird zu Hause gesteuert – unabhängig von
Cloud-Diensten.**

- **Alles im eigenen Netzwerk:** Wake Word, Spracherkennung, das KI-Gehirn, die Sprachausgabe und die Websuche
  laufen lokal – auf dem Pi selbst oder auf einem Server im Heimnetz (siehe [Sprachserver](docs/SPRACHSERVER.md)
  und [Gehirn und Websuche](docs/GEHIRN_UND_WEBSUCHE.md)).
- **Keine Drittanbieter nötig:** kein Konto, kein Abo, keine Aufnahmen und Gespräche auf fremden Servern.
  Cloud-Dienste gibt es nur als *optionale* Alternative.
- **Das ist der Kern, nicht ein Extra:** Kein anderer gängiger Sprachassistent bietet das. Genau dafür wurde das
  Projekt gebaut.
- **Offen und anpassbar:** freie Sprache statt fester Befehle, Home Assistant als Zentrale, alles per
  Webinterface oder Handy-App einstellbar.

### Lokal zuerst: die Bausteine

Bei jedem Baustein steht die lokale Möglichkeit an erster Stelle, die Cloud-Dienste sind die Alternative:

| Baustein | Lokal im eigenen Netz (empfohlen) | Alternative (Cloud) |
|---|---|---|
| **Gehirn** | **lokal (eigener Server)** – jedes OpenAI-kompatible Modell im Heimnetz (`gehirn: lokal`) | Claude (`claude`), OpenAI (`openai`), Anbieter wie tensorx oder OpenRouter über die OpenAI-Schnittstelle |
| **Spracherkennung** | **eigener Server** im Heimnetz (`stt.anbieter: server`): **Parakeet** (erkennt am besten, etwa 2 GB RAM) oder **Vosk** (klein, etwa 300 MB); auch Vosk oder Whisper direkt auf dem Pi | Groq, OpenAI Whisper |
| **Sprachausgabe** | **Piper auf dem Pi** oder Phonon (auf dem Pi oder als Server im Heimnetz, `tts.engine: server`) | ElevenLabs, Gradium |
| **Websuche** | **SearXNG** im Heimnetz (`websuche.anbieter: searxng`) | DuckDuckGo, Websuche von Claude |
| **Wake Word, Aufnahme** | openWakeWord und Silero (Sprache oder Geräusch?), immer lokal | – |
| **Smarthome** | Home Assistant im Heimnetz | – |

**Parakeet und Vosk** laufen zusammen mit Phonon (Sprachausgabe) und SearXNG auf einem Debian-Server oder in einer
Proxmox-VM; dafür reichen 4 GB RAM und 4 Kerne (siehe [Sprachserver](docs/SPRACHSERVER.md)). Parakeet erkennt freie
Fragen, Namen, Satzzeichen und das Wake Word deutlich besser, Vosk braucht weniger Speicher. Text und Aufnahmen
bleiben im Heimnetz.

Die Auswahl ist im Webinterface unter Einstellungen einstellbar; die Schlüssel für Cloud-Dienste braucht man nur,
wenn man sie wirklich verwendet.

### Für lokale KI-Modelle gedacht

Das Gehirn des Assistenten ist für **lokale KI** gebaut: ein Sprachmodell, das im eigenen Heimnetz läuft, z. B. auf
einem PC oder kleinen Server. Vorzugsweise sind das **kleine lokale Modelle** wie **NVIDIA Nemotron** oder
**Ornith** – sie brauchen wenig Hardware und antworten schnell. Damit auch kleine Modelle die Werkzeuge (Licht,
Timer, Einkaufsliste, Musik …) bedienen, gibt es einen Kompaktmodus, einen Ersatzweg „Werkzeuge als Text“ und eine
allgemeine Werkzeugwahl, die erfundene Aufrufe abfängt. Der Assistent erkennt beim Start selbst,
wie das Modell Werkzeuge bekommen muss (z. B. über die eigene Modellvorlage), und schaltet bei kleinen Modellen
die Denkphase aus (siehe [Gehirn](docs/GEHIRN_UND_WEBSUCHE.md#andere-und-kleine-modelle)).

**Empfehlung:** **Nemotron** für den Lautsprecher im Alltag – es schaltet am zuverlässigsten und antwortet schnell.
**Ornith** liegt knapp dahinter und ist die bessere Wahl, wenn Websuche, Musik und ausführliche Antworten wichtiger sind
als das Schalten.

Vergleich kleiner Modelle auf einem eigenen Server (alles neu gemessen am 30.12.2026, für alle dieselben Fragen, ohne Denkphase: 123
Schaltsätze in nachgebauten Häusern, 50 Fragen zur Werkzeugwahl, 16 Rezepte für die Einkaufsliste, 42 Sätze zu Radio und Musik, 29 Fragen zur
Websuche, 14 Fragen wie in der App; je zwei bis drei Läufe, Einzelheiten in
[Gehirn](docs/GEHIRN_UND_WEBSUCHE.md#modellvergleich-kleiner-modelle-24122026) und [Messung der Websuche](docs/MESSUNG_WEBSUCHE.md)).
„Websuche“ zählt richtige Antworten, egal ob dafür eine Suche nötig war oder nicht.

| Platz | Modell | Quantisierung | Größe | Vision | Schalten | Werkzeugwahl | Rezepte | Radio, Musik | Websuche | Kurzurteil | Nachteil |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF` | Q3_K_XL | 5,6 GB | ✅ | 99 % | 90 % | 100 % | 94 % | 82 % | Schaltet am zuverlässigsten und schnell, Rezepte fehlerfrei – erste Wahl für den Alltag | Nachrichten ungenau, zeigt bei Rezeptsuchen nur Bilder, antwortet auf einfache Fragen öfter falsch oder gar nicht |
| 2 | `Ornith-1.5-9B-GGUF` | Q4_K_M | 6,4 GB | ✅ | 94 % | 96 % | 91 % | 98 % | 92 % | Am besten bei Werkzeugwahl, Musik und Websuche, zeigt Rezepte vollständig, schaltet im Zweifel meist lieber nichts | Lässt beim Schalten öfter etwas aus, etwas langsamer, erzählt seine Schritte mit, rechnet im Kopf falsch |
| 3 | `gemma-4-E4B-it-GGUF` | Q4_K_XL | 6,2 GB | ✅ | 97 % | 87 % | 100 % | 86 % | 91 % | Am schnellsten, Rezepte fehlerfrei, gut bei der Websuche | Verspricht Korrekturen, ohne sie zu machen; fragt bei Radio nach, statt es einzuschalten; Nachrichten ungenau |
| 4 | `Qwen3.5-4B-GGUF` | Q4_K_XL | 3,6 GB | ✅ | 94 % | 91 % | 97 % | 95 % | 79 % | Bestes Verhältnis von Speicher zu Leistung, beste Nachrichten | Schaltet gelegentlich das Falsche, sagt, dass es die Uhrzeit nicht kennt |
| 5 | `Qwen3.5-2B-GGUF` | Q4_K_XL | 2,0 GB | ✅ | 60 % | 76 % | 66 % | 80 % | 52 % | Kleinstes Modell, höchstens für ganz einfache Befehle | Zu ungenau für den Alltag, erfindet Fakten, sucht fast nie im Netz |

Außer Konkurrenz: Das größere `gemma-4-26b-a4b` bei einem Cloud-Anbieter (OVH) beantwortete bei der Websuche alle Fragen richtig (100 %).
Die anderen Spalten sind dafür nicht gemessen.

Eingestellt wird nur die Serveradresse, das Modell und ggf. ein Schlüssel, im Webinterface unter
Einstellungen → KI-Agent. Wer lieber einen Cloud-Dienst nutzt, wählt dort stattdessen Claude, OpenAI oder einen
anderen OpenAI-kompatiblen Anbieter.

```
Mikrofon ─► Wake Word (openWakeWord, lokal) ─► Aufnahme bis zur Pause (Silero, lokal)
        ─► Spracherkennung (eigener Server im Heimnetz: Parakeet oder Vosk; alternativ Groq / OpenAI)
        ─► Gehirn: lokaler Server im Heimnetz (Streaming, Werkzeuge, Websuche über SearXNG; alternativ Claude)
        ─► Sätze sofort vorlesen (Piper oder Phonon, lokal) ─► USB-Lautsprecher oder Bluetooth-Box
```

## Was er kann

- **Frei reden** – Fragen, Erklärungen, Rückfragen, kurzes Gesprächsgedächtnis (5 Minuten)
- **Home Assistant** – Licht, Rollos, Heizung, Szenen … mit Ausnahmen und mehreren Wünschen in einem Satz; schaltet nur, was du im Webinterface freigibst; ausgeliefert im Trockenmodus (sagt nur, was es schalten würde)
- **Timer, Erinnerungen, zeitversetzte Aktionen** („in 10 Minuten Licht aus“)
- **Währungen umrechnen** (Europäische Zentralbank), **Wetter** (Open-Meteo ohne Schlüssel, wahlweise DWD, yr.no oder OpenWeatherMap), **Websuche** (eigenes SearXNG im Heimnetz) und **Webseiten lesen**
- **Einkaufsliste** als To-do-Liste in Home Assistant (damit auch in der Companion-App am Handy)
- **„Kann ich jetzt Wäsche waschen?“** – Stromüberschuss aus Home Assistant; auch „Wie viel Strom verbrauchen wir gerade?“
- **Notizen** über den Haushalt, die er sich dauerhaft merkt
- **Musik vom NAS** – „Spiel Queen“, „nächstes Lied“, „das letzte Lied nochmal“, „lauter“; auch im Reiter „Musik“ der Handy-App
- **Internetradio** – „Spiel SWR3“, „Mach das Radio an“, „nächster Sender“; Sender im Webinterface oder in der App eintragen
- **Bluetooth**: Handy koppeln und Musik zuspielen; Ton wahlweise über USB-Lautsprecher oder eine Bluetooth-Box
- **Webinterface** – Status, Unterhaltung wie in der App, Logs live, Einstellungen (ein „Speichern“ für alles), Wake Word und Stimme wählen, Netzwerk (LAN, WLAN, Bluetooth), Updates

## So sieht es aus

Die Android-App (Unterhaltung, Musik, Befehle, Einkaufsliste) spricht direkt mit dem Assistenten im Heimnetz:

<p align="center">
  <img src="screenshots/app1.png" alt="Unterhaltung: Rezept suchen, Zutaten auf die Einkaufsliste, Bildersuche" width="23%">
  <img src="screenshots/app2.png" alt="Musik vom NAS: Suche, Wiedergabe, Lautstärke" width="23%">
  <img src="screenshots/app3.png" alt="Befehle: Schnellzugriffe, Status, Ausgabe, Lautstärke, Stromverbrauch" width="23%">
  <img src="screenshots/app4.png" alt="Einkaufsliste aus Home Assistant" width="23%">
</p>

Die Windows-App sitzt als Symbol im Infobereich der Taskleiste und öffnet sich mit Strg + Leertaste. Sie spielt Musik und Radio direkt am
PC, hat dieselben Schnellzugriffe wie die Handy-App und einen Chat mit Mikrofon und Anhängen; Timer aus dem Chat klingeln am PC
([docs/WINDOWS_APP.md](docs/WINDOWS_APP.md)):

<p align="center">
  <img src="screenshots/windows1.png" alt="Windows-App dunkel: Musik, Schnellzugriffe und Chat" width="35%">
  <img src="screenshots/windows2.png" alt="Windows-App hell: Musik, Schnellzugriffe und Chat" width="35%">
</p>

## Das Gehäuse zum Selbstdrucken

Runde 3D-Druck-Gehäuse für Mikrofon-Array (XVF3800) und Lautsprecher, wahlweise **flach mit Compute Module 4**
(links) oder **höher mit Raspberry Pi 5** (rechts). Dateien, Maße und Anleitung: [hardware/README.md](hardware/README.md).

**Stand in der Praxis:**

- **Mikrofon (XVF3800): noch nicht perfekt.** Die Aufnahme klappt nicht immer zuverlässig, und für große Räume ist sie noch nicht gut
  genug. Läuft nebenher ein Fernseher, überhört das Gerät öfter das Wake Word.
- **Mitschnitt zum Verbessern:** Damit es in den eigenen Räumen besser klappt, kann das Gerät das Mikrofon über mehrere Tage
  aufnehmen, auf ein NAS oder ein Laufwerk am Pi. Die Aufnahmen wertet man später am PC aus und findet so die passenden Einstellungen.
  Der Mitschnitt ist ab Werk aus und wird im Webinterface eingeschaltet ([docs/MIKROFON_MESSUNG.md](docs/MIKROFON_MESSUNG.md)).
- **Mögliche Alternative, noch nicht getestet:** mehrere kleine Mikrofone in den Ecken des Raumes, zum Beispiel reSpeaker Lite. Ob das
  besser funktioniert, muss sich erst in der Praxis zeigen ([Plan für einen Test](docs/PLAN_SATELLITEN.md)).
- **Android-App: alltagstauglich.** Sie funktioniert sehr gut und ist die zuverlässige Alternative, wenn das Gerät im Raum einen nicht
  versteht ([docs/ANDROID_APP.md](docs/ANDROID_APP.md)).

<p align="center">
  <img src="hardware/gehaeuse_cm4/bilder/3_explosion.png" alt="Explosionszeichnung Gehäuse mit CM4: Fuß mit Schallkegel, Körper, Lautsprecher, Trennplatte, CM4 mit CM4-NANO, XVF3800, Deckel mit Lochgitter" width="45%">
  <img src="hardware/gehaeuse_pi5/bilder/3_explosion.png" alt="Explosionszeichnung Gehäuse mit Raspberry Pi 5: Fuß mit Schallkegel, gelochter Körper, Lautsprecher, Trennplatte, Raspberry Pi 5, XVF3800, Deckel mit Lochgitter" width="45%">
</p>

## Schnellstart

Projekt auf den Pi kopieren (Raspberry Pi OS 64-bit), dann ein Befehl für alles:

```bash
cd ~/local-smarthome
bash oneclickinstall.sh
```

Das Skript fragt, was hier laufen soll und was auf einem anderen Server, und zeigt am Ende die Adresse des
Webinterfaces. Dort trägst du KI-Modell und Home Assistant ein und startest den Assistenten.

| Teil | Wofür | Wo | Skript |
|---|---|---|---|
| Assistent, Webinterface, Bluetooth, Musik, dauerhaftes Log | hören, antworten, schalten, einstellen | Gerät mit Mikrofon und Lautsprecher | `install.sh`, `web_einrichten.sh`, `pipewire_einrichten.sh`, `musik_einrichten.sh`, `log_einrichten.sh` |
| Spracherkennung (Parakeet, Vosk) | aus Sprache wird Text | hier oder anderer Server | `stt_server/einrichten_debian.sh --parakeet` |
| Sprachausgabe (Phonon) | natürlichere Stimme als Piper | hier oder anderer Server | `stt_server/einrichten_debian.sh --sprachausgabe` |
| Websuche (SearXNG) | eigene Suchmaschine | hier oder anderer Server | `searxng_einrichten.sh` |
| KI-Modell, Home Assistant | verstehen, Geräte schalten | bringst du mit | nur Adresse eintragen |

**Auslagern:** Auf dem anderen Server dasselbe Paket entpacken und `bash oneclickinstall.sh --nur spracherkennung`
ausführen. Ein Pi mit 1 GB RAM schafft nur die erste Zeile selbst, ab etwa 4 GB passt alles außer dem KI-Modell.

Ausführlich: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## Dokumentation

| Datei | Inhalt |
|---|---|
| [docs/HARDWARE.md](docs/HARDWARE.md) | Teile, getestete Kombination, Mikrofon-Varianten, Kühlung, Gehäuse |
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Alle Dienste im Überblick, Installer, Auslagern auf andere Server, Updates |
| [docs/KONFIGURATION.md](docs/KONFIGURATION.md) | Alle Abschnitte der `config.yaml` und `.env` erklärt |
| [docs/FUNKTIONEN.md](docs/FUNKTIONEN.md) | Was man sagen kann, alle Werkzeuge des Gehirns |
| [docs/GEHIRN_UND_WEBSUCHE.md](docs/GEHIRN_UND_WEBSUCHE.md) | Lokaler Server (empfohlen) vs. Claude, Websuche mit SearXNG, Systemprompt, Aussprache |
| [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md) | Anbindung, Trockenmodus, Schalten, Rückfragen, erlaubte Domains, Einkaufsliste, Wäsche/Stromüberschuss |
| [docs/MUSIK.md](docs/MUSIK.md) | Musik vom NAS: einrichten, Sprachbefehle, App, Fehlersuche |
| [docs/MIKROFON_MESSUNG.md](docs/MIKROFON_MESSUNG.md) | Mikrofon tagelang mitschneiden und am PC die besten Einstellungen finden |
| [docs/AUDIO_UND_BLUETOOTH.md](docs/AUDIO_UND_BLUETOOTH.md) | ALSA vs. PipeWire, Halbduplex, Bluetooth-Boxen, Handy als Quelle |
| [docs/SPRACHSERVER.md](docs/SPRACHSERVER.md) | Spracherkennung und Sprachausgabe als Dienst (Parakeet, Vosk, Phonon), hier oder auf einem Server |
| [docs/WEBINTERFACE.md](docs/WEBINTERFACE.md) | Funktionen, Updates per ZIP, Notfall-Hotspot |
| [docs/API.md](docs/API.md) | HTTP-Schnittstellen: Handy-App und eigene Skripte, Verwaltung, intern |
| [docs/ANDROID_APP.md](docs/ANDROID_APP.md) | Android-App: Plan, Stand, Koppeln, bauen und installieren |
| [docs/WINDOWS_APP.md](docs/WINDOWS_APP.md) | Windows-App im Infobereich: Musik am PC, Schnellzugriffe, Chat |
| [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md) | Aufbau des Codes, Abläufe, Threads, Schnittstellen |
| [docs/ENTWICKLUNG.md](docs/ENTWICKLUNG.md) | Tests, Konventionen, eigenes Werkzeug, Paket bauen |
| [docs/FEHLERSUCHE.md](docs/FEHLERSUCHE.md) | Bekannte Probleme und ihre Lösung |
| [docs/SICHERHEIT.md](docs/SICHERHEIT.md) | Schlüssel, Passwörter, Netz, Rechte |
| [docs/OFFENE_PUNKTE.md](docs/OFFENE_PUNKTE.md) | Ideen und angefangene Themen |
| [docs/PLAN_SCHALTEN.md](docs/PLAN_SCHALTEN.md) | Plan für Version 2: Schalten über Home Assistant, Modellvergleich |
| [docs/PLAN_SATELLITEN.md](docs/PLAN_SATELLITEN.md) | Plan: mehrere Mikrofone im Raum kombinieren, Testaufbau mit Raspberry Pis |
| [docs/GESCHWINDIGKEIT.md](docs/GESCHWINDIGKEIT.md) | Messwerte, was schon schneller gemacht wurde, weitere Ideen |
| [hardware/README.md](hardware/README.md) | 3D-Druck-Gehäuse (CM4 flach und Pi-5-Version) |
| [CLAUDE.md](CLAUDE.md) | Hinweise für die Weiterentwicklung mit Claude Code |

## Befehle

| Befehl | Zweck |
|---|---|
| `.venv/bin/python -m assistent` | Normalbetrieb (läuft als Dienst `local-smarthome`) |
| `… --text` / `… --text --laut` | Chat im Terminal, ohne Mikrofon (optional mit Sprachausgabe) |
| `… --test-mikro` | Pegel und Wake-Word-Score live |
| `… --test-sprache "Text"` | Sprachausgabe testen |
| `… --geraete` | Audiogeräte auflisten |
| `… --test-ha` | Home-Assistant-Verbindung, Räume und Assist prüfen |
| `… --systemprompt` / `… --systemprompt-anlegen` | fertigen Systemprompt zeigen / als `systemprompt.txt` zum Bearbeiten anlegen |
| `… --werkzeuge` | alle Werkzeuge der KI als JSON (aktive und abgeschaltete; Webinterface → Werkzeuge) |
| `… --debug` | ausführliches Log |
| `.venv/bin/python -m assistent.web --passwort` | Passwort fürs Webinterface setzen |

Tests (ohne Hardware): `.venv/bin/pip install pytest && .venv/bin/python -m pytest -q`
