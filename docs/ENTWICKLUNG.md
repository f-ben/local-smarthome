# Entwicklung

## Umgebung am PC

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pip install --no-deps openwakeword==0.6.0
.venv/bin/python -m pytest -q          # rund 1250 Tests, einige Minuten, keine Hardware nötig
```

Unter Linux braucht `sounddevice` die Bibliothek PortAudio (`libportaudio2`) – nur zum Import; die Tests
ersetzen alle Audiogeräte. `--text` funktioniert auch am PC (Gehirn + Werkzeuge ohne Mikrofon).

## Tests

| Datei | Prüft |
|---|---|
| `test_logik.py` | Text fürs Vorlesen, SatzSplitter, Konfiguration, Timer, Werkzeuge |
| `test_hilfen.py` | gemeinsame Helfer: Umlaute, Befehle mit Eingabe und Zeitgrenze, JSON lesen, Datei in einem Zug mit Rechten ersetzen |
| `test_heimnetz.py` | Bilder und Video-Seiten laden: nichts aus dem Heimnetz, auch nicht über eine Weiterleitung |
| `test_kleinigkeiten.py` | kleine Bausteine von Gehirn und Werkzeugen: kW und W, Ja/Nein in den Einstellungen, Platzhalter, Anzahl |
| `test_start.py` | Testmodus mit der eingestellten Ausgabe, Musik im Gespräch und beim Beenden, Erkenner auf dem Pi (Protokoll, Bereinigen) |
| `test_ablauf.py` | Hauptschleife mit nachgebautem Mikro/STT/Gehirn: Wake Word, Halbduplex, Vorlauf, Nachfrage, Unterbrechen |
| `test_lokal.py` | lokales Gehirn (Streaming, Tool-Calls, Denkfilter), Vorab-Suche, `faktenfrage`, Websuche-Fallback, Uhrzeiten/Daten |
| `test_kleine_modelle.py` | andere/kleine Modelle: Werkzeuge als Text, Prüfung des Servers, Denkmodelle, Aufträge mit Erinnerung und Notweg, Kompaktmodus (große Modelle unverändert) |
| `test_such_entscheid.py` | Modell entscheidet vorab über die Websuche, „ich schau nach“ ohne Suche, Steuerzeichen in der Antwort |
| `test_nur_behauptet.py` | Schalten nur behauptet statt ausgeführt, „Bürolicht“ und „licht büro 50“, „Stop“ beim klingelnden Timer |
| `test_denkfelder.py` | Server kennt die Felder für die Denkphase nicht (OVH), leere Antwort beim Schalten, ehrliche Meldung, wenn die KI ausfällt |
| `test_lautsprecher.py` | Wiederverbinden, Wachhalten (nachgebautes sounddevice) |
| `test_waehrung.py` | Währungsfragen, Kursabfrage, kurzer erster Satz |
| `test_strom.py` | Schwellen-Check (Alexa-Port) und Prognose |
| `test_einkauf.py` | Einkaufsliste HA/lokal |
| `test_systemprompt.py` | Vorlage, Platzhalter, eigene Datei |
| `test_videos.py` | Video-Adressen erkennen, Videosuche, `video_zeigen`, Karte beim Lesen einer Video-Seite, Ereignis `videos`, CSP und Player im Web-Chat; Systemprompt im Webinterface bearbeiten |
| `test_rezept.py` | Zutaten auf Rezeptseiten finden, Rezept liegt den Suchtreffern bei |
| `test_werkzeug_uebersicht.py` | Reiter „Werkzeuge“: aktive/abgeschaltete Werkzeuge, Bereiche, Parameter |
| `test_bt.py` | Handy-Kopplung mit nachgebautem bluetoothctl |
| `test_audioweg.py` | PipeWire-Ausgaben, Box koppeln/wählen, Wachhund, Box per Sprache |
| `test_web.py` | echter HTTP-Server mit nachgebauten Systembefehlen: Anmeldung, API, Update-ZIP, WLAN-Rückfall |
| `test_windows_app.py` | Windows-App: mpv, Kopplung, Chat, Timer, Mikrofon, Tastenkürzel, Brücke zur Oberfläche (nur unter Windows) |
| `test_pcmusik.py` | Musik per Chat aus der Windows-App: spielt am PC, Ergebnis kommt zurück |
| `test_musik.py`, `test_musik_schnittstellen.py` | Sammlung, Suche und Abspieler mit nachgebautem mpv; Musik in Steuer-Schnittstelle, App und Webinterface |
| `test_radio.py` | Senderliste, Abspielen mit totem Sender und Neuverbinden, Radio per Sprache, Schnittstellen |
| `test_modelle.py` | Wake Word/Stimme: Katalog, Download mit Fortschritt, YAML-Zeile setzen, Hochladen, Stimmentests aller Motoren mit ihren Meldungen |

Kein Test, sondern Messung mit einem echten Sprachmodell: `python tests/messen_schalten.py` (Schalten),
`python tests/messen_radio.py` (Radio und Musik) und `python tests/messen_suche.py` (Websuche). Haus, Abspieler und Suchmaschine sind
nachgebaut, es schaltet und spielt nichts Echtes.

Auf dem Pi: `tests/messen_mikro.py` misst, wie gut beide Kanäle der XVF3800 das Wake Word in Ruhe, bei Stereo- und bei Mono-Musik
hören (spielt echte Musik, der Assistent muss dafür aus sein). Über Tage im Alltag misst
`assistent/mikro_messung.py`, ausgewertet wird mit `tests/auswerten_mikro.py` ([MIKROFON_MESSUNG.md](MIKROFON_MESSUNG.md)).

Prinzip: Alles, was Hardware oder Systemprogramme braucht, bekommt eine austauschbare Funktion/Klasse
(`run`, `oeffnen`, `ausfuehren`, Fake-Klassen in den Tests). **Jeder behobene Fehler bekommt einen Test.**

`conftest.py` liefert die Einstellungen `cfg`: den Standard, geändert um das Wörterbuch `CFG` aus der Testdatei. Eine eigene
Vorbereitung braucht eine Testdatei dafür nicht.

## Gemeinsame Helfer

Vor einer neuen kleinen Hilfsfunktion hier nachsehen, damit keine Kopien entstehen:

- **`assistent/hilfen.py`** (nur Standardbibliothek, auch fürs Webinterface): Umlaute umschreiben, Systembefehl ausführen,
  JSON-Objekt lesen, JSON-Datei in einem Zug ersetzen.
- **`assistent/web/yaml_text.py`**: Abschnitte in `config.yaml` finden, ohne Kommentare anzufassen. Einen Wert ändert
  `yaml_wert_setzen` in `assistent/web/modelle.py`; das benutzt auch `pipewire_einrichten.sh`.
- **App:** `ui/Bausteine.kt`, `ui/Links.kt`, `ui/Symbole.kt`, `widget/WidgetFarben.kt`; Anfragen an den Pi über `holen`,
  `senden` und `strom` in `daten/Api.kt`.

## Konventionen

- **Deutsch**: Bezeichner, Kommentare, Log-Meldungen, Oberfläche. Werkzeugnamen in `snake_case` ohne Umlaute.
- Python ≥ 3.11, `from __future__ import annotations`, Typen mit `|`.
- **Speicher sparen** (CM4 1 GB): schwere Pakete nur lazy importieren; das Webinterface nutzt nur die
  Standardbibliothek und importiert weder openWakeWord noch Piper. `anthropic` lädt erst, wenn Claude das Gehirn
  ist (dauert Sekunden; bremste sonst auch den Reiter „Werkzeuge“).
- Neue Einstellung: Standardwert in `config.py` (`STANDARD`) **und** kommentiert in `config.example.yaml`
  **und** in `docs/KONFIGURATION.md`.
- Texte, die vorgelesen werden, sind kurz und ohne Anglizismen; Zahlen als Ziffern.
- Fehler aus Systemprogrammen in verständliche Sätze übersetzen (siehe `Audioweg._diagnose`).

## Eigenes Werkzeug

1. In `Werkzeuge.definitionen()` einen Eintrag (`name`, `description`, `input_schema`) – ggf. nur unter einer
   Bedingung (`if self.ha_aktiv:`).
2. Methode `_w_<name>(self, …)` → gibt `str` oder `dict` zurück (wird JSON).
3. Schaltet es etwas: Namen in `AKTIONEN` aufnehmen (beeinflusst das Nachfrage-Verhalten).
4. Darf es zeitversetzt laufen: in `PLANBARE_WERKZEUGE`.
5. Braucht das Modell eine Regel dazu: in `gehirn_texte.py` (`SMARTHOME_HINWEIS` o. ä.). Kleine Modelle sehen es nur,
   wenn es in `WERKZEUG_GRUPPEN` (`gehirn_saetze.py`) steht (Kompaktmodus); eine Kurzregel gehört ggf. nach `KOMPAKT_REGELN`.
6. Dauert es lange: `self.zwischendurch("Moment …")` spricht sofort einen Satz.
7. Für den Reiter „Werkzeuge“ im Webinterface: Namen in `BEREICHE` (`werkzeuge.py`) eintragen, bei einer Bedingung
   auch in `BEDINGUNGEN` (ein Test schlägt fehl, wenn der Bereich fehlt).
8. Test schreiben.

## Paket bauen und ausliefern

```bash
cd ..   # Ordner über local-smarthome/
zip -qr local-smarthome.zip local-smarthome \
  -x '*/__pycache__/*' '*/.pytest_cache/*' '*/.venv/*' '*/.git/*' \
     'local-smarthome/daten/*' 'local-smarthome/stimmen/*' 'local-smarthome/modelle/*' \
     'local-smarthome/systemprompt*.txt' 'local-smarthome/config.yaml' 'local-smarthome/.env' 'local-smarthome/CLAUDE.local.md' \
     'local-smarthome/android/*' 'local-smarthome/windows/*'
```

Die Android-App (`android/`) gehört nicht ins Pi-Paket – siehe [ANDROID_APP.md](ANDROID_APP.md). Die Windows-App
(`windows/`) ebenso wenig – siehe [WINDOWS_APP.md](WINDOWS_APP.md).

Das ZIP muss den Ordner `local-smarthome/` enthalten (sonst lehnt das Webinterface es ab) und unter
50 MB bleiben. Einspielen: Webinterface → System → Update, oder `scp` + `unzip -o` + Dienste neu starten.

## Gehäuse (hardware/)

Parametrisch mit `manifold3d` + `trimesh`. Nach jeder Änderung `python gehaeuse.py`, dann **immer**
`python hardware/pruefen.py` (alle Gehäuse: geschlossenes Netz, jede 0,2-mm-Schicht gefüllt = im Slicer massiv, nicht hohl) und
`python passung.py` (Kollisionen/Passungen). Siehe [../hardware/README.md](../hardware/README.md).
