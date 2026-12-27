package de.wohnzimmer.assistent.daten

/**
 * Eine Kachel ausführen – in der App und in den Schnellzugriff-Widgets (im Hintergrund, ohne App): Gerät direkt umschalten
 * oder den Satz als Kachel-Frage an den Pi (die KI stellt dann keine Rückfragen). ApiFehler gehen an den Aufrufer.
 */
object KachelAusfuehrung {
    /** [nichtFreigegeben]: Der Pi darf das nicht schalten – die App zeigt [text] dann als kurze Einblendung (Toast). */
    data class Ergebnis(val text: String, val fehler: Boolean, val geraet: GeraetZustand? = null, val nichtFreigegeben: Boolean = false)

    /** [handyTimer]/[timer]: Timer-Kacheln stellen den Timer auf dem Handy (siehe [TimerLogik]). */
    suspend fun ausfuehren(
        api: Api, b: Befehl, laut: Boolean,
        handyTimer: List<TimerAnPi>? = null, timer: suspend (FrageEreignis.Timer) -> Unit = {},
    ): Ergebnis {
        if (b.entity.isNotBlank()) {
            val z = try {
                api.schalten(b.entity)
            } catch (e: ApiFehler.Server) {
                if (e.nichtFreigegeben) return Ergebnis(e.message.orEmpty(), true, nichtFreigegeben = true)
                throw e
            }
            return Ergebnis(BefehleLogik.geraetText(z) ?: "geschaltet", false, z)
        }
        var text = ""
        var fehler = false
        var gesperrt = false
        api.fragen(b.satz, laut, kachel = true, handyTimer = handyTimer).collect { e ->
            when (e) {
                is FrageEreignis.Stueck -> text += e.text
                is FrageEreignis.Fertig -> { text = e.antwort.ifBlank { text }; gesperrt = e.nichtFreigegeben }
                is FrageEreignis.Fehler -> { text = e.meldung; fehler = true }
                is FrageEreignis.Bilder, is FrageEreignis.Videos -> Unit   // Kacheln zeigen nur den Text
                is FrageEreignis.Timer -> timer(e)
            }
        }
        return Ergebnis(text.trim().ifEmpty { "Erledigt." }, fehler, nichtFreigegeben = gesperrt)
    }
}
