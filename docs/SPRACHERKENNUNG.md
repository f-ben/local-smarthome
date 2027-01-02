# Spracherkennung ohne Groq

## Auf dem Pi: Vosk

Webinterface → Einstellungen → Spracherkennung → „Vosk (auf dem Pi)“ → Übernehmen. Lädt einmal das kleine deutsche
Modell (`vosk-model-small-de-0.15`, ca. 45 MB, Apache 2.0) nach `modelle/vosk-de/`, braucht laut Hersteller rund
300 MB RAM und prüft es mit einem Testsatz. Gut für kurze Befehle, bei freien Fragen und Namen deutlich ungenauer.
Ohne Satzzeichen und Großschreibung – das stört den KI-Agenten in der Regel nicht.

# Auf dem eigenen PC

Der Pi schickt die Aufnahme dann an `stt_server/server.py` auf deinem PC statt in die Cloud. Die Aufnahmen
werden dort weder gespeichert noch protokolliert. Ist der PC aus, versteht der Assistent nichts – er weicht
bewusst nicht heimlich auf die Cloud aus.

Als Dienst, auf dem Assistenten selbst oder auf einem Server: [SPRACHSERVER.md](SPRACHSERVER.md).

## Parakeet und die falsche Sprache

Parakeet v3 rät die Sprache selbst, einen Schalter „immer Deutsch“ gibt es nicht. Manche Aufnahmen stehen auf der Kippe: „Alexa,
welche Timer hast du gerade?“ wurde je nach ein paar Zehntelsekunden Versatz zu „Alexa.“ oder „Alexa, you can't.“ (gemessen am
31.12.2026; Lautstärke, Kanal und Stille am Ende halfen nicht). Dagegen gibt es zwei Dinge:

- `stt.server_stille_davor_ms: 500`: eine halbe Sekunde Stille vor jeder Aufnahme. Zehn klare Befehle: 10 statt 9 richtig, die
  Timer-Frage mit 0,4 bis 0,55 s 14 von 16, mit 0,1 oder 0,3 s 0 von 8.
- `stt.server_zweiter_versuch: true`: Kam nichts oder Englisch zurück, obwohl länger gesprochen wurde, geht dieselbe Aufnahme mit 0,4 s
  Stille noch einmal hin.

Reicht das nicht: Canary lässt sich fest auf Deutsch stellen, siehe [OFFENE_PUNKTE.md](OFFENE_PUNKTE.md) Punkt 40.

## Auf dem PC (Windows)

```powershell
powershell -ExecutionPolicy Bypass -File stt_server\\starten.ps1
```

- Standard ist **Parakeet v3** (int8, Prozessor, ca. 670 MB, braucht etwa 2 GB RAM). Erkennt die Sprache selbst.
- `--motor whisper` nimmt Whisper large-v3-turbo mit fest eingestelltem Deutsch.
- `--motor vosk` nimmt das kleine Vosk-Modell wie auf dem Pi (braucht `pip install vosk`, lädt das Modell selbst).
- Port 8190. Beim ersten Start fragt die Windows-Firewall: im privaten Netz zulassen.
- Soll er einen Schlüssel verlangen: vorher die Umgebungsvariable `STT_API_KEY` setzen.

## Auf dem Pi

Webinterface → Einstellungen → Spracherkennung → „Eigener Server“ → `http://<PC>:8190/v1` → Testen und übernehmen.
