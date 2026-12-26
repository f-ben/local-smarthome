package de.wohnzimmer.assistent.daten

import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import java.net.InetSocketAddress
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Jede Anfrage der App an den Pi: Weg, Adresse, Inhalt und was aus der Antwort wird – dazu Abbrechen und Abreißen. */
class SchnittstelleTest {
    private lateinit var server: HttpServer
    private val anfragen = java.util.Collections.synchronizedList(mutableListOf<String>())
    private val koepfe = java.util.Collections.synchronizedList(mutableListOf<String>())
    private val abgebrochen = CountDownLatch(1)

    @Volatile
    private var antwort: String = "{}"

    @Volatile
    private var status = 200

    @Volatile
    private var warten: CountDownLatch? = null
    private val api get() = Api("http://127.0.0.1:${server.address.port}/", "k")

    @Before
    fun starten() {
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.executor = java.util.concurrent.Executors.newCachedThreadPool()
        server.createContext("/") { ex ->
            anfragen += "${ex.requestMethod} ${ex.requestURI} ${ex.requestBody.readBytes().decodeToString()}".trim()
            koepfe += listOf("Authorization", "X-Assistent", "Content-Type").joinToString("|") { ex.requestHeaders.getFirst(it) ?: "-" }
            warten?.await(5, TimeUnit.SECONDS)
            val raus = antwort.toByteArray()
            ex.sendResponseHeaders(status, raus.size.toLong())
            ex.responseBody.use { it.write(raus) }
        }
        server.createContext("/api/app/sprechen") { ex ->
            anfragen += "${ex.requestMethod} ${ex.requestURI} ${ex.requestBody.readBytes().decodeToString()}"
            ex.responseHeaders.add("X-Sample-Rate", "24000")
            ex.sendResponseHeaders(200, 0)
            try {
                ex.responseBody.use { aus -> repeat(300) { aus.write(ByteArray(64)); aus.flush(); Thread.sleep(10) } }
            } catch (e: java.io.IOException) {
                abgebrochen.countDown()
            }
        }
        server.start()
    }

    @After
    fun stoppen() = server.stop(0)

    private fun <T> pruefen(anfrage: String, json: String, ergebnis: T, tun: suspend (Api) -> T) = runBlocking {
        antwort = json
        assertEquals(ergebnis, tun(api))
        assertEquals(anfrage, anfragen.last())
        val typ = if (anfrage.startsWith("GET")) "-" else "application/json; charset=utf-8"
        assertEquals("Bearer k|1|$typ", koepfe.last())
    }

    @Test
    fun alleAnfragen() {
        pruefen("""POST /api/app/koppeln {"code":"123456","name":"Pixel „8“"}""", """{"token": "t"}""", KoppelAntwort("t", "Assistent")) {
            it.koppeln("123456", "Pixel „8“") }
        pruefen("GET /api/app/status", """{"name": "Alexa", "neu": {}}""", Status("Alexa", null)) { it.status(listOf(" ", "")) }
        pruefen("GET /api/app/status?geraete=light.a%26b,switch.c", """{"assistent": {"zustand": "x"}}""",
            Status("Assistent", AssistentZustand("x"))) { it.status(listOf(" light.a&b ", "switch.c")) }
        pruefen("GET /api/app/befehle", """{"befehle": [{"titel": "A"}]}""", listOf(Befehl("A"))) { it.befehle() }
        pruefen("GET /api/app/befehle", "{}", emptyList()) { it.befehle() }
        pruefen("GET /api/app/einkauf", """{"artikel": ["Eier"], "erledigt": ["Tee"]}""", EinkaufListe(listOf("Eier"), listOf("Tee"))) {
            it.einkaufGanz() }
        pruefen("""POST /api/app/einkauf {"hinzufuegen":["Käse \"mild\""],"entfernen":["Tee"],"loeschen":["Öl"]}""",
            """{"artikel": ["Käse"], "stand_schon_drauf": ["Salz"], "nicht_gefunden": ["Öl"]}""",
            EinkaufErgebnis(listOf("Käse"), standSchonDrauf = listOf("Salz"), nichtGefunden = listOf("Öl"))) {
            it.einkaufAendern(listOf("Käse \"mild\""), listOf("Tee"), listOf("Öl")) }
        pruefen("""POST /api/app/schalten {"entity":"light.a"}""", """{"zustand": "on", "helligkeit": 5}""", GeraetZustand("on", 5)) {
            it.schalten("light.a") }
        pruefen("GET /api/app/geraete", """{"geraete": [{"entity": "light.a"}]}""", listOf(HaGeraet("light.a"))) { it.geraete() }
        pruefen("GET /api/app/logs?zeilen=10&suche=%C3%A4+%26", """{"text": "a\nb"}""", "a\nb") { it.logs(1, " ä & ") }
        pruefen("GET /api/app/sprachmodell", """{"modell": "m"}""", KiAuswahl(modell = "m")) { it.kiModelle() }
        pruefen("""POST /api/app/sprachmodell {"modell":"m"}""", """{"hinweis": "gut"}""", "gut") { it.kiModellSetzen("m") }
        pruefen("""POST /api/app/vergessen {}""", "kein json", Unit) { it.vergessen() }
        pruefen("GET /api/app/musik", """{"eingerichtet": false}""", MusikStatus(eingerichtet = false)) { it.musik() }
        pruefen("GET /api/app/musik/suche?q=a%20%2B%20%26", """{"listen": ["L"]}""", MusikSuche(listen = listOf("L"))) { it.musikSuche("a + &") }
        pruefen("""POST /api/app/musik {"radio":"3"}""", """{"text": "läuft"}""", MusikStatus(text = "läuft")) {
            it.musikBefehl(MusikBefehl(radio = "3")) }
        val sender = """{"sender": [{"id": "1", "name": "SWR3", "url": "http://x"}]}"""
        val liste = listOf(RadioSender("1", "SWR3", "http://x"))
        pruefen("GET /api/app/radio", sender, liste) { it.radioSender() }
        pruefen("""POST /api/app/radio {"name":"SWR3","url":"http://x"}""", sender, liste) { it.radioSetzen(RadioSender("", "SWR3", "http://x")) }
        pruefen("""POST /api/app/radio {"loeschen":"1"}""", "{}", emptyList()) { it.radioLoeschen("1") }
    }

    @Test
    fun hoerenSchicktTonUndLiestDenText() = runBlocking {
        antwort = """{"text": "Milch"}"""
        assertEquals("Milch", api.hoeren("RIFF".toByteArray()))
        assertEquals("POST /api/app/hoeren RIFF", anfragen.single())
        assertEquals("Bearer k|1|audio/wav", koepfe.single())
    }

    @Test
    fun jederWegMeldetDenFehlerDesPi() = runBlocking {
        val wege = listOf<suspend (Api) -> Unit>({ it.status() }, { it.schalten("light.a") }, { it.fragen("x", false).toList() }, { it.hoeren(ByteArray(2)) })
        for (weg in wege) {
            status = 500
            antwort = """{"fehler": "kaputt"}"""
            try { weg(api); fail() } catch (e: ApiFehler.Server) { assertEquals(500 to "kaputt", e.status to e.message) }
            antwort = "<html>"
            try { weg(api); fail() } catch (e: ApiFehler.Server) { assertEquals("Fehler 500", e.message) }
            status = 401
            try { weg(api); fail() } catch (e: ApiFehler.NichtGekoppelt) { }
        }
    }

    @Test
    fun stoppBeimVorlesenTrenntDieVerbindung() = runBlocking {
        val erstes = withTimeout(5_000) { api.sprechen("Hallo").first() }
        assertEquals(24_000, erstes.rate)
        assertTrue("Der Pi hätte das Auflegen bemerken müssen", abgebrochen.await(5, TimeUnit.SECONDS))
        assertEquals("""POST /api/app/sprechen {"text":"Hallo","strom":true}""", anfragen.single())
    }

    @Test
    fun jedesSammelnIstEineNeueAnfrage() = runBlocking {
        // mitWiederholung und der Vorleser holen denselben Fluss womöglich noch einmal
        antwort = "event: fertig\ndata: {\"antwort\": \"ja\"}\n\n"
        val fluss = api.fragen("x", false)
        assertTrue(anfragen.isEmpty())
        repeat(2) { assertEquals(listOf(FrageEreignis.Fertig("ja")), fluss.toList()) }
        assertEquals(2, anfragen.size)
    }

    @Test
    fun abgebrochenesLadenDerMusikIstKeinFehler() = runBlocking {
        // Bildschirm verlassen, während der Pi noch antwortet: kein Fehlertext, und das Abbrechen kommt an
        warten = CountDownLatch(1)
        val aufgaben = Job()
        val m = MusikModell({ api }, CoroutineScope(Dispatchers.Default + aufgaben))
        var gemeldet: Throwable? = null
        val fertig = CompletableDeferred<Unit>()
        val laden = launch(Dispatchers.Default) {
            try { m.laden() } catch (e: Throwable) { gemeldet = e; throw e } finally { fertig.complete(Unit) }
        }
        m.senderSpielen(RadioSender("1", "SWR3", "http://x"))
        m.aktion("pause")
        withTimeout(5_000) { while (anfragen.size < 3) kotlinx.coroutines.delay(5) }
        laden.cancel()
        aufgaben.cancel()
        warten!!.countDown()
        laden.join()
        aufgaben.cancelAndJoin()
        fertig.await()
        assertTrue(gemeldet is java.util.concurrent.CancellationException)
        val z = m.zustand.value
        assertEquals(listOf(null, null, null, null), listOf(z.fehler, z.ladeFehler, z.meldung, z.status))
        assertEquals("der Sender „verbindet“ nicht ewig", null, z.verbindet)
    }
}
