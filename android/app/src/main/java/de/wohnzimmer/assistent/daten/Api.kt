package de.wohnzimmer.assistent.daten

import de.wohnzimmer.assistent.sprache.PcmLeser
import de.wohnzimmer.assistent.sprache.TonStueck
import de.wohnzimmer.assistent.sprache.Wav
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.ProducerScope
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.Call
import okhttp3.EventListener
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Fehler, die die Oberfläche unterscheiden muss. */
sealed class ApiFehler(nachricht: String) : Exception(nachricht) {
    /**
     * Pi nicht erreichbar (kein Heimnetz, Tunnel aus, Pi aus). [gesendet] = false: Die Verbindung kam gar nicht
     * zustande, der Pi hat die Anfrage also sicher nicht bekommen – dann darf man sie wiederholen.
     */
    class NichtErreichbar(val grund: String, val gesendet: Boolean = true) : ApiFehler("Der Pi ist nicht erreichbar ($grund).") {
        /** Für Anfragen ohne Nebenwirkung: auch nach einem Abriss mittendrin wiederholen, nur nicht nach langem Warten. */
        val kurzerAussetzer: Boolean get() = !gesendet || grund != "SocketTimeoutException"
    }

    /** Zugangsschlüssel ungültig, z. B. im Webinterface entfernt. */
    class NichtGekoppelt : ApiFehler("Dieses Handy ist nicht (mehr) gekoppelt.")

    /** Antwort mit Fehlermeldung vom Pi, z. B. falscher Kopplungscode oder Assistent aus. */
    class Server(val status: Int, nachricht: String, val nichtFreigegeben: Boolean = false) : ApiFehler(nachricht)
}

/**
 * [tun] ausführen; kam die Verbindung nicht zustande, [verbinden] abwarten und genau einmal wiederholen. Nach längerer
 * Pause mit ausgeschaltetem Bildschirm brauchen WLAN bzw. VPN ein paar Sekunden. War die Anfrage schon unterwegs, wird
 * nicht wiederholt – sonst liefe eine Frage („Licht umschalten“) womöglich doppelt; [darf] kann das lockern.
 */
suspend fun <T> mitWiederholung(
    verbinden: suspend () -> Boolean, darf: (ApiFehler.NichtErreichbar) -> Boolean = { !it.gesendet }, tun: suspend () -> T,
): T = try {
    tun()
} catch (e: ApiFehler.NichtErreichbar) {
    if (!darf(e) || !verbinden()) throw e
    tun()
}

/** Merkt sich, ob die Anfrage überhaupt auf die Leitung kam. */
private class Sendewaechter : EventListener() {
    @Volatile
    var gesendet = false

    override fun requestHeadersStart(call: Call) {
        gesendet = true
    }
}

@Serializable
data class KoppelAntwort(val token: String, val name: String = "Assistent")

@Serializable
data class AssistentZustand(
    val zustand: String = "",
    val spricht: Boolean = false,
    @SerialName("letzte_antwort") val letzteAntwort: String = "",
    @SerialName("letzte_zeit") val letzteZeit: Double = 0.0,
    val lautstaerke: Int? = null,
    val ausgabe: String? = null,
    val timer: List<TimerInfo> = emptyList(),
    /** Bezug (+) bzw. Einspeisung (−) am Netzzähler in kW (Sensor im Webinterface eingestellt); null = nicht eingerichtet
     *  oder gerade unbekannt. */
    @SerialName("strom_kw") val stromKw: Double? = null,
    /** Zustand der Geräte auf den Kacheln (nur die erfragten). */
    val geraete: Map<String, GeraetZustand> = emptyMap(),
    /** Der Pi schneidet gerade das Mikrofon im Raum mit – nur dann lässt sich „im Raum nicht gehört“ melden. */
    val mitschnitt: Boolean = false,
    /** Mikrofon des Geräts im Raum; null = älterer Pi, der es nicht schalten kann. */
    @SerialName("mikrofon_an") val mikrofonAn: Boolean? = null,
)

@Serializable
data class TimerInfo(val name: String, @SerialName("rest_s") val restS: Int = 0, val aktion: Boolean = false)

/** Schnellbefehl: ein gespeicherter Satz (vom Pi aus app.befehle oder selbst auf dem Handy angelegt). */
@Serializable
data class Befehl(
    val titel: String,
    val satz: String = "",
    val symbol: String = "",
    /** Licht/Schalter in Home Assistant: dann schaltet die Kachel direkt um (an → aus, aus → an), ohne KI. */
    val entity: String = "",
)

/** „on“/„off“ (oder unavailable …); Helligkeit 0–100, wenn an und dimmbar. */
@Serializable
data class GeraetZustand(val zustand: String = "", val helligkeit: Int? = null, val entity: String = "") {
    val an: Boolean get() = zustand == "on"
}

/** Für die Auswahl beim Anlegen einer Kachel. */
@Serializable
data class HaGeraet(val entity: String, val name: String = "", val bereich: String = "")

@Serializable
private data class GeraeteListe(val geraete: List<HaGeraet> = emptyList())

@Serializable
private data class SchaltAnfrage(val entity: String)

@Serializable
private data class MikrofonAnfrage(val an: Boolean)

@Serializable
private data class MikrofonAntwort(@SerialName("mikrofon_an") val mikrofonAn: Boolean)

@Serializable
private data class SprechAnfrage(val text: String, val strom: Boolean)

@Serializable
data class BefehlListe(val befehle: List<Befehl> = emptyList())

@Serializable
data class Status(val name: String = "Assistent", val assistent: AssistentZustand? = null)

/** Ein Bild aus der Bildersuche des Pi (Werkzeug bild_suchen); die App lädt es direkt aus dem Netz. */
@Serializable
data class Bild(
    val bild: String,
    val vorschau: String = "",
    val titel: String = "",
    /** Webseite, auf der das Bild steht („Quelle öffnen“). */
    val seite: String = "",
    /** Kurzer Name der Seite, z. B. „pixabay.com“. */
    val quelle: String = "",
) {
    val klein: String get() = vorschau.ifBlank { bild }
}

/**
 * Ein Video unter der Antwort (Werkzeug video_zeigen oder eine gelesene Video-Seite, siehe assistent/videos.py).
 * [einbetten]: Player-Adresse – YouTube (ohne Cookies), Vimeo, Dailymotion spielen in der App; sonst (Mediatheken)
 * öffnet Antippen die Seite bzw. die Mediathek-App.
 */
@Serializable
data class Video(
    val url: String,
    val titel: String = "",
    val vorschau: String = "",
    val quelle: String = "",
    val art: String = "",
    val einbetten: String = "",
    /** Länge, z. B. „12:34“ – leer, wenn unbekannt. */
    val dauer: String = "",
) {
    /** Nur Player der bekannten Anbieter, nur https – alles andere öffnet den Browser. */
    val player: String?
        get() {
            val uri = try {
                java.net.URI(einbetten)
            } catch (e: Exception) {
                return null
            }
            return einbetten.takeIf { uri.scheme == "https" && uri.host in PLAYER }
        }

    companion object {
        val PLAYER = setOf("www.youtube-nocookie.com", "player.vimeo.com", "www.dailymotion.com")
    }
}

@Serializable
data class EinkaufListe(val artikel: List<String> = emptyList(), val erledigt: List<String> = emptyList())

@Serializable
data class EinkaufErgebnis(
    val artikel: List<String> = emptyList(),
    val hinzugefuegt: List<String> = emptyList(),
    @SerialName("stand_schon_drauf") val standSchonDrauf: List<String> = emptyList(),
    val entfernt: List<String> = emptyList(),
    @SerialName("nicht_gefunden") val nichtGefunden: List<String> = emptyList(),
    /** Abgehakte Einträge – stehen in Home Assistant als „erledigt“. */
    val erledigt: List<String> = emptyList(),
    val geloescht: List<String> = emptyList(),
)

@Serializable
private data class KoppelAnfrage(val code: String, val name: String)

@Serializable
private data class EinkaufAnfrage(val hinzufuegen: List<String>, val entfernen: List<String>, val loeschen: List<String> = emptyList())

@Serializable
private data class FrageAnfrage(
    val text: String,
    val laut: Boolean,
    val kachel: Boolean = false,
    /** Laufende Timer des Handys – dann stellt der Pi Timer hier statt im Wohnzimmer (null = wie bisher). */
    @SerialName("handy_timer") val handyTimer: List<TimerAnPi>? = null,
    /** Dateien zur Frage (Base64); fehlt = wie bisher. */
    val anhaenge: List<AnhangDaten>? = null,
)

@Serializable
private data class LogAntwort(val text: String = "")

/** Ein Modell zur Auswahl: [id] geht an den Pi, [titel] wird angezeigt. */
@Serializable
data class KiModell(val id: String, val titel: String = "") {
    val anzeige: String get() = titel.ifBlank { id }
}

/** Was der Pi gerade benutzt („Anbieter“: claude, lokal oder openai). */
@Serializable
data class KiAktiv(val gehirn: String = "", val modell: String = "", val url: String = "")

/**
 * KI-Modell: [aktiv] läuft gerade, [liste] sind die Modelle des eingestellten Anbieters, [modell] ist darin
 * vorgewählt; [hinweis], wenn die Liste nicht abrufbar war (dann eine Ersatzliste).
 */
@Serializable
data class KiAuswahl(
    val aktiv: KiAktiv = KiAktiv(),
    val gehirn: String = "",
    val modell: String = "",
    val liste: List<KiModell> = emptyList(),
    val hinweis: String = "",
)

@Serializable
private data class KiAnfrage(val modell: String)

@Serializable
private data class Hinweis(val hinweis: String = "")

@Serializable
private data class Erkannt(val text: String = "")

/**
 * Schnittstelle zum Webinterface auf dem Pi (`/api/app/…`, siehe docs/WEBINTERFACE.md).
 * [adresse] z. B. „http://192.168.1.20“, [schluessel] der Zugangsschlüssel aus dem Koppeln.
 */
class Api(
    private val adresse: String,
    private val schluessel: String? = null,
    private val client: OkHttpClient = STANDARD_CLIENT,
) {
    suspend fun koppeln(code: String, geraetename: String): KoppelAntwort =
        senden("/api/app/koppeln", KoppelAnfrage.serializer(), KoppelAnfrage(code, geraetename), KoppelAntwort.serializer())

    /** [geraete]: Lichter/Schalter, deren Zustand die Kacheln zeigen. */
    suspend fun status(geraete: List<String> = emptyList()): Status {
        val liste = geraete.filter { it.isNotBlank() }
        val zusatz = if (liste.isEmpty()) ""
            else "?geraete=" + liste.joinToString(",") { java.net.URLEncoder.encode(it.trim(), "UTF-8") }
        return holen("/api/app/status$zusatz", Status.serializer())
    }

    suspend fun befehle(): List<Befehl> = holen("/api/app/befehle", BefehlListe.serializer()).befehle

    suspend fun einkauf(): List<String> = einkaufGanz().artikel

    /** Offene und erledigte Einträge. */
    suspend fun einkaufGanz(): EinkaufListe = holen("/api/app/einkauf", EinkaufListe.serializer())

    /** entfernen = abhaken (bleibt als erledigt stehen), loeschen = ganz aus der Liste. */
    suspend fun einkaufAendern(
        hinzufuegen: List<String> = emptyList(), entfernen: List<String> = emptyList(), loeschen: List<String> = emptyList(),
    ): EinkaufErgebnis =
        senden("/api/app/einkauf", EinkaufAnfrage.serializer(), EinkaufAnfrage(hinzufuegen, entfernen, loeschen), EinkaufErgebnis.serializer())

    /**
     * Frage an den Assistenten; die Antwort kommt Stück für Stück. Wer den Flow abbricht, trennt die Verbindung –
     * dann bricht auch der Pi die Antwort ab (wie „Stopp“). [laut]: zusätzlich im Wohnzimmer sprechen.
     * [kachel]: von einer Schnellbefehl-Taste – der Pi sagt der KI dann, dass sie keine Rückfragen stellen darf.
     * [handyTimer]: laufende Timer des Handys – dann kommen Timer als [FrageEreignis.Timer] zurück.
     * [anhaenge]: Dateien zur Frage; der Pi liest sie und gibt sie dem Modell mit.
     */
    fun fragen(
        text: String, laut: Boolean, kachel: Boolean = false, handyTimer: List<TimerAnPi>? = null,
        anhaenge: List<AnhangDaten>? = null,
    ): Flow<FrageEreignis> = strom(
        "/api/app/fragen", FrageAnfrage.serializer(), FrageAnfrage(text, laut, kachel, handyTimer, anhaenge?.takeIf { it.isNotEmpty() }),
        lesenS = FRAGE_TIMEOUT_S, schreibenS = 300,     // Anhänge: bis 50 MB hochladen
    ) { antwort ->
        val quelle = antwort.body!!.source()
        val leser = SseLeser()
        while (true) {
            val zeile = quelle.readUtf8Line() ?: break
            leser.zeile(zeile)?.let { send(it) }
        }
    }

    /** Spracheingabe „Remote“: WAV (16 kHz, mono, 16 bit) an den Pi, erkannt mit dem dort eingestellten Dienst. */
    suspend fun hoeren(wav: ByteArray): String =
        ausfuehren(anfrage("/api/app/hoeren").post(wav.toRequestBody(WAV_TYP)).build())
            .let { json.decodeFromString(Erkannt.serializer(), it).text }

    /**
     * Ist der Pi erreichbar? Höchstens 3 s (Plan: „Erreichbarkeitstest“). Wirft [ApiFehler.NichtGekoppelt], wenn der
     * Pi zwar antwortet, das Handy aber nicht mehr kennt – das ist kein Netzproblem.
     */
    suspend fun erreichbar(): Boolean = withContext(Dispatchers.IO) {
        val kurz = client.newBuilder().callTimeout(ERREICHBAR_MS, TimeUnit.MILLISECONDS).build()
        try {
            kurz.newCall(anfrage("/api/app/status").get().build()).execute().use {
                if (it.code == 401) throw ApiFehler.NichtGekoppelt()
                true          // auch 5xx: der Pi selbst antwortet
            }
        } catch (e: IOException) {
            false
        }
    }

    /** Licht/Schalter umschalten: an → aus, aus → an (ohne Helligkeit, also die zuletzt eingestellte). */
    suspend fun schalten(entity: String): GeraetZustand =
        senden("/api/app/schalten", SchaltAnfrage.serializer(), SchaltAnfrage(entity), GeraetZustand.serializer())

    /** Lichter und Schalter aus Home Assistant – für die Auswahl beim Anlegen einer Kachel. */
    suspend fun geraete(): List<HaGeraet> = holen("/api/app/geraete", GeraeteListe.serializer()).geraete

    /**
     * Sprachausgabe „Remote“: der Pi spricht [text] mit seiner Stimme und schickt den Ton in Stücken, sobald sie da sind.
     * Ein Pi mit älterem Paket schickt den ganzen Satz als WAV – dann kommt er hier in einem Stück an.
     */
    fun sprechen(text: String): Flow<TonStueck> = strom(
        "/api/app/sprechen", SprechAnfrage.serializer(), SprechAnfrage(text, strom = true), lesenS = 60,
    ) { antwort ->
        val koerper = antwort.body!!
        val rate = antwort.header("X-Sample-Rate")?.toIntOrNull()
        if (rate == null) {
            Wav.lesen(koerper.bytes())?.let { send(it) }
        } else {
            val leser = PcmLeser(rate)
            val puffer = ByteArray(16_384)
            val quelle = koerper.byteStream()
            while (true) {
                val n = quelle.read(puffer)     // liefert, was da ist, wartet nicht auf volle 16 KB
                if (n < 0) break
                leser.stueck(puffer, n)?.let { send(it) }
            }
        }
    }

    /**
     * Log des Pi (Assistent und Webinterface, wie unter System → Logs), die letzten [zeilen] Zeilen (10–5000);
     * mit [suche] nur Zeilen, die den Text enthalten (Groß/klein egal).
     */
    suspend fun logs(zeilen: Int = 300, suche: String = ""): String {
        val teile = listOfNotNull(
            "zeilen=" + zeilen.coerceIn(10, 5000),
            suche.trim().takeIf { it.isNotEmpty() }?.let { "suche=" + java.net.URLEncoder.encode(it, "UTF-8") },
        )
        return holen("/api/app/logs?" + teile.joinToString("&"), LogAntwort.serializer()).text
    }

    /** Modelle des eingestellten Anbieters samt dem, was gerade läuft. Anbieter und Server stellt nur das Webinterface um. */
    suspend fun kiModelle(): KiAuswahl = holen("/api/app/sprachmodell", KiAuswahl.serializer())

    /** Modell umstellen; der Assistent startet dann neu. Antwort: Hinweis des Pi für die Anzeige. */
    suspend fun kiModellSetzen(modell: String): String =
        senden("/api/app/sprachmodell", KiAnfrage.serializer(), KiAnfrage(modell), Hinweis.serializer()).hinweis

    /** „Neue Unterhaltung“: Der Pi vergisst den bisherigen Verlauf der App. */
    suspend fun vergessen() {
        post("/api/app/vergessen", "{}")
    }

    /** Mikrofon des Geräts im Raum (nicht das vom Handy) ein- oder ausschalten; Ergebnis: ist es jetzt an? */
    suspend fun mikrofonSchalten(an: Boolean): Boolean =
        senden("/api/app/mikrofon", MikrofonAnfrage.serializer(), MikrofonAnfrage(an), MikrofonAntwort.serializer()).mikrofonAn

    /** Das Gerät im Raum hat nicht reagiert: Der Pi markiert in seinem Mikrofon-Mitschnitt die letzten 2 Minuten. */
    suspend fun imRaumNichtGehoert() {
        post("/api/app/nicht_gehoert", "{}")
    }

    /** Musik vom NAS und Radio: was läuft, Lautstärke, Sammlung ({"eingerichtet": false}, wenn keine Musik eingerichtet ist). */
    suspend fun musik(): MusikStatus = holen("/api/app/musik", MusikStatus.serializer())

    /** Passende Künstler, Alben, Titel und Playlists aus der Sammlung. */
    suspend fun musikSuche(suche: String): MusikSuche =
        holen("/api/app/musik/suche?q=" + java.net.URLEncoder.encode(suche, "UTF-8").replace("+", "%20"), MusikSuche.serializer())

    /**
     * Steuern oder etwas abspielen; die Antwort ist der neue Zustand samt kurzer Rückmeldung ([MusikStatus.text]).
     * Leere Felder fallen weg (Standardwerte werden nicht geschickt): der Pi erkennt am Vorhandenen, was gemeint ist.
     */
    suspend fun musikBefehl(befehl: MusikBefehl): MusikStatus =
        senden("/api/app/musik", MusikBefehl.serializer(), befehl, MusikStatus.serializer())

    /** Die Radiostationen (Name und Adresse) in der eingetragenen Reihenfolge – dieselbe Liste wie im Webinterface. */
    suspend fun radioSender(): List<RadioSender> =
        holen("/api/app/radio", RadioListe.serializer()).sender

    /** Sender anlegen oder (mit [RadioSender.id]) ändern; Antwort: die neue Liste. */
    suspend fun radioSetzen(sender: RadioSender): List<RadioSender> =
        senden("/api/app/radio", RadioSender.serializer(), sender, RadioListe.serializer()).sender

    suspend fun radioLoeschen(id: String): List<RadioSender> =
        senden("/api/app/radio", RadioLoeschen.serializer(), RadioLoeschen(id), RadioListe.serializer()).sender

    // ------------------------------------------------------------ intern

    private suspend fun <T> holen(pfad: String, antwort: KSerializer<T>): T =
        json.decodeFromString(antwort, ausfuehren(anfrage(pfad).get().build()))

    private suspend fun <A, T> senden(pfad: String, art: KSerializer<A>, daten: A, antwort: KSerializer<T>): T =
        json.decodeFromString(antwort, post(pfad, json.encodeToString(art, daten)))

    private suspend fun post(pfad: String, koerper: String): String =
        ausfuehren(anfrage(pfad).post(koerper.toRequestBody(JSON_TYP)).build())

    /**
     * Anfrage, deren Antwort in Stücken kommt; [lesen] schickt sie weiter. Jedes Sammeln ist eine neue Anfrage, Abbrechen
     * trennt die Verbindung. [lesenS]/[schreibenS]: so viele Sekunden darf beim Lesen bzw. Hochladen Ruhe sein.
     */
    private fun <A, T> strom(
        pfad: String, art: KSerializer<A>, daten: A, lesenS: Long, schreibenS: Long = SCHREIBEN_S,
        lesen: suspend ProducerScope<T>.(Response) -> Unit,
    ): Flow<T> = callbackFlow {
        val waechter = Sendewaechter()
        val call = client.newBuilder().eventListener(waechter).readTimeout(lesenS, TimeUnit.SECONDS).writeTimeout(schreibenS, TimeUnit.SECONDS).build()
            .newCall(anfrage(pfad).post(json.encodeToString(art, daten).toRequestBody(JSON_TYP)).build())
        launch(Dispatchers.IO) {
            try {
                call.execute().use { antwort ->
                    if (!antwort.isSuccessful) throw fehler(antwort.code, antwort.body?.string().orEmpty(), pfad)
                    lesen(antwort)
                }
                close()
            } catch (e: ApiFehler) {
                close(e)
            } catch (e: IOException) {      // auch mittendrin, z. B. beim Wechsel von Mobilfunk auf WLAN
                close(if (call.isCanceled()) null else ApiFehler.NichtErreichbar(e.javaClass.simpleName, waechter.gesendet))
            }
        }
        awaitClose { call.cancel() }
    }

    private fun anfrage(pfad: String): Request.Builder {
        val b = Request.Builder().url(adresse.trimEnd('/') + pfad).header("X-Assistent", "1")
        if (!schluessel.isNullOrEmpty()) b.header("Authorization", "Bearer $schluessel")
        return b
    }

    private suspend fun ausfuehren(anfrage: Request): String = withContext(Dispatchers.IO) {
        val waechter = Sendewaechter()
        val antwort = try {
            client.newBuilder().eventListener(waechter).build().newCall(anfrage).execute()
        } catch (e: IOException) {
            throw ApiFehler.NichtErreichbar(e.javaClass.simpleName, waechter.gesendet)
        }
        antwort.use {
            val text = try {
                it.body?.string().orEmpty()
            } catch (e: IOException) {
                throw ApiFehler.NichtErreichbar(e.javaClass.simpleName)
            }
            if (it.isSuccessful) text else throw fehler(it.code, text, anfrage.url.encodedPath)
        }
    }

    private fun fehler(status: Int, text: String, pfad: String): ApiFehler =
        if (status == 401 && pfad != "/api/app/koppeln") ApiFehler.NichtGekoppelt()
        else ApiFehler.Server(status, fehlertext(text) ?: "Fehler $status", nichtFreigegeben(text))

    /** Der Pi schaltet das Gerät nicht, weil es im Webinterface unter „Freigaben“ nicht erlaubt ist. */
    private fun nichtFreigegeben(text: String): Boolean = try {
        json.parseToJsonElement(text).jsonObject["nicht_freigegeben"]?.jsonPrimitive?.content == "true"
    } catch (e: Exception) {
        false
    }

    private fun fehlertext(text: String): String? = try {
        json.parseToJsonElement(text).jsonObject["fehler"]?.jsonPrimitive?.content
    } catch (e: Exception) {
        null
    }

    companion object {
        private val JSON_TYP = "application/json; charset=utf-8".toMediaType()
        private val WAV_TYP = "audio/wav".toMediaType()
        const val ERREICHBAR_MS = 3_000L

        /** So lange darf zwischen zwei Antwortstücken Ruhe sein (Werkzeuge, Websuche) – wie auf dem Pi. */
        private const val FRAGE_TIMEOUT_S = 300L
        private const val SCHREIBEN_S = 20L
        val json = Json { ignoreUnknownKeys = true }

        /** 3 s für den Verbindungsaufbau: so lange gilt der Pi beim Öffnen der App als „erreichbar“ (Plan). */
        val STANDARD_CLIENT: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(3, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .writeTimeout(SCHREIBEN_S, TimeUnit.SECONDS)
            .build()
    }
}
