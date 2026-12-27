package de.wohnzimmer.assistent.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventTimeoutCancellationException
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.semantics
import de.wohnzimmer.assistent.daten.KachelAusfuehrung
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Text in die Zwischenablage, wie Strg+C am PC. Ab Android 13 zeigt das System selbst an, was kopiert wurde. */
fun kopieren(context: Context, text: String) {
    val ablage = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    ablage.setPrimaryClip(ClipData.newPlainText("Nachricht", text))
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) Toast.makeText(context, "Kopiert", Toast.LENGTH_SHORT).show()
}

/** Kurze Einblendung, wenn eine Kachel etwas schalten sollte, das nicht freigegeben ist – auch aus dem Widget. */
suspend fun hinweisZeigen(context: Context, e: KachelAusfuehrung.Ergebnis) {
    if (e.nichtFreigegeben) withContext(Dispatchers.Main) { Toast.makeText(context, e.text, Toast.LENGTH_LONG).show() }
}

/**
 * Langes Tippen kopiert [text] (null = nichts zu kopieren). Gelauscht wird vor den Kindern: So klappt es auch auf einem Link
 * oder Bild in der Nachricht, und das Loslassen danach öffnet sie nicht. Kurzes Tippen und Rollen bleiben unberührt.
 */
@Composable
fun Modifier.langesTippenKopiert(text: String?): Modifier {
    if (text == null) return this
    val context = LocalContext.current
    val haptik = LocalHapticFeedback.current
    val los by rememberUpdatedState {
        haptik.performHapticFeedback(HapticFeedbackType.LongPress)
        kopieren(context, text)
    }
    return this.semantics { onLongClick("Nachricht kopieren") { los(); true } }.pointerInput(Unit) {
        awaitEachGesture {
            val unten = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val lang = try {
                withTimeout(viewConfiguration.longPressTimeoutMillis) {
                    while (true) {
                        val e = awaitPointerEvent(PointerEventPass.Initial)
                        val p = e.changes.firstOrNull { it.id == unten.id }
                        if (p == null || !p.pressed || e.changes.size > 1 ||
                            (p.position - unten.position).getDistance() > viewConfiguration.touchSlop) break
                    }
                    false
                }
            } catch (_: PointerEventTimeoutCancellationException) {
                true
            }
            if (lang) {
                los()
                do {
                    val e = awaitPointerEvent(PointerEventPass.Initial)
                    e.changes.forEach { it.consume() }
                } while (e.changes.any { it.pressed })
            }
        }
    }
}
