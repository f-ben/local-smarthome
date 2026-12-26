package de.wohnzimmer.assistent.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextDecoration
import de.wohnzimmer.assistent.daten.EinkaufLogik

/** Adresse mit dem Browser öffnen (oder der App, die dafür zuständig ist). */
fun imBrowserOeffnen(context: Context, adresse: String) {
    try {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(adresse)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (e: ActivityNotFoundException) {
        // kein Browser – nichts zu tun
    }
}

/**
 * Text mit anklickbaren Links (öffnen den Browser) – für Einkaufsliste und Chat. Erkannt wird wie in
 * [EinkaufLogik.links]: http(s)://… und www.…, ohne Satzzeichen dahinter.
 */
@Composable
fun mitLinks(text: String, farbe: Color): AnnotatedString = remember(text, farbe) {
    buildAnnotatedString {
        append(text)
        EinkaufLogik.links(text).forEach { l ->
            addLink(
                LinkAnnotation.Url(l.adresse, TextLinkStyles(SpanStyle(color = farbe, textDecoration = TextDecoration.Underline))),
                l.bereich.first, l.bereich.last + 1,
            )
        }
    }
}
