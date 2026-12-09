package com.exnihilo34.oracle.core

import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlinx.serialization.json.JsonArray
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class VoiceAndUpdatesTest {
    private fun wav(samples: ShortArray, rate: Int = 24000): ByteArray {
        val data = ByteBuffer.allocate(samples.size * 2).order(ByteOrder.LITTLE_ENDIAN).apply { samples.forEach { putShort(it) } }.array()
        val out = ByteArrayOutputStream()
        fun le(v: Int, n: Int) = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(v).array().copyOf(n)
        out.write("RIFF".toByteArray()); out.write(le(36 + data.size, 4)); out.write("WAVE".toByteArray())
        out.write("fmt ".toByteArray()); out.write(le(16, 4)); out.write(le(1, 2)); out.write(le(1, 2))
        out.write(le(rate, 4)); out.write(le(rate * 2, 4)); out.write(le(2, 2)); out.write(le(16, 2))
        out.write("LIST".toByteArray()); out.write(le(3, 4)); out.write(byteArrayOf(1, 2, 3, 0))
        out.write("data".toByteArray()); out.write(le(data.size, 4)); out.write(data)
        return out.toByteArray()
    }

    @Test
    fun wavFilesAreRead() {
        val samples = ShortArray(2400) { (if (it % 2 == 0) 8000 else -8000).toShort() }
        val pcm = Pcm.fromWav(wav(samples))
        assertEquals(24000, pcm.sampleRate)
        assertEquals(1, pcm.channels)
        assertEquals(2400, pcm.samples.size)
        assertEquals(100.0, pcm.durationMs)
        assertTrue(pcm.envelope().all { it > 0.0 })
    }

    @Test
    fun turnDetectorHearsSpeechAndAPause() {
        val d = TurnDetector(silenceMs = 1300.0, maxMs = 120000.0)
        var t = 0.0
        val events = mutableListOf<TurnDetector.Event>()
        repeat(20) { t += 50; events += d.feed(0.02, t) }
        repeat(30) { t += 50; events += d.feed(0.8, t) }
        repeat(40) { t += 50; events += d.feed(0.02, t) }
        assertEquals(listOf(TurnDetector.Event.START, TurnDetector.Event.END), events.filter { it != TurnDetector.Event.NONE })
    }

    @Test
    fun captionTailKeepsTheLastWords() {
        val long = (1..60).joinToString(" ") { "word$it" }
        val tail = Talk.tail(long)
        assertTrue(tail.startsWith("…word"))
        assertTrue(tail.endsWith("word60"))
        assertTrue(tail.length <= Talk.CAPTION_CHARS)
    }

    private fun release(tag: String, draft: Boolean = false, apk: String? = null, host: String = "github.com") = """
        {"tag_name":"$tag","draft":$draft,"prerelease":false,"html_url":"https://github.com/ExNihilo34/Oracle/releases/tag/$tag","body":"notes",
         "assets":[{"name":"${apk ?: "Oracle-Android-${tag.removePrefix("android-")}.apk"}","size":100,"digest":"sha256:ABC",
                    "browser_download_url":"https://$host/ExNihilo34/Oracle/releases/download/$tag/x.apk"},
                   {"name":"SHA256SUMS.txt","size":10,"browser_download_url":"https://github.com/ExNihilo34/Oracle/releases/download/$tag/SHA256SUMS.txt"}]}
    """

    @Test
    fun newestAndroidReleaseIsChosen() {
        val list = J.parse("[" + listOf(
            release("v2.3.0"),
            release("android-v1.0.0"),
            release("android-v1.2.0"),
            release("android-v1.3.0", draft = true),
            release("android-v1.4.0", apk = "other.apk"),
            release("android-v1.5.0", host = "evil.example.com"),
        ).joinToString(",") + "]") as JsonArray
        val found = AppUpdates.newest(list, Version(1, 0, 0))!!
        assertEquals("android-v1.2.0", found.tag)
        assertEquals("abc", found.apkDigest)
        assertNull(AppUpdates.newest(list, Version(1, 2, 0)))
    }

    @Test
    fun onlyGitHubIsTrusted() {
        assertTrue(AppUpdates.isAllowed("https://github.com/ExNihilo34/Oracle/releases/download/a/b.apk"))
        assertTrue(AppUpdates.isAllowed("https://release-assets.githubusercontent.com/x"))
        assertFalse(AppUpdates.isAllowed("http://github.com/x"))
        assertFalse(AppUpdates.isAllowed("https://github.com.evil.io/x"))
        val sums = "${"a".repeat(64)}  Oracle-Android-v1.0.0.apk\n${"b".repeat(64)} *other.txt\n"
        assertEquals("a".repeat(64), AppUpdates.sumFor(sums, "Oracle-Android-v1.0.0.apk"))
        assertEquals("b".repeat(64), AppUpdates.sumFor(sums, "other.txt"))
        assertNull(AppUpdates.sumFor(sums, "missing"))
        assertTrue(Version.parse("1.10.0")!! > Version.parse("1.9.9")!!)
    }
}
