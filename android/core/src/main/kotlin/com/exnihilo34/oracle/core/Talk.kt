package com.exnihilo34.oracle.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.util.Base64
import kotlin.math.sqrt

/** The audio of a voice conversation: the microphone (with the phone's echo removal) and the speaker. */
interface ConversationAudio {
    suspend fun allowed(): Boolean

    /** Starts the microphone; [onAudio] gets 16 kHz mono samples (any thread). Throws when it can't. */
    fun start(onAudio: (ShortArray, Int) -> Unit)

    /** Where Oracle's voice plays during the conversation. */
    val out: AudioOut

    /** Ends the microphone and lets the phone's audio go back to normal. */
    fun stop()

    /** Keeps the screen on while a conversation runs. */
    fun keepAwake(on: Boolean) {}
}

data class TalkState(
    val phase: Phase = Phase.OFF,
    val muted: Boolean = false,
    val push: Boolean = false,
    val holding: Boolean = false,
    val interruptOn: Boolean = true,
    val caption: String = "",
    val note: String = "",
    /** Loudness 0…1 for the orb. */
    val level: Double = 0.0,
) {
    enum class Phase { OFF, STARTING, LISTENING, HEARING, WRITING, THINKING, SPEAKING, PAUSED }

    val active: Boolean get() = phase != Phase.OFF

    val title: String
        get() = when (phase) {
            Phase.OFF -> ""
            Phase.STARTING -> TalkRules.Words.STARTING
            Phase.LISTENING -> if (push) TalkRules.Words.HOLD else TalkRules.Words.LISTENING
            Phase.HEARING -> TalkRules.Words.HEARING
            Phase.WRITING -> TalkRules.Words.WRITING
            Phase.THINKING -> TalkRules.Words.THINKING
            Phase.SPEAKING -> TalkRules.Words.SPEAKING
            Phase.PAUSED -> TalkRules.Words.PAUSED
        }

    val hint: String
        get() {
            if (note.isNotEmpty()) return note
            return when (phase) {
                Phase.LISTENING -> if (push) TalkRules.Words.HOLD_HINT else TalkRules.Words.LISTENING_HINT
                Phase.HEARING, Phase.WRITING -> caption
                Phase.THINKING -> if (push) TalkRules.Words.HOLD_INTERRUPT else ""
                Phase.SPEAKING -> if (push) TalkRules.Words.HOLD_INTERRUPT else if (interruptOn) TalkRules.Words.SPEAKING_HINT else TalkRules.Words.TAP_HINT
                Phase.PAUSED -> TalkRules.Words.PAUSED_HINT
                else -> ""
            }
        }

    val orbLabel: String
        get() {
            if (push) return TalkRules.Words.HOLD
            return when (phase) {
                Phase.HEARING -> TalkRules.Words.SEND_NOW
                Phase.THINKING, Phase.SPEAKING -> TalkRules.Words.INTERRUPT
                Phase.PAUSED -> TalkRules.Words.UNMUTE
                Phase.LISTENING -> TalkRules.Words.LISTENING
                else -> TalkRules.Words.TALK
            }
        }
}

/**
 * A voice conversation (Oracle 2.2): talk with Oracle and hear it answer, all of it on the PC. A
 * port of the iPhone app's TalkController (and the web app's ui/talk.js). The microphone stays open;
 * a turn starts when the person starts talking (TurnDetector) or holds the circle, is written down
 * on the PC like voice typing, and is sent as a "spoken" message. The reply is said sentence by
 * sentence while it is still being written; talking over Oracle stops it when the PC allows that.
 */
class Talk(private val session: Session, private val scope: CoroutineScope, private val audio: ConversationAudio) {
    private val _state = MutableStateFlow(TalkState())
    val state: StateFlow<TalkState> = _state

    private var chat: ChatController? = null
    private var speaker: Speaker? = null
    private var detector = TurnDetector(silenceMs = SILENCE_MS, maxMs = MAX_TURN_MS)
    private val preroll = ArrayDeque<ByteArray>()
    private var prerollBytes = 0
    private var turn: TalkTurn? = null
    private var reply: Reply? = null
    private var language = ""
    private var voiceless: String? = null
    private var quietUntil = 0.0
    private var holdAt = 0.0
    private var noteJob: Job? = null

    private class Reply {
        var id = ""
        var said = 0
        var done = false
    }

    private val s get() = _state.value
    private fun now() = session.platform.nowMs()

    suspend fun start(chat: ChatController) {
        val api = session.api ?: return
        if (s.active) return
        this.chat = chat
        reply = null
        turn = null
        language = ""
        voiceless = null
        preroll.clear()
        prerollBytes = 0
        quietUntil = 0.0
        detector = TurnDetector(silenceMs = SILENCE_MS, maxMs = MAX_TURN_MS)
        val settings = session.settings.value
        _state.value = TalkState(phase = TalkState.Phase.STARTING, push = settings.talkMode == "push", interruptOn = settings.talkInterrupt)

        // Wake the PC's parts while the microphone starts.
        scope.launch {
            try {
                api.call("POST", "/api/speech/warm")
            } catch (_: Throwable) {
            }
        }
        scope.launch {
            try {
                val opened = DictationResult.from(api.sendObject("POST", "/api/dictation", body()))
                if (opened.id.isNotEmpty()) api.call("DELETE", "/api/dictation/${opened.id}")
            } catch (_: Throwable) {
            }
        }
        session.loadSettings()
        if (s.phase != TalkState.Phase.STARTING) return
        val fresh = session.settings.value
        _state.update { it.copy(push = fresh.talkMode == "push", interruptOn = fresh.talkInterrupt) }

        if (!audio.allowed()) {
            end()
            session.toast(VoiceText.DENIED, error = true, ms = 6000)
            return
        }
        if (s.phase != TalkState.Phase.STARTING) return
        try {
            val sp = Speaker(api, scope, audio.out, session.platform::nowMs)
            sp.onState = { state -> speakerState(state) }
            sp.onLevel = { level -> if (s.phase == TalkState.Phase.SPEAKING) _state.update { it.copy(level = level) } }
            sp.onError = { message, fatal ->
                if (fatal) voiceless = language
                showNote(message)
            }
            speaker = sp
            audio.start { samples, count ->
                val copy = samples.copyOf(count)
                scope.launch { onAudio(copy) }
            }
        } catch (e: CancellationException) {
            end()
            throw e
        } catch (e: Throwable) {
            end()
            session.toast((e as? ApiError)?.message ?: e.message ?: "The microphone isn't available right now.", error = true, ms = 6000)
            return
        }
        audio.keepAwake(true)
        chat.onReply = { message, finished -> onReply(message, finished) }
        listen()
    }

    /** Ends the conversation (what was said stays in the chat). */
    fun end() {
        if (!s.active) return
        turn?.cancel()
        turn = null
        reply = null
        noteJob?.cancel()
        noteJob = null
        speaker?.let {
            it.onState = null; it.onLevel = null; it.onError = null
            it.close()
        }
        speaker = null
        try {
            audio.stop()
        } catch (_: Throwable) {
        }
        audio.keepAwake(false)
        chat?.onReply = null
        chat = null
        _state.value = TalkState()
    }

    /** The PC's status changed: a conversation needs both of its parts ready. */
    fun statusChanged(action: String, message: String) {
        if (!s.active || s.phase == TalkState.Phase.STARTING || action == "talk") return
        end()
        session.toast(if (action == "off") TalkRules.Words.OFF else message.ifEmpty { TalkRules.Words.UNAVAILABLE }, error = action != "off")
    }

    fun orbTapped() {
        if (!s.active || s.push) return
        when (s.phase) {
            TalkState.Phase.SPEAKING, TalkState.Phase.THINKING -> {
                interrupt()
                quietUntil = now() + AFTER_SPEECH_MS
            }
            TalkState.Phase.HEARING -> scope.launch { endTurn() }
            TalkState.Phase.PAUSED -> toggleMute()
            else -> {}
        }
    }

    fun holdDown() {
        if (!s.active || s.holding || !s.push || s.phase == TalkState.Phase.STARTING || s.phase == TalkState.Phase.WRITING) return
        _state.update { it.copy(holding = true) }
        holdAt = now()
        if (s.phase == TalkState.Phase.SPEAKING || s.phase == TalkState.Phase.THINKING) interrupt()
        if (s.muted) toggleMute()
        if (turn == null) beginTurn(HOLD_PREROLL_MS)
    }

    fun holdUp() {
        if (!s.holding) return
        _state.update { it.copy(holding = false) }
        if (s.phase == TalkState.Phase.HEARING) scope.launch { endTurn() }
    }

    fun toggleMute() {
        if (!s.active || s.phase == TalkState.Phase.STARTING) return
        val muted = !s.muted
        _state.update { it.copy(muted = muted, level = 0.0) }
        if (muted) {
            turn?.cancel()
            turn = null
            if (s.phase == TalkState.Phase.LISTENING || s.phase == TalkState.Phase.HEARING) setPhase(TalkState.Phase.PAUSED)
        } else {
            detector.reset()
            if (s.phase == TalkState.Phase.PAUSED) setPhase(TalkState.Phase.LISTENING)
        }
    }

    // ------------------------------------------------------------ Hearing

    private fun onAudio(samples: ShortArray) {
        if (!s.active || s.phase == TalkState.Phase.STARTING || s.muted) return
        val pcm = toBytes(samples)
        var sum = 0.0
        for (x in samples) sum += (x / 32768.0) * (x / 32768.0)
        val loudness = VoiceText.meter(if (samples.isEmpty()) 0.0 else sqrt(sum / samples.size))
        if (pcm.isNotEmpty()) {
            preroll.addLast(pcm)
            prerollBytes += pcm.size
            val keep = (PREROLL_MS * 16).toInt() * 2
            while (preroll.size > 1 && prerollBytes - preroll.first().size >= keep) prerollBytes -= preroll.removeFirst().size
        }
        turn?.push(pcm)
        if (s.phase == TalkState.Phase.LISTENING || s.phase == TalkState.Phase.HEARING) _state.update { it.copy(level = loudness) }
        if (s.push) {
            val t = turn
            if (t != null && t.seconds >= MAX_HOLD_SECONDS) scope.launch { endTurn() }
            return
        }
        val now = now()
        if (now < quietUntil) return
        val overOracle = s.phase == TalkState.Phase.SPEAKING || s.phase == TalkState.Phase.THINKING
        if (overOracle && !s.interruptOn) return
        if (!overOracle && s.phase != TalkState.Phase.LISTENING && s.phase != TalkState.Phase.HEARING) return
        when (detector.feed(loudness, now)) {
            TurnDetector.Event.START -> {
                if (overOracle) interrupt()
                if (s.phase == TalkState.Phase.LISTENING) beginTurn(if (overOracle) INTERRUPT_PREROLL_MS else PREROLL_MS)
            }
            TurnDetector.Event.END -> if (s.phase == TalkState.Phase.HEARING) scope.launch { endTurn() }
            TurnDetector.Event.NONE -> {}
        }
    }

    private fun beginTurn(prerollMs: Double) {
        val api = session.api ?: return
        val t = TalkTurn(api, scope)
        t.onText = { text -> if (t === turn || s.phase == TalkState.Phase.WRITING) _state.update { it.copy(caption = tail(text)) } }
        t.onError = { message ->
            if (t === turn) {
                turn = null
                t.cancel()
                showNote(message)
                listen()
            }
        }
        turn = t
        val need = (prerollMs * 16).toInt() * 2
        var have = 0
        var from = preroll.size
        while (from > 0 && have < need) {
            from -= 1
            have += preroll[from].size
        }
        for (i in from until preroll.size) t.push(preroll[i])
        t.start()
        setPhase(TalkState.Phase.HEARING)
    }

    private suspend fun endTurn() {
        val t = turn ?: return
        turn = null
        if (s.push && now() - holdAt < MIN_HOLD_MS) {
            t.cancel()
            showNote(TalkRules.Words.HOLD_LONGER)
            listen()
            return
        }
        setPhase(TalkState.Phase.WRITING)
        val (heard, error) = t.finish()
        if (!s.active || s.phase != TalkState.Phase.WRITING) return
        val text = heard.trim()
        if (text.isEmpty()) {
            showNote(error ?: TalkRules.Words.NOT_HEARD)
            listen()
            return
        }
        if (t.language.isNotEmpty()) language = t.language
        sendTurn(text)
    }

    private suspend fun sendTurn(text: String) {
        if (!session.hasModel) {
            showNote(TalkRules.Words.NO_MODEL)
            listen()
            return
        }
        val r = Reply()
        reply = r
        setPhase(TalkState.Phase.THINKING)
        val until = now() + WAIT_IDLE_MS
        while (chat?.state?.value?.isGenerating == true && now() < until) {
            delay(100)
            if (!s.active || reply !== r) return
        }
        val chat = chat ?: run { end(); return }
        val sent = chat.sendSpoken(text) { id -> r.id = id }
        if (!s.active || reply !== r) return
        if (!sent) {
            reply = null
            listen()
        }
    }

    private fun interrupt() {
        reply = null
        if (s.phase == TalkState.Phase.SPEAKING || s.phase == TalkState.Phase.THINKING) setPhase(if (s.muted) TalkState.Phase.PAUSED else TalkState.Phase.LISTENING)
        speaker?.stop()
        val chat = chat
        if (chat != null && chat.state.value.isGenerating) scope.launch { chat.stop() }
    }

    private fun listen(afterSpeech: Boolean = false) {
        if (!s.active) return
        detector.reset()
        if (afterSpeech) {
            preroll.clear()
            prerollBytes = 0
            quietUntil = now() + AFTER_SPEECH_MS
        }
        setPhase(if (s.muted) TalkState.Phase.PAUSED else TalkState.Phase.LISTENING)
    }

    private fun speakerState(state: Speaker.State) {
        if (!s.active) return
        if (state == Speaker.State.SPEAKING && s.phase == TalkState.Phase.THINKING) {
            setPhase(TalkState.Phase.SPEAKING)
        } else if (state == Speaker.State.IDLE && s.phase == TalkState.Phase.SPEAKING) {
            val r = reply
            if (r != null && r.done) afterReply(r) else setPhase(TalkState.Phase.THINKING)
        }
    }

    private fun afterReply(r: Reply) {
        if (reply !== r) return
        reply = null
        listen(afterSpeech = true)
    }

    private fun onReply(message: ChatMessage, finished: Boolean) {
        val r = reply ?: return
        val speaker = speaker ?: return
        if (!s.active || r.id.isEmpty() || message.id != r.id || r.done) return
        val list = TalkRules.sentences(message.content, finished)
        if (voiceless != null && voiceless == language) r.said = list.size
        while (r.said < list.size) {
            speaker.say(list[r.said], language)
            r.said += 1
        }
        if (!finished) return
        r.done = true
        if (message.error.isNotEmpty() && !message.wasStopped && message.content.isEmpty()) showNote(message.error)
        speaker.end()
        if (!speaker.speaking) afterReply(r)
    }

    private fun setPhase(next: TalkState.Phase) {
        if (s.phase == next) return
        detector.strict = next == TalkState.Phase.SPEAKING || next == TalkState.Phase.THINKING
        _state.update {
            it.copy(
                phase = next,
                caption = if (next != TalkState.Phase.HEARING && next != TalkState.Phase.WRITING) "" else it.caption,
                level = if (next != TalkState.Phase.LISTENING && next != TalkState.Phase.HEARING && next != TalkState.Phase.SPEAKING) 0.0 else it.level,
            )
        }
        val said = when (next) {
            TalkState.Phase.LISTENING -> if (s.push) TalkRules.Words.HOLD else TalkRules.Words.LISTENING
            TalkState.Phase.THINKING -> TalkRules.Words.THINKING
            TalkState.Phase.SPEAKING -> TalkRules.Words.SPEAKING
            TalkState.Phase.PAUSED -> TalkRules.Words.PAUSED
            else -> null
        }
        said?.let { session.platform.announce(it) }
    }

    private fun showNote(text: String) {
        _state.update { it.copy(note = text) }
        noteJob?.cancel()
        if (text.isEmpty()) return
        noteJob = scope.launch {
            delay(NOTE_MS)
            _state.update { it.copy(note = "") }
        }
    }

    companion object {
        const val PREROLL_MS = 700.0
        const val HOLD_PREROLL_MS = 250.0
        const val INTERRUPT_PREROLL_MS = 500.0
        const val SILENCE_MS = 1300.0
        const val MAX_TURN_MS = 120_000.0
        const val MAX_HOLD_SECONDS = 600.0
        const val MIN_HOLD_MS = 350.0
        const val AFTER_SPEECH_MS = 350.0
        const val WAIT_IDLE_MS = 6000.0
        const val NOTE_MS = 4500L
        const val CAPTION_CHARS = 140

        fun toBytes(samples: ShortArray): ByteArray {
            val out = ByteArray(samples.size * 2)
            for (i in samples.indices) {
                val v = samples[i].toInt()
                out[2 * i] = (v and 0xff).toByte()
                out[2 * i + 1] = ((v shr 8) and 0xff).toByte()
            }
            return out
        }

        /** The end of a long caption: "…the last words". */
        fun tail(text: String): String {
            if (text.length <= CAPTION_CHARS) return text
            var end = text.takeLast(CAPTION_CHARS - 1)
            val space = end.indexOfFirst { it.isWhitespace() }
            if (space >= 0) end = end.substring(space + 1)
            return "…$end"
        }
    }
}

/** One turn of a conversation: a dictation on the PC fed by the conversation's microphone. */
private class TalkTurn(private val api: ApiClient, private val scope: CoroutineScope) {
    private var id = ""
    private var seq = 0
    private val audio = ByteArrayOutputStream()
    private var pending: Pair<Int, ByteArray>? = null
    private var opening: Job? = null
    private var loop: Job? = null
    private var closed = false
    private var samples = 0L
    var text = ""
        private set
    var language = ""
        private set
    var onText: ((String) -> Unit)? = null
    var onError: ((String) -> Unit)? = null

    val seconds: Double get() = samples / Dictation.RATE

    fun push(pcm: ByteArray) {
        if (closed || pcm.isEmpty()) return
        audio.write(pcm)
        samples += pcm.size / 2
    }

    fun start() {
        opening = scope.launch {
            try {
                id = DictationResult.from(api.sendObject("POST", "/api/dictation", body())).id
                if (closed) {
                    forget()
                    return@launch
                }
                loop = scope.launch {
                    while (isActive) {
                        delay(Dictation.SEND_EVERY_MS)
                        if (closed) return@launch
                        sendPiece(final = false)
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                if (!closed) {
                    closed = true
                    onError?.invoke(describe(e))
                }
            }
        }
    }

    suspend fun finish(): Pair<String, String?> {
        opening?.join()
        if (id.isEmpty()) return text to null
        closed = true
        loop?.cancel(); loop = null
        val error = withContext(NonCancellable) { sendPiece(final = true) }
        return text to error
    }

    fun cancel() {
        closed = true
        loop?.cancel(); loop = null
        forget()
    }

    private fun forget() {
        if (id.isEmpty()) return
        val gone = id
        id = ""
        scope.launch {
            try {
                api.call("DELETE", "/api/dictation/$gone")
            } catch (_: Throwable) {
            }
        }
    }

    private suspend fun sendPiece(final: Boolean): String? {
        if (id.isEmpty()) return null
        pending?.let { waiting ->
            val failed = post(waiting, false, if (final) 3 else 1)
            if (failed != null) return if (final) failed else null
        }
        val data = audio.toByteArray()
        audio.reset()
        if (data.isEmpty() && !final) return null
        seq += 1
        val piece = seq to data
        pending = piece
        return post(piece, final, if (final) 3 else 1)
    }

    private suspend fun post(piece: Pair<Int, ByteArray>, final: Boolean, attempts: Int): String? {
        val request = body("seq" to piece.first, "audio" to Base64.getEncoder().encodeToString(piece.second), "final" to final)
        var last = ""
        for (attempt in 1..attempts) {
            if (id.isEmpty()) return null
            try {
                val result = DictationResult.from(api.sendObject("POST", "/api/dictation/$id/audio", request))
                pending = null
                text = VoiceText.spoken(result.text, result.partial)
                if (result.language.isNotEmpty()) language = result.language
                onText?.invoke(text)
                return null
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                val code = e.statusCode()
                if (e is ApiError.Unreachable || code == 503 || code == 504) {
                    last = describe(e)
                    if (attempt < attempts) delay(700)
                    continue
                }
                pending = null
                val message = describe(e)
                if (!final && !closed) {
                    closed = true
                    loop?.cancel(); loop = null
                    onError?.invoke(message)
                }
                return message
            }
        }
        return last
    }

    private fun describe(e: Throwable) = (e as? ApiError)?.message ?: TalkRules.Words.NOT_HEARD
}
