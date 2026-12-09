package com.exnihilo34.oracle.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.net.URI
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/** A version such as 1.2.3. */
data class Version(val major: Int, val minor: Int, val patch: Int) : Comparable<Version> {
    override fun compareTo(other: Version) = compareValuesBy(this, other, { it.major }, { it.minor }, { it.patch })
    override fun toString() = "$major.$minor.$patch"

    companion object {
        private val plain = Regex("""^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})$""")

        fun parse(text: String): Version? = plain.matchEntire(text.trim())?.destructured?.let { (a, b, c) -> Version(a.toInt(), b.toInt(), c.toInt()) }
    }
}

/** A release of the Android app on GitHub (tag android-vX.Y.Z). */
data class AndroidRelease(
    val version: Version,
    val tag: String,
    val url: String,
    val notes: String,
    val apkName: String,
    val apkUrl: String,
    val apkSize: Long,
    /** sha256 from GitHub's own asset digest ("" when GitHub gave none). */
    val apkDigest: String,
    val sumsUrl: String,
)

/**
 * The Android app's own updates (the same recipe as the PC's, docs/dev/SELF_UPDATE.md): the
 * releases list on GitHub is checked now and then; the newest android-vX.Y.Z release newer than
 * this app is downloaded (resumed after a break), checked against its size, SHA256SUMS.txt and
 * GitHub's digest, and then handed to Android's installer.
 */
object AppUpdates {
    const val REPO = "ExNihilo34/Oracle"
    const val RELEASES_API = "https://api.github.com/repos/$REPO/releases?per_page=30"
    const val TAG_PREFIX = "android-v"
    private val allowedHosts = listOf("github.com", "api.github.com")

    /** Only GitHub (and the hosts GitHub keeps release files on) is ever downloaded from. */
    fun isAllowed(url: String): Boolean {
        val uri = try {
            URI(url)
        } catch (_: Exception) {
            return false
        }
        if (uri.scheme != "https") return false
        val host = uri.host?.lowercase() ?: return false
        return host in allowedHosts || host.endsWith(".githubusercontent.com")
    }

    fun apkName(version: Version) = "Oracle-Android-v$version.apk"

    /** The newest Android release in a GitHub releases list newer than [current], or null. */
    fun newest(list: JsonArray, current: Version?): AndroidRelease? {
        var best: AndroidRelease? = null
        for (item in list) {
            val o = item as? JsonObject ?: continue
            if (o.bool("draft") || o.bool("prerelease")) continue
            val tag = o.str("tag_name")
            if (!tag.startsWith(TAG_PREFIX)) continue
            val version = Version.parse(tag.removePrefix("android-")) ?: continue
            if (current != null && version <= current) continue
            if (best != null && version <= best.version) continue
            val assets = o.list("assets", objects { it })
            val apk = assets.firstOrNull { it.str("name") == apkName(version) } ?: continue
            val sums = assets.firstOrNull { it.str("name") == "SHA256SUMS.txt" } ?: continue
            val apkUrl = apk.str("browser_download_url")
            val sumsUrl = sums.str("browser_download_url")
            if (!isAllowed(apkUrl) || !isAllowed(sumsUrl)) continue
            best = AndroidRelease(
                version, tag, o.str("html_url"), o.str("body"), apk.str("name"), apkUrl, apk.long("size"),
                apk.str("digest").removePrefix("sha256:").lowercase(), sumsUrl,
            )
        }
        return best
    }

    /** The hash for [name] in a SHA256SUMS.txt ("<hash>  <name>" lines). */
    fun sumFor(sums: String, name: String): String? = sums.lineSequence().map { it.trim() }.mapNotNull { line ->
        val parts = line.split(Regex("\\s+"), limit = 2)
        if (parts.size == 2 && parts[1].trimStart('*') == name && parts[0].length == 64) parts[0].lowercase() else null
    }.firstOrNull()

    fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(1 shl 16)
            while (true) {
                val n = input.read(buffer)
                if (n <= 0) break
                digest.update(buffer, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    class Failed(message: String) : Exception(message)

    /** Checks GitHub. [etag]/[cached]: the last answer, sent back so an unchanged list costs nothing. */
    class Checker(private val userAgent: String = "OracleAndroid") {
        private val client = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS)
            .followRedirects(true).followSslRedirects(true).build()
        var etag: String = ""
        var cached: String = ""

        suspend fun latest(current: Version?): AndroidRelease? = withContext(Dispatchers.IO) {
            val request = Request.Builder().url(RELEASES_API).header("Accept", "application/vnd.github+json")
                .header("User-Agent", userAgent).apply { if (etag.isNotEmpty() && cached.isNotEmpty()) header("If-None-Match", etag) }.build()
            val text = client.newCall(request).execute().use { response ->
                when {
                    response.code == 304 -> cached
                    response.isSuccessful -> response.body?.string().orEmpty().also {
                        cached = it
                        etag = response.header("ETag").orEmpty()
                    }
                    response.code == 403 || response.code == 429 -> throw Failed("GitHub asked to wait a while before checking again.")
                    else -> throw Failed("GitHub answered ${response.code}.")
                }
            }
            val list = J.parse(text) as? JsonArray ?: throw Failed("GitHub sent a list this app doesn't understand.")
            newest(list, current)
        }

        /**
         * Downloads the release's APK into [dir] (resuming a part already there) and checks it.
         * Returns the checked file. [progress] gets 0…1.
         */
        suspend fun download(release: AndroidRelease, dir: File, progress: (Double) -> Unit = {}): File = withContext(Dispatchers.IO) {
            dir.mkdirs()
            val target = File(dir, release.apkName)
            val part = File(dir, release.apkName + ".part")
            dir.listFiles()?.forEach { if (it != target && it != part) it.delete() }
            val sums = fetchText(release.sumsUrl)
            val expected = sumFor(sums, release.apkName) ?: throw Failed("The release has no checksum for ${release.apkName}.")
            if (release.apkDigest.isNotEmpty() && release.apkDigest != expected) throw Failed("The release's checksums don't agree.")
            if (target.exists() && target.length() == release.apkSize && sha256(target) == expected) return@withContext target
            target.delete()
            if (part.length() > release.apkSize) part.delete()
            var have = part.length()
            val request = Request.Builder().url(release.apkUrl).header("User-Agent", userAgent)
                .apply { if (have > 0) header("Range", "bytes=$have-") }.build()
            client.newCall(request).execute().use { response ->
                val finalUrl = response.request.url.toString()
                if (!isAllowed(finalUrl)) throw Failed("The download went somewhere other than GitHub.")
                if (response.code == 200) {
                    have = 0
                } else if (response.code != 206) {
                    throw Failed("The download failed (${response.code}).")
                }
                val body = response.body ?: throw Failed("The download was empty.")
                FileOutputStream(part, have > 0).use { out ->
                    val input = body.byteStream()
                    val buffer = ByteArray(1 shl 16)
                    while (true) {
                        currentCoroutineContext().ensureActive()
                        val n = input.read(buffer)
                        if (n <= 0) break
                        out.write(buffer, 0, n)
                        have += n
                        if (have > release.apkSize) throw Failed("The download is larger than the release says.")
                        if (release.apkSize > 0) progress(have.toDouble() / release.apkSize)
                    }
                }
            }
            if (part.length() != release.apkSize) throw Failed("The download is incomplete. It will go on next time.")
            val actual = sha256(part)
            if (actual != expected) {
                part.delete()
                throw Failed("The download didn't match its checksum, so it was thrown away.")
            }
            if (!part.renameTo(target)) throw Failed("The download couldn't be saved.")
            target
        }

        private fun fetchText(url: String): String {
            if (!isAllowed(url)) throw Failed("Not a GitHub address.")
            val request = Request.Builder().url(url).header("User-Agent", userAgent).build()
            return client.newCall(request).execute().use { response ->
                if (!isAllowed(response.request.url.toString())) throw Failed("The download went somewhere other than GitHub.")
                if (!response.isSuccessful) throw Failed("GitHub answered ${response.code}.")
                response.body?.string().orEmpty()
            }
        }
    }
}
