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

/** The phone's microphone as 16 kHz mono 16-bit samples (the app records with AudioRecord). */
interface Microphone {
    /** Asks for the permission when needed. False when it was refused. */
    suspend fun allowed(): Boolean

    /** Starts recording; [onSamples] is called from a recording thread. Throws when the mic is busy. */
    fun start(onSamples: (ShortArray, Int) -> Unit)
    fun stop()
}

/** Audio waiting to be sent, filled from the recording thread. */
class SampleBuffer {
    private val data = ByteArrayOutputStream()
    private var lastRms = 0.0
    private var total = 0L

    @Synchronized
    fun reset() {
        data.reset(); lastRms = 0.0; total = 0
    }

    @Synchronized
    fun take(): ByteArray = data.toByteArray().also { data.reset() }

    @Synchronized
    fun meter(): Pair<Double, Double> = lastRms to total / Dictation.RATE

    @Synchronized
    fun add(samples: ShortArray, count: Int) {
        if (count <= 0) return
        var sum = 0.0
        val bytes = ByteArray(count * 2)
        for (i in 0 until count) {
            val s = samples[i].toInt()
            bytes[2 * i] = (s and 0xff).toByte()
            bytes[2 * i + 1] = ((s shr 8) and 0xff).toByte()
            val x = s / 32768.0
            sum += x * x
        }
        data.write(bytes)
        total += count
        lastRms = sqrt(sum / count)
    }
}

data class DictationState(
    val phase: Phase = Phase.IDLE,
    /** Fixed text plus the guess for what is being said now. */
    val spoken: String = "",
    val seconds: Double = 0.0,
    /** The last 32 loudness values (0…1), for the moving bars. */
    val levels: List<Double> = List(32) { 0.0 },
    /** The PC is still loading the voice model. */
    val waitingForPc: Boolean = false,
) {
    enum class Phase { IDLE, STARTING, LISTENING, FINISHING }

    val isActive: Boolean get() = phase != Phase.IDLE
}

/**
 * Voice typing (Oracle 2.2): the microphone is sent to the PC about once a second; the PC's
 * whisper.cpp answers with the text so far. A port of the iPhone app's DictationController.
 */
class Dictation(private val session: Session, private val scope: CoroutineScope, private val mic: Microphone) {
    private val _state = MutableStateFlow(DictationState())
    val state: StateFlow<DictationState> = _state

    private var api: ApiClient? = null
    private var id = ""
    private var seq = 0
    private val samples = SampleBuffer()
    private var loop: Job? = null
    private var meter: Job? = null
    private var recording = false
    private var onError: (String) -> Unit = {}
    private var pending: Pair<Int, ByteArray>? = null

    /** Called when the PC ended the dictation by itself; the composer keeps the text. */
    var finishedEarly: ((String) -> Unit)? = null

    suspend fun start(onError: (String) -> Unit) {
        val api = session.api ?: return
        if (_state.value.phase != DictationState.Phase.IDLE) return
        this.api = api
        this.onError = onError
        _state.value = DictationState(phase = DictationState.Phase.STARTING)
        seq = 0
        pending = null
        samples.reset()
        if (!mic.allowed()) {
            _state.value = DictationState()
            onError(VoiceText.DENIED)
            return
        }
        try {
            id = DictationResult.from(api.sendObject("POST", "/api/dictation", body())).id
            mic.start { buffer, count -> samples.add(buffer, count) }
            recording = true
        } catch (e: CancellationException) {
            stopMic(); dropOnPc(); _state.value = DictationState()
            throw e
        } catch (e: Throwable) {
            stopMic(); dropOnPc(); _state.value = DictationState()
            onError(describe(e))
            return
        }
        _state.update { it.copy(phase = DictationState.Phase.LISTENING, waitingForPc = true) }
        meter = scope.launch {
            while (isActive) {
                delay(50)
                tickMeter()
            }
        }
        loop = scope.launch {
            while (isActive) {
                delay(SEND_EVERY_MS)
                if (_state.value.phase != DictationState.Phase.LISTENING) return@launch
                sendPiece(final = false)
            }
        }
    }

    /** Stops listening, sends the rest and returns the whole text ("" when nothing was heard). */
    suspend fun finish(): String {
        val phase = _state.value.phase
        if (phase != DictationState.Phase.LISTENING && phase != DictationState.Phase.STARTING) return _state.value.spoken
        _state.update { it.copy(phase = DictationState.Phase.FINISHING) }
        loop?.cancel(); loop = null
        stopMic()
        withContext(NonCancellable) { sendPiece(final = true) }
        val text = _state.value.spoken
        reset()
        return text
    }

    /** Stops listening and drops what was said. */
    fun cancel() {
        if (_state.value.phase == DictationState.Phase.IDLE) return
        loop?.cancel(); loop = null
        stopMic()
        dropOnPc()
        reset()
    }

    private fun dropOnPc() {
        val client = api ?: return
        val gone = id
        if (gone.isEmpty()) return
        scope.launch {
            try {
                client.call("DELETE", "/api/dictation/$gone")
            } catch (_: Throwable) {
            }
        }
        id = ""
    }

    private fun reset() {
        meter?.cancel(); meter = null
        id = ""
        pending = null
        _state.value = DictationState()
    }

    private fun stopMic() {
        if (recording) {
            recording = false
            try {
                mic.stop()
            } catch (_: Throwable) {
            }
        }
    }

    private suspend fun sendPiece(final: Boolean) {
        if (id.isEmpty()) return
        pending?.let { waiting -> if (!post(waiting, false, if (final) 3 else 1)) return }
        val data = samples.take()
        if (data.isEmpty() && !final) return
        seq += 1
        val piece = seq to data
        pending = piece
        post(piece, final, if (final) 3 else 1)
    }

    private suspend fun post(piece: Pair<Int, ByteArray>, final: Boolean, attempts: Int): Boolean {
        val api = api ?: return false
        if (id.isEmpty()) return false
        val request = body("seq" to piece.first, "audio" to Base64.getEncoder().encodeToString(piece.second), "final" to final)
        for (attempt in 1..attempts) {
            try {
                val result = DictationResult.from(api.sendObject("POST", "/api/dictation/$id/audio", request))
                pending = null
                if (_state.value.phase != DictationState.Phase.IDLE) {
                    _state.update {
                        it.copy(waitingForPc = false, spoken = VoiceText.spoken(result.text, result.partial), seconds = maxOf(it.seconds, result.seconds))
                    }
                }
                return true
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                val code = e.statusCode()
                val retryable = e is ApiError.Unreachable || code == 503 || code == 504
                if (retryable) {
                    if (attempt < attempts) delay(700) else if (final) onError(describe(e))
                    continue
                }
                if (e is ApiError.Unauthorized) session.handleUnauthorized()
                pending = null
                onError(describe(e))
                if (_state.value.phase == DictationState.Phase.LISTENING) {
                    loop?.cancel(); loop = null
                    stopMic()
                    val text = _state.value.spoken
                    reset()
                    finishedEarly?.invoke(text)
                }
                return false
            }
        }
        return false
    }

    private fun tickMeter() {
        if (_state.value.phase != DictationState.Phase.LISTENING) return
        val (rms, recorded) = samples.meter()
        _state.update { it.copy(levels = it.levels.drop(1) + VoiceText.meter(rms), seconds = maxOf(it.seconds, recorded)) }
    }

    private fun describe(e: Throwable) = (e as? ApiError)?.message ?: "Voice typing stopped. Please try again."

    companion object {
        const val SEND_EVERY_MS = 900L
        const val RATE = 16_000.0
    }
}
