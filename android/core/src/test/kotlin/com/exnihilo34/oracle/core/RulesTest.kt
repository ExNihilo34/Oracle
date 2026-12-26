package com.exnihilo34.oracle.core

import java.io.File
import java.util.Base64
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class RulesTest {
    @Test
    fun addressesAreCleanedUp() {
        assertEquals("https://my-pc.tailnet.ts.net", ServerAddress.normalize("  my-pc.tailnet.ts.net/ "))
        assertEquals("https://my-pc.tailnet.ts.net:8443", ServerAddress.normalize("https://my-pc.tailnet.ts.net:8443/#pair=X"))
        assertEquals("http://192.168.1.20:8484", ServerAddress.normalize("192.168.1.20"))
        assertNull(ServerAddress.normalize(""))
        assertNull(ServerAddress.normalize("not an address"))
        assertNull(ServerAddress.normalize("https://pc:99999"))
    }

    @Test
    fun pairingCodesAreFormatted() {
        assertEquals("ABCD-EFGH", ServerAddress.formatCode(" abcd efgh "))
        val scanned = ServerAddress.parsePairing("https://my-pc.tailnet.ts.net/#pair=ABCD-EFGH")
        assertEquals("https://my-pc.tailnet.ts.net", ServerAddress.normalize(scanned.server!!))
        assertEquals("ABCD-EFGH", scanned.code)
    }

    @Test
    fun chatsAreGroupedByDay() {
        val now = java.util.Calendar.getInstance().apply { set(2026, 11, 9, 15, 0, 0) }.timeInMillis
        val day = 24 * 3600 * 1000L
        val chats = listOf(
            ChatSummary("a", "Today", updatedAt = now - 1000),
            ChatSummary("b", "Starred", updatedAt = now - 40 * day, starred = true),
            ChatSummary("c", "Yesterday", updatedAt = now - day),
            ChatSummary("d", "Week", updatedAt = now - 4 * day),
            ChatSummary("e", "Old", updatedAt = now - 90 * day),
            ChatSummary("f", "Project chat", updatedAt = now, kind = "project"),
        )
        val sections = Session.sections(chats, "", now)
        assertEquals(listOf("Starred", "Today", "Yesterday", "Previous 7 days", "Older"), sections.map { it.title })
        assertEquals(listOf("a"), sections[1].chats.map { it.id })
        assertEquals(listOf("d"), Session.sections(chats, "week", now).flatMap { it.chats }.map { it.id })
        // A project's chats stay on its page, except a starred one; a search finds them all.
        val mixed = listOf(ChatSummary("p", "Roof", now, projectId = "h"), ChatSummary("s", "Roof plan", now, starred = true, projectId = "h"),
            ChatSummary("o", "Roof tiles", now))
        assertEquals(listOf("s", "o"), Session.sections(mixed, "", now).flatMap { it.chats }.map { it.id })
        assertEquals(setOf("p", "s", "o"), Session.sections(mixed, "roof", now).flatMap { it.chats }.map { it.id }.toSet())
    }

    @Test
    fun statusSummaryNamesTheModel() {
        val status = OracleStatus(model = CurrentModel(id = "m", name = "Gemma 4 12B", state = "loading", progress = 0.5))
        val summary = Session.summary(SessionState(status = status, connection = Connection.ONLINE))
        assertEquals("Loading Gemma 4 12B · 50%", summary.text)
        assertEquals(StatusSummary.Tone.BUSY, summary.tone)
        assertEquals("Reconnecting…", Session.summary(SessionState(status = status, connection = Connection.RECONNECTING)).text)
    }

    @Test
    fun uploadBodyIsBase64InPieces() {
        val dir = kotlin.io.path.createTempDirectory().toFile()
        val source = File(dir, "a.bin")
        val bytes = ByteArray(10_001) { (it * 7).toByte() }
        source.writeBytes(bytes)
        val out = File(dir, "body.json")
        UploadBody.write("notes \"1\".txt", source, out, chunkBytes = 1000)
        val json = J.obj(out.readText())!!
        assertEquals("notes \"1\".txt", json.str("name"))
        assertTrue(Base64.getDecoder().decode(json.str("data")).contentEquals(bytes))
        dir.deleteRecursively()
    }

    @Test
    fun statusIsReadTolerantly() {
        val status = OracleStatus.from(J.obj("""{"app":{"name":"Oracle","version":"2.2.0"},"model":{"id":"x","name":"Qwen","state":"loaded","vision":true},"features":["tools","projects"],"hardware":{"text":"RTX 4090"},"unknown":1}""")!!)
        assertEquals("2.2.0", status.appVersion)
        assertTrue(status.has(Features.PROJECTS))
        assertTrue(status.model.vision)
        assertEquals("RTX 4090", status.hardwareText)
    }

    @Test
    fun revealNeverSplitsACharacter() {
        val text = "Hi 👋🏽 there"
        val reveal = Reveal("", 0.0)
        var now = 0.0
        repeat(200) {
            now += 16.0
            reveal.step(text, now, ended = true)
            val shown = reveal.visible(text)
            assertTrue(shown.isEmpty() || !Character.isHighSurrogate(shown.last()), "split at ${shown.length}")
        }
        assertTrue(reveal.isComplete(text))
    }
}
