package de.wohnzimmer.assistent.ui

import de.wohnzimmer.assistent.R

/** Symbolnamen aus app.befehle → Bild. Die Reihenfolge gilt auch für die Auswahl im Dialog. */
val SYMBOLE = linkedMapOf(
    "licht" to R.drawable.ic_licht, "mond" to R.drawable.ic_mond, "timer" to R.drawable.ic_timer,
    "wetter" to R.drawable.ic_wetter, "sonne" to R.drawable.ic_sonne, "musik" to R.drawable.ic_musik,
    "einkauf" to R.drawable.ic_einkauf,
)

/** Bild einer Kachel, in der App und im Widget; unbekannt = Raster-Symbol. */
fun befehlSymbol(name: String) = SYMBOLE[name.lowercase()] ?: R.drawable.ic_befehle
