# Windows-App

Musik, Schnellzugriffe und Chat am PC, als Symbol im Infobereich der Taskleiste. Der Ton kommt aus dem PC. Entwurf und
Entscheidungen: [PLAN_WINDOWS_APP.md](PLAN_WINDOWS_APP.md).

![Die App in dunklem Windows: links Musik, Schnellzugriffe und Chat, rechts die Einstellungen](windows/app.png)

In hellem Windows ist sie hell: [app_hell.png](windows/app_hell.png). Die Unterhaltung in den Bildern ist ein Beispiel.

## Starten

`windows\dist\LocalSmarthome\LocalSmarthome.exe` doppelklicken. Der Ordner `LocalSmarthome` (142 MB) ist die ganze App und lässt
sich an jede Stelle verschieben; Python braucht sie nicht. Beim ersten Start warnt Windows eventuell, weil sie nicht signiert ist.

Neu bauen nach einer Änderung (lädt beim ersten Mal mpv und legt `windows\.venv` an, danach etwa 30 Sekunden):

```powershell
powershell -ExecutionPolicy Bypass -File windows\bauen.ps1
```

Ohne Bauen, zum Entwickeln: einmal `windows\einrichten.ps1`, dann `windows\start.cmd`.

**Koppeln:** im Webinterface unter **System → Handy-App** auf „Gerät koppeln“ drücken. In der App: Zahnrad, dann
„Koppeln“, und den Code eintippen. Ohne Kopplung geht nur die Musik aus der Sammlung.

**Update des Pi nötig:** Erst mit dem Stand vom 30.12.2026 spielt „Spiel The Prodigy“ aus dem Chat am PC. Fehlt das Update, steht
das über dem Eingabefeld.

Beim ersten Start liest die App die Sammlung ein, bei 1106 Titeln etwa eine Minute. Schließt man sie vorher, beginnt sie beim
nächsten Mal von vorn. Danach liest sie stündlich und bei jedem Start nur Neues.

## Bedienung

- **Öffnen und schließen:** Klick auf das Symbol oder **Strg + Leertaste**, schließen auch mit Esc. Ein Klick
  außerhalb blendet das Fenster aus, sobald die Maustaste losgelassen wird. So lassen sich trotzdem Dateien aus dem Explorer
  hineinziehen. Die Musik läuft bei geschlossenem Fenster weiter.
- **Neue Antwort bei geschlossenem Fenster:** roter Punkt am Symbol und ein Popup unten rechts mit höchstens drei Zeilen. Es
  verschwindet nach 6 Sekunden, mit der Maus darüber erst danach. Ein Klick öffnet das Fenster, dann ist auch der Punkt weg. Hinter
  dem kleinen Pfeil der Taskleiste sieht man den Punkt nicht. Das Popup kommt auch bei „Nicht stören“ und macht keinen Ton.
- **Rechtsklick auf das Symbol:** Öffnen, Musik Pause/Weiter, Einstellungen, Beenden. Windows versteckt neue Symbole gern hinter dem
  kleinen Pfeil; von dort lässt es sich auf die Taskleiste ziehen.
- **Musik:** Steuerung wie in der Handy-App ([MUSIK.md](MUSIK.md)). Die Lupe öffnet Radio und Sammlung. Eingabetaste im Suchfeld
  spielt das Passendste, Anklicken genau diesen Treffer.
- **Schnellzugriffe:** die Kacheln aus dem Webinterface. Mausrad nach unten zeigt mehr rechts, nach oben links; Pfeile und Ziehen gehen
  auch. Geräte-Kacheln schalten direkt, die anderen stellen ihre Frage im Chat.
- **Chat:** Eingabetaste sendet, Umschalt + Eingabetaste macht eine neue Zeile. Dateien über die Klammer, durch Hineinziehen oder
  Einfügen (höchstens 8, zusammen 50 MB). Der Verlauf ist für alle gekoppelten Geräte gemeinsam. Links und Videos öffnen im Browser.
- **Mikrofon:** Klick, sprechen, nach einer kurzen Pause wird die Frage abgeschickt. Nochmal klicken beendet die Aufnahme sofort.
  Musik pausiert so lange. Es gilt das Standardmikrofon von Windows.
- **Timer** aus dem Chat laufen und klingeln am PC, auch über einen Neustart der App. „Stop“ oder „Timer stop“ im Chat macht das Klingeln aus. Ist das Fenster zu, erscheint dabei ein Popup,
  das stehen bleibt: Ein Klick darauf stoppt und löscht den Timer. Läuft einer ab, während sie aus ist, klingelt er
  nicht mehr, steht beim nächsten Start aber da.
- **Nicht vom PC aus:** Musik oder Lautstärke für später planen („Musik in 30 Minuten aus“). Die KI sagt das dann.
- **Einstellungen:** Tastenkürzel, Ausgabegerät (sofort wirksam), Start mit Windows (ab Werk aus), Kopplung. Der Musikordner wird nur
  angezeigt.

**Zum Tastenkürzel:** Solange die App läuft, kommt es in anderen Programmen nicht mehr an, Strg + Leertaste also z. B. nicht bei den
Vorschlägen in VS Code. Ändern: Knopf, neue Tasten drücken, fertig. Belegte Kombinationen lehnt die App ab.

## Technik

| Datei in `windows/` | Inhalt |
|---|---|
| `pc_app/app.py` | Start und `Bruecke`: alles, was die Oberfläche aufrufen darf |
| `pc_app/fenster.py` | Fenster über der Taskleiste (pywebview), Symbol, Menü, roter Punkt |
| `pc_app/popup.py` | Popup am Bildschirmrand: neue Antwort, abgelaufener Timer |
| `pc_app/chat.py` | Unterhaltung, Spracheingabe, Musikaufrufe der KI ausführen |
| `pc_app/kuerzel.py`, `mikrofon.py`, `wecker.py` | Tastenkürzel, Aufnahme (winmm), Timer |
| `pc_app/seite.html` | Oberfläche, hell und dunkel wie Windows |
| `pc_app/abspieler.py` | mpv für Windows; Warteschlange, Suche und Radio sind die des Pi (`assistent/musik.py`, `bibliothek.py`, `radio.py`) |
| `pc_app/win.py` | Named Pipe zu mpv, mpv endet mit der App (Job-Objekt), Schlüssel verschlüsseln (DPAPI), Autostart, nur einmal laufen |
| `pc_app/pi.py` | alle Anfragen an den Pi über `/api/app/…` ([API.md](API.md)) |
| `bauen.ps1`, `einrichten.ps1` | `.exe` bauen (PyInstaller), Umgebung und mpv holen |
| `icon_bauen.py` | baut `app.ico` und `app_neu.ico` (mit rotem Punkt) aus dem Icon der Android-App; nach einer Änderung dort erneut ausführen |

- Ein zweiter Start öffnet nur das Fenster der laufenden App.
- Daten und Log liegen in `%LOCALAPPDATA%\LocalSmarthome` (`app.log`, `mpv.log`, `einstellungen.json`, `musik.db`, `timer.json`). Für Versuche
  lässt sich mit der Umgebungsvariable `LOCAL_SMARTHOME_PC_DATEN` ein anderer Ordner angeben.
- Der Musikordner steht als Vorgabe in `STANDARD` (`app.py`).
- Tests: `python -m pytest -q tests/test_windows_app.py`, ohne Fenster und Ton, nur unter Windows.
- Der Ordner gehört nicht ins Pi-Paket (mpv allein hat über 100 MB), siehe [ENTWICKLUNG.md](ENTWICKLUNG.md).

## Fehlersuche

| Meldung / Problem | Abhilfe |
|---|---|
| Tastenkürzel tut nichts | Einstellungen öffnen: Benutzt es ein anderes Programm, steht das dort als Meldung |
| „Keine Verbindung zum Server …“ | Der PC ist noch nicht gekoppelt, siehe oben |
| „Kein Mikrofon gefunden …“ | Windows-Einstellungen → Datenschutz → Mikrofon: Zugriff für Desktop-Apps erlauben |
| Beim Bauen „Die App laeuft noch“ | Rechtsklick auf das Symbol, Beenden |
| „mpv fehlt …“ | `windows\einrichten.ps1` ausführen |
| „Nicht erreichbar: Ordner … nicht gefunden“ | NAS an? Den Musikordner im Explorer öffnen |
| Spielt, aber kein Ton | Ausgabegerät in den Einstellungen prüfen, dann `mpv.log` |
| „Dieser PC ist nicht mehr gekoppelt.“ | Neuen Code erzeugen und erneut koppeln |
