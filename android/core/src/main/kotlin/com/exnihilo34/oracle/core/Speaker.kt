package com.exnihilo34.oracle.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sqrt

/** 16-bit PCM audio from a WAV file. */
class Pcm(val samples: ShortArray, val sampleRate: Int, val channels: Int) {
    val frames: Int get() = samples.size / maxOf(1, channels)
    val durationMs: Double get() = frames * 1000.0 / maxOf(1, sampleRate)

    /** Loudness of every 1/30 s, 0…1 (for the orb). */
    fun envelope(): List<Double> {
        val step = maxOf(1, sampleRate / 30) * channels
        val out = ArrayList<Double>(samples.size / step + 1)
        var start = 0
        while (start < samples.size) {
            val end = minOf(samples.size, start + step)
            var sum = 0.0
            for (i in start until end) {
                val x = samples[i] / 32768.0
                sum += x * x
            }
            out += VoiceText.meter(sqrt(sum / maxOf(1, end - start)))
            start = end
        }
        return out
    }

    companion object {
        /** Reads a PCM16 WAV file (what POST /api/speech answers). Throws on anything else. */
        fun fromWav(data: ByteArray): Pcm {
            val b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
            fun tag(at: Int) = String(data, at, 4, Charsets.US_ASCII)
            if (data.size < 12 || tag(0) != "RIFF" || tag(8) != "WAVE") throw ApiError.InvalidResponse
            var at = 12
            var rate = 0
            var channels = 0
            var bits = 0
            while (at + 8 <= data.size) {
                val id = tag(at)
                val size = b.getInt(at + 4)
                val body = at + 8
                if (id == "fmt ") {
                    channels = b.getShort(body + 2).toInt()
                    rate = b.getInt(body + 4)
                    bits = b.getShort(body + 14).toInt()
                } else if (id == "data") {
                    if (bits != 16 || rate <= 0 || channels <= 0) throw ApiError.InvalidResponse
                    val length = minOf(if (size < 0) data.size - body else size, data.size - body)
                    val samples = ShortArray(length / 2)
                    ByteBuffer.wrap(data, body, length).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(samples)
                    if (samples.isEmpty()) throw ApiError.InvalidResponse
                    return Pcm(samples, rate, channels)
                }
                at = body + size + (size and 1)
                if (size < 0) break
            }
            throw ApiError.InvalidResponse
        }
    }
}

/** Plays audio (the app uses AudioTrack; for a conversation, on the call stream so echo is removed). */
interface AudioOut {
    /** Plays [pcm]; [onDone] when it has been heard (on any thread). */
    fun play(pcm: Pcm, onDone: () -> Unit)
    fun stop()
    fun close() {}
}

/**
 * Oracle's voice (Oracle 2.2): says sentences one after another. Each sentence is made on the PC
 * (POST /api/speech, a WAV file), the next ones while the one before is playing. Used by "Read
 * aloud" and by voice conversations. A port of the iPhone app's Speaker.
 */
class Speaker(private val api: ApiClient, private val scope: CoroutineScope, private val out: AudioOut, private val clock: () -> Double) {
    enum class State { IDLE, SPEAKING }

    var onState: ((State) -> Unit)? = null
    var onLevel: ((Double) -> Unit)? = null
    /** A sentence couldn't be said. fatal: the voice is missing or off (409, 422): it stops. */
    var onError: ((String, Boolean) -> Unit)? = null

    private class Sentence(val text: String, val language: String) {
        var task: Deferred<Result<Pcm>>? = null
    }

    private val queue = ArrayDeque<Sentence>()
    private var ended = true
    private var active = false
    private var heard = false
    private var generation = 0
    private var meter: Job? = null
    private var envelope: List<Double> = emptyList()
    private var playStarted = 0.0

    val speaking: Boolean get() = active

    fun say(text: String, language: String = "") {
        val trimmed = text.trim()
        if (trimmed.isEmpty()) return
        ended = false
        queue.addLast(Sentence(trimmed, language))
        fetchAhead()
        if (!active) next(generation)
    }

    fun end() {
        ended = true
        if (!active && queue.isEmpty()) setIdle()
    }

    fun stop() {
        generation += 1
        queue.forEach { it.task?.cancel() }
        queue.clear()
        ended = true
        out.stop()
        if (active || heard) setIdle()
    }

    fun close() {
        stop()
        out.close()
    }

    private fun fetchAhead() {
        for (sentence in queue.take(AHEAD + 1)) {
            if (sentence.task != null) continue
            val request = body("text" to sentence.text, "language" to sentence.language.ifEmpty { null })
            sentence.task = scope.async(Dispatchers.IO) {
                try {
                    Result.success(Pcm.fromWav(api.bytes("POST", "/api/speech", request, "audio/wav")))
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    Result.failure(e)
                }
            }
        }
    }

    private fun next(gen: Int) {
        if (gen != generation) return
        if (queue.isEmpty()) {
            if (ended) setIdle() else active = false
            return
        }
        active = true
        val sentence = queue.first()
        fetchAhead()
        scope.launch {
            val result = try {
                sentence.task?.await() ?: return@launch
            } catch (_: CancellationException) {
                return@launch
            }
            if (gen != generation) return@launch
            if (queue.firstOrNull() === sentence) queue.removeFirst()
            result.fold(
                onSuccess = { play(it, gen) },
                onFailure = { e ->
                    val status = e.statusCode()
                    val fatal = status == 409 || status == 422
                    onError?.invoke((e as? ApiError)?.message ?: TalkRules.Words.SPEECH_FAILED, fatal)
                    if (fatal) stop() else next(gen)
                },
            )
        }
    }

    private fun play(pcm: Pcm, gen: Int) {
        envelope = pcm.envelope()
        try {
            out.play(pcm) {
                scope.launch { if (gen == generation) next(gen) }
            }
        } catch (_: Throwable) {
            onError?.invoke(TalkRules.Words.SPEECH_FAILED, true)
            stop()
            return
        }
        playStarted = clock()
        if (!heard) {
            heard = true
            onState?.invoke(State.SPEAKING)
        }
        if (meter == null) {
            meter = scope.launch {
                while (isActive) {
                    val index = ((clock() - playStarted) / (1000.0 / 30)).toInt()
                    onLevel?.invoke(envelope.getOrElse(index) { 0.0 })
                    delay(33)
                }
            }
        }
    }

    private fun setIdle() {
        active = false
        heard = false
        meter?.cancel()
        meter = null
        onLevel?.invoke(0.0)
        onState?.invoke(State.IDLE)
    }

    companion object {
        const val AHEAD = 2
    }
}
