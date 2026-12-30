# Plan: Windows-App im Infobereich

Stand: 30.12.2026. **Alle Schritte sind umgesetzt**, Bedienung und Technik: [WINDOWS_APP.md](WINDOWS_APP.md). Dieses Dokument hält
Entwurf und Entscheidungen fest.

## Aussehen

![Die fertige App: links Musik, Schnellzugriffe und Chat, rechts die Einstellungen](windows/app.png)

Die Einstellungen liegen im selben Fenster, ein zweites gibt es nicht (Ben, 30.12.2026).

**Von Ben gewünscht:** eigenständige App mit Symbol im Infobereich. Ein Klick darauf öffnet das Fenster, von oben nach unten:
Musiksteuerung, Schnellzugriffe zum seitlichen Scrollen, Chat. Die Musik kommt aus dem PC. Ein einstellbares Tastenkürzel öffnet
das Fenster jederzeit. Der Musikordner wird nur angezeigt und ist nicht änderbar.

- **Musik:** dieselben Knöpfe und Balken wie in der Handy-App. Die Lupe öffnet die Auswahl Radio / Sammlung.
- **Schnellzugriffe:** dieselben Kacheln wie in App und Webinterface. Mausrad nach unten zeigt mehr Einträge
  rechts, nach oben links. Ziehen und Pfeil gehen auch.
- **Chat:** mit dem Mausrad scrollbar. Antwort erscheint laufend. Dateien anhängen (Büroklammer, Hineinziehen, Einfügen) und Eingabe per
  Mikrofon gehören dazu. Der Verlauf ist wie heute für alle gekoppelten Geräte gemeinsam.
- **Scrollen ohne Klick:** Es scrollt immer das, worüber die Maus steht.

**Icon:** dasselbe wie bei der Android-App (Bens Wunsch), auch im Infobereich.

**Von mir ergänzt:** Farben folgen Windows (hell/dunkel), Start mit Windows, Wahl des Ausgabegeräts, Rechtsklick auf das Symbol
mit Pause, Einstellungen und Beenden.

## Tastenkürzel

- Voreinstellung **Strg + Leertaste** (Bens Wunsch). Auf seinem PC am 30.12.2026 geprüft: frei. Strg + Alt + Leertaste ist belegt.
- Solange die App läuft, kommt Strg + Leertaste in anderen Programmen nicht mehr an, z. B. Vorschläge in VS Code oder „Spalte
  markieren“ in Excel. Stört das, lässt sich das Kürzel ändern.
- **Ändern:** Knopf drücken, neue Tasten drücken, fertig. Gilt sofort. Ist die Kombination belegt, sagt die App das und behält
  die alte. Mindestens eine Zusatztaste ist Pflicht. Strg + Alt entspricht AltGr, deshalb warnt die App bei Zeichen wie @ und €.
- Einmal drücken öffnet das Fenster mit dem Cursor im Chatfeld, nochmal drücken oder Esc schließt es. Die Musik läuft weiter.
- Technik: `RegisterHotKey` von Windows. Die App liest dabei keine anderen Tastendrücke mit.
- Ist das Kürzel beim Start von einem anderen Programm belegt, meldet die App das. Das Symbol geht immer.
- Grenze: Spiele im exklusiven Vollbild können das Fenster verdecken.

## Musik auf dem PC

Die App hat einen **eigenen Abspieler**. PC und Pi spielen unabhängig voneinander, der Pi muss keinen Ton übertragen.

| Quelle | Weg |
|---|---|
| Sammlung | direkt vom NAS, `\\192.168.1.250\public\Musik` (vom PC aus geprüft: erreichbar, 1106 Titel) |
| Radio | direkt vom Sender, die Senderliste kommt vom Pi |

- `assistent/musik.py` (Warteschlange, Spulen, Mischen, Radio mit Neuverbinden) und `assistent/bibliothek.py` (Einlesen, Suche)
  werden wiederverwendet. Beide steuern bzw. füttern `mpv`, das gibt es auch für Windows (0.42.0).
- Unterschiede zum Pi: Verbindung zu mpv über eine Named Pipe statt Unix-Socket, Tonausgabe `wasapi`.
- Ist der Pi aus, geht die Sammlung trotzdem, Radio mit der zuletzt geholten Liste. Chat und Kacheln brauchen den Pi.

### Chat: „Spiel The Prodigy“ muss am PC landen

Umgesetzt nach dem Vorbild von `handy_timer` (`assistent/pcmusik.py`):

1. Die App schickt bei `/api/app/fragen` das Feld `pc_musik` mit ihrem Musikzustand mit.
2. Ist es da, gehen `musik_abspielen`, `musik_steuern` und `lautstaerke_setzen` als Ereignis `musik` an die App. Sie führt den Aufruf aus
   und meldet das Ergebnis an `/api/app/pc_musik` zurück. So weiß die KI, was wirklich passiert ist.
3. Ohne das Feld (Handy, Webinterface, Sprache) bleibt alles wie bisher.

Anders als zuerst geplant: Vom PC aus geht es immer um diesen PC (Bens Wunsch vom 30.12.2026). Auch Timer laufen deshalb am PC, und
geplante Musik („in 30 Minuten aus“) lehnt der Pi ab, weil sie bei ihm liefe.

## Dabei gefunden und behoben: Zwei Drittel der Musik fehlten auf dem Pi

`Bibliothek._dateien` übersprang alle Ordner, die mit `#` anfangen. Gemeint war der Papierkorb `#recycle`. Bens Ordner heißen aber
„# Breakbeat“, „# Dubstep“ usw. Am 30.12.2026 mit dem Projektcode gegen das NAS gezählt: **365 von 1106 Titeln** werden gefunden,
741 liegen in `#`-Ordnern. Seit dem 30.12.2026 werden nur noch `#recycle` und
`#snapshot` ausgelassen. Auf dem Pi wirkt das nach dem nächsten Update.

## Technik

**Python + pywebview**, als eigener Ordner `windows/` im Projekt.

- Oberfläche als HTML in WebView2 (auf dem PC vorhanden), Infobereich über Windows Forms (kommt mit pywebview), gebaut mit PyInstaller.
- Grund: Musik und Suche sind schon in Python da und getestet, die Tests laufen mit `pytest` wie alles andere.
- Nicht genommen: **C#/WPF** wäre schlanker, der Musikteil müsste aber neu geschrieben werden (und das .NET-SDK fehlt).
  **Electron** bringt einen ganzen Browser mit und hätte denselben Nachteil.
- „Eigenständig“ heißt: ein Ordner mit `.exe` und mpv, kein Python nötig. 142 MB, das meiste davon mpv.
- Ohne Signatur warnt Windows SmartScreen womöglich beim ersten Start.

**Kopplung** wie beim Handy: Code aus System → Handy-App eintippen. Der Schlüssel liegt mit Windows-Mitteln verschlüsselt (DPAPI)
unter `%LOCALAPPDATA%`, Einstellungen daneben. Kommunikation nur über `/api/app/…`, die Oberfläche selbst sieht den Schlüssel nicht.

**Pi-Paket:** `windows/` in beiden Paket-Befehlen in `CLAUDE.md` ausschließen, wie `android/`.

## Schritte

Alle erledigt: `#`-Ordner einlesen, Gerüst (Symbol, Fenster, Kürzel, Autostart), Musik am PC, Schnellzugriffe und Chat, Musik per Chat,
`.exe`.

## Nicht dabei

Vorlesen der Antworten, Einkaufsliste und Medientasten der Tastatur. Die Schnittstellen dafür gibt es schon, das lässt sich
später ergänzen.
