package de.wohnzimmer.assistent.daten

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class KopplungslinkTest {
    @Test
    fun liestLinkAusDemWebinterface() {
        // genau so, wie /api/kopplung ihn baut (Adresse URL-kodiert)
        val k = Kopplungslink.lesen("localsmarthome://koppeln?u=http%3A%2F%2F192.168.1.20%3A8180&c=483920")
        assertEquals(Kopplung("http://192.168.1.20:8180", "483920"), k)
    }

    @Test
    fun lehntFremdeOderKaputteLinksAb() {
        listOf(
            "https://example.com/?u=x&c=123456",
            "localsmarthome://anderes?u=http%3A%2F%2Fpi%3A8080&c=123456",
            "localsmarthome://koppeln?u=http%3A%2F%2Fpi%3A8080",
            "localsmarthome://koppeln?c=123456",
            "localsmarthome://koppeln?u=http%3A%2F%2Fpi%3A8080&c=12345",
            "localsmarthome://koppeln?u=http%3A%2F%2Fpi%3A8080%2Fapi&c=123456",
            "kein link",
            "",
        ).forEach { assertNull(it, Kopplungslink.lesen(it)) }
    }

    @Test
    fun adresseVonHand() {
        assertEquals("http://192.168.1.20:8180", Kopplungslink.adresseBereinigen(" 192.168.1.20:8180/ "))
        assertEquals("http://claude.heim.local:8180", Kopplungslink.adresseBereinigen("http://claude.heim.local:8180"))
        assertEquals("https://pi.example:8443", Kopplungslink.adresseBereinigen("https://pi.example:8443"))
        assertNull(Kopplungslink.adresseBereinigen(""))
        assertNull(Kopplungslink.adresseBereinigen("http://"))
        assertNull(Kopplungslink.adresseBereinigen("http://pi:8080/api/app"))
    }

    @Test
    fun codeVonHand() {
        assertEquals("483920", Kopplungslink.codeBereinigen("483 920"))
        assertEquals("483920", Kopplungslink.codeBereinigen("483-920"))
        assertNull(Kopplungslink.codeBereinigen("48392"))
        assertNull(Kopplungslink.codeBereinigen("4839201"))
        assertNull(Kopplungslink.codeBereinigen("48a920"))
    }
}
