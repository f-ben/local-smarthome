package de.wohnzimmer.assistent.daten

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** Ein Titel aus der Musiksammlung auf dem NAS (wie ihn der Pi liefert). */
@Serializable
data class MusikTitel(
    val pfad: String,
    val kuenstler: String = "",
    val album: String = "",
    val titel: String = "",
    val nummer: Int = 0,
    val dauer: Double = 0.0,
) {
    /** Ohne Tag: der Dateiname ohne Endung. */
    val anzeige: String get() = titel.ifBlank { pfad.substringAfterLast('/').substringBeforeLast('.') }
}

@Serializable
data class MusikBibliothek(val titel: Int = 0, val listen: Int = 0, val laeuft: Boolean = false, val gelesen: Int = 0,
                           val fehler: String = "")

/** GET /api/app/musik – und die Antwort auf jeden Befehl. zustand: spielt | pause | gestoppt | aus. */
@Serializable
data class MusikStatus(
    val eingerichtet: Boolean = true,
    val zustand: String = "aus",
    val name: String = "",
    val position: Int = 0,
    val anzahl: Int = 0,
    val lautstaerke: Int = 0,
    val titel: MusikTitel? = null,
    @SerialName("zeit_s") val zeitS: Double? = null,
    @SerialName("dauer_s") val dauerS: Double? = null,
    val bibliothek: MusikBibliothek? = null,
    /** „radio“ oder „sammlung“: was läuft bzw. zuletzt lief. */
    val art: String = "sammlung",
    /** Gibt es eine Musiksammlung? Ein älterer Pi schickt das nicht – dort gibt es nur sie. */
    val sammlung: Boolean = true,
    val sender: LaufenderSender? = null,
    /** Beim Radio: was der Sender gerade spielt, falls er es mitschickt. */
    val laeuft: String = "",
    /** Was an einem Befehl nicht ging („Das war der letzte Titel.“); leer, wenn er geklappt hat. */
    val text: String = "",
) {
    val spielt: Boolean get() = zustand == "spielt"
    val hatTitel: Boolean get() = titel != null && zustand != "aus"
    val radio: Boolean get() = art == "radio" && sender != null
}

@Serializable
data class LaufenderSender(val id: String, val name: String = "")

/** Eine Radiostation; [id] vergibt der Pi (leer = neu). */
@Serializable
data class RadioSender(val id: String = "", val name: String = "", val url: String = "")

@Serializable
internal data class RadioListe(val sender: List<RadioSender> = emptyList())

@Serializable
internal data class RadioLoeschen(val loeschen: String)

@Serializable
data class MusikKuenstler(val name: String, val titel: Int = 0)

@Serializable
data class MusikAlbum(val name: String, val kuenstler: String = "", val titel: Int = 0)

/** GET /api/app/musik/suche?q=… */
@Serializable
data class MusikSuche(
    val kuenstler: List<MusikKuenstler> = emptyList(),
    val alben: List<MusikAlbum> = emptyList(),
    val titel: List<MusikTitel> = emptyList(),
    val listen: List<String> = emptyList(),
) {
    val leer: Boolean get() = kuenstler.isEmpty() && alben.isEmpty() && titel.isEmpty() && listen.isEmpty()
}

/** POST /api/app/musik – genau eines davon: aktion (+wert), suche (+art), album/kuenstler, liste, pfade (+start), radio (Kennung des Senders). */
@Serializable
data class MusikBefehl(
    val aktion: String? = null,
    val wert: Int? = null,
    val suche: String? = null,
    val art: String? = null,
    val album: String? = null,
    val kuenstler: String? = null,
    val liste: String? = null,
    val pfade: List<String>? = null,
    val start: Int? = null,
    val name: String? = null,
    val radio: String? = null,
)

/** Der Dialog „Sender bearbeiten“ bzw. „Sender hinzufügen“ ([sender] ohne id). */
data class SenderDialog(val sender: RadioSender, val fehler: String? = null, val speichert: Boolean = false) {
    val neu: Boolean get() = sender.id.isEmpty()
    val vollstaendig: Boolean get() = sender.name.isNotBlank() && sender.url.isNotBlank()
}

/** Der Finger zieht am Fortschrittsbalken: Ziel in Sekunden im Titel [pfad]. */
data class Stelle(val pfad: String, val sekunden: Double)

data class MusikZustand(
    val status: MusikStatus? = null,
    val laedt: Boolean = false,
    /** Ein Befehl ging nicht („Den Sender … erreiche ich gerade nicht.“) – bleibt stehen bis zum nächsten Befehl. */
    val fehler: String? = null,
    /** Der Pi antwortet gerade nicht; verschwindet von selbst, sobald er es wieder tut. */
    val ladeFehler: String? = null,
    val meldung: String? = null,
    val suche: String = "",
    val treffer: MusikSuche? = null,
    val sucht: Boolean = false,
    /** Während der Finger auf dem Regler ist: diese Lautstärke zeigen, nicht die vom Pi. */
    val lautstaerkeZiehen: Int? = null,
    /** Während der Finger auf dem Fortschrittsbalken ist: diese Stelle zeigen, nicht die vom Pi. */
    val stelleZiehen: Stelle? = null,
    /** Radiostationen; null = noch nicht geladen. */
    val sender: List<RadioSender>? = null,
    /** Kennung des Senders, auf den der Pi gerade noch wartet (bis etwa 8 s). */
    val verbindet: String? = null,
    val dialog: SenderDialog? = null,
)

object MusikLogik {
    /** Links/Rechts-Schalter: die gemerkte Stellung; ohne sie das, was läuft oder was es überhaupt gibt. */
    fun radioAnsicht(gemerkt: Boolean?, s: MusikStatus?): Boolean =
        gemerkt ?: (s != null && (s.radio || !s.eingerichtet || !s.sammlung))

    /** Unter dem Namen in der Senderliste: läuft er, verbindet er – sonst, woher er kommt. */
    fun senderZeile(sender: RadioSender, z: MusikZustand): String {
        return when {
            z.verbindet == sender.id -> "verbindet …"
            !senderAktiv(sender, z) -> rechner(sender.url)
            z.status?.spielt == true -> "läuft gerade"
            else -> "pausiert"
        }
    }

    /** Hervorgehoben in der Liste: läuft, ist pausiert oder verbindet gerade. */
    fun senderAktiv(sender: RadioSender, z: MusikZustand): Boolean {
        val s = z.status
        return z.verbindet == sender.id ||
            (s != null && s.radio && s.sender?.id == sender.id && s.zustand in listOf("spielt", "pause"))
    }

    /** „https://wdr.example:8000/live.mp3?x=1“ → „wdr.example“. */
    fun rechner(url: String): String =
        url.substringAfter("://").takeWhile { it !in "/?#" }.substringAfterLast('@').substringBefore(':').ifBlank { url }

    /** Stelle im laufenden Titel in Sekunden: die gezogene, sonst die vom Pi. */
    fun stelle(z: MusikZustand): Double =
        z.stelleZiehen?.takeIf { it.pfad == z.status?.titel?.pfad }?.sekunden ?: z.status?.zeitS ?: 0.0

    /** 185.4 → „3:05“, 3725 → „1:02:05“. */
    fun zeit(sekunden: Double?): String {
        val s = (sekunden ?: 0.0).toLong().coerceAtLeast(0)
        val h = s / 3600
        val m = (s % 3600) / 60
        val r = s % 60
        return if (h > 0) "%d:%02d:%02d".format(h, m, r) else "%d:%02d".format(m, r)
    }

    /** Verbleibende Zeit: 185.4 von 200 → „−0:15“. Ganze Sekunden, damit sie mit der vergangenen zusammen die Länge ergibt. */
    fun rest(stelle: Double, dauer: Double): String = "−" + zeit((dauer.toLong() - stelle.toLong()).toDouble())

    /** Unterzeile im Kopf. */
    fun unterzeile(z: MusikZustand, offline: Boolean): String {
        val s = z.status
        return when {
            offline -> "nur im Heimnetz"
            s == null -> if (z.laedt) "lädt …" else ""
            !s.eingerichtet -> "nicht eingerichtet"
            s.bibliothek?.laeuft == true -> "Sammlung wird eingelesen …"
            s.zustand == "spielt" -> "spielt · ${s.lautstaerke} %"
            s.zustand == "pause" -> "pausiert · ${s.lautstaerke} %"
            s.zustand == "gestoppt" -> "gestoppt"
            !s.sammlung -> "bereit"
            else -> s.bibliothek?.titel?.let { "$it Titel in der Sammlung" } ?: "bereit"
        }
    }

    /** „Titel 3 von 12 · Album X von Y“ */
    fun warteschlange(s: MusikStatus): String =
        if (s.radio) "" else listOfNotNull(
            if (s.anzahl > 1) "Titel ${s.position + 1} von ${s.anzahl}" else null,
            s.name.takeIf { it.isNotBlank() },
        ).joinToString(" · ")

    /** Ein Titel aus den Treffern: die ganze Trefferliste ab diesem Titel spielen. */
    fun titelBefehl(treffer: List<MusikTitel>, index: Int, suche: String): MusikBefehl =
        MusikBefehl(pfade = treffer.map { it.pfad }, start = index.coerceIn(0, (treffer.size - 1).coerceAtLeast(0)),
                    name = "Suche „${suche.trim()}“")
}

/**
 * Reiter „Musik“: hält den Zustand und spricht mit dem Pi. [api] liefert die aktuelle Verbindung (null = nicht
 * gekoppelt); [scope] nur für Tests – sonst der viewModelScope.
 */
class MusikModell(
    private var api: () -> Api? = { null },
    scope: CoroutineScope? = null,
) : ViewModel() {
    private val bereich: CoroutineScope = scope ?: viewModelScope
    private val _zustand = MutableStateFlow(MusikZustand())
    val zustand: StateFlow<MusikZustand> = _zustand.asStateFlow()
    private var suchJob: Job? = null
    /** Zählt Befehle: Eine Abfrage, die ein Befehl überholt hat, darf den neuen Stand nicht zurückdrehen. */
    private var befehlNr = 0

    fun verbinden(v: Verbindung) {
        api = { Api(v.adresse, v.schluessel) }
    }

    /** Zustand holen (der Bildschirm ruft das alle paar Sekunden, solange er sichtbar ist). */
    suspend fun laden() {
        val a = api() ?: return
        _zustand.update { it.copy(laedt = it.status == null) }
        val nr = befehlNr
        try {
            val s = a.musik()
            _zustand.update { it.copy(status = if (nr == befehlNr) s else it.status, laedt = false, ladeFehler = null) }
        } catch (e: ApiFehler) {
            _zustand.update { it.copy(laedt = false, ladeFehler = e.message) }
        }
    }

    fun senden(befehl: MusikBefehl) {
        val a = api() ?: return
        befehlNr++
        bereich.launch {
            try {
                val s = a.musikBefehl(befehl)
                befehlNr++
                _zustand.update { it.copy(status = s, fehler = null, meldung = s.text.ifBlank { null }, lautstaerkeZiehen = null) }
            } catch (e: ApiFehler) {
                _zustand.update { it.copy(fehler = e.message, lautstaerkeZiehen = null) }
            }
        }
    }

    // ------------------------------------------------------------ Radio

    /** Senderliste holen: beim Öffnen und ab und zu, damit Änderungen aus dem Webinterface erscheinen. */
    suspend fun senderLaden() {
        val a = api() ?: return
        try {
            val liste = a.radioSender()
            _zustand.update { it.copy(sender = liste) }
        } catch (e: ApiFehler) {
            // Nicht erreichbar meldet schon laden(); ein älterer Pi kennt die Senderliste noch nicht
            if (e is ApiFehler.Server) _zustand.update { it.copy(sender = it.sender ?: emptyList(), fehler = if (it.sender == null)
                "Die Senderliste ist nicht abrufbar. Ist auf dem Pi die neueste Version?" else it.fehler) }
        }
    }

    /** Antippen in der Liste. Läuft der Sender schon, passiert nichts; ist er pausiert, geht es weiter. */
    fun senderSpielen(sender: RadioSender) {
        val a = api() ?: return
        val s = _zustand.value.status
        if (_zustand.value.verbindet != null) return
        if (s != null && s.radio && s.sender?.id == sender.id) {
            if (s.zustand == "spielt") return
            if (s.zustand == "pause") return aktion("weiter")
        }
        _zustand.update { it.copy(verbindet = sender.id, fehler = null, meldung = null) }
        bereich.launch {
            try {
                val neu = a.musikBefehl(MusikBefehl(radio = sender.id))
                _zustand.update { it.copy(status = neu) }      // was läuft, steht oben in der Karte
            } catch (e: ApiFehler) {
                _zustand.update { it.copy(fehler = e.message) }
                laden()                                        // was vorher lief, ist jetzt aus
            } finally {
                _zustand.update { it.copy(verbindet = null) }
            }
        }
    }

    fun senderBearbeiten(sender: RadioSender) = _zustand.update { it.copy(dialog = SenderDialog(sender)) }

    fun senderNeu() = senderBearbeiten(RadioSender())

    fun dialogAendern(name: String, url: String) = _zustand.update { z ->
        z.copy(dialog = z.dialog?.let { it.copy(sender = it.sender.copy(name = name, url = url), fehler = null) })
    }

    fun dialogZu() = _zustand.update { it.copy(dialog = null) }

    /** Speichern prüft der Pi (Name doppelt, Adresse ungültig …); bei einem Fehler bleibt der Dialog mit dem Grund offen. */
    fun dialogSpeichern() {
        val a = api() ?: return
        val d = _zustand.value.dialog ?: return
        if (d.speichert || !d.vollstaendig) return
        _zustand.update { it.copy(dialog = d.copy(speichert = true, fehler = null)) }
        bereich.launch {
            try {
                val liste = a.radioSetzen(d.sender.copy(name = d.sender.name.trim(), url = d.sender.url.trim()))
                _zustand.update { it.copy(sender = liste, dialog = null) }
                laden()                                        // mit dem ersten Sender gilt Musik als eingerichtet
            } catch (e: ApiFehler) {
                val grund = e.message?.replace(SENDER_NUMMER, "")
                _zustand.update { z -> z.copy(dialog = z.dialog?.copy(speichert = false, fehler = grund)) }
            }
        }
    }

    fun senderLoeschen(sender: RadioSender) {
        val a = api() ?: return
        bereich.launch {
            try {
                val liste = a.radioLoeschen(sender.id)
                _zustand.update { it.copy(sender = liste, fehler = null) }
            } catch (e: ApiFehler) {
                _zustand.update { it.copy(fehler = e.message) }
                senderLaden()                                  // vielleicht hat ihn schon jemand gelöscht
            }
        }
    }

    // ------------------------------------------------------------ Steuern

    fun aktion(aktion: String, wert: Int? = null) = senden(MusikBefehl(aktion = aktion, wert = wert))

    /** Um so viele Sekunden vor (oder mit Minus zurück). Die Anzeige springt sofort, damit mehrfaches Tippen zählt. */
    fun spulen(sekunden: Int) = stelleSenden("spulen", sekunden) { it + sekunden }

    fun stelleZiehen(sekunden: Double) = _zustand.update { z ->
        val pfad = z.stelleZiehen?.pfad ?: z.status?.titel?.pfad
        if (pfad == null) z else z.copy(stelleZiehen = Stelle(pfad, sekunden))
    }

    /** Losgelassen: dorthin springen – außer inzwischen läuft schon der nächste Titel. */
    fun stelleLoslassen() {
        val z = _zustand.value
        val ziel = z.stelleZiehen ?: return
        _zustand.update { it.copy(stelleZiehen = null) }
        if (ziel.pfad == z.status?.titel?.pfad) stelleSenden("springen", ziel.sekunden.toInt()) { ziel.sekunden }
    }

    private fun stelleSenden(aktion: String, wert: Int, neu: (Double) -> Double) {
        val dauer = _zustand.value.status?.dauerS ?: return
        _zustand.update { z -> z.copy(status = z.status?.let { it.copy(zeitS = neu(it.zeitS ?: 0.0).coerceIn(0.0, dauer)) }) }
        aktion(aktion, wert)
    }

    fun lautstaerkeZiehen(wert: Int) = _zustand.update { it.copy(lautstaerkeZiehen = wert.coerceIn(0, 100)) }

    fun lautstaerkeLoslassen() {
        _zustand.value.lautstaerkeZiehen?.let { aktion("lautstaerke", it) }
    }

    /** Tippen im Suchfeld: kurz warten, dann suchen (nicht bei jedem Buchstaben eine Anfrage). */
    fun sucheAendern(text: String) {
        _zustand.update { it.copy(suche = text) }
        suchJob?.cancel()
        if (text.isBlank()) {
            _zustand.update { it.copy(treffer = null, sucht = false) }
            return
        }
        val a = api() ?: return
        suchJob = bereich.launch {
            delay(SUCH_PAUSE_MS)
            _zustand.update { it.copy(sucht = true) }
            try {
                val t = a.musikSuche(text.trim())
                _zustand.update { if (it.suche == text) it.copy(treffer = t, sucht = false, fehler = null) else it }
            } catch (e: ApiFehler) {
                _zustand.update { it.copy(sucht = false, fehler = e.message) }
            }
        }
    }

    fun meldungWeg() = _zustand.update { it.copy(meldung = null, fehler = null, ladeFehler = null) }

    companion object {
        const val SUCH_PAUSE_MS = 350L
        const val AKTUALISIEREN_MS = 2_000L
        /** Jede wievielte Aktualisierung auch die Senderliste holt. */
        const val SENDER_ALLE = 5
        /** „Sender 3 („SWR3“): “ vor dem Grund – im Dialog geht es ohnehin nur um diesen einen. */
        private val SENDER_NUMMER = Regex("(?m)^Sender \\d+( \\(„[^“]*“\\))?: ")
    }
}
