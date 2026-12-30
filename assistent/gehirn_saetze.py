"""Gesprochene Sätze verstehen, ohne KI: Auftrag, Frage, Bedingung, Einwand, Radiosender und passende Werkzeuge."""
from __future__ import annotations

import re

from . import radio

# Fragen, bei denen das Modell die aktuelle Lautstärke kennen muss ("etwas lauter" = jetzt + 10)
_LAUTSTAERKE_FRAGE = re.compile(r"laut|leise|ton\b|volume", re.IGNORECASE)

# „Wenn es regnet, mach die Rollos zu“: Nach dem Nachsehen kann Nichtstun richtig sein
_BEDINGT = re.compile(r"\b(wenn|falls|sofern|solange|je nach\w*|nur bei)\b|\bob\b.*\bdann\b", re.IGNORECASE)
# „Such im Netz, was passiert, wenn man …“ ist eine Wissensfrage und keine Bedingung
_KEINE_BEDINGUNG = re.compile(r"\b(was|wie|warum|wieso|weshalb)\b[^.]*\bwenn\b(?!.*\bdann\b)", re.IGNORECASE)

# Behauptet eine Antwort, es sei etwas geschaltet? Und gibt sie zu, dass es nicht ging?
_BEHAUPTET = re.compile(r"\b(erledigt|fertig|\w*geschaltet|\w*gestellt|\w*gemacht|ich (stell|schalt|setz|mach|dimm)e?)\b", re.IGNORECASE)
_ZUGEGEBEN = re.compile(r"\b(nichts|nicht|kein\w*)\b", re.IGNORECASE)


def rueckfrage(text: str) -> bool:
    """Endet mit einer Frage, auch wenn danach noch ein Satz kommt: „Willst du es trotzdem? Dann sag einfach Ja.“"""
    return bool(re.search(r"\?[^?]{0,120}$", text.strip()))


def bedingt(text: str) -> bool:
    """„Wenn das Licht an ist, dann such …“: eins nach dem anderen, und nach dem Nachsehen wird nichts erzwungen."""
    return bool(_BEDINGT.search(text)) and not _KEINE_BEDINGUNG.search(text)


_BILD_NUTZEN = re.compile(r"\b(beschreib\w*|erklär\w*|erkenn\w*|passend\w*|farben?|sag|vergleich\w*|zu sehen|drauf|darauf)\b", re.IGNORECASE)

# Steckt in dem Satz auch eine Frage oder Bitte um Auskunft, reicht ein Ton nicht
_AUSKUNFT = re.compile(r"\b(wie|was|wann|warum|wieso|wo|wer|welche\w*|ob|sag\w*|erzähl\w*|erklär\w*)\b", re.IGNORECASE)
# Mehrere Wünsche in einem Satz: erst nach der zweiten Aktion aufhören, sonst geht die zweite verloren
_MEHRTEILIG = re.compile(r"\b(und|außerdem|sowie|dann|danach)\b|,", re.IGNORECASE)
_FAKT_JA = re.compile(
    r"\b(wer (ist|war|sind|waren|hat|hatte|wurde|spielt|spielte|gewann|gewinnt|regiert|leitet|erfand|schrieb)"
    r"|wann (wurde|wurden|wird|werden|ist|sind|war|hat|hatte|fand|findet|kam|kommt|starb|beginnt|begann|endet"
    r"|erschien|spielt|gibt|öffnet|schließt|fährt)"
    r"|nächste[nrs]? (mal|ziehung|spiel|termin|feiertag|rennen|folge)|lotto\w*|ziehung|gezogen|öffnungszeit\w*"
    r"|geboren|gestorben|verstorben|lebt\b.{0,40}\bnoch|wie alt (ist|war|wurde|wird)|in welchem jahr|seit wann"
    r"|welches jahr|wie viele|wie viel|wie hoch|wie groß|wie lang|wie weit|wie schwer|wie schnell|wie tief"
    r"|einwohner|ergebnis|gewonnen|kostet|preis)\b", re.IGNORECASE)
_FAKT_NEIN = re.compile(
    r"\b(wie viel uhr (ist es|haben wir)|wie spät (ist es|haben wir)|welche uhrzeit (ist es|haben wir)|timer|wecker|erinner\w*|einkaufsliste|liste|wetter|regen|regn\w*|schnee\w*|(ge)?schnei(en|t|te)|grad|temperatur|warm|kalt"
    r"|sonne|sonnig|gewitter\w*|niesel\w*|nebel\w*|frost\w*|glätte|glatt\w*|hagel\w*|heiß|kühl|stürm\w*|sturm\w*|bewölkt|wolke\w*|regenschirm|schirm|jacke"
    r"|licht|lampe|heizung|rollo\w*|strom|watt|überschuss|wäsche|waschen|lautstärke|leiser|lauter|notiz\w*"
    # Fragen ums eigene Haus („Wann wurde die Tür geöffnet?“) gehören zu Home Assistant, nicht ins Netz
    r"|\w*zimmer|büro|küche|bad|flur|keller|garage|garten|terrasse|\w*tür(en)?|\w*fenster|(garagen|hof|garten)?tor|steckdose\w*|schalter|\w*lampe\w*|(decken|steh|nacht)licht"
    r"|eben|gerade|vorhin|heute früh"
    r"|ich|mich|mir|wir|uns|unser\w*)\b"
    r"|\d+\s*(mal|plus|minus|geteilt|durch|hoch|[-+*/x])\s*\d+"
    r"|\bwie viel (ist|sind|macht|ergibt)\b.{0,30}\b(mal|plus|minus|geteilt|durch|hoch)\b", re.IGNORECASE)


# Fragen nach Aktuellem, die eine Websuche brauchen (für lokal.denken: websuche) – zusätzlich zu Suchaufträgen
# („such mir …“, „im Internet“) und Faktenfragen
_AKTUELL = re.compile(r"\b(neu(es|igkeit\w*|ste\w*)|aktuell\w*|nachricht\w*|news|schlagzeile\w*|rezept\w*"
                      r"|preis\w*|kostet|öffnungszeit\w*|ergebnis(se)? (von|vom|der|des)|spielstand)\b",
                      re.IGNORECASE)


def faktenfrage(text: str) -> bool:
    """Grob: Geht es um Personen, Daten oder Zahlen aus der Welt (→ erst suchen)?"""
    return bool(_FAKT_JA.search(text)) and not _FAKT_NEIN.search(text)


# „Moment, ich schau nach.“, „ich suche den genauen Zeitraum“, „Ich werde das nachschauen“ – nicht „Soll ich nachschauen?“ und nicht
# „ich konnte das nicht nachschauen“. Eine Zeile „websuche anfrage=…“ ist ein missglückter Aufruf (Nemotron, 30.12.2026)
_ANGEKUENDIGT = re.compile(
    r"\bich\b(?![^.!?\n]{0,30}\b(kann|konnte|könnte|habe|hab|soll|sollte)\b)[^.!?\n]{0,30}?\b(schau|guck|seh)e?\b[^.!?\n]{0,40}?\bnach\b"
    r"|\b(schau|guck|seh)e? ich\b[^.!?\n]{0,40}?\bnach\b"
    r"|\bich (such|google|recherchier)e?\b|\b(such|google|recherchier)e? ich\b"
    r"|\b(ich werde|ich will|lass mich|ich muss)\b[^.!?\n]{0,40}?\b(nachschauen|nachsehen|nachschlagen|suchen|recherchieren)\b"
    r"|^\W*websuche\b", re.IGNORECASE | re.MULTILINE)


def suche_angekuendigt(text: str, fertig: bool = True) -> int | None:
    """Sagt der Text, dass gleich nachgeschaut wird? → Stelle hinter diesem Satz, sonst None. fertig=False: Der Text wächst noch,
    zählt also erst, wenn der Satz zu Ende ist. Eine Rückfrage („Schau ich danach?“) ist keine Ankündigung."""
    for m in _ANGEKUENDIGT.finditer(text):
        ende = re.compile(r"[.!?:…]+(?=\s|$)|\n").search(text, m.end())
        if ende is None:
            return len(text) if fertig else None
        if "?" not in ende.group():
            return ende.end()
    return None


# Auch „Bürolicht“ und „Küchenrollo“, aber nicht „veröffentlicht“ und „Pflicht“
_LICHT = (r"(?!(?:ge)?schlicht|\w*pflicht|\w*(?:öffent|mög|deut|heim|wirk|herr)licht)\w*(?:licht\w*|lampe\w*|leuchte\w*)")
SCHALT_AUFTRAG = ("smarthome_schalten", "aktion_planen")

# „Stop“, während ein Timer klingelt, meint das Klingeln und nicht die Musik (28.12.2026)
NUR_STOPP = re.compile(
    r"^\W*((bitte|jetzt|ok|okay|ja)\W+)*((mach|schalt|stell|stopp?|beende)\w*\s+)?((den|das|der)\s+)?((timer|wecker|alarm|klingeln|piepen|bimmeln|gebimmel|geklingel|gepiepe)\W*)?"
    r"(stopp?|stoppen|aus|ab|halt|ruhe|genug|schluss|still|beenden|ausschalten|ausmachen|hör auf|aufhören)?(\W+zu\W+(klingeln|piepen|bimmeln))?(\W+(bitte|jetzt|danke|timer|wecker))*\W*$",
    re.IGNORECASE)

# Aufträge, die ohne Werkzeugaufruf nicht erledigt sein können. Kleine Modelle sagen sonst "Steht auf der Liste."
# und haben nichts getan, oder erfinden Nachrichten, statt zu suchen.
# (Muster, Werkzeuge – eines davon muss aufgerufen sein, gilt auch für Sätze in Frageform)
_FRAGE = re.compile(r"\?\s*$|^\s*(ist|sind|brennt|brennen|leuchtet|was|wie|welche\w*|steht|stehen|hab\w*|gibt)\b",
                    re.IGNORECASE)
# Einwand oder Wieso-Frage („wieso …“, „aber du hast nur 90 g …“): keine erzwungene Werkzeugwahl; eine echte Frage
# („Wie wird das Wetter morgen?“): nur nachschauende Werkzeuge (siehe _kandidaten). Höfliche Aufträge („Kannst du das
# Licht ausmachen?“) zählen nicht als Frage.
_EINWAND = re.compile(r"^\s*(wieso|warum|weshalb|stimmt|aber|echt|wirklich)\b|\baber du\b|\bdu hast\b"
                      r"|\b(falsch|fehler|verwechselt|unterscheid\w*)\b", re.IGNORECASE)
_HOEFLICH = re.compile(r"^\s*(kannst|könntest|würdest|magst|kann|bitte|mach|setz|schreib|nimm|schalt)\w*\b",
                       re.IGNORECASE)


def einwand(text: str) -> bool:
    return bool(_EINWAND.search(text))


def nur_frage(text: str) -> bool:
    return bool(_FRAGE.search(text)) and not _HOEFLICH.match(text)


# Was die erzwungene Werkzeugwahl nie wählen darf: Sie rät aus einem einzelnen Satz, ohne den Verlauf. Aus „im Rezept
# steht 100g Zucker, aber du hast nur 90g auf die Liste gesetzt“ wurde einkaufsliste_entfernen – der Zucker war weg
# (SmolLM3, 20.12.2026). Ausdrückliche Aufträge („nimm Zucker von der Liste“) ruft das Modell selbst auf.
NICHT_ERZWINGEN = {"einkaufsliste_entfernen", "einkaufsliste_leeren", "timer_loeschen", "notiz_loeschen",
                   "bluetooth_trennen"}

# Was als Video-Wunsch gilt (Auftrag, Werkzeugauswahl im Kompaktmodus, Videos aus der Websuche zeigen)
_VIDEO_WORT = (r"(videos?|clips?|filme?|film\b|dokus?\b|dokumentation\w*|reportage\w*|tutorials?|youtube"
               r"|mediathek|sendung\w*)")
# Für erzwungene Aufrufe enger („Such mir Filme mit Tom Hanks“ ist eher eine Websuche)
_VIDEO_AUFTRAG = r"(videos?|clips?|dokus?\b|dokumentation\w*|reportage\w*|tutorials?)"
VIDEO_WUNSCH = re.compile(rf"\b{_VIDEO_WORT}", re.IGNORECASE)

# „Kennst du eine gute Seite über Downhill?“, „Wo kann ich mich über Downhill informieren?“ – gewünscht ist eine Seite, nicht die Auskunft.
# Was hier nicht passt, entscheidet nach der Suche das Modell (GehirnBasis._seite_gewuenscht)
_SEITEN_WORT = (r"((web|internet)-?(seiten?|adressen?|auftritte?)|websites?|home-?pages?|links?|urls?|blogs?|(online-?|internet-?)?foren|"
                r"(online-?|internet-?)?forum|(online-?|internet-?)portale?|(online|web)-?shops?|"
                r"seiten?\s+(im\s+(internet|netz)|über|zu|zum|zur|für|mit|die|wo|auf\s+der))\b")
_SEITE_VERB = r"\b(such|find|kenn|empfiehl|empfehl|zeig|nenn|gib|schick|hast|hätte|brauch|welche)\w*\b"
_WO_NACHLESEN = (
    r"\bwo\s+(kann|könnte|finde|find|gibt|erfahre|erfahr|lese|steht)\b.{0,60}\b(informier\w*|nachles\w*|infos?|informationen|mehr\s+(über|zu)|"
    r"einlesen|schlau\w*\s*machen)\b"
    # „Ich würde mich gern zum Thema Imkern einlesen“, „was zum Nachlesen“ – nicht „kannst du mich informieren, wenn …“
    r"|\b(ich|man)\b.{0,60}\b(über|zu|zum|zur|in)\b.{0,40}\b(einlesen|nachlesen|informieren|schlau\s*machen)\b|\bzum\s+(nach|ein)lesen\b")
SEITE_GESUCHT = re.compile(rf"{_SEITE_VERB}.{{0,60}}?\b{_SEITEN_WORT}|{_WO_NACHLESEN}", re.IGNORECASE)
# „Google mal, wann die Sommerzeit beginnt“: Gewünscht ist die Auskunft. Ornith 9B hielt das für den Wunsch nach einer Seite (28.12.2026)
AUSKUNFT_GEFRAGT = re.compile(r"\b(wann|warum|wieso|weshalb|wie\s+(viele?|hoch|alt|lange?|weit|groß|spät|teuer|schnell|schwer|tief|breit|warm|kalt|oft))\b",
                              re.IGNORECASE)
# Dafür muss gesucht werden. „Schick mir den Link“ meint dagegen meist einen, der schon im Gespräch steht
_SEITE_SUCHEN = re.compile(rf"{_SEITE_VERB}.{{0,60}}?(?<!\bden )(?<!\bdie )(?<!\bder )(?<!\bzur )(?<!\bdiese )\b{_SEITEN_WORT}|{_WO_NACHLESEN}",
                           re.IGNORECASE)

AUFTRAEGE = [
    (re.compile(r"\b(auf|in|zur)\s+(die\s+|der\s+|meine\s+|unsere\s+)?einkaufsliste\b"
                r"|\beinkaufsliste\b.{0,40}\b(setz|füg|schreib|pack|trag|nimm)\w*", re.IGNORECASE),
     ("einkaufsliste_hinzufuegen",), False),
    # nur echte Suchaufträge – "Ich suche mein Handy" ist keiner
    (re.compile(r"\b(google\w*|recherchier\w*)\b|\bim (internet|netz)\b|^\W*(bitte\s+)?such\w*\b"
                r"|\bsuch\w*\s+(mir|uns|mal|bitte|nach)\b|\bkannst du\b.*\bsuchen\b", re.IGNORECASE),
     ("websuche", "webseite_lesen"), True),
    (_SEITE_SUCHEN, ("websuche", "webseite_lesen"), True),
    (re.compile(rf"\b({_LICHT}|\w*steckdose\w*|\w*rollos?|\w*roll?l(?:aden|äden))\b.*\b(an|aus|auf|zu|hoch|runter|ein|einschalten|ausschalten|anmachen"
                r"|ausmachen|anschalten|dimm\w*|heller|dunkler)\b"
                rf"|\b(schalt\w*|mach\w*|dimm\w*)\b.*\b{_LICHT}\b", re.IGNORECASE),
     SCHALT_AUFTRAG, False),
    # nur in App und Web-Chat (dort gibt es video_zeigen); vor den Bildern: „Zeig mir ein Video …“
    # Log 21.12.2026: „Kannst du mir eine Dokumentation raussuchen …“ und „ich kann das Video nicht sehen, kannst du mir
    # das hier in den Chat posten“ – beides ohne Aufruf beantwortet („ich bin ein Textassistent“)
    (re.compile(rf"\b(zeig|such|find|poste?|schick|send|gib|hol)\w*\b.{{0,50}}\b{_VIDEO_AUFTRAG}"
                rf"|\b{_VIDEO_AUFTRAG}.{{0,60}}\b(hier\s*rein|hier\s+im\s+chat|in\s+den\s+chat|poste?n?|schick\w*"
                rf"|zeig\w*|\w*such\w*|\w*find\w*)\b"
                rf"|\b(videos?|dokus?)\s+(von|vom|über|zu|zum|zur|wie)\b", re.IGNORECASE), ("video_zeigen",), True),
    # nur in der App (dort gibt es bild_suchen): SmolLM3 schrieb sonst "[Hier erscheinen Bilder …]"
    (re.compile(r"\bzeig\w*\b.{0,30}\b(bild|bilder|foto|fotos)\b|\b(bild|bilder|foto|fotos)\s+(von|vom|der|des)\b"
                r"|\bwie (sieht|sehen)\b.+\baus\b", re.IGNORECASE), ("bild_suchen",), True),
    # Musik: Nemotron E4B sagte „ich spiele dir The Prodigy an“ und rief nichts auf (19.12.2026)
    (re.compile(r"^\W*((bitte|jetzt|mal|doch)\s+)*spiel\w*\b"
                r"|\bstarte?\b.{0,15}\b(musik|lied|song|album|playlist|radio)\b"
                r"|\b(musik|lied|song|album|playlist)\b.{0,20}\b(an|abspielen|starten|spielen)\s*[.!]*$"
                # enger als bei Musik: „das Radio im Bad an“ kann ein Gerät meinen
                r"|\bradio(\s+(bitte|mal|wieder|jetzt))*\s+(an|ein|anmachen|einschalten|anschalten|hören)\s*(bitte)?\s*[.!]*$",
                re.IGNORECASE),
     ("musik_abspielen", "aktion_planen"), False),
    (re.compile(r"\b(nächste[snr]?|vorherige[snr]?|letzte[snr]?|andere[nr]?)\s+(lied|song|titel|track|(radio)?sender)\b"
                r"|\b(musik|radio)\b.{0,15}\b(aus|stopp\w*|anhalten|pausier\w*|lauter|leiser|weiter)\b"
                r"|^\W*(pause|weiter|stopp?|lauter|leiser)\W*$", re.IGNORECASE),
     ("musik_steuern", "musik_abspielen", "lautstaerke_setzen", "aktion_planen"), False),
]

_BILD_FUELLWOERTER = re.compile(
    r"^\s*(kannst du |bitte )?(zeig\w*|such\w*)?\s*(mir|uns)?\s*(mal )?(bitte )?(ein paar |einige |ein |eine |"
    r"mehrere )?(bilder|bild|fotos|foto)?\s*(von|vom|von der|von dem|der|des)?\s*(einem|einer|einen|eine|ein)?\s*"
    r"|^\s*wie (sieht|sehen)\s+|\s+(aus|zeigen)\s*\??\s*$|[?.!]+\s*$", re.IGNORECASE)


# Füllwörter einer Video-Bitte – übrig bleibt das Thema („wie so ein fetter Airbus gebaut wird“)
_VIDEO_FUELLWOERTER = re.compile(
    r"\b(kannst|könntest|du|mir|uns|mal|bitte|doch|nee|nein|ja|okay|ok|dann|noch|ein|eine|einen|einem|einer"
    r"|paar|einige|mehrere|irgendwelche|so|oder so|\w*such\w*|zeig\w*|\w*find\w*|gib|hol|schick\w*|post\w*|send\w*"
    r"|videos?|clips?|filme?|dokus?|dokumentation(en)?|reportagen?|tutorials?|von|vom|über|zu|zum|zur|der|des|dem"
    r"|im internet|im netz|raus|heraus)\b|[?.!,]+", re.IGNORECASE)


def video_suchbegriff(frage: str) -> str:
    """"Zeig mir ein Video, wie man Brot backt" → "wie man Brot backt". Leer bei Rückbezug („das Video“, „hier
    rein“, „von vorhin“): Gemeint ist ein Treffer aus der Unterhaltung, nichts Neues zu suchen."""
    if _RUECKBEZUG.search(frage):
        return ""
    begriff = " ".join(_VIDEO_FUELLWOERTER.sub(" ", frage).split())
    return begriff if len(begriff) >= 3 else ""


_RUECKBEZUG = re.compile(r"\b(das|dieses|den|dem|die|diese)\s+(video|doku\w*|clip|film)\b|\bhier\s*rein\b|\bin den chat\b"
                         r"|\bhier\s+im\s+chat\b|\b(vorhin|eben|gerade)\b", re.IGNORECASE)


def bild_suchbegriff(frage: str) -> str:
    """"Zeig mir Fotos vom Eiffelturm bei Nacht" → "Eiffelturm bei Nacht" (Notweg, wenn das Modell nicht sucht)."""
    begriff = _BILD_FUELLWOERTER.sub("", frage).strip()
    begriff = re.sub(r"^(ein|eine|einen|der|die|das)\s+", "", begriff, flags=re.IGNORECASE)
    return begriff or frage.strip()


_SUCH_FUELLWOERTER = [
    (re.compile(r"\b(was gibt es|was gibt's|gibt es was) (neues|aktuelles)\b", re.IGNORECASE), "Neuigkeiten"),
    (re.compile(r"\bund (fass|setz|schreib|pack|trag|füg|sag|lies|erzähl|nenn)\w*[^.?!]*", re.IGNORECASE), ""),
    (re.compile(r"\b(such\w*|google\w*|recherchier\w*|schau\w* nach|mir|bitte|mal|doch|kannst du|nach)\b",
                re.IGNORECASE), ""),
    (re.compile(r"\bim (internet|netz)\b|\bonline\b", re.IGNORECASE), ""),
    (re.compile(r"[?.!,]+"), " "),
]


def such_begriff(frage: str) -> str:
    """"Suche mir im Internet ein Rezept für Apfelkuchen und setze …" → "ein Rezept für Apfelkuchen"."""
    t = frage
    for muster, ersatz in _SUCH_FUELLWOERTER:
        t = muster.sub(ersatz, t)
    return " ".join(t.split()) or frage.strip()


# Notweg: Ruft das Modell auch nach der Erinnerung nichts auf, macht das Gehirn den Aufruf selbst – soweit sich die
# Angaben aus dem Satz ablesen lassen (Home Assistant Assist versteht "Licht im Büro an" selbst). Die Einkaufsliste
# hat keinen Notweg: welche Artikel, weiß nur das Modell.
NOTWEG = {"smarthome_schalten", "websuche", "bild_suchen", "video_zeigen"}


def notweg_name(auftrag: tuple) -> str:
    return auftrag[0] if auftrag[0] in NOTWEG else ""


# Was nach dem Namen eines Senders (im_satz) ein Auftrag ist: „SWR3 an“, „ich will 1LIVE hören“, „schalt auf SWR1 um“
_SENDER_AUS = re.compile(r"\baus\W*(bitte)?\W*$|\b(ausschalten|ausmachen|stopp\w*|lauter|leiser|pausier\w*)\b", re.IGNORECASE)
_SENDER_AN = re.compile(r"\b(an|ein)\W*(bitte)?\W*$|\b(spiel\w*|starte?|hören|einschalten|anmachen|anschalten|abspielen|wechsel\w*|wechsle"
                        r"|schalt\w*|mach\w*|stell\w*|lass)\b", re.IGNORECASE)


# „Mach das Radio im Bad an“ meint ein anderes Gerät. Ornith startete darauf das Internetradio (25.12.2026)
_RADIO_WOANDERS = re.compile(r"\bradio\s+(im|in der|in)\s+(?!wohnzimmer)\w*(zimmer|bad|küche|büro|keller|flur|garage|garten|werkstatt"
                             r"|dachboden|terrasse|balkon)\b", re.IGNORECASE)
_SPAETER = re.compile(r"\b(später|nachher|gleich|morgen\w*|heute|übermorgen|sobald|wenn|falls|bevor|nach|um\s+(\d|halb|viertel|\w+\s+uhr)"
                      r"|uhr|stunden?|minuten?|sekunden?|in\s+(\d+|eine[rmn]?|zwei|drei|fünf|zehn))\b", re.IGNORECASE)
# Musik ohne jeden Wunsch („Spiel Musik“, „Mach bitte Musik an“): Zufall, ohne nachzufragen
_NUR_MUSIK = re.compile(r"^\W*((bitte|jetzt|mal|doch)\s+)*(spiel\w*|mach\w*|starte?)(\s+(bitte|mal|doch|jetzt|etwas|ein bisschen|die))*"
                        r"\s+musik(\s+(bitte|an|ab))*\W*$", re.IGNORECASE)


def sender_auftrag(text: str, sender: list[dict]) -> tuple | None:
    """Der Satz nennt einen eingetragenen Sender: Was soll damit geschehen? Es zählt nur der Satzteil mit dem Sender
    („Licht aus und SWR3 an“)."""
    teile = re.split(r"[,;]|\b(?:und|dann|danach)\b", text, flags=re.IGNORECASE)
    text = next((t for t in teile if radio.im_satz(t, sender)), text)
    if _SENDER_AUS.search(text):
        return "musik_steuern", "musik_abspielen", "lautstaerke_setzen", "aktion_planen"
    return ("musik_abspielen", "aktion_planen") if _SENDER_AN.search(text) or len(text.split()) <= 3 else None


def notweg_aufruf(auftrag: tuple, frage: str) -> tuple[str, dict] | None:
    name = notweg_name(auftrag)
    if name == "smarthome_schalten":
        return name, {"satz": frage.strip()}
    if name == "websuche":
        return name, {"anfrage": such_begriff(frage)}
    if name == "bild_suchen":
        return name, {"anfrage": bild_suchbegriff(frage)}
    if name == "video_zeigen":
        begriff = video_suchbegriff(frage)
        return (name, {"anfrage": begriff}) if begriff else None
    return None


# Welche Werkzeuge ein kleines Modell zu sehen bekommt: Suche immer, der Rest nur, wenn die Frage danach klingt
WERKZEUG_GRUPPEN = [
    (None, ("websuche", "webseite_lesen")),
    (re.compile(rf"licht|lampe|leucht|schalt|heizung|thermostat|rollo|jalousie|steckdose|ventilator|szene|dimm|"
                rf"\b(an|aus|ein)\s*$|fernseher|tür|fenster|warm ist es (im|in der)", re.IGNORECASE),
     ("smarthome_schalten", "smarthome_frage", "smarthome_geraete")),
    (re.compile(r"\b(in|um|nach)\s+\d+|\bin (einer|einem|zwei|drei|zehn|fünf)\b|\bum \d|später|morgen früh",
                re.IGNORECASE), ("aktion_planen",)),
    (re.compile(r"einkauf|liste|zutat|besorg|kaufen", re.IGNORECASE),
     ("einkaufsliste_hinzufuegen", "einkaufsliste_entfernen", "einkaufsliste_anzeigen", "einkaufsliste_leeren")),
    (re.compile(r"timer|weck|erinner|stoppuhr|minuten|sekunden", re.IGNORECASE),
     ("timer_stellen", "timer_auflisten", "timer_loeschen")),
    # „wird es heute regnen“ passte nicht („regnen“ ≠ „regen“) – Nemotron E4B bekam nur die Websuche und las
    # veraltete Auszüge vor (Log 21.12.2026, 20:25). Deshalb Wortstämme statt einzelner Formen.
    # „schnei“ nur als schneien/schneit – „Zwiebeln schneiden“ ist kein Wetter.
    (re.compile(r"wetter|gewitter|regen|regn|schnee|schnei(?:en|te?)\b|sonne|sonnig|temperatur|grad|warm|kalt|wind|niesel|nebel|frost|glätte|glatt"
                r"|hagel|heiß|kühl|sturm|stürm|bewölk|wolke|schirm|jacke", re.IGNORECASE), ("wetter",)),
    (re.compile(r"euro|dollar|franken|pfund|kurs|währung|yen|kronen", re.IGNORECASE), ("wechselkurs",)),
    (re.compile(r"merk|notiz|vergiss", re.IGNORECASE), ("notiz_merken", "notiz_loeschen")),
    (re.compile(r"lauter|leiser|lautstärke", re.IGNORECASE), ("lautstaerke_setzen", "musik_steuern")),
    (re.compile(r"musik|radio|\bsender|lied|song|titel|album|playlist|\bspiel\w*|pause|weiter|nächste|vorherige|zurück|nochmal|"
                r"stopp|stop\b|\bhör\w*|läuft|mischen", re.IGNORECASE), ("musik_abspielen", "musik_steuern")),
    (re.compile(r"wäsche|waschmaschine|trockner|spülmaschine|solar|überschuss|strom|verbrauch|einspeis|\bspeis\w*\b.*\bein\b|watt",
                re.IGNORECASE),
     ("strom_ueberschuss_pruefen",)),
    (re.compile(r"bluetooth|koppl|box|lautsprecher|ausgabe|soundcore|kopfhörer", re.IGNORECASE),
     ("bluetooth_koppeln", "bluetooth_geraete", "bluetooth_trennen", "ausgabe_waehlen", "ausgaben_zeigen",
      "box_neu_koppeln")),
    (re.compile(r"bild|foto|zeig|aussehen|aussieht|\b(sieht|sehen)\b.+\baus\b", re.IGNORECASE), ("bild_suchen",)),
    (re.compile(r"video|clip|\bfilm|\bdoku|reportage|tutorial|sendung|youtube|mediathek|anschau|ansehen|\böffne|\blink"
                r"|\bpost|in den chat|hier rein", re.IGNORECASE), ("video_zeigen",)),
]


def werkzeuge_fuer(frage: str, alle: list[dict], schon_benutzt: set[str]) -> list[dict]:
    """Nur die Werkzeuge, deren Schlagwörter zur Frage (oder zum bisherigen Gespräch) passen: für die Absicherung bei
    kleinen Modellen (_kandidaten) und als Angebot, wenn lokal.werkzeug_filter an ist."""
    namen = set(schon_benutzt)
    for muster, gruppe in WERKZEUG_GRUPPEN:
        if muster is None or muster.search(frage):
            namen.update(gruppe)
    return [d for d in alle if d["name"] in namen]
