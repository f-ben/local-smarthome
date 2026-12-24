# Spracherkennung und Sprachausgabe als Dienst (Parakeet, Vosk, Phonon)

Beide Dienste können auf dem Assistenten selbst laufen (ab etwa 4 GB RAM) oder auf einem anderen Rechner im Heimnetz, z. B.
einer Debian-12-VM in Proxmox. Ausgelagert spart das Gerät Speicher, und der Server rechnet schneller. Text und Aufnahmen
bleiben im Heimnetz und werden auf dem Server weder gespeichert noch protokolliert. Alle Dienste im Überblick:
[INSTALLATION.md](INSTALLATION.md#welche-dienste-gibt-es-und-wo-laufen-sie).

| Dienst | Programm | Port | RAM |
|---|---|---|---|
| `local-smarthome-sprachausgabe` | `stt_server/tts_server.py` (Phonon) | 8191 | einige 100 MB |
| `local-smarthome-spracherkennung` | `stt_server/server.py`, Parakeet **oder** Vosk | 8190 | Parakeet etwa 2 GB, Vosk etwa 300 MB |

Gemessen (4 Kerne, Container): beide brauchen etwa 0,16 s je Sekunde Ton. Parakeet erkennt aber deutlich besser
(Satzzeichen, Groß/klein, Wake Word richtig statt „herr jahres“) – wenn der RAM reicht, Parakeet nehmen.
Vosk nutzt dasselbe kleine deutsche Modell wie auf dem Pi (`vosk-model-small-de-0.15`, 45 MB) und lädt es beim
ersten Start nach `/var/lib/local-smarthome-sprachserver/vosk-de`. Parakeet erkennt freie Fragen und Namen deutlich besser.

Für beide zusammen (plus SearXNG) reichen 4 GB RAM und 4 Kerne.

## Proxmox

**Container (CT/LXC):** nichts am Prozessor einzustellen, der Container nutzt den Prozessor des Hosts direkt.
Arbeitsspeicher unter Ressourcen → Arbeitsspeicher. Die Dienste laufen mit eingeschränkten Rechten, dafür braucht der
Container Optionen → Features → „Verschachtelung“ (bei neuen Containern meist schon an). Fehlt sie, zeigt
`systemctl status local-smarthome-sprachausgabe` einen Fehler mit `NAMESPACE`.

**Virtuelle Maschine (VM):** In der VM unter **Hardware → Prozessoren → Bearbeiten** den **Typ** auf `host` stellen. Sonst sieht die VM die
schnellen Rechenbefehle des Prozessors (AVX2) nicht, und Phonon und Parakeet rechnen deutlich langsamer. Danach die
VM ganz herunterfahren und neu starten (ein Neustart von innen reicht nicht). Alternativ auf dem Proxmox-Host:
`qm set <VM-Nummer> --cpu host`.

## Einrichten

Projekt auf den Rechner kopieren und dort im Projektordner:

```bash
bash oneclickinstall.sh --nur spracherkennung,sprachausgabe     # oder nur eines davon
```

Oder das Skript direkt; dafür genügt der Ordner `stt_server/`:

| Aufruf | richtet ein |
|---|---|
| `sudo bash stt_server/einrichten_debian.sh` | Parakeet und Phonon |
| `… --parakeet` | nur Spracherkennung mit Parakeet |
| `… --vosk` | nur Spracherkennung mit Vosk |
| `… --sprachausgabe` | nur Phonon (kombinierbar, z. B. `--sprachausgabe --vosk`) |

**Phonon braucht einen Token.** Der Installer fragt danach, sonst nachtragen: `HF_TOKEN` in
`/etc/local-smarthome-sprachserver.env`, danach `sudo systemctl restart local-smarthome-sprachausgabe`. Den Token gibt es
unter huggingface.co/settings/tokens (Typ „Read“). Vorher auf huggingface.co/gradium/phonon-40m-de den Bedingungen
zustimmen. Ohne Token: die Modelldateien in einen Ordner legen und dessen Pfad als `PHONON_MODELL` eintragen.

Beim ersten Start lädt jeder Dienst sein Modell: `journalctl -u local-smarthome-sprachausgabe -f`, fertig bei „Bereit“.

Das Skript lässt sich mehrfach ausführen, z. B. nach einem Update. `/etc/local-smarthome-sprachserver.env` bleibt dabei,
wie sie ist (Ports, Kerne, Token, Schlüssel). Nur die Wahl zwischen Parakeet und Vosk folgt dem Aufruf.

Dienste, Pfade und Ports sind andere als beim Sprachserver des heutigen Wohnzimmer-Assistenten (`sprachausgabe`,
`spracherkennung`, Ports 8090/8091). Beide können auf demselben Server laufen, brauchen dann aber doppelt Speicher. Der
Assistent kann stattdessen auch den vorhandenen Server mitbenutzen: einfach dessen Adresse eintragen.

## Im Assistenten eintragen

- **Stimme:** Webinterface → Einstellungen → Stimme → „Phonon (eigener Server)“ → `http://<server>:8191/v1` →
  Stimme wählen → Testen und übernehmen. Ist der Server aus, spricht der Pi mit Piper und versucht es nach einer
  Minute wieder.
- **Spracherkennung:** in `/etc/local-smarthome-sprachserver.env` `STT_MOTOR=parakeet` oder `STT_MOTOR=vosk` wählen, einschalten mit
  `sudo systemctl enable --now local-smarthome-spracherkennung` (nach einem Wechsel: `sudo systemctl restart local-smarthome-spracherkennung`), dann
  Webinterface → Spracherkennung → „Eigener Server“ → `http://<server>:8190/v1`. Ist der Server aus, versteht der
  Assistent nichts – er weicht bewusst nicht heimlich auf die Cloud aus. Zurück auf Groq oder Vosk jederzeit über
  dasselbe Auswahlfeld. Ausschalten auf dem Server: `sudo systemctl disable --now local-smarthome-spracherkennung`.

## Nutzer und Dateien

Das Skript braucht root. Die Dienste selbst laufen nicht als root, sondern als Nutzer `local-smarthome-sprachserver`, den systemd nur
für die Laufzeit anlegt (kein Login, kein Passwort, keine Rechte außerhalb seines Ordners).

| Pfad | Inhalt | gehört |
|---|---|---|
| `/opt/local-smarthome-sprachserver/` | Programm und Python-Umgebung | root, für die Dienste nur lesbar |
| `/var/lib/local-smarthome-sprachserver/` | heruntergeladene Modelle | `local-smarthome-sprachserver` |
| `/etc/local-smarthome-sprachserver.env` | Einstellungen, Token | root, nur für root lesbar (systemd liest sie vor dem Start) |

## Stimme als Strom

Der Pi holt den Ton stückweise (`"stream": true`) und spielt den Satzanfang, während der Server den Rest noch
rechnet. Der erste Ton kommt so nach wenigen Zehntelsekunden statt nach dem ganzen Satz. Dafür braucht der Server
die neue `tts_server.py` – nach einem Update den Ordner `stt_server/` neu kopieren und das Einrichtungsskript
noch einmal laufen lassen. Ein älterer Server liefert weiter ganze Sätze; der Pi kommt mit beidem zurecht.

## Log

`journalctl -u local-smarthome-sprachausgabe -f` bzw. `journalctl -u local-smarthome-spracherkennung -f` zeigt jede Anfrage mit der IP des Pi,
Stimme bzw. erkanntem Text und Rechenzeit, z. B. `192.168.1.20: Stimme Nele, 42 Zeichen → 2.9 s Ton in 0.41 s gerechnet`.

## Schlüssel (optional)

Soll nur der Pi die Server benutzen dürfen: in `/etc/local-smarthome-sprachserver.env` `TTS_API_KEY` bzw. `STT_API_KEY` setzen,
Dienste neu starten und denselben Wert im Webinterface bei den Schlüsseln eintragen.
