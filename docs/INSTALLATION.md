# Installation

Vom leeren Pi bis zum laufenden Assistenten. Kurz: Projekt auf das Gerät kopieren, `bash oneclickinstall.sh` starten,
Fragen beantworten, den Rest im Browser einstellen.

## Welche Dienste gibt es, und wo laufen sie?

Der Assistent besteht aus mehreren Teilen. Fünf gehören fest auf das Gerät mit Mikrofon und Lautsprecher, drei kannst
du dort **oder auf einem anderen Server** laufen lassen, zwei bringst du selbst mit.

**Auf dem Gerät mit Mikrofon und Lautsprecher**

| Teil | Wofür | Skript | Dienst | Port |
|---|---|---|---|---|
| Assistent | hört zu, versteht, schaltet, antwortet; Piper als Stimme | `install.sh` | `local-smarthome` | intern 8866 |
| Webinterface | Einstellungen, Logs, Updates, Zugang für die Handy-App | `web_einrichten.sh` | `local-smarthome-web` | 80 |
| Ton und Bluetooth | Bluetooth-Boxen, Handy als Musikquelle | `pipewire_einrichten.sh` | PipeWire, `bt-agent` | – |
| Musik | spielt Musik vom NAS und Internetradio | `musik_einrichten.sh` | keiner, der Assistent spielt sie ab | – |
| Dauerhaftes Log | das Log übersteht einen Neustart, höchstens 200 MB | `log_einrichten.sh` | keiner, stellt `systemd-journald` ein | – |

**Hier oder auf einem anderen Server**

| Teil | Wofür | Skript | Dienst | Port | RAM etwa | Ohne diesen Dienst |
|---|---|---|---|---|---|---|
| Spracherkennung (Parakeet, wahlweise Vosk) | macht aus dem Gesprochenen Text | `stt_server/einrichten_debian.sh --parakeet` bzw. `--vosk` | `local-smarthome-spracherkennung` | 8190 | 2 GB, Vosk 300 MB | Vosk direkt im Assistenten oder ein Cloud-Dienst wie Groq |
| Sprachausgabe (Phonon) | natürlichere Stimme | `stt_server/einrichten_debian.sh --sprachausgabe` | `local-smarthome-sprachausgabe` | 8191 | 500 MB | Piper spricht direkt auf dem Gerät |
| Websuche (SearXNG) | eigene Suchmaschine | `searxng_einrichten.sh` | Docker-Container `local-smarthome-searxng` | 8988 | 400 MB | DuckDuckGo |

**Wird nicht installiert, nur eingetragen**

| Teil | Wofür | Wo |
|---|---|---|
| KI-Modell | versteht Fragen und wählt Werkzeuge | eigener Rechner, meist mit Grafikkarte (llama.cpp, Unsloth, Ollama, vLLM …), oder Cloud; siehe [GEHIRN_UND_WEBSUCHE.md](GEHIRN_UND_WEBSUCHE.md) |
| Home Assistant | schaltet die Geräte | deine vorhandene Installation; siehe [HOME_ASSISTANT.md](HOME_ASSISTANT.md) |

Dieselbe Übersicht zeigt das Skript selbst, dazu, was auf dem Rechner gerade läuft:

```bash
bash oneclickinstall.sh --uebersicht
```

### Was passt auf welches Gerät?

Der Installer rechnet den Speicher grob zusammen und bietet nur an, was passt.

| Arbeitsspeicher | Läuft auf dem Gerät | Besser auslagern |
|---|---|---|
| 1 GB (z. B. CM4 mit 1 GB) | Assistent mit Piper, Webinterface, Bluetooth, Musik | Spracherkennung, Sprachausgabe, Websuche |
| 2 GB | dazu Phonon und SearXNG | Spracherkennung mit Parakeet |
| ab 4 GB | alles | nur das KI-Modell |

Die Werte sind Schätzungen. Ob ein Pi mit 4 GB für Parakeet und Phonon schnell genug ist, wurde noch nicht gemessen;
dauern die Antworten dort zu lange, lagere die beiden aus.

## 1. Betriebssystem

1. **Raspberry Pi OS Lite (64-bit)** mit dem Raspberry Pi Imager schreiben. In den Imager-Einstellungen
   Hostname (z. B. `claude`), Benutzer, WLAN und **SSH** setzen.
   CM4 mit eMMC: Boot-Schalter des CM4-NANO auf „Flash“, per USB mit `rpiboot` als Laufwerk einbinden.
2. Starten, per SSH anmelden, aktualisieren:
   ```bash
   sudo apt update && sudo apt full-upgrade -y && sudo reboot
   ```

Alle Befehle ab hier als normaler Nutzer (nicht root) im Projektordner.

## 2. Projekt auf das Gerät

```bash
# vom PC aus
scp local-smarthome.zip ben@claude.local:~
# auf dem Pi
unzip -o local-smarthome.zip && cd ~/local-smarthome
```

`unzip -o` über einen bestehenden Ordner ist ungefährlich: Das Paket enthält **keine** `config.yaml`, `.env`,
`systemprompt.txt`, `systemprompt_klein.txt`, `daten/`, `stimmen/` oder `modelle/` – deine Einstellungen bleiben. Später geht ein Update
bequemer über das Webinterface (System → Update einspielen).

## 3. Installieren

```bash
bash oneclickinstall.sh
```

Das Skript fragt bei Spracherkennung, Sprachausgabe und Websuche, ob sie hier laufen, auf einem anderen Server oder
wegbleiben sollen, zeigt den Plan und legt nach deinem Ja los. Am Ende stehen Adresse und Passwort des Webinterfaces.

- **Mehrfach ausführbar.** Passwort, `config.yaml` und `.env` bleiben. Die Adressen der Dienste trägt es nur in eine
  frisch angelegte `config.yaml` ein; sonst zeigt es sie zum Eintragen im Webinterface.
- **Schlägt ein Teil fehl,** geht es mit den übrigen weiter; am Ende steht, was zu wiederholen ist. Nur ohne Assistent
  oder Webinterface bricht es ab.
- **Phonon** braucht einen kostenlosen HuggingFace-Token. Fehlt er, spricht Piper, bis du ihn einträgst
  ([SPRACHSERVER.md](SPRACHSERVER.md)).

| Aufruf | Zweck |
|---|---|
| `bash oneclickinstall.sh --plan` | nur zeigen, was installiert würde |
| `bash oneclickinstall.sh --uebersicht` | alle Dienste erklärt, mit Zustand auf diesem Rechner |
| `bash oneclickinstall.sh --nur spracherkennung` | nur diesen Dienst, z. B. auf einem anderen Server; mehrere mit Komma |
| `bash oneclickinstall.sh --ja` | ohne Rückfragen: alles hier, was in den Speicher passt |
| `… --spracherkennung=hier` / `vosk` / `192.168.1.10` / `aus` | Wahl vorgeben; ebenso `--sprachausgabe=` und `--websuche=` (dort ohne `vosk`) |

Umgebungsvariablen: `WEB_PASSWORT` (mind. 7 Zeichen, sonst zufällig), `HF_TOKEN` und die Variablen von `install.sh`
([unten](#installsh)), z. B. `EINGANG_KARTE=Series AUSGANG_KARTE=J65 bash oneclickinstall.sh`.

## 4. Dienste auf einem anderen Server

Beispiel: Der Pi hat 1 GB, Spracherkennung und Stimme sollen auf einen Server mit Debian 12 (auch Ubuntu oder ein
zweiter Pi mit 64-bit-System; root ist dort erlaubt).

1. **Auf dem Server:** dasselbe Paket hinkopieren und nur die gewünschten Dienste installieren. Fehlt `unzip`:
   `sudo apt install unzip`.
   ```bash
   scp local-smarthome.zip ben@<server>:~
   # auf dem Server
   unzip -o local-smarthome.zip && cd ~/local-smarthome
   bash oneclickinstall.sh --nur spracherkennung,sprachausgabe
   ```
   Am Ende stehen die Adressen, z. B. `http://192.168.1.10:8190/v1`.
2. **Auf dem Gerät:** bei der Installation „läuft auf einem anderen Server“ wählen und die Adresse eingeben. Es genügt
   `192.168.1.10`, Port und `/v1` ergänzt das Skript.
3. **Später umziehen:** Dienst auf dem neuen Server installieren, dann im Webinterface unter Einstellungen →
   Spracherkennung, Stimme bzw. Websuche die neue Adresse eintragen. Den alten abschalten, z. B. mit
   `sudo systemctl disable --now local-smarthome-spracherkennung`.

Proxmox, Schlüssel und Einzelheiten: [SPRACHSERVER.md](SPRACHSERVER.md). Die Dienste sind nur fürs Heimnetz gedacht, gib
ihre Ports nicht ins Internet frei.

## 5. Einstellen und starten

Im Browser `http://<hostname>.local` öffnen, anmelden und eintragen:

- **KI-Modell:** Einstellungen → KI-Agent
- **Home Assistant:** System → `config.yaml` (`homeassistant.url`) und Schlüssel (`HA_TOKEN`)
- **Name und Ort:** System → `config.yaml`, Abschnitt `assistent`

Dann den Assistenten im Webinterface starten oder so:

```bash
sudo systemctl start local-smarthome
journalctl -u local-smarthome -f
```

Prüfen, ob er nach einem Neustart von selbst startet: `systemctl is-enabled local-smarthome` → `enabled`.

### Schlüssel (`.env`)

Im Webinterface unter den Schlüsseln oder mit `nano .env`:

| Schlüssel | Wofür | Woher |
|---|---|---|
| `GROQ_API_KEY` | Spracherkennung (Standard) | console.groq.com/keys |
| `ANTHROPIC_API_KEY` | nur bei `gehirn: claude` | console.anthropic.com |
| `LOKAL_API_KEY` | nur bei `gehirn: lokal`, falls der Server einen verlangt | eigener Server |
| `OPENAI_API_KEY` | nur bei `gehirn: openai` und/oder `stt.anbieter: openai` | platform.openai.com |
| `ELEVENLABS_API_KEY` | nur bei `tts.engine: elevenlabs` | elevenlabs.io → API-Keys |
| `OPENWEATHERMAP_API_KEY` | nur bei `wetter.dienst: openweathermap` | home.openweathermap.org/api_keys (kostenlos) |
| `HA_TOKEN` | Home Assistant | HA → Profil → Sicherheit → Langlebiges Zugriffstoken |

### config.yaml

Mindestens: `assistent.name`, `ort`, `breitengrad`/`laengengrad` (Wetter), `wakeword.modell`, `gehirn`.
Mit Tascam: `audio.eingangskanaele: 2`, `audio.kanal: 0` (links) und `audio.halbduplex: true`.
Mit eigenem KI-Server: Abschnitt `lokal` (siehe [GEHIRN_UND_WEBSUCHE.md](GEHIRN_UND_WEBSUCHE.md)).
Alle Einstellungen: [KONFIGURATION.md](KONFIGURATION.md).

### Testen

```bash
.venv/bin/python -m assistent --test-sprache "Hallo, ich bin dein neuer Assistent."
.venv/bin/python -m assistent --test-mikro      # Pegel + Wake-Word-Score, Wake Word sagen → Score nahe 1
.venv/bin/python -m assistent --text            # Gehirn ohne Mikrofon testen
.venv/bin/python -m assistent --test-ha         # nur mit Home Assistant
```

## 6. Updates

- **Webinterface → System → Update einspielen**: die neue `local-smarthome.zip` hochladen. Geschützt bleiben
  `config.yaml`, `.env`, `systemprompt.txt`, `systemprompt_klein.txt`, `daten/`, `stimmen/`, `modelle/`, `.venv/`, `.git/`. Ändert sich
  `requirements.txt`, wird `pip install` ausgeführt. Danach starten beide Dienste neu.
- Bringt das Update eine neue Dienstdatei mit (z. B. beim Wechsel von Port 8180 auf 80), einmal `./web_einrichten.sh`
  ausführen. Bis dahin läuft das Webinterface auf Port 8080.
- Oder per `scp` + `unzip -o` wie oben, dann `sudo systemctl restart local-smarthome local-smarthome-web`.
- Beides aktualisiert nur Assistent und Webinterface. Spracherkennung, Sprachausgabe und Websuche bringst du auf den neuen
  Stand, indem du `bash oneclickinstall.sh --nur …` auf dem jeweiligen Rechner mit dem neuen Paket noch einmal ausführst.

## Die Skripte einzeln

`oneclickinstall.sh` ruft nur diese Skripte auf. Du kannst jedes auch selbst starten, alle sind mehrfach ausführbar.

### install.sh

```bash
cat /proc/asound/cards                    # Kartennamen in [eckigen Klammern] notieren
EINGANG_KARTE=Series AUSGANG_KARTE=J65 ./install.sh
```

| Variable | Standard | Bedeutung |
|---|---|---|
| `EINGANG_KARTE` / `AUSGANG_KARTE` | reSpeaker XVF3800, falls gefunden | ALSA-Kartenname für Mikro und Lautsprecher |
| `WAKEWORD` | `hey_jarvis` | wird gleich heruntergeladen (`alexa`, `hey_mycroft`, `hey_rhasspy` …) |
| `STIMME` | `de_DE-thorsten-medium` | Piper-Stimme, wird nach `stimmen/` geladen |

Das Skript

1. installiert Systempakete (PortAudio, ALSA-Plugins für sauberes Resampling …),
2. legt die Python-Umgebung `.venv` an, installiert `requirements.txt` und openWakeWord 0.6.0 (`--no-deps`, ONNX),
3. lädt Wake-Word-Modell und Stimme,
4. kopiert `config.example.yaml` → `config.yaml` und `.env.example` → `.env` (nur wenn noch nicht vorhanden, `chmod 600`),
5. schreibt `~/.asoundrc` (Standard-Ein-/Ausgabe, Resampler `speexrate_medium`) und schaltet **Halbduplex** ein,
   wenn das Mikro keine XVF3800 ist – **außer** `audio.system` steht schon auf `pipewire`, dann bleibt `~/.asoundrc` unberührt,
6. setzt USB-Rechte für den LED-Ring der XVF3800,
7. richtet den systemd-Dienst `local-smarthome` ein und aktiviert ihn (startet nach jedem Neustart).

Das Skript kann jederzeit erneut laufen.

### web_einrichten.sh

```bash
./web_einrichten.sh
```

Installiert NetworkManager-Werkzeuge, legt eine eng begrenzte sudo-Regel an (nur Dienst starten/stoppen,
Neustart, nmcli, Logs), fragt das Passwort ab (mind. 7 Zeichen) und startet den Dienst `local-smarthome-web`.
Danach: `http://<hostname>.local`. Details: [WEBINTERFACE.md](WEBINTERFACE.md).

### pipewire_einrichten.sh

Für Bluetooth-Boxen als Ausgabe und das Handy als Musikquelle:

```bash
./pipewire_einrichten.sh
```

Sieben Schritte: Pakete → bluez-alsa abschalten → BlueZ als Lautsprecher + Agent ohne PIN → PipeWire mit
`linger` ohne Anmeldung → `~/.asoundrc` wird zu `~/.asoundrc.vor-pipewire`, Mikro als Standardquelle →
Dienste bekommen `XDG_RUNTIME_DIR` → `config.yaml` wird gesichert (`config.yaml.vor-pipewire`) und auf
`audio.system: pipewire`, `bluetooth.empfaenger: true` gestellt, USB-Lautsprecher als Ausgabe gewählt.
Schritt 6 kann eine Weile dauern. Details: [AUDIO_UND_BLUETOOTH.md](AUDIO_UND_BLUETOOTH.md).

### musik_einrichten.sh

```bash
bash musik_einrichten.sh
```

Installiert `mpv` und `cifs-utils`, den Einhäng-Helfer und dessen sudo-Regel. Danach im Webinterface unter
Musik → Musik vom NAS die Freigabe eintragen. Auch wer nur Radio hören will, braucht das Skript (wegen `mpv`) und trägt
dann unter Musik → Radiostationen die Sender ein. Details: [MUSIK.md](MUSIK.md).

### log_einrichten.sh

```bash
bash log_einrichten.sh                    # andere Grenze: --groesse 500 · anzeigen: --status · abschalten: --aus
```

Auf dem Raspberry Pi kann das Log nur im Arbeitsspeicher liegen, dann ist es nach jedem Neustart weg. Das Skript lässt es
dauerhaft in `/var/log/journal` speichern, höchstens 200 MB; danach fallen die ältesten Einträge weg. Was seit dem letzten
Start im Log steht, wird übernommen, der Assistent läuft weiter. Die Einstellung steht in
`/etc/systemd/journald.conf.d/90-local-smarthome.conf` und gilt für das Log des ganzen Geräts. Ein neuer Lauf ohne `--groesse` behält die
eingestellte Grenze. Geschrieben wird gesammelt alle paar Minuten, das schont die Speicherkarte; zieht jemand den Stecker, können
deshalb die letzten Minuten fehlen.

### stt_server/einrichten_debian.sh

```bash
sudo bash stt_server/einrichten_debian.sh --parakeet        # oder --vosk, --sprachausgabe; ohne Option: Parakeet und Phonon
```

Richtet Spracherkennung und Sprachausgabe ein. Details: [SPRACHSERVER.md](SPRACHSERVER.md).

### searxng_einrichten.sh

```bash
sudo bash searxng_einrichten.sh                             # anderer Port: sudo PORT=9000 bash …
```

Installiert Docker, falls es fehlt, legt die Einstellungen in `/etc/local-smarthome-searxng/` an und startet SearXNG als
Container. Zum Schluss prüft eine Probesuche, ob es antwortet.

## Worauf achten

- **Doppelte Abschnitte in config.yaml** (z. B. zweimal `assistent:`) werden erkannt und abgelehnt – YAML würde
  sonst stillschweigend den ersten Block löschen.
- **Stimme nicht in `high`** auf dem CM4 (zu langsam). `medium` oder `low`.
- **Kühlkörper** aufs CM4.
- **Hotspot-Passwort** in `web.hotspot_passwort` ändern.
- **Mikro ohne AEC** (Tascam): Halbduplex an lassen, sonst hört er sich selbst.
- Nach `pipewire_einrichten.sh` **keine** eigene `~/.asoundrc` mehr anlegen.
