# Änderungsprotokoll: Denkphase und Websuche

**Regel:** Jede Änderung an der Denkphase oder an der Websuche bekommt hier einen Eintrag, **im selben Arbeitsschritt wie die
Änderung**: wann, warum, was. Vorher diese Datei lesen. Dreht eine Änderung eine frühere zurück, steht im Eintrag, welche und
warum der alte Grund nicht mehr gilt.

Dazu gehört alles, was entscheidet, **ob** gedacht oder gesucht wird, **womit** und **wie lange**: Einstellungen und ihre
Standards (`lokal.denken`, `websuche.*`), Vorentscheidung (`SUCHE_PROMPT`), Wortlisten (`faktenfrage`, `_AKTUELL`, `AUFTRAEGE`
für die Suche), Suchmaschinen, Zeitgrenzen und zweite Versuche.

## So gilt es heute (31.12.2026)

**Wird gesucht?**

1. Schaltbefehle, klare Aufträge („such mir …“, Einkaufsliste, Musik) und Anhänge: keine Vorentscheidung. „Such mir …“ sucht.
2. Sonst fragt der Assistent das Modell vorab (`websuche.vorab: true`). Wetter und Währungen gehen an eigene Werkzeuge.
3. Nur wenn das Modell keine brauchbare Auskunft gibt, entscheidet die Wortliste (`faktenfrage`).
4. Das Modell kann beim Antworten selbst noch suchen. Kündigt es eine Suche nur an, wird sie eingefordert.

**Wird gedacht?** (`lokal.denken`, Standard `aus`)

- `aus`: nie. `an`: immer.
- `websuche`: bei Suchaufträgen und Fragen nach Aktuellem oder Fakten, außer die Vorentscheidung sagt „keine Suche nötig“. Und
  immer, sobald in dieser Antwort gesucht wurde (Treffer lesen).
- Kurze Hilfsanfragen (Vorentscheidung, Schaltabsicht, Aufwärmen) immer ohne.
- Leere Antwort: ein zweiter Versuch ohne Denkphase.

**Womit?** `websuche.anbieter` der Reihe nach. SearXNG wartet höchstens 1,5 s auf langsame Suchmaschinen; ein zweiter Versuch
ohne Grenze nur, wenn eine zu langsam war, nicht wenn eine sperrt.

## Offen

- **Leere Antwort trotz Suche:** Mit `denken: websuche` kam gemma-4-26b bei OVH am 30.12.2026 zweimal nach 19 s leer zurück
  (ComfyUI-Frage, alle Tokens fürs Denken verbraucht). Noch nicht geändert.
- **SearXNG:** DuckDuckGo verlangt ein Captcha, Google sperrt. DuckDuckGo direkt springt ein.
- **„Nenne mir die Quelle dazu“** löst eine neue Suche aus; die genannte Seite muss nicht die von vorher sein.

## Protokoll (neueste oben)

Neuer Eintrag:

```
### TT.MM.JJJJ – kurze Überschrift
- **Warum:** Beobachtung (Log, Messung, Wunsch)
- **Geändert:** was vorher galt → was jetzt gilt (Datei/Einstellung)
- **Beleg:** Test, Messung, Commit
```

### 31.12.2026, 11:57 – Ben stellt die Denkphase auf seinem Pi auf „aus“
- **Warum:** „Travis“ (ein Hörfehler) wurde im Netz gesucht, dann dachte Gemma 26B bei OVH 19,7 s nach und kam leer zurück.
- **Geändert:** nur Bens `config.yaml`: `lokal.denken: websuche` → `aus`. Am Programm und am Standard (`aus`) ändert sich nichts.
  Gegen den Grund vom 21.12. spricht: Den Vorteil beim Lesen von Webseiten zeigten damals kleine Modelle, Gemma 26B war nicht dabei.
- **Beleg:** Log vom 31.12.2026, 11:52 und 11:57

### 31.12.2026 – „Keine Suche nötig“ heißt auch keine Denkphase
- **Warum:** „Wie viele Tage sind es vom … bis zum …“: Vorentscheidung sagte „nein“, die Wortliste schaltete trotzdem die
  Denkphase ein. 20 s, leere Antwort, zweiter Versuch ohne Denken. Von Ben so entschieden.
- **Geändert:** Bei `denken: websuche` geht ein klares Nein der Vorentscheidung der Wortliste vor (`gehirn_lokal.py`,
  `_vorab_unnoetig`). Sucht das Modell dann doch selbst, denkt es wie bisher beim Lesen der Treffer.
- **Beleg:** `tests/test_such_entscheid.py::test_keine_suche_noetig_heisst_auch_keine_denkphase`

### 30.12.2026, 16:29 – Wetter und Währungen: keine Websuche
- **Warum:** „Wie wird das Wetter morgen“ suchte erst im Netz.
- **Geändert:** Die Vorentscheidung nennt zuerst das Thema; bei Wetter und Währung wird nicht gesucht. Der Wetterdienst liefert
  auch Stunden.
- **Beleg:** `c62dddc`, `MESSUNG_WEBSUCHE.md` (Nachtrag Wetter)

### 30.12.2026, 16:05 – Gesperrte Suchmaschinen nennen, nicht doppelt fragen
- **Warum:** Google sperrte SearXNG, gesagt wurde nur „keine Ergebnisse“.
- **Geändert:** Grund steht in Log und Antwort. Zweiter Versuch nur noch bei zu langsamer Suchmaschine, nicht bei Sperre.
- **Beleg:** `6f3f216`

### 30.12.2026, 15:35 – Denkphase standardmäßig aus, „auto“ entfernt; SearXNG 1,5 s
- **Warum:** Bei `auto` entschied der Server, Gemma 26B brauchte 7 bis 11 s je Antwort statt 1 bis 2. Jede Suche dauerte 3 s,
  weil DuckDuckGo in SearXNG nicht antwortete.
- **Geändert:** `lokal.denken` Standard `aus` (vorher `auto`). SearXNG wartet höchstens 1,5 s. Vorentscheidung erkennt knappe
  Fragen.
- **Beleg:** `d741456`

### 30.12.2026, 15:01 – Das Modell entscheidet vorab, ob gesucht wird
- **Warum:** Gemma schrieb „Moment, ich schau nach.“, suchte nicht und riet. Die Wortliste traf schlecht.
- **Geändert:** Vorentscheidung vor der Antwort; Wortliste nur noch als Reserve. Angekündigte Suchen werden eingefordert.
- **Beleg:** `77e213e`, Messung Gemma 26B 46 → 78 von 78 (`MESSUNG_WEBSUCHE.md`)

### 28.12.2026 – Server, die Felder für die Denkphase ablehnen
- **Warum:** OVH kennt `chat_template_kwargs` nicht, jede Schaltabsicht scheiterte.
- **Geändert:** Nur das abgelehnte Feld fällt weg (`_mit_denkfeldern`).
- **Beleg:** `bd2172d`, `tests/test_denkfelder.py`

### Vor dem 24.12.2026 (alter Assistent, aus Notizen rekonstruiert, ohne Commits)
- **23.12.:** Vorab-Schritte ohne Denkphase (1,5 statt 0,4 s).
- **21.12.:** `denken: websuche` gebaut. Mit Denken lasen Nemotron, Qwen3.5 und Gemma Seiten öfter selbst und fassten
  Konkretes zusammen; beim Wetter fragten sie aber nach dem Standort, und alles dauerte 2–5× so lange (`OFFENE_PUNKTE.md`
  30, 31). Eine Einstellung `lokal.denken` statt mehrerer (33). Kaputte DuckDuckGo-Links verworfen (29).
- **19.12.:** SmolLM3 traf ohne Denkphase die Werkzeuge besser (23 statt 18 von 24).
