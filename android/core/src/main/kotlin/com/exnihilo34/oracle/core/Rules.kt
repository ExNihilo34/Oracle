package com.exnihilo34.oracle.core

import java.text.NumberFormat
import java.util.Locale
import kotlin.math.log10

/** How much the model thinks before it answers (docs/API.md "Thinking"). Same as Effort.swift / effort.js. */
object Effort {
    val levels = listOf("auto", "off", "low", "medium", "high")
    const val TITLE = "Thinking"
    const val NO_THINKING = "This model can't think before it answers."
    const val FOOTNOTE = "For this chat. More thinking can help with harder questions, but takes longer."

    fun isLevel(value: String) = value in levels
    fun level(stored: String) = if (isLevel(stored)) stored else "auto"

    fun label(level: String) = when (level) {
        "off" -> "Off"; "low" -> "Low"; "medium" -> "Medium"; "high" -> "High"; else -> "Auto"
    }

    fun help(level: String) = when (level) {
        "off" -> "Answer straight away"; "low" -> "Think briefly"; "medium" -> "Think a normal amount"
        "high" -> "Think hard"; else -> "The model's own setting"
    }

    data class Offer(val canThink: Boolean, val levels: List<String>)

    fun offer(thinking: Boolean?, effort: List<String>?): Offer {
        if (thinking == false) return Offer(false, emptyList())
        val rest = levels.filter { it != "auto" }
        if (thinking == true && effort != null) return Offer(true, listOf("auto") + rest.filter { it in effort })
        return Offer(true, levels)
    }

    fun shown(stored: String, offer: Offer): String {
        val chosen = level(stored)
        if (!offer.canThink || chosen in offer.levels) return chosen
        val from = levels.indexOf(chosen).coerceAtLeast(0)
        return listOf("low", "medium", "high").firstOrNull { it in offer.levels && levels.indexOf(it) >= from } ?: "auto"
    }

    fun retryLabel(level: String) = if (level == "off") "Retry without thinking" else "Retry with ${label(level)} thinking"
}

/** Messages waiting to be sent (docs/API.md "Waiting messages"). Same as QueueText in Effort.swift. */
object QueueText {
    const val SEND_NOW = "Send now"
    const val EDIT = "Edit"
    const val REMOVE = "Remove"
    const val EDIT_TITLE = "Edit the waiting message"
    const val QUEUED = "Added to the queue. It goes out when the reply finishes."
    const val QUEUE_BUTTON = "Send when the reply finishes"

    fun label(count: Int, generating: Boolean): String = if (generating) {
        if (count == 1) "1 message waiting · goes out when this reply finishes" else "$count messages waiting · they go out one by one when this reply finishes"
    } else {
        if (count == 1) "1 message waiting · not sent yet" else "$count messages waiting · not sent yet"
    }

    fun preview(item: QueuedMessage): String {
        val text = item.content.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (text.isNotEmpty()) return if (text.length > 300) text.take(300) + "…" else text
        return if (item.images.size > 1) "${item.images.size} images" else "Image"
    }
}

/**
 * The live link rule: while a reply is written in a chat that may hold outside text, a link stays a
 * link only when its address is one of the chat's sources or was typed by the person.
 */
object LinkRule {
    fun applies(projectId: String, messages: List<ChatMessage>): Boolean =
        projectId.isNotEmpty() || messages.any { it.steps.isNotEmpty() || it.sources.isNotEmpty() }

    fun allowed(messages: List<ChatMessage>): Set<String> {
        val allowed = mutableSetOf<String>()
        for (m in messages) {
            if (m.isUser) allowed.addAll(addresses(m.content))
            for (s in m.sources) canonical(s.url).takeIf { it.isNotEmpty() }?.let(allowed::add)
        }
        return allowed
    }

    fun isAllowed(url: String, allowed: Set<String>): Boolean {
        val address = canonical(url)
        return address.isNotEmpty() && address in allowed
    }

    private val head = Regex("^https?://[^/?#\\\\]+", RegexOption.IGNORE_CASE)

    fun canonical(raw: String): String {
        var url = raw.trim().filter { it.code >= 0x20 && it.code != 0x7F }
        if (url.isEmpty() || url.any { it.isWhitespace() }) return ""
        if (url.lowercase().startsWith("www.")) url = "https://$url"
        if (url.lowercase().startsWith("mailto:")) {
            val rest = url.drop(7)
            val q = rest.indexOf('?')
            val address = if (q >= 0) rest.substring(0, q) else rest
            if (!address.contains("@")) return ""
            return "mailto:" + address.lowercase() + (if (q >= 0) rest.substring(q) else "")
        }
        val m = head.find(url) ?: return ""
        var rest = url.substring(m.range.last + 1)
        val hash = rest.indexOf('#')
        if (hash >= 0) rest = rest.substring(0, hash)
        if (!rest.startsWith("/")) rest = "/$rest"
        return m.value.lowercase() + rest
    }

    private val urlPattern = Regex(
        "(?i)\\b((?:https?://|mailto:|www\\.)[^\\s<>\"']+|[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}(?:/[^\\s<>\"']*)?)"
    )

    /** Every web and e-mail address in a text the person typed, canonical. */
    fun addresses(text: String): Set<String> {
        val found = mutableSetOf<String>()
        for (m in urlPattern.findAll(text)) {
            val typed = m.value.trimEnd('.', ',', ')', ';', ':', '!', '?')
            val lower = typed.lowercase()
            when {
                lower.startsWith("http://") || lower.startsWith("https://") || lower.startsWith("mailto:") || lower.startsWith("www.") ->
                    canonical(typed).takeIf { it.isNotEmpty() }?.let(found::add)
                typed.contains("@") && !typed.contains("/") -> canonical("mailto:$typed").takeIf { it.isNotEmpty() }?.let(found::add)
                else -> {
                    canonical("https://$typed").takeIf { it.isNotEmpty() }?.let(found::add)
                    canonical("http://$typed").takeIf { it.isNotEmpty() }?.let(found::add)
                }
            }
        }
        return found
    }
}

/** Message actions (2.2): which actions a message offers, their words, and the bodies. Same as MessageRules.swift. */
object MessageRules {
    val reasons = listOf("Not true", "Didn't do what I asked", "Too long", "Too short", "Should have searched the web", "Hard to follow", "Other")
    const val MAX_NOTE = 500

    object Words {
        const val COPIED = "Copied"
        const val EDIT_TITLE = "Edit your message"
        const val EDIT_HINT = "Sending it again keeps the earlier version. Use the arrows to go back to it."
        const val EMPTY_EDIT = "Write something first."
        const val DELETE_TITLE = "Delete this message?"
        const val DELETE_USER = "Your message and Oracle's reply to it are deleted from this chat."
        const val DELETE_USER_ALONE = "Your message is deleted from this chat."
        const val DELETE_REPLY = "This reply is deleted from this chat."
        const val DELETE_VERSION = "Only the version you see is deleted. The other versions stay, and the one before it is shown."
        const val DELETED = "Deleted."
        const val UP_TITLE = "What did you like?"
        const val UP_PLACEHOLDER = "Anything Oracle should keep doing? (optional)"
        const val DOWN_TITLE = "What went wrong?"
        const val DOWN_PLACEHOLDER = "Tell Oracle more (optional)"
        const val LEARNS = "Oracle learns from this. It stays on your PC."
        const val THANKS = "Thanks. Oracle will keep that in mind."
    }

    data class Versions(val count: Int, val index: Int) {
        val text: String get() = "${index + 1} / $count"
        val label: String get() = "Version ${index + 1} of $count"
    }

    data class Actions(
        val copy: Boolean = false,
        val edit: Boolean = false,
        val react: Boolean = false,
        val retry: Boolean = false,
        val delete: Boolean = false,
        val versions: Boolean = false,
    )

    fun editable(chatId: String?, kind: String) = !chatId.isNullOrEmpty() && kind.isEmpty()
    fun ownMessage(m: ChatMessage) = m.isUser && !m.isFromOracle

    fun versions(m: ChatMessage): Versions? {
        val count = m.versionCount
        if (count < 2) return null
        return Versions(count, if (m.version in 0 until count) m.version else count - 1)
    }

    fun saved(m: ChatMessage) = m.id.isNotEmpty() && !m.id.startsWith("local-") && !m.id.startsWith("pending-")

    fun actions(m: ChatMessage, chatId: String?, kind: String, live: Boolean, newest: Boolean): Actions {
        val edit = editable(chatId, kind)
        if (m.isUser) {
            val own = ownMessage(m)
            return Actions(
                copy = own && m.content.isNotEmpty(),
                edit = own && edit && !live && saved(m),
                delete = own && edit && !live && saved(m),
                versions = edit && versions(m) != null,
            )
        }
        val written = !m.pending && (m.content.isNotEmpty() || m.error.isNotEmpty())
        return Actions(
            copy = written && m.content.isNotEmpty(),
            react = written && m.content.isNotEmpty() && saved(m),
            retry = written && !live && (newest || edit),
            delete = written && edit && !live && saved(m),
            versions = edit && versions(m) != null,
        )
    }

    data class ReactionBody(val value: String?, val reasons: List<String>?, val note: String?)

    fun reactionBody(value: String, picked: List<String> = emptyList(), note: String = ""): ReactionBody {
        if (value != "up" && value != "down") return ReactionBody(null, null, null)
        val chosen = if (value == "down") reasons.filter { it in picked } else emptyList()
        val text = note.trim().take(MAX_NOTE)
        return ReactionBody(value, chosen.ifEmpty { null }, text.ifEmpty { null })
    }

    fun deleteText(messages: List<ChatMessage>, message: ChatMessage): String {
        if (versions(message) != null) return Words.DELETE_VERSION
        if (!message.isUser) return Words.DELETE_REPLY
        val index = messages.indexOfFirst { it.id == message.id }
        if (index < 0) return Words.DELETE_USER_ALONE
        return if (index + 1 < messages.size && !messages[index + 1].isUser) Words.DELETE_USER else Words.DELETE_USER_ALONE
    }

    fun without(message: ChatMessage, messages: List<ChatMessage>): List<ChatMessage> {
        val index = messages.indexOfFirst { it.id == message.id }
        if (index < 0 || versions(messages[index]) != null) return messages
        var end = index + 1
        if (messages[index].isUser) while (end < messages.size && !messages[end].isUser) end++
        return messages.subList(0, index) + messages.subList(end, messages.size)
    }
}

/** Voice typing (2.2): the words and small rules. Same as VoiceText in VoiceModels.swift. */
object VoiceText {
    const val SETUP_TITLE = "Set up voice typing?"
    const val OFF = "Voice typing is switched off on your PC (Settings → Voice)."
    const val DENIED = "Oracle isn't allowed to use the microphone. Allow it in Android Settings → Apps → Oracle → Permissions."
    const val LISTENING = "Listening…"
    const val FINISHING = "Writing it down…"
    const val READY = "Voice typing is ready. Tap the microphone and talk."
    const val TOO_LONG = "Voice typing stops after 30 minutes. Your text is kept."

    fun setupMessage(mb: Int): String {
        val size = if (mb > 0) ", about ${megabytes(mb)}" else ""
        return "Oracle downloads a speech recognizer (whisper.cpp) and a voice model to your PC once$size. Everything you say is turned into text on your PC and never leaves it."
    }

    fun installing(progress: Double) = "Getting voice typing ready… ${Math.round(progress.coerceIn(0.0, 1.0) * 100)}%"

    fun megabytes(mb: Int) = if (mb >= 1000) String.format(Locale.US, "%.1f GB", mb / 1024.0) else "${maxOf(1, mb)} MB"

    /** What a tap on the microphone does: "record", "setup", "wait", "off" or "unavailable". */
    fun action(features: List<String>, voice: VoiceStatus?): String {
        if (Features.VOICE !in features || voice == null) return "unavailable"
        if (!voice.enabled) return "off"
        return when (voice.state) {
            "unavailable" -> "unavailable"; "ready" -> "record"; "installing" -> "wait"; else -> "setup"
        }
    }

    fun shown(features: List<String>, voice: VoiceStatus?) = action(features, voice).let { it != "unavailable" && it != "off" }

    fun spoken(text: String, partial: String): String {
        val a = text.trim()
        val b = partial.trim()
        if (a.isEmpty()) return b
        if (b.isEmpty()) return a
        return "$a $b"
    }

    fun compose(before: String, spoken: String): String {
        if (spoken.isEmpty()) return before
        if (before.isEmpty() || before.last().isWhitespace()) return before + spoken
        return "$before $spoken"
    }

    fun clock(seconds: Double): String {
        val s = maxOf(0, seconds.toInt())
        return String.format(Locale.US, "%d:%02d", s / 60, s % 60)
    }

    /** Loudness 0..1 of an RMS value (samples in -1..1), for the meter. */
    fun meter(rms: Double): Double {
        val db = 20 * log10(maxOf(rms, 1e-9))
        return ((db + 60) / 50).coerceIn(0.0, 1.0)
    }
}

/** Projects (design 1.3): the words and pure helpers. Same as ProjectText.swift. */
object ProjectText {
    const val EMPTY = "A project keeps chats, instructions and files for one topic together."
    const val NO_CHATS = "No chats in this project yet."
    const val GONE = "That project doesn't exist any more."
    const val ADD_INSTRUCTIONS = "Add instructions"
    const val INSTRUCTIONS_HELP = "Tell the model how to answer in this project. This applies to every chat here."
    const val NO_FILES = "Add files the model should know: PDFs, documents, notes."
    const val PLACEHOLDER = "Start a chat in this project"
    const val DESCRIPTION_LABEL = "What is it about? (optional)"
    const val VIEW_TEXT_LINE = "This is the text the model reads."
    const val NO_MODEL = "Load a model to see how much of this it can read."
    const val TOO_MUCH_SEARCH = "Too much to read at once. Oracle picks the best passages for each message, and the model can search the files."
    const val TOO_MUCH_AUTO = "Too much to read at once. Oracle picks the best passages for each message. This model can't search the files itself, so answers may miss things."
    const val READING = "Reading…"
    const val TOO_LARGE = "This file is larger than 20 MB."
    const val EMPTY_FILE = "This file is empty."
    const val DELETED = "Project deleted"
    const val UPLOAD_BUSY = "Another file is being uploaded. Try again in a moment."
    const val MAX_FILE_BYTES = 20L * 1024 * 1024
    const val FILE_GONE = "That file isn't in the project any more."
    const val DESCRIPTION_HELP = "Only for you. The model doesn't read this."
    const val WAITING = "Waiting…"
    const val INTERRUPTED = "Upload interrupted."
    const val UNREADABLE = "The file couldn't be read. Try adding it again."
    const val REFUSED_FALLBACK = "Oracle couldn't add this file."
    const val UNDO_MS = 10_000L

    fun noMatch(query: String) = "No projects match \"$query\"."
    fun name(raw: String) = raw.trim().ifEmpty { "Project" }
    fun plural(count: Int, one: String, many: String? = null) = "$count ${if (count == 1) one else (many ?: one + "s")}"

    fun metaLine(files: Int, chats: Int, ago: String) =
        listOf(plural(files, "file"), plural(chats, "chat"), ago).filter { it.isNotEmpty() }.joinToString(" · ")

    fun size(bytes: Long): String {
        val v = maxOf(0, bytes)
        if (v < 1024) return "$v B"
        if (v < 1024 * 1024) return "${Math.round(v / 1024.0)} KB"
        return String.format(Locale.US, "%.1f MB", v / (1024.0 * 1024.0))
    }

    fun kindLabel(kind: String) = when (kind) {
        "pdf" -> "PDF"; "docx" -> "Word"; "pptx" -> "PowerPoint"; "xlsx" -> "Excel"; "epub" -> "EPUB"
        "html" -> "HTML"; "text" -> "Text"; else -> "File"
    }

    data class Line(val text: String, val warn: Boolean)

    fun fileLine(file: ProjectFile): Line = when (file.status) {
        "processing" -> Line(READING, false)
        "empty", "failed" -> Line(file.note.trim().ifEmpty { "No text found in this file." }, true)
        else -> Line("${kindLabel(file.kind)} · ${size(file.sizeBytes)}", false)
    }

    data class Capacity(val text: String, val fill: Double, val warn: Boolean, val bar: Boolean)

    fun capacity(knowledge: Knowledge?, files: List<ProjectFile>): Capacity? {
        if (files.none { it.status == "ready" } || knowledge == null) return null
        val context = knowledge.contextSize
        if (context <= 0 || knowledge.mode.isEmpty()) return Capacity(NO_MODEL, 0.0, false, false)
        val tokens = maxOf(0, knowledge.tokens)
        val budget = if (knowledge.budget > 0) knowledge.budget else context
        if (knowledge.mode == "full") {
            val percent = maxOf(1, Math.round(tokens.toDouble() / context * 100).toInt())
            val model = knowledge.modelName.trim().ifEmpty { "the model" }
            return Capacity("Read in full with every message · $percent % of $model's context size", minOf(1.0, tokens.toDouble() / budget), false, true)
        }
        return Capacity(if (knowledge.mode == "search") TOO_MUCH_SEARCH else TOO_MUCH_AUTO, 1.0, true, true)
    }

    fun instructionsPreview(text: String): String {
        val joined = text.replace("\r", "").split("\n").map { it.trim() }.filter { it.isNotEmpty() }.take(4).joinToString("\n")
        return if (joined.length > 280) joined.take(279).trim() + "…" else joined
    }

    fun filter(list: List<ProjectSummary>, query: String): List<ProjectSummary> {
        val needle = query.trim()
        if (needle.isEmpty()) return list
        return list.filter { it.displayName.contains(needle, true) || it.description.contains(needle, true) }
    }
}

/** Small formatters for metadata lines. */
object Format {
    fun number(value: Int): String = NumberFormat.getIntegerInstance(Locale.US).format(value)

    fun bytes(value: Long): String {
        if (value <= 0) return ""
        val gb = value / 1e9
        if (gb >= 1) return String.format(Locale.US, "%.1f GB", gb)
        val mb = value / 1e6
        if (mb >= 1) return String.format(Locale.US, "%.0f MB", mb)
        return String.format(Locale.US, "%.0f KB", value / 1e3)
    }

    /** "42 tok/s · 1,204 tokens · Gemma 4 12B" */
    fun stats(message: ChatMessage): String {
        val parts = mutableListOf<String>()
        message.stats?.let { s ->
            s.tokensPerSecond?.takeIf { it > 0 }?.let { parts.add(String.format(Locale.US, "%.0f tok/s", it)) }
            s.completionTokens?.takeIf { it > 0 }?.let { parts.add(if (it == 1) "1 token" else "${number(it)} tokens") }
        }
        if (message.modelName.isNotEmpty()) parts.add(message.modelName)
        return parts.joinToString(" · ")
    }

    fun thinkingTitle(message: ChatMessage): String {
        val ms = message.stats?.thinkingMs ?: 0
        return if (ms > 0) "Thought for ${maxOf(1, Math.round(ms / 1000.0).toInt())} s" else "Thought for a moment"
    }

    fun modelDetail(model: AIModel): String = listOf(model.quant, bytes(model.sizeBytes)).filter { it.isNotEmpty() }.joinToString(" · ")

    fun percent(value: Double) = "${Math.round(value.coerceIn(0.0, 1.0) * 100)}%"

    /** "3 days ago" style for project lists. */
    fun ago(millis: Long?, now: Long = System.currentTimeMillis()): String {
        if (millis == null) return ""
        val minutes = (now - millis) / 60000
        return when {
            minutes < 1 -> "just now"
            minutes < 60 -> "$minutes min ago"
            minutes < 60 * 24 -> "${minutes / 60} h ago"
            minutes < 60 * 24 * 2 -> "yesterday"
            minutes < 60 * 24 * 30 -> "${minutes / (60 * 24)} days ago"
            else -> "${minutes / (60 * 24 * 30)} months ago"
        }
    }
}

/** Cleans up what people type (or scan) as the server address and the pairing code. Same as ServerAddress.swift. */
object ServerAddress {
    const val DEFAULT_PORT = 8484

    /** Normalises an address to `scheme://host[:port]`, or null when it can't be one. */
    fun normalize(input: String): String? {
        var text = input.trim()
        if (text.isEmpty()) return null
        var scheme = ""
        val lower = text.lowercase()
        if (lower.startsWith("https://")) {
            scheme = "https"; text = text.drop(8)
        } else if (lower.startsWith("http://")) {
            scheme = "http"; text = text.drop(7)
        }
        val cut = text.indexOfFirst { it == '/' || it == '?' || it == '#' }
        if (cut >= 0) text = text.substring(0, cut)
        text = text.trim()
        if (text.isEmpty() || text.contains(' ')) return null
        if (scheme.isEmpty()) {
            val plain = prefersPlainHttp(text)
            scheme = if (plain) "http" else "https"
            val hasPort = if (text.startsWith("[")) text.contains("]:") else text.contains(":")
            if (plain && !hasPort) text += ":$DEFAULT_PORT"
        }
        val host = hostOf(text)
        if (host.isEmpty() || !host.all { it.isLetterOrDigit() || it in ".-_:[]" }) return null
        val port = portOf(text)
        if (port != null && (port.toIntOrNull() == null || port.toInt() !in 1..65535)) return null
        return "$scheme://$text"
    }

    private fun hostOf(authority: String): String {
        if (authority.startsWith("[")) return authority.substringBefore("]") + "]"
        return authority.substringBefore(":")
    }

    private fun portOf(authority: String): String? {
        val rest = if (authority.startsWith("[")) authority.substringAfter("]", "") else authority
        val colon = rest.indexOf(':')
        return if (colon >= 0) rest.substring(colon + 1) else null
    }

    data class Pairing(val server: String?, val code: String?)

    /** Splits a scanned QR payload such as `https://pc.tailnet.ts.net/#pair=ABCD-EFGH`. */
    fun parsePairing(payload: String): Pairing {
        val text = payload.trim()
        val at = text.indexOf("#pair=")
        if (at >= 0) {
            val server = text.substring(0, at)
            var code = text.substring(at + 6)
            val end = code.indexOfFirst { it == '&' || it == '/' || it == '?' }
            if (end >= 0) code = code.substring(0, end)
            code = try {
                java.net.URLDecoder.decode(code, "UTF-8")
            } catch (_: Exception) {
                code
            }
            val formatted = formatCode(code)
            return Pairing(server.ifEmpty { null }, if (formatted.length == 9) formatted else null)
        }
        val compact = text.filter { !it.isWhitespace() && it != '-' }
        if (compact.length == 8 && compact.all { it.code < 128 && it.isLetterOrDigit() }) return Pairing(null, formatCode(compact))
        val lower = text.lowercase()
        if (lower.startsWith("http://") || lower.startsWith("https://")) return Pairing(text, null)
        return Pairing(null, null)
    }

    fun formatCode(input: String): String {
        val chars = input.uppercase().filter { it.code < 128 && it.isLetterOrDigit() }.take(8)
        return if (chars.length > 4) chars.take(4) + "-" + chars.drop(4) else chars
    }

    private fun prefersPlainHttp(authority: String): Boolean {
        var host = authority.lowercase()
        if (host.startsWith("[")) return true
        var port = ""
        val colon = host.lastIndexOf(':')
        if (colon >= 0) {
            port = host.substring(colon + 1); host = host.substring(0, colon)
        }
        if (port == DEFAULT_PORT.toString()) return true
        if (host == "localhost" || host.endsWith(".local")) return true
        if (!host.contains(".")) return true
        return isIPv4(host)
    }

    fun isIPv4(host: String): Boolean {
        val parts = host.split(".")
        if (parts.size != 4) return false
        return parts.all { p -> p.toIntOrNull()?.let { it in 0..255 } == true && p.isNotEmpty() }
    }
}

/** Splits a Server-Sent Events stream into the payloads of its `data:` lines (lines end at LF only). */
object Sse {
    fun payload(line: String): String? {
        val l = line.removeSuffix("\r")
        if (!l.startsWith("data:")) return null
        val rest = l.substring(5)
        return if (rest.startsWith(" ")) rest.substring(1) else rest
    }
}
