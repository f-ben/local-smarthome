package de.wohnzimmer.assistent.daten

import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.net.InetSocketAddress
import java.util.Collections

/** Reiter „Musik“, Seite Radio: Schalter, Senderliste, Bearbeiten und Abspielen gegen einen nachgebauten Pi. */
class RadioTest {
    private lateinit var server: HttpServer
    private val anfragen: MutableList<String> = Collections.synchronizedList(mutableListOf())

    private val swr = RadioSender("aaaa1111", "SWR3", "https://swr.example/swr3.m3u")
    private val tot = RadioSender("bbbb2222", "Tot", "https://tot.example/x")

    /** Antwort des Pi auf POST /api/app/radio bzw. GET; die Tests stellen sie um. */
    @Volatile private var liste = 200 to """{"sender": [${zeile(swr)}, ${zeile(tot)}], "stand": "x"}"""
    @Volatile private var speichern = 200 to """{"ok": true, "sender": [${zeile(swr)}], "stand": "y"}"""
    @Volatile private var laeuft = """{"eingerichtet": true, "sammlung": true, "art": "sammlung", "zustand": "aus", "lautstaerke": 40}"""

    private val radioLaeuft = """{"eingerichtet": true, "sammlung": false, "art": "radio", "zustand": "spielt", "anzahl": 1,
        "position": 0, "name": "SWR3", "lautstaerke": 40, "zeit_s": null, "dauer_s": null, "laeuft": "Toto – Africa",
        "sender": {"id": "aaaa1111", "name": "SWR3"}, "titel": {"pfad": "", "titel": "SWR3", "kuenstler": "", "album": ""}}"""

    private fun zeile(s: RadioSender) = """{"id": "${s.id}", "name": "${s.name}", "url": "${s.url}"}"""

    @Before
    fun starten() {
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { ex ->
            val koerper = ex.requestBody.readBytes().decodeToString()
            anfragen += "${ex.requestMethod} ${ex.requestURI.rawPath} $koerper".trim()
            val (code, text) = when (ex.requestURI.path) {
                "/api/app/radio" -> if (ex.requestMethod == "GET") liste else speichern
                "/api/app/musik" -> when {
                    ex.requestMethod == "GET" -> 200 to laeuft
                    "bbbb2222" in koerper -> 502 to """{"fehler": "Den Sender Tot erreiche ich gerade nicht."}"""
                    else -> { laeuft = radioLaeuft; 200 to radioLaeuft.replaceFirst("{", """{"text": "SWR3 läuft.", """) }
                }
                else -> 404 to """{"fehler": "nicht gefunden"}"""
            }
            val raus = text.toByteArray()
            ex.sendResponseHeaders(code, raus.size.toLong())
            ex.responseBody.use { it.write(raus) }
        }
        server.start()
    }

    @After
    fun stoppen() = server.stop(0)

    private val api get() = Api("http://127.0.0.1:${server.address.port}", "schluessel")

    @OptIn(ExperimentalCoroutinesApi::class)
    private fun TestScope.bis(bedingung: () -> Boolean) {
        repeat(300) {
            advanceUntilIdle()
            if (bedingung()) return
            Thread.sleep(10)
        }
        throw AssertionError("nicht eingetreten")
    }

    // ---------------------------------------------------------------- Logik

    @Test
    fun schalterNimmtDieGemerkteStellungSonstWasPasst() {
        val radio = MusikStatus(art = "radio", sender = LaufenderSender("a", "SWR3"), zustand = "spielt")
        assertTrue(MusikLogik.radioAnsicht(true, MusikStatus()))
        assertFalse("Gewähltes bleibt, auch wenn Radio läuft", MusikLogik.radioAnsicht(false, radio))
        assertTrue(MusikLogik.radioAnsicht(null, radio))
        assertFalse(MusikLogik.radioAnsicht(null, MusikStatus()))
        assertTrue("ohne NAS gibt es nur Radio", MusikLogik.radioAnsicht(null, MusikStatus(sammlung = false)))
        assertTrue(MusikLogik.radioAnsicht(null, MusikStatus(eingerichtet = false)))
    }

    @Test
    fun zeileUnterDemSendernamen() {
        val spielt = MusikStatus(art = "radio", sender = LaufenderSender(swr.id, swr.name), zustand = "spielt")
        assertEquals("läuft gerade", MusikLogik.senderZeile(swr, MusikZustand(status = spielt)))
        assertEquals("tot.example", MusikLogik.senderZeile(tot, MusikZustand(status = spielt)))
        assertEquals("pausiert", MusikLogik.senderZeile(swr, MusikZustand(status = spielt.copy(zustand = "pause"))))
        assertEquals("swr.example", MusikLogik.senderZeile(swr, MusikZustand(status = spielt.copy(zustand = "gestoppt"))))
        assertEquals("swr.example", MusikLogik.senderZeile(swr, MusikZustand(status = spielt.copy(art = "sammlung"))))
        assertEquals("verbindet …", MusikLogik.senderZeile(tot, MusikZustand(status = spielt, verbindet = tot.id)))
        assertEquals("wdr.example", MusikLogik.rechner("http://nutzer:geheim@wdr.example:8000/live.mp3?x=1"))
        assertEquals("wdr.example", MusikLogik.rechner("https://wdr.example?a=b@c"))
    }

    @Test
    fun beimRadioKeineWarteschlange() {
        val s = Api.json.decodeFromString(MusikStatus.serializer(), radioLaeuft)
        assertTrue(s.radio && s.hatTitel)
        assertEquals("Toto – Africa", s.laeuft)
        assertEquals("SWR3", s.titel?.anzeige)
        assertEquals("", MusikLogik.warteschlange(s))
        assertEquals("bereit", MusikLogik.unterzeile(MusikZustand(status = s.copy(zustand = "aus")), offline = false))
    }

    @Test
    fun aeltererPiOhneRadioFelder() {
        val s = Api.json.decodeFromString(MusikStatus.serializer(), """{"eingerichtet": true, "zustand": "aus"}""")
        assertTrue(s.sammlung)
        assertFalse(s.radio)
    }

    // ---------------------------------------------------------------- Api

    @Test
    fun anlegenAendernUndLoeschenSchickenWasDerPiErwartet() = runTest {
        assertEquals(listOf(swr, tot), api.radioSender())
        api.radioSetzen(RadioSender(name = "1LIVE", url = "http://x.example/a"))
        assertEquals("""POST /api/app/radio {"name":"1LIVE","url":"http://x.example/a"}""", anfragen.last())
        api.radioSetzen(swr)
        assertEquals("""POST /api/app/radio {"id":"aaaa1111","name":"SWR3","url":"https://swr.example/swr3.m3u"}""", anfragen.last())
        assertEquals(listOf(swr), api.radioLoeschen(tot.id))
        assertEquals("""POST /api/app/radio {"loeschen":"bbbb2222"}""", anfragen.last())
    }

    // ---------------------------------------------------------------- Modell

    private fun TestScope.modell() = MusikModell({ api }, TestScope(StandardTestDispatcher(testScheduler)))

    @Test
    fun antippenSpieltUndNochmalAntippenStoertNicht() = runTest {
        val m = modell()
        m.laden(); m.senderLaden()
        assertEquals(2, m.zustand.value.sender?.size)
        m.senderSpielen(swr)
        assertEquals(swr.id, m.zustand.value.verbindet)
        m.senderSpielen(tot)                                   // während des Verbindens gesperrt
        bis { m.zustand.value.verbindet == null }
        assertEquals("""POST /api/app/musik {"radio":"aaaa1111"}""", anfragen.last())
        assertEquals("SWR3", m.zustand.value.status?.sender?.name)
        val vorher = anfragen.size
        m.senderSpielen(swr)
        assertNull(m.zustand.value.verbindet)
        assertEquals("läuft schon: kein Neustart", vorher, anfragen.size)
    }

    @Test
    fun pausierterSenderGehtWeiter() = runTest {
        laeuft = radioLaeuft.replace("\"spielt\"", "\"pause\"")
        val m = modell()
        m.laden()
        m.senderSpielen(swr)
        bis { m.zustand.value.status?.spielt == true }
        assertEquals("""POST /api/app/musik {"aktion":"weiter"}""", anfragen.last())
    }

    /** Der Grund muss stehen bleiben: das Aktualisieren alle 2 s hätte ihn sofort wieder gelöscht. */
    @Test
    fun toterSenderMeldetSichUndDieMeldungBleibt() = runTest {
        val m = modell()
        m.laden()
        m.senderSpielen(tot)
        bis { m.zustand.value.verbindet == null }
        m.laden()
        assertEquals("Den Sender Tot erreiche ich gerade nicht.", m.zustand.value.fehler)
        m.senderSpielen(swr)
        assertNull("der nächste Versuch räumt sie weg", m.zustand.value.fehler)
        bis { m.zustand.value.verbindet == null }
    }

    @Test
    fun dialogBleibtBeiEinemFehlerOffenUndSchliesstNachDemSpeichern() = runTest {
        val m = modell()
        m.senderNeu()
        assertTrue(m.zustand.value.dialog!!.neu)
        m.dialogAendern("SWR3", " ")
        m.dialogSpeichern()
        assertTrue("ohne Adresse wird nichts geschickt", anfragen.isEmpty())

        speichern = 400 to """{"fehler": "Sender 3 („SWR3“): Den Namen gibt es schon."}"""
        m.dialogAendern(" SWR3 ", " https://a.example/b ")
        m.dialogSpeichern()
        bis { m.zustand.value.dialog?.fehler != null }
        assertEquals("Den Namen gibt es schon.", m.zustand.value.dialog?.fehler)
        assertFalse(m.zustand.value.dialog!!.speichert)
        assertEquals("""POST /api/app/radio {"name":"SWR3","url":"https://a.example/b"}""", anfragen.last())

        speichern = 200 to """{"ok": true, "sender": [${zeile(swr)}]}"""
        m.dialogAendern("SWR 3", "https://a.example/b")
        assertNull("beim Tippen verschwindet der alte Grund", m.zustand.value.dialog?.fehler)
        m.dialogSpeichern()
        bis { m.zustand.value.dialog == null }
        assertEquals(listOf(swr), m.zustand.value.sender)
    }

    @Test
    fun loeschenUndSchonGeloescht() = runTest {
        val m = modell()
        m.senderLaden()
        m.senderLoeschen(tot)
        bis { m.zustand.value.sender?.size == 1 }
        speichern = 400 to """{"fehler": "Den Sender gibt es nicht mehr."}"""
        liste = 200 to """{"sender": []}"""
        m.senderLoeschen(swr)
        bis { m.zustand.value.sender?.isEmpty() == true }
        assertEquals("Den Sender gibt es nicht mehr.", m.zustand.value.fehler)
    }

    @Test
    fun aeltererPiKenntDieListeNicht() = runTest {
        liste = 404 to """{"fehler": "nicht gefunden"}"""
        val m = modell()
        m.senderLaden()
        assertEquals(emptyList<RadioSender>(), m.zustand.value.sender)
        assertNotNull(m.zustand.value.fehler)
        m.meldungWeg()
        m.senderLaden()
        assertNull("nur einmal melden", m.zustand.value.fehler)
    }
}
