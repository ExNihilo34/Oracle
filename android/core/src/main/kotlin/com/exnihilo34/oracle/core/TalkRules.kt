package com.exnihilo34.oracle.core

/**
 * Voice conversations and "Read aloud" (2.2), the parts without a microphone or a speaker. The
 * same rules as the web app (ui/talkstate.js) and the iPhone app (TalkRules.swift).
 */
object TalkRules {
    object Words {
        const val TALK = "Talk with Oracle"
        const val SETUP_TITLE = "Set up voice conversations?"
        const val READY = "Voice conversations are ready. Tap the sound-wave button and talk."
        const val OFF = "Voice conversations are switched off on your PC (Settings → Voice)."
        const val UNAVAILABLE = "Voice conversations aren't available on this PC."
        const val STARTING = "Starting…"
        const val LISTENING = "Listening"
        const val LISTENING_HINT = "Talk whenever you like. Pause when you're done."
        const val HOLD = "Hold to talk"
        const val HOLD_HINT = "Hold the circle while you talk."
        const val HEARING = "Listening…"
        const val WRITING = "Writing it down…"
        const val THINKING = "Thinking…"
        const val SPEAKING = "Speaking"
        const val SPEAKING_HINT = "Talk or tap to interrupt."
        const val TAP_HINT = "Tap the circle to interrupt."
        const val PAUSED = "Paused"
        const val PAUSED_HINT = "The microphone is off."
        const val NO_MODEL = "Choose a model first."
        const val END = "End conversation"
        const val NOT_HEARD = "Oracle didn't catch that. Try again."
        const val READ_SETUP_TITLE = "Hear replies read aloud?"
        const val NOTHING_TO_READ = "There is nothing to read aloud in this reply."
        const val SPEECH_FAILED = "Oracle couldn't say that. Please try again."
        const val HOLD_INTERRUPT = "Hold the circle to interrupt and talk."
        const val HOLD_LONGER = "Hold the circle the whole time you talk."
        const val UNMUTE = "Turn the microphone back on"
        const val INTERRUPT = "Stop speaking"
        const val SEND_NOW = "Send now"
        const val MUTE = "Turn the microphone off"

        fun setupMessage(parts: String) =
            "To talk with Oracle, your PC downloads $parts once. Everything you say and everything Oracle says stays on your PC."

        fun readSetupMessage(mb: Int): String {
            val size = if (mb > 0) " of about ${VoiceText.megabytes(mb)}" else ""
            return "Oracle's voice is a one-time download to your PC$size. It speaks on your PC; nothing leaves it."
        }

        fun installing(progress: Double) = "Getting voice conversations ready… ${Math.round(progress.coerceIn(0.0, 1.0) * 100)}%"

        fun readInstalling(progress: Double) = "Getting Oracle’s voice ready… ${Math.round(progress.coerceIn(0.0, 1.0) * 100)}%"
    }

    fun talkShown(features: List<String>, voice: VoiceStatus?, speech: SpeechStatus?): Boolean {
        if (Features.TALK !in features || voice == null || speech == null) return false
        return speech.enabled && speech.state != "unavailable" && voice.enabled && voice.state != "unavailable"
    }

    /** "talk", "setup", "wait", "off" or "unavailable". */
    fun talkAction(features: List<String>, voice: VoiceStatus?, speech: SpeechStatus?): String {
        if (Features.TALK !in features || voice == null || speech == null) return "unavailable"
        if (!speech.enabled || !voice.enabled) return "off"
        if (speech.state == "unavailable" || voice.state == "unavailable") return "unavailable"
        if (speech.state == "ready" && voice.state == "ready") return "talk"
        if (speech.state == "installing" || voice.state == "installing") return "wait"
        return "setup"
    }

    fun readAloudShown(features: List<String>, speech: SpeechStatus?): Boolean =
        Features.TALK in features && speech != null && speech.enabled && speech.state != "unavailable"

    /** "speak", "setup", "wait", "off" or "unavailable". */
    fun speechAction(features: List<String>, speech: SpeechStatus?): String {
        if (Features.TALK !in features || speech == null) return "unavailable"
        if (!speech.enabled) return "off"
        return when (speech.state) {
            "unavailable" -> "unavailable"; "ready" -> "speak"; "installing" -> "wait"; else -> "setup"
        }
    }

    data class Part(val what: String, val mb: Int)

    fun missingParts(voice: VoiceStatus?, speech: SpeechStatus?): List<Part> {
        val out = mutableListOf<Part>()
        val v = voice ?: VoiceStatus()
        val s = speech ?: SpeechStatus()
        if (v.state != "ready" && v.state != "installing") out.add(Part("voice", v.downloadMB))
        if (s.state != "ready" && s.state != "installing") out.add(Part("speech", s.downloadMB))
        return out
    }

    fun partsText(parts: List<Part>): String {
        val items = parts.map { part ->
            val name = if (part.what == "voice") "voice typing" else "Oracle's voice"
            if (part.mb > 0) "$name (about ${VoiceText.megabytes(part.mb)})" else name
        }
        if (items.isEmpty()) return ""
        if (items.size == 1) return items[0]
        return items.dropLast(1).joinToString(", ") + " and " + items.last()
    }

    fun installProgress(voice: VoiceStatus?, speech: SpeechStatus?): Double {
        val parts = mutableListOf<Double>()
        if (voice?.state == "installing") parts.add(voice.progress)
        if (speech?.state == "installing") parts.add(speech.progress)
        return if (parts.isEmpty()) 0.0 else parts.sum() / parts.size
    }

    private val abbreviations = setOf("mr", "mrs", "ms", "dr", "st", "vs", "etc", "e.g", "i.e", "no", "fig", "approx", "jr", "sr", "prof", "mt")
    private val closers = setOf('"', '”', '’', '\'', ')', ']', '*', '_')
    const val MAX_SENTENCE = 360

    /** Text without its code: closed ``` blocks become a paragraph break; an open one ends the text. */
    fun withoutCode(text: String): Pair<String, Boolean> {
        val out = mutableListOf<String>()
        var inFence = false
        for (line in text.split("\n")) {
            val trimmed = line.trimStart(' ')
            val indent = line.length - trimmed.length
            if (indent <= 3 && (trimmed.startsWith("```") || trimmed.startsWith("~~~"))) {
                inFence = !inFence
                out.add("")
                continue
            }
            if (!inFence) out.add(line)
        }
        return out.joinToString("\n") to inFence
    }

    private fun speakable(s: String) = s.any { it.isLetterOrDigit() }

    /** The sentences of a reply, in order. Without `done` only sentences that are surely complete. */
    fun sentences(text: String, done: Boolean = false): List<String> {
        val (plain, open) = withoutCode(text)
        val src = plain.toCharArray()
        val out = mutableListOf<String>()
        var start = 0
        fun push(end: Int) {
            val piece = String(src, start, end - start).split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
            if (piece.isNotEmpty() && speakable(piece)) out.add(piece)
            start = end
        }
        var i = 0
        while (i < src.size) {
            val ch = src[i]
            if (ch == '\n') {
                push(i + 1); i += 1; continue
            }
            if (ch == '.' || ch == '!' || ch == '?' || ch == '…') {
                var j = i + 1
                while (j < src.size && (src[j] == '.' || src[j] == '!' || src[j] == '?')) j++
                while (j < src.size && src[j] in closers) j++
                if (j >= src.size) break
                if (src[j].isWhitespace()) {
                    val sofar = String(src, start, i - start).trim()
                    var word = (sofar.split(Regex("\\s+")).lastOrNull() ?: "").lowercase()
                    word = word.dropWhile { it in "(\"'“‘" }
                    val single = word.length == 1 && word[0] in 'a'..'z'
                    val number = sofar.isNotEmpty() && sofar.all { it in '0'..'9' }
                    val abbreviation = ch == '.' && (word in abbreviations || single || number)
                    if (!abbreviation) {
                        push(j); i = j; continue
                    }
                }
                i = j
                continue
            }
            if (i - start >= MAX_SENTENCE) {
                val piece = String(src, start, i - start)
                val cut = maxOf(piece.lastIndexOf(", "), piece.lastIndexOf("; "))
                val space = piece.lastIndexOf(' ')
                val at = if (cut > MAX_SENTENCE / 3) cut + 1 else space
                push(start + if (at > 0) at else piece.length)
                continue
            }
            i++
        }
        if (done && !open) push(src.size)
        return out
    }

    /** The language of a reply when its letters say it ("zh", "el", "ru"...), else "". */
    fun scriptLanguage(text: String): String {
        var letters = 0; var kana = 0; var han = 0; var greek = 0; var arabic = 0; var devanagari = 0; var cyrillic = 0
        var ukrainian = false
        var seen = 0
        val it = text.codePoints().iterator()
        while (it.hasNext() && seen < 2000) {
            val cp = it.nextInt(); seen++
            if (!Character.isLetter(cp)) continue
            letters++
            when (cp) {
                in 0x3040..0x30FF -> kana++
                in 0x4E00..0x9FFF, in 0x3400..0x4DBF, in 0xF900..0xFAFF, in 0x20000..0x2FA1F -> han++
                in 0x0370..0x03FF, in 0x1F00..0x1FFF -> greek++
                in 0x0600..0x06FF, in 0x0750..0x077F, in 0x08A0..0x08FF, in 0xFB50..0xFDFF, in 0xFE70..0xFEFF -> arabic++
                in 0x0900..0x097F -> devanagari++
                in 0x0400..0x052F -> {
                    cyrillic++
                    if ("іїєґІЇЄҐ".codePoints().anyMatch { c -> c == cp }) ukrainian = true
                }
            }
        }
        if (letters == 0) return ""
        fun share(n: Int) = n.toDouble() / letters >= 0.3
        if (share(kana)) return ""
        if (share(han)) return "zh"
        if (share(greek)) return "el"
        if (share(arabic)) return "ar"
        if (share(devanagari)) return "hi"
        if (share(cyrillic)) return if (ukrainian) "uk" else "ru"
        return ""
    }

    fun orbScale(level: Double): Double {
        val x = level.coerceIn(0.0, 1.0)
        return 1 + 0.28 * x * x
    }
}

/**
 * Hears when someone starts and stops talking, from the loudness the microphone reports about 20
 * times a second ([VoiceText.meter]: 0..1). It learns how loud the room is while nobody talks.
 * `strict`: while Oracle speaks, only clear, sustained speech counts.
 */
class TurnDetector(
    var silenceMs: Double = 1200.0,
    var minSpeechMs: Double = 250.0,
    var maxMs: Double = 90000.0,
    var strict: Boolean = false,
) {
    enum class Event { NONE, START, END }

    var noise = 0.15
        private set
    var talking = false
        private set
    private var loudMs = 0.0
    private var quietMs = 0.0
    private var talkedMs = 0.0
    private var last: Double? = null

    fun reset() {
        noise = 0.15; loudMs = 0.0; quietMs = 0.0; talking = false; talkedMs = 0.0; last = null
    }

    val threshold: Double get() = if (strict) maxOf(0.55, noise + 0.3) else maxOf(0.32, noise + 0.14)

    fun feed(level: Double, now: Double): Event {
        val dt = last?.let { (now - it).coerceIn(0.0, 500.0) } ?: 50.0
        last = now
        val loud = level >= threshold
        if (!talking) {
            if (!loud) noise = noise * 0.97 + minOf(level, 0.5) * 0.03
            loudMs = if (loud) loudMs + dt else maxOf(0.0, loudMs - dt * 2)
            if (loudMs >= (if (strict) maxOf(minSpeechMs, 350.0) else minSpeechMs)) {
                talking = true
                quietMs = 0.0
                talkedMs = loudMs
                return Event.START
            }
            return Event.NONE
        }
        talkedMs += dt
        quietMs = if (loud) 0.0 else quietMs + dt
        if (quietMs >= silenceMs || talkedMs >= maxMs) {
            talking = false
            loudMs = 0.0
            return Event.END
        }
        return Event.NONE
    }
}
