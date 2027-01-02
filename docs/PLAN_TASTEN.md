# Plan: Bedienung am Gehäuse (Mikrofon stumm, lauter, leiser)

Stand: 28.12.2026. **Zurückgestellt (Ben, 28.12.2026):** Das Gehäuse bleibt vorerst, wie es ist, ohne Tasten und ohne Display.
Nichts umgesetzt. Nicht von selbst damit anfangen.

Falls es weitergeht: Bens Favorit ist **Variante B**, das runde Display **mit Touch**, Lautstärke und Stumm per Antippen.

## Zwei Varianten

- **A – Tasten:** alles ab „Kurz“. Ben (28.12.2026): im Hinterkopf behalten, der Einbau ist ihm aber zu aufwendig.
- **B – rundes Touch-Display in der Deckelmitte:** Bens Vorschlag, nächster Abschnitt.
- **Mischung:** Display für Lautstärke, Uhr und Timer, dazu nur der Stößel für die eingebaute Stummtaste. Der braucht keine
  Drähte und kein Löten.

## Variante B: Display im Deckel

![Entwurf: rundes Touch-Display versenkt im Deckel, mit Schnitt](hardware/entwurf_display.png)

[Waveshare 1.28inch Touch LCD](https://www.waveshare.com/1.28inch-touch-lcd.htm): 240 × 240 Punkte, Bild Ø 32,4 mm, Modul
Ø 38,5 mm (39,9 mm mit der Lasche), 4 Gewinde M2. Bild über SPI (GC9A01), Berührung über I²C (CST816S).

**Beim Kauf achten auf:** „Touch“ und **CST816S** in der Beschreibung, dazu die Anschlüsse TP_SDA, TP_SCL, TP_INT und TP_RST.
Viele gleich aussehende Module mit GC9A01 haben nur 7 Stifte (RST, CS, DC, SDA, SCL, GND, VCC) und **keinen Touch**. `LCD_BL`
sollte auch dabei sein, sonst lässt sich das Display nachts wohl nicht dimmen. Andere Module haben andere Maße als hier.

**Aufbau nach Bens Skizze (28.12.2026):** Das Display liegt bündig in einer Wanne im Deckel, ein aufgesetzter Ring
(Ø 46 mm, 1 mm hoch) verdeckt die Kante. Eingesetzt wird es von oben, so kommt man später wieder heran.

- **Höhe:** Unter dem Display liegt die Mikrofonplatine (Ø 99 mm). Mit **geschätzt** 9 mm Bautiefe samt Stecker (Waveshare
  nennt sie nicht) braucht es 8 mm zwischen Deckel und Platine, bisher ist es 1 mm. Das Gehäuse wird 94 statt 87 mm hoch.
  Am Modell geprüft: keine Kollision. In der Wanne fehlt noch die Aussparung für die Lasche des Displays.
- **Kabel:** 13 Adern, durch die 8 mm Luft nach hinten und am Platinenrand hinunter (7 mm Platz).
- **Nachteil LED-Ring:** Er liegt dann 8 mm unter dem Gitter und schimmert nur schwach durch. Den Zustand (hört zu, denkt,
  stumm) zeigt deshalb das Display. Größere Löcher über dem Ring helfen zusätzlich.
- **Nachteil Mikrofone:** Auch sie liegen tiefer. Drei zusätzliche Lochreihen auf ihrer Höhe halten den Raum offen. Ob Wake
  Word und Richtungserkennung leiden, muss eine Probe zeigen (Schritt 4).
- **Ausweg,** falls die Probe schlecht ausfällt: Platine oben lassen und nur die Mitte des Deckels als 6 mm hohen Sockel
  anheben. Gleiche Gesamthöhe, LED-Ring und Mikrofone bleiben direkt unter dem Gitter, das Display steht dafür vor.
- **Anschluss:** 40-polige Leiste des CM4-NANO, mit 3,3 V. Pins laut Waveshare: BCM 8, 9, 10, 11, 25, 27, 18 (Bild) und
  2, 3, 4, 17 (Berührung). Das Projekt nutzt bisher keinen davon. SPI und I²C einschalten.
- **Knackpunkt:** die Stiftleiste. Sie sitzt mitten auf dem CM4-NANO, auf der Seite mit den Buchsen, nicht auf der Seite des
  CM4. Aufgesteckte Kabelbuchsen brauchen dort Höhe, die Dome sind nur 5 mm hoch. Am Gerät nachsehen; sonst höhere Dome.
- **Flachbandanschlüsse des CM4-NANO** helfen nicht: CSI ist ein Kamera-Eingang, DSI (nur NANO-B und -C) passt nicht zu einem
  SPI-Display. Runde DSI-Displays gibt es bei Waveshare ab 3,4 Zoll, das verdeckt den LED-Ring.
- **Ausweichlösung, falls die Stiftleiste nicht erreichbar ist:** [Seeed Round Display for
  XIAO](https://wiki.seeedstudio.com/get_start_round_display/) (1,28 Zoll, 240 × 240, Touch, Ø 39 mm) mit einem XIAO ESP32.
  Der kleine Rechner sitzt hinten auf dem Display und spricht per WLAN oder USB mit dem Pi, bei WLAN reichen zwei Drähte für
  den Strom. Dafür tiefer (Maß nicht angegeben), zusätzliche Kosten und eine eigene Firmware, die gepflegt werden muss.
- **Rote Stumm-Leuchte der Platine** (r ≈ 15 mm) verschwindet unter dem Display. Stumm zeigt dann das Display.

**Bedienung:** Uhr, Datum und laufender Timer. Antippen zeigt Lautstärke (− / +) und Mikrofon. Klingelt ein Timer, stoppt
jedes Antippen. Nachts dunkel oder aus.

**Stumm per Display** macht zuerst nur die Software: Der Assistent verwirft den Ton (`Assistent.mikrofon_schalten`, seit
02.01.2027 für die Knöpfe in Webinterface und App). Das geht auch mit dem Tascam. Hängt die Software, reagiert der Knopf nicht. Ob sich die XVF3800
zusätzlich per USB stumm schalten lässt, zeigt Schritt 1 unten.

**Schritte B**

1. Display einzeln am Pi anschließen, Beispielprogramm von Waveshare laufen lassen. Bautiefe, Stecker und Stiftleiste messen.
2. Software: neue Datei `assistent/display.py`, SPI und I²C injizierbar, Bild nur bei Änderung neu zeichnen, schwere Pakete
   erst laden, wenn das Display eingeschaltet ist (`display.aktiv: false` als Standard). Speicher und Last auf dem CM4 messen.
3. Deckel mit Wanne, Ring, Lochreihen und Kabelweg; `passung.py` erweitern, `pruefen.py` „ALLE OK“. Zuerst nur die Mitte
   als Probe drucken.
4. Mit eingebautem Display prüfen: Wake Word und Richtungserkennung so gut wie vorher?
5. Einrichtungsskript für SPI/I²C (mehrfach ausführbar) und Doku.

## Kurz (Variante A)

- **Stumm:** Die reSpeaker XVF3800 hat schon eine Stummtaste und eine rote Leuchte. Das Gehäuse verdeckt die Taste nur.
  Nötig sind ein gedruckter Stößel durch die Wand und etwas Software, damit der Assistent vom Stummschalten weiß.
- **Lauter/leiser:** zwei Taster, angelötet an freie Eingänge der XVF3800. Der Pi liest sie über dasselbe USB-Kabel.

## So könnte es aussehen (Variante A)

![Entwurf: Gehäuse mit Stumm, leiser und lauter](hardware/entwurf_tasten.png)

Gerendert aus dem Modell `gehaeuse_cm4/d118`, die Tasten sind nur ins Bild eingesetzt. Tasten Ø 7,4 mm (Stumm) und
Ø 6,4 mm. Wie hell die LEDs durch das Lochgitter scheinen, ist geschätzt.

## Was die XVF3800 mitbringt

Quellen: [Seeed-Wiki](https://wiki.seeedstudio.com/respeaker_xvf3800_introduction/) und
[`xvf_host.py`](https://github.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/blob/master/python_control/xvf_host.py).

| Teil | Lage | Anschluss |
|---|---|---|
| Stummtaste | Unterseite, am Platinenrand, drückt **nach außen**; 90° neben der USB-C-Buchse | `X1D09`, gedrückt = low |
| rote Stumm-Leuchte | Oberseite, nahe der Mitte | `X0D30`, high = stumm |
| Reset-Taste | gegenüber der Stummtaste | **nicht** nach außen führen |
| freie Eingänge | Stiftleiste auf der Platine | `X1D13`, `X1D34`, dazu `GND` und `VDDIO` |

- Das Stummschalten macht die Firmware der XVF3800, nicht der Pi. Es wirkt also auch, wenn der Assistent hängt. Ob die
  Mikrofone dabei auch elektrisch getrennt werden, sagt Seeed nicht.
- Der Pi liest über USB den Stummzustand (`GPO_READ_VALUES`, 20/0) und die Eingänge (`GPI_READ_VALUES`, 36/0). Kurze
  Drücke merkt sich die Platine bis zum Abholen (`GPI_EVENT_PENDING_ALL`, 36/7).
- Wird die Stummtaste beim Einschalten gehalten, startet die Platine im Wartungsmodus. Der Stößel darf deshalb nie klemmen.

## Bedienung

| Taste | kurz | halten |
|---|---|---|
| Stumm | Mikrofon aus/an | – |
| lauter / leiser | ein Schritt (`musik.schritt`, 10 %) | läuft weiter |
| jede Taste, wenn ein Timer klingelt | stoppt das Klingeln | – |

- Lauter/leiser gilt wie beim Sprachbefehl der Musik, wenn welche läuft, sonst der Stimme. Bei der Stimme kommt ein kurzer Ton.
- **Stumm:** LED-Ring rot (gibt es schon, `Assistent.mikrofon_schalten`). Eine laufende Aufnahme und das
  Nachfrage-Fenster enden sofort. Timer, Musik, App und Webinterface laufen weiter.
- Der Timer-Punkt ist wichtig: Stumm hört das Gerät das Wake Word nicht, ein Timer würde sonst bis zu 10 Minuten klingeln.

## Tasten oder Touchscreen?

| | Tasten | Touchscreen |
|---|---|---|
| Blind und im Dunkeln bedienbar | ja | nein |
| Stumm, auch wenn die Software hängt | ja | nein |
| Platz | in der Seitenwand | in der Deckelmitte, Gehäuse 7 mm höher |
| Aufwand | Stößel, 2 Taster, etwa 4 Drähte | Display stecken, 13 Adern verlegen; mehr Software |
| Mehrwert | – | Uhr, Timer, laufender Titel |

**Bens Favorit:** Touchscreen (siehe oben). Der Stößel für die echte Stummtaste bleibt als Ergänzung möglich, er kostet nur ein
Druckteil.

## Gehäuse (Variante A)

Gerechnet für `gehaeuse_cm4/d118`. Die Winkel stammen vom Produktfoto, auf ein paar Grad genau.

- **Heute** nimmt `passung.py` die USB-C-Buchse bei 0° an. Dann liegt die Stummtaste bei 91°, genau hinter dem Schraubdom bei 90°.
- **Neu:** XVF3800 um 90° drehen, USB-C bei 270°. Die Stummtaste liegt dann bei 0°, also **vorn, gegenüber dem Netzkabel**.
  Am engsten wird es zwischen Lautsprecherstecker und Dom bei 330° (rund 10 mm, Mitte zu Mitte).
- **Stößel** (neues Teil `6_stoessel.stl`): Von der Platine bis zur Außenwand sind es rund 9 mm. Ein Kragen innen hält ihn
  fest, etwas Spiel verhindert das Klemmen.
- **Leiser und lauter** rechts daneben, bei etwa 20° und 38°, auf gleicher Höhe. Innen sind dort 7 mm Platz, das reicht für
  flache Taster in einer gedruckten Halterung.
- Das Lochband im Deckelrand bekommt um die Tasten ein geschlossenes Feld. Symbole auf den Tasten, Stumm
  größer und weiter vorstehend, damit man es fühlt.
- Alle drei Deckel-Varianten ändern sich. `gehaeuse_pi5` und `d131` haben die Dome an denselben Winkeln; dort nur, falls Ben sie braucht.

## Schritte (Variante A)

1. **Platine auf dem Tisch messen** (braucht die XVF3800, ändert nichts am Assistenten).
   Firmware-Version; Stummzustand und Eingänge lesen; kommt bei Stumm wirklich Stille über USB; bleibt Stumm nach
   Stromausfall; lässt sich Stumm auch per USB setzen; Spannung an `VDDIO`. Mit dem Messschieber: Lage, Höhe und Hub der Taste.
2. **Software Stumm.** Neue Datei `assistent/tasten.py`: fragt die Platine etwa zehnmal pro Sekunde ab, USB-Zugriff
   injizierbar und mit `leds.py` geteilt. Dazu Verhalten in `__main__.py`, `mikrofon_an` in `/zustand` und Anzeige im
   Webinterface gibt es schon. Ohne XVF3800 (heute Tascam) passiert nichts.
3. **Gehäuse Stumm.** Platine drehen, Stößel, geschlossenes Feld; `passung.py` um Taste und Stößel erweitern; `pruefen.py`
   muss „ALLE OK“ melden. Zuerst nur ein Ringstück als Probe drucken.
4. **Lauter/leiser.** Zwei Taster gegen `GND` an `X1D13` und `X1D34`, je ein Widerstand (10 kΩ) nach `VDDIO`, weil die
   Eingänge offen sind. Drähte flach löten: Unter der Platinenmitte sind nur 4 mm Luft. Dann Software und Halterung.
5. **Doku:** `ANLEITUNG.md`, `HARDWARE.md`, `KONFIGURATION.md`, `FUNKTIONEN.md`, `API.md`.

Einstellung (Standard passt, Ben muss nichts eintragen): `tasten.aktiv: true`.

**Tests ohne Hardware:** stumm während Aufnahme, Antwort und Nachfrage; Timer stoppen; halten; Musik oder Stimme;
Platine abgezogen und wieder da; keine XVF3800 vorhanden.

## Offen

- Ist die XVF3800 schon da, und ist ein Deckel schon gedruckt? Schritt 3 braucht einen neuen Deckel.
- Reicht Stumm am Gerät, oder auch in App und Webinterface? Geht nur, wenn sich Stumm in Schritt 1 per USB setzen lässt.
  Vorschlag: aus der Ferne nur **aus**schalten, einschalten nur am Gerät.
