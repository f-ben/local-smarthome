# CLAUDE.md – Hinweise für Claude Code

Selbstgebauter Sprachassistent (Echo-Dot-Ersatz) auf einem Raspberry Pi CM4 mit 1 GB RAM. Python, läuft als
systemd-Dienst. Überblick: `README.md`, Details: `docs/`. **Sprache im Projekt: Deutsch** (Code-Bezeichner,
Kommentare, Logs, Oberfläche, Doku, Antworten an Ben).

## Version 2 – Nachfolger des alten Assistenten

Dies ist **local-smarthome** (Version 2). Das Python-Paket heißt innen weiter `assistent`. Den alten Assistenten
(`wohnzimmer-assistent`) gibt es nicht mehr: abgeschaltet und gelöscht (Ben, 25.12.2026). Auf Dienste und Ports von ihm
muss nichts mehr Rücksicht nehmen.

- Liegt am PC noch ein Ordner `../wohnzimmer-assistent`, ist das ein Rest: nichts darin ändern oder löschen, außer Ben sagt es.
- **Dienste und Ports:** `local-smarthome`, `local-smarthome-web` (Port 80, ersatzweise 8080), Steuer-Schnittstelle intern 8866.
- **Sprachdienste:** `local-smarthome-spracherkennung` 8190, `local-smarthome-sprachausgabe` 8191, SearXNG 8988. Bens
  Sprachserver aus der Zeit des alten Assistenten (192.168.1.186, Ports 8090/8091): mitbenutzen ja, nichts daran ändern.
- **Echtes Schalten:** Ben hat am 24.12.2026 in seiner `config.yaml` den Trockenmodus ausgeschaltet, um selbst zu testen. Claude schaltet
  am echten Home Assistant nur, wenn Ben es für den jeweiligen Versuch sagt. Der ausgelieferte Standard bleibt `trockenmodus: true`.
- Kopiert vom Stand `6df5682` des alten Assistenten (24.12.2026). Plan: `docs/PLAN_SCHALTEN.md`; nach jedem Schritt
  anhalten und Ben entscheiden lassen.

## Befehle

```bash
python -m pytest -q                       # alle Tests, ohne Hardware (rund 1800, etwa 9 min)
python -m pytest -q tests/test_lokal.py   # einzelne Datei
python -m assistent --text                # Gehirn + Werkzeuge im Terminal (braucht config.yaml/.env)
python -m assistent.pruefstand            # feste Testfragen ans echte Modell (schaltet wirklich, wenn trockenmodus aus ist!)
python tests/messen_schalten.py           # Schalten mit echtem Modell gegen ein nachgebautes Haus (schaltet nichts Echtes)
python tests/messen_radio.py              # Radio und Musik per Sprache mit echtem Modell, Abspieler nachgebaut (spielt nichts Echtes)
python tests/auswerten_mikro.py <NAS-Ordner> ergebnis   # Mikrofon-Mitschnitt vom Pi auswerten (docs/MIKROFON_MESSUNG.md)
python tests/messen_suche.py              # sucht das echte Modell dann im Netz, wenn es nötig ist? Suchmaschine nachgebaut
```

Setup am PC: `pip install -r requirements.txt -r requirements-dev.txt && pip install --no-deps openwakeword==0.6.0`.

Paket für den Pi bauen (aus dem Ordner darüber; Ordner `local-smarthome/` muss im ZIP liegen):

```bash
zip -qr local-smarthome.zip local-smarthome -x '*/__pycache__/*' '*/.pytest_cache/*' '*/.venv/*' \
  '*/.git/*' 'local-smarthome/daten/*' 'local-smarthome/stimmen/*' 'local-smarthome/modelle/*' \
  'local-smarthome/systemprompt*.txt' 'local-smarthome/config.yaml' 'local-smarthome/.env' 'local-smarthome/CLAUDE.local.md' \
  'local-smarthome/android/*' 'local-smarthome/windows/*'
```

Unter Windows (PowerShell, im selben Ordner darüber; `tar.exe` ist in Windows eingebaut, `-a` macht wegen der
Endung `.zip` ein ZIP mit `/`-Pfaden):

```powershell
tar.exe -a -cf local-smarthome.zip --exclude=__pycache__ --exclude=.pytest_cache --exclude=.venv --exclude=.git --exclude=*.bak --exclude=local-smarthome/daten --exclude=local-smarthome/stimmen --exclude=local-smarthome/modelle --exclude=local-smarthome/android --exclude=local-smarthome/windows --exclude=local-smarthome/systemprompt.txt --exclude=local-smarthome/systemprompt_klein.txt --exclude=local-smarthome/config.yaml --exclude=local-smarthome/.env --exclude=local-smarthome/CLAUDE.local.md local-smarthome
```

Ben spielt es über das Webinterface ein (System → Update) oder per `scp` + `unzip -o`.

Android-App (`android/`, gehört nicht ins Pi-Paket): in Android Studio öffnen. Tests und APK ohne Android Studio:
`cd android && ./gradlew testDebugUnitTest assembleDebug` (JDK aus `…/Android Studio/jbr`, SDK in `local.properties`).

Windows-App (`windows/`, gehört nicht ins Pi-Paket): `docs/WINDOWS_APP.md`. Sie benutzt `assistent/musik.py`, `bibliothek.py`,
`radio.py`, `hilfen.py` und aus `steuerung.py` die Musik mit; Tests in `tests/test_windows_app.py` (laufen nur unter Windows).

## Regeln für Änderungen

- **Jede Änderung mit Tests**; jeder behobene Fehler bekommt einen Regressionstest.
- **Denkphase und Websuche – Protokoll ist Pflicht** (Ben, 31.12.2026): Vor jeder Änderung daran
  `docs/AENDERUNGEN_SUCHE_DENKEN.md` lesen; im selben Arbeitsschritt dort eintragen, wann, warum und was geändert wurde, und
  „So gilt es heute“ anpassen. Gilt auch für Standards, Wortlisten, Prompts, Suchmaschinen und Zeitgrenzen. Widerspricht
  etwas einem früheren Eintrag, Ben das vorher sagen.
- **Keine Hardware/Systemprogramme direkt** in Logik-Code: über die injizierbaren Funktionen (`run`, `ausfuehren`,
  `oeffnen`, `_bt`) gehen, damit Tests sie nachbauen können (siehe Fakes in `tests/`).
- **RAM ist knapp** (1 GB): schwere Pakete lazy importieren; das Webinterface (`assistent/web/`) nutzt nur die
  Standardbibliothek und importiert weder openWakeWord noch Piper (Probehören läuft als eigener Prozess).
- **Neue Einstellung** = Standard in `assistent/config.py` (`STANDARD`) + kommentiert in `config.example.yaml`
  + `docs/KONFIGURATION.md`. Bens `config.yaml` wird nie ausgeliefert – er muss neue Schlüssel nicht eintragen,
  wenn der Standard passt.
- **Doku mitpflegen**: betroffene Datei in `docs/` und ggf. `README.md` aktualisieren.
- **Vorgelesener Text**: kurz, keine Anglizismen, Zahlen/Uhrzeiten/Daten als Ziffern (`sprechen.fuer_sprache`
  macht daraus Wörter). Systemprompt: `SYSTEM_VORLAGE` in `assistent/gehirn_texte.py`.
- **Neues Werkzeug**: Definition in `Werkzeuge.definitionen()` + Methode `_w_<name>`; ggf. `AKTIONEN`,
  `PLANBARE_WERKZEUGE`, Hinweis im Systemprompt. Siehe `docs/ENTWICKLUNG.md`.
- **Neuer Dienst oder neues Installationsskript**: in `oneclickinstall.sh` (Übersicht und Ablauf), in der Dienste-Tabelle
  von `docs/INSTALLATION.md` und in `tests/test_installer.py` ergänzen.
- Shell-Skripte (`oneclickinstall.sh`, `install.sh`, `pipewire_einrichten.sh`, `web_einrichten.sh`, `musik_einrichten.sh`,
  `musik_einhaengen.sh`, `log_einrichten.sh`, `searxng_einrichten.sh`, `stt_server/einrichten_debian.sh`) müssen **mehrfach ausführbar** sein
  und dürfen bestehende Einstellungen nicht überschreiben (vorher sichern). Mit `bash -n` prüfen.
  Kein `bluetoothctl` direkt nach `systemctl restart bluetooth` (Segfault) – `busctl` nehmen.
- **3D-Modelle** (`hardware/`): nach jeder Änderung `python hardware/pruefen.py` laufen lassen – jede STL muss im Slicer als
  massiv erkannt werden („ALLE OK“), vor jeder Übergabe.

## Fallen, die schon einmal zugeschlagen haben

- numpy-Typen (`np.float32`) sind nicht JSON-serialisierbar → in Schnittstellen `float()` casten.
- YAML: doppelte Abschnitte löschen still den ersten → `yaml_laden` lehnt sie ab; Tests dafür existieren.
- Wake Word wird verzögert erkannt → 1,2 s Vorlauf in die Aufnahme, Wake Word per `wakeword_entfernen` aus dem Text.
- Halbduplex darf nur bei **Sprache** taub schalten, nicht bei Signaltönen (sonst fehlen die ersten Wörter).
- `pipefail` + `grep` ohne Treffer beendet Skripte still.
- Piper `high`-Stimmen sind auf dem CM4 3–4× langsamer als Echtzeit.
- Kleine lokale Modelle schreiben Zahlen als Wörter falsch → Ziffern schreiben lassen.
- DuckDuckGo (`ddgs`) liefert zeitweise nichts → Fallback-Backends, SearXNG geplant.

## Bens Geräte und Einstellungen (Stand des alten Assistenten, zur Orientierung)

**Das Repository ist öffentlich.** Adressen und Orte darin sind Beispiele (`192.168.1.x`, `heim.local`, Schmallenberg). Bens echte
stehen in `CLAUDE.local.md` (nur am PC, in `.gitignore`) und kommen nie ins Repo, auch nicht in Tests, Doku, Bilder oder Commit-Texte.

- Pi: `claude.heim.local` (192.168.1.20), Nutzer `ben`, Raspberry Pi OS 64-bit.
- Mikro: Tascam DR-05X (ALSA `Series`, ohne AEC → Halbduplex). Ausgabe: Jabra Evolve 65 (USB, `J65`);
  Bluetooth-Box Anker Soundcore Boom 2. Audio über **PipeWire** (`audio.system: pipewire`).
- Gehirn: `gehirn: lokal` → Basalt `http://192.168.1.100:8080/v1`, Modell `Qwen4-35B-NVFP4`,
  `extra.reasoning_effort: none`. STT: Groq.
- Wake Word `alexa`, Schwelle 0.8. Home Assistant `http://192.168.1.51:8123`; Einkaufsliste `todo.einkaufsliste`;
  Stromüberschuss im Modus `schwelle` mit `sensor.zahler_411_kpl_leistung`, `weather.forecast_home_2`,
  `input_number.waesche_schwelle_watt`. Webinterface und Bluetooth-Empfänger sind eingerichtet.
- Musik: NAS-Freigabe `\\192.168.1.250\public\Musik` (SMB, eingehängt nach `/mnt/local_smarthome_musik`, `docs/MUSIK.md`).
  `musik_einhaengen.sh` läuft als root-eigene Kopie `/usr/local/sbin/local-smarthome-musik-einhaengen` – nach Änderungen
  daran muss Ben `bash musik_einrichten.sh` erneut ausführen.
- Offene Themen: `docs/OFFENE_PUNKTE.md`.
