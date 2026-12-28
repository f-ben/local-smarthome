package de.wohnzimmer.assistent.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import de.wohnzimmer.assistent.R
import de.wohnzimmer.assistent.daten.MusikBefehl
import de.wohnzimmer.assistent.daten.MusikLogik
import de.wohnzimmer.assistent.daten.MusikModell
import de.wohnzimmer.assistent.daten.MusikStatus
import de.wohnzimmer.assistent.daten.MusikZustand
import de.wohnzimmer.assistent.daten.RadioSender
import de.wohnzimmer.assistent.daten.SenderDialog
import de.wohnzimmer.assistent.daten.Verbindung
import kotlinx.coroutines.delay

/**
 * Reiter „Musik“: was im Wohnzimmer läuft, darunter der Schalter Radio / Sammlung. [radioGemerkt] ist seine letzte Stellung
 * (null = noch nie umgeschaltet).
 */
@Composable
fun MusikBildschirm(verbindung: Verbindung, offline: Boolean, radioGemerkt: Boolean?, onAnsicht: (Boolean) -> Unit,
                    modell: MusikModell = viewModel()) {
    LaunchedEffect(verbindung) { modell.verbinden(verbindung) }
    // Solange der Reiter offen ist: alle 2 s nachsehen, was läuft (Sprache und andere Handys steuern mit)
    LaunchedEffect(verbindung, offline) {
        var runde = 0
        while (!offline) {
            modell.laden()
            if (runde++ % MusikModell.SENDER_ALLE == 0) modell.senderLaden()
            delay(MusikModell.AKTUALISIEREN_MS)
        }
    }
    val z by modell.zustand.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxSize()) {
        Kopf("Musik", MusikLogik.unterzeile(z, offline))
        if (z.laedt || z.sucht) LinearProgressIndicator(Modifier.fillMaxWidth().padding(horizontal = 16.dp).height(2.dp))
        val s = z.status
        when {
            offline -> Box(Modifier.padding(16.dp)) {
                OfflineKarte("Musik geht nur mit dem Pi", "Musik und Radio laufen im Wohnzimmer – dafür muss " +
                    "der Pi erreichbar sein.")
            }
            // Bis zur ersten Antwort ist offen, was es gibt: sonst spränge der Schalter um
            s == null && radioGemerkt == null && z.ladeFehler == null -> Unit
            else -> MusikInhalt(z, modell, MusikLogik.radioAnsicht(radioGemerkt, s), onAnsicht)
        }
    }
    z.dialog?.let { SenderDialogFenster(it, modell) }
}

@Composable
private fun MusikInhalt(z: MusikZustand, modell: MusikModell, radio: Boolean, onAnsicht: (Boolean) -> Unit) {
    val s = z.status
    var loeschen by remember { mutableStateOf<RadioSender?>(null) }
    loeschen?.let { sender ->
        AlertDialog(
            onDismissRequest = { loeschen = null },
            title = { Text("Sender löschen?") },
            text = { Text("„${sender.name}“ verschwindet auch aus dem Webinterface.") },
            confirmButton = {
                TextButton(onClick = { modell.senderLoeschen(sender); loeschen = null }) { Text("Löschen", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { loeschen = null }) { Text("Abbrechen") } },
        )
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp),
               verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (s == null || s.eingerichtet) item(key = "spieler") { Spieler(s, z, modell) }
        (z.fehler ?: z.ladeFehler ?: z.meldung)?.let { text ->
            item(key = "meldung") {
                Meldung(text, fehler = z.fehler != null || z.ladeFehler != null, modifier = Modifier.clickable(onClick = modell::meldungWeg))
            }
        }
        item(key = "schalter") { RadioSammlung(radio, onAnsicht) }
        if (radio) {
            senderliste(z, modell, onLoeschen = { loeschen = it })
            return@LazyColumn
        }
        if (s != null && (!s.eingerichtet || !s.sammlung)) {
            item(key = "keine") {
                Meldung("Noch keine Musiksammlung eingerichtet. Im Webinterface unter Musik → Musik vom NAS die Freigabe " +
                    "eintragen.", fehler = false)
            }
            return@LazyColumn
        }
        item(key = "suche") { Suchfeld(z.suche, modell::sucheAendern) }
        val t = z.treffer
        if (z.suche.isBlank()) {
            item(key = "zufall") {
                Knopfzeile("Zufall aus der ganzen Sammlung", R.drawable.ic_zufall) {
                    modell.senden(MusikBefehl(art = "alles", suche = ""))
                }
            }
        } else if (t != null && t.leer && !z.sucht) {
            item(key = "nichts") { Text("Nichts gefunden.", Modifier.padding(8.dp), color = MaterialTheme.colorScheme.onSurfaceVariant) }
        } else if (t != null) {
            gruppe("Künstler", t.kuenstler.map { it.name to "${it.titel} Titel" }) { i ->
                modell.senden(MusikBefehl(kuenstler = t.kuenstler[i].name))
            }
            gruppe("Alben", t.alben.map { it.name to listOf(it.kuenstler, "${it.titel} Titel").filter { x -> x.isNotBlank() }.joinToString(" · ") }) { i ->
                modell.senden(MusikBefehl(album = t.alben[i].name, kuenstler = t.alben[i].kuenstler))
            }
            gruppe("Playlists", t.listen.map { it to "" }) { i -> modell.senden(MusikBefehl(liste = t.listen[i])) }
            gruppe("Titel", t.titel.map { it.anzeige to listOf(it.kuenstler, it.album).filter { x -> x.isNotBlank() }.joinToString(" · ") }) { i ->
                modell.senden(MusikLogik.titelBefehl(t.titel, i, z.suche))
            }
        }
    }
}

/** Karte oben: laufender Titel, Knöpfe, Lautstärke. */
@Composable
private fun Spieler(s: MusikStatus?, z: MusikZustand, modell: MusikModell) {
    val form = RoundedCornerShape(18.dp)
    Column(
        Modifier.fillMaxWidth().clip(form).background(MaterialTheme.colorScheme.surfaceContainerLow)
            .border(1.dp, MaterialTheme.colorScheme.outlineVariant, form).padding(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        val titel = s?.titel?.takeIf { s.hatTitel || s.zustand == "gestoppt" }
        val radio = s?.radio == true
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(titel?.anzeige ?: "Es läuft nichts", Modifier.weight(1f, fill = false), fontSize = 18.sp,
                 fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (radio && s?.spielt == true) Text(
                "LIVE", Modifier.clip(CircleShape).background(MaterialTheme.colorScheme.primaryContainer).padding(horizontal = 8.dp, vertical = 2.dp),
                fontSize = 10.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp, color = MaterialTheme.colorScheme.primary,
            )
        }
        val unter = listOfNotNull(titel?.kuenstler?.takeIf { it.isNotBlank() }, titel?.album?.takeIf { it.isNotBlank() })
        Text(
            if (radio) s?.laeuft.orEmpty().ifBlank { "Radio" } else if (titel != null) unter.joinToString(" · ") else "Such unten etwas aus oder sag „Alexa, spiel …“",
            fontSize = 13.sp, textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis,
        )
        if (s != null && s.hatTitel) {
            MusikLogik.warteschlange(s).takeIf { it.isNotBlank() }?.let {
                Text(it, fontSize = 11.5.sp, color = MaterialTheme.colorScheme.outline, maxLines = 1, overflow = TextOverflow.Ellipsis,
                     modifier = Modifier.padding(top = 2.dp))
            }
        }
        val aktiv = s != null && (s.hatTitel || s.zustand == "gestoppt")
        val laeuft = s?.hatTitel == true
        val dauer = if (laeuft) s.dauerS ?: 0.0 else 0.0
        BoxWithConstraints(Modifier.fillMaxWidth().padding(top = 12.dp)) {
            val klein = minOf(44.dp, (maxWidth - 56.dp) / 6)          // schmale Handys: alle sieben Knöpfe passen nebeneinander
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically) {
                SpulKnopf(R.drawable.ic_zurueck_15, "15 Sekunden zurück", dauer > 0, klein) { modell.spulen(-15) }
                RunderKnopf(R.drawable.ic_vorheriger, if (radio) "Vorheriger Sender" else "Vorheriger Titel", laeuft, klein) { modell.aktion("vorheriges") }
                RunderKnopf(R.drawable.ic_stopp, "Stopp", laeuft, klein) { modell.aktion("stopp") }
                RunderKnopf(
                    if (s?.spielt == true) R.drawable.ic_pause else R.drawable.ic_abspielen,
                    if (s?.spielt == true) "Pause" else "Abspielen", aktiv, 56.dp, gross = true,
                ) { modell.aktion(if (s?.spielt == true) "pause" else "weiter") }
                RunderKnopf(R.drawable.ic_zufall, "Rest mischen", laeuft && !radio, klein) { modell.aktion("mischen") }
                RunderKnopf(R.drawable.ic_naechster, if (radio) "Nächster Sender" else "Nächster Titel", laeuft, klein) { modell.aktion("naechstes") }
                SpulKnopf(R.drawable.ic_vor_15, "15 Sekunden vor", dauer > 0, klein) { modell.spulen(15) }
            }
        }
        if (dauer > 0) {
            val stelle = MusikLogik.stelle(z)
            Balkenzeile(
                links = { Text(MusikLogik.zeit(stelle), fontSize = 12.sp, maxLines = 1, color = MaterialTheme.colorScheme.onSurfaceVariant) },
                rechts = MusikLogik.rest(stelle, dauer), wert = stelle.toFloat(), hoechstens = dauer.toFloat(),
                name = "Stelle im Titel", ansage = MusikLogik.zeit(stelle),
                onZiehen = { modell.stelleZiehen(it.toDouble()) }, onLoslassen = modell::stelleLoslassen,
            )
        }
        if (s != null) {
            val wert = z.lautstaerkeZiehen ?: s.lautstaerke
            Balkenzeile(
                links = { Icon(painterResource(R.drawable.ic_lautsprecher), null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant) },
                rechts = "$wert %", wert = wert.toFloat(), hoechstens = 100f, name = "Lautstärke", ansage = "$wert %",
                onZiehen = { modell.lautstaerkeZiehen(it.toInt()) }, onLoslassen = modell::lautstaerkeLoslassen,
            )
        }
    }
}

/**
 * Fortschritt und Lautstärke: dieselbe Zeile, links und rechts gleich breit – so sind beide Balken gleich lang und bündig.
 * Schmaler Balken mit rundem Griff: ziehen oder antippen, losgelassen wird gesendet.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Balkenzeile(links: @Composable () -> Unit, rechts: String, wert: Float, hoechstens: Float, name: String, ansage: String,
                        onZiehen: (Float) -> Unit, onLoslassen: () -> Unit) {
    val anteil = (wert / hoechstens).coerceIn(0f, 1f)
    val zustand = remember(hoechstens) { SliderState(value = wert, trackRange = 0f..hoechstens) }
    zustand.value = wert                                    // der Wert kommt immer aus dem Modell, auch beim Ziehen
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(52.dp)) { links() }
        Slider(
            state = zustand, onValueChange = onZiehen, onValueChangeFinished = onLoslassen,
            modifier = Modifier.weight(1f).semantics {
                contentDescription = name
                stateDescription = ansage
            },
            thumb = { Box(Modifier.size(16.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primary)) },
            track = {
                Box(Modifier.fillMaxWidth().height(4.dp).clip(CircleShape).background(MaterialTheme.colorScheme.outlineVariant)) {
                    Box(Modifier.fillMaxWidth(anteil).height(4.dp).background(MaterialTheme.colorScheme.primary))
                }
            },
        )
        Text(rechts, Modifier.width(52.dp), fontSize = 12.sp, maxLines = 1, textAlign = TextAlign.End, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun SpulKnopf(@DrawableRes symbol: Int, text: String, aktiv: Boolean, groesse: Dp, onKlick: () -> Unit) {
    Box(
        Modifier.size(groesse).clip(CircleShape).clickable(enabled = aktiv, onClick = onKlick).then(if (aktiv) Modifier else Modifier.alpha(0.35f)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(painterResource(symbol), text, Modifier.size(30.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun RunderKnopf(@DrawableRes symbol: Int, text: String, aktiv: Boolean, groesse: Dp, gross: Boolean = false, onKlick: () -> Unit) {
    Box(
        Modifier.size(groesse).clip(CircleShape)
            .background(if (gross) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant)
            .clickable(enabled = aktiv, onClick = onKlick).then(if (aktiv) Modifier else Modifier.alpha(0.35f)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(painterResource(symbol), text, Modifier.size(if (gross) 26.dp else 20.dp),
             tint = if (gross) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Suchfeld(text: String, onAendern: (String) -> Unit) {
    val form = RoundedCornerShape(14.dp)
    Row(
        Modifier.fillMaxWidth().height(48.dp).clip(form).background(MaterialTheme.colorScheme.surfaceContainerLow)
            .border(1.5.dp, MaterialTheme.colorScheme.primary, form).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        BasicTextField(
            value = text, onValueChange = onAendern, singleLine = true,
            textStyle = TextStyle(fontSize = 14.5.sp, color = MaterialTheme.colorScheme.onSurface),
            cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            modifier = Modifier.weight(1f),
            decorationBox = { feld ->
                if (text.isEmpty()) Text("Künstler, Album, Titel …", fontSize = 14.5.sp, color = MaterialTheme.colorScheme.outline)
                feld()
            },
        )
        if (text.isNotEmpty()) Box(
            Modifier.size(32.dp).clip(RoundedCornerShape(10.dp)).clickable { onAendern("") },
            contentAlignment = Alignment.Center,
        ) {
            Icon(painterResource(R.drawable.ic_x), "Suche leeren", Modifier.size(15.dp), tint = MaterialTheme.colorScheme.outline)
        }
    }
}

@Composable
private fun Knopfzeile(text: String, @DrawableRes symbol: Int, onKlick: () -> Unit) {
    val form = RoundedCornerShape(16.dp)
    Row(
        Modifier.fillMaxWidth().clip(form).background(MaterialTheme.colorScheme.surfaceContainerLow).clickable(onClick = onKlick)
            .padding(horizontal = 14.dp, vertical = 13.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(painterResource(symbol), null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
        Text(text, fontSize = 15.sp)
    }
}

/** Links/Rechts-Schalter „Radio / Sammlung“. */
@Composable
private fun RadioSammlung(radio: Boolean, onAnsicht: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().height(48.dp).clip(CircleShape).background(MaterialTheme.colorScheme.surfaceVariant).padding(4.dp)) {
        listOf(true to "Radio", false to "Sammlung").forEach { (wert, text) ->
            val an = wert == radio
            Box(
                Modifier.weight(1f).fillMaxSize().clip(CircleShape)
                    .background(if (an) MaterialTheme.colorScheme.primary else androidx.compose.ui.graphics.Color.Transparent)
                    .selectable(selected = an, role = Role.Tab, onClick = { onAnsicht(wert) }),
                contentAlignment = Alignment.Center,
            ) {
                Text(text, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold,
                     color = if (an) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** Alle Sender: Antippen spielt, der Stift bearbeitet, der Kreis löscht (nach Rückfrage). */
private fun LazyListScope.senderliste(z: MusikZustand, modell: MusikModell, onLoeschen: (RadioSender) -> Unit) {
    val sender = z.sender ?: return
    if (sender.isEmpty()) item(key = "keinsender") {
        Text("Noch keine Radiostationen eingetragen.", Modifier.padding(8.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    else item(key = "sender") {                              // höchstens 50 Zeilen: eine Karte wie die Treffergruppen
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
            sender.forEachIndexed { i, s ->
                if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f))
                Senderzeile(s, z, modell, onLoeschen)
            }
        }
    }
    item(key = "senderneu") { Knopfzeile("Sender hinzufügen", R.drawable.ic_plus, modell::senderNeu) }
}

@Composable
private fun Senderzeile(s: RadioSender, z: MusikZustand, modell: MusikModell, onLoeschen: (RadioSender) -> Unit) {
    val aktiv = MusikLogik.senderAktiv(s, z)
    Row(
        Modifier.fillMaxWidth().clickable(enabled = z.verbindet == null, onClickLabel = "Sender spielen") { modell.senderSpielen(s) }
            .padding(start = 14.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            val farbe = if (aktiv) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
            Text(s.name, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = farbe,
                 fontWeight = if (aktiv) FontWeight.SemiBold else FontWeight.Normal)
            Text(MusikLogik.senderZeile(s, z), fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                 color = if (aktiv) farbe else MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Box(Modifier.size(44.dp).clip(CircleShape).clickable { modell.senderBearbeiten(s) }, contentAlignment = Alignment.Center) {
            Icon(painterResource(R.drawable.ic_stift), "${s.name} bearbeiten", Modifier.size(19.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Box(Modifier.size(44.dp).clip(CircleShape).clickable { onLoeschen(s) }, contentAlignment = Alignment.Center) {
            Box(Modifier.size(28.dp).clip(CircleShape).background(MaterialTheme.colorScheme.errorContainer), contentAlignment = Alignment.Center) {
                Icon(painterResource(R.drawable.ic_x), "${s.name} löschen", Modifier.size(13.dp), tint = MaterialTheme.colorScheme.error)
            }
        }
    }
}

/** Name und Adresse eines Senders; geprüft und gespeichert wird auf dem Pi. */
@Composable
private fun SenderDialogFenster(d: SenderDialog, modell: MusikModell) {
    AlertDialog(
        onDismissRequest = modell::dialogZu,
        title = { Text(if (d.neu) "Sender hinzufügen" else "Sender bearbeiten") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(d.sender.name, { modell.dialogAendern(it.take(40), d.sender.url) }, label = { Text("Name") },
                    singleLine = true, keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Words, imeAction = ImeAction.Next))
                OutlinedTextField(d.sender.url, { modell.dialogAendern(d.sender.name, it.replace("\n", "").take(500)) },
                    label = { Text("Adresse (URL)") }, placeholder = { Text("https://…") }, maxLines = 4,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, autoCorrectEnabled = false, imeAction = ImeAction.Done))
                d.fehler?.let { Text(it, color = MaterialTheme.colorScheme.error, fontSize = 13.sp) }
            }
        },
        confirmButton = {
            TextButton(onClick = modell::dialogSpeichern, enabled = d.vollstaendig && !d.speichert) { Text(if (d.speichert) "Speichert …" else "Speichern") }
        },
        dismissButton = { TextButton(onClick = modell::dialogZu) { Text("Abbrechen") } },
    )
}

/** Eine Treffergruppe als Karte; Antippen spielt den Eintrag. */
private fun LazyListScope.gruppe(titel: String, zeilen: List<Pair<String, String>>, onKlick: (Int) -> Unit) {
    if (zeilen.isEmpty()) return
    item(key = "kopf:$titel") {
        Text(titel, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.primary,
             modifier = Modifier.padding(start = 4.dp, top = 6.dp))
    }
    itemsIndexed(zeilen, key = { i, _ -> "$titel:$i" }) { i, (oben, unten) ->
        val r = 16.dp
        val form = RoundedCornerShape(
            topStart = if (i == 0) r else 0.dp, topEnd = if (i == 0) r else 0.dp,
            bottomStart = if (i == zeilen.lastIndex) r else 0.dp, bottomEnd = if (i == zeilen.lastIndex) r else 0.dp,
        )
        Column(Modifier.clip(form).background(MaterialTheme.colorScheme.surfaceContainerLow)) {
            Row(
                Modifier.fillMaxWidth().clickable { onKlick(i) }.padding(horizontal = 14.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(Modifier.weight(1f)) {
                    Text(oben, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (unten.isNotBlank()) Text(unten, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                 maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                Icon(painterResource(R.drawable.ic_abspielen), "Abspielen", Modifier.size(16.dp), tint = MaterialTheme.colorScheme.primary)
            }
            if (i != zeilen.lastIndex) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f))
        }
    }
}
