package com.exnihilo34.oracle.platform

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import androidx.core.content.ContextCompat
import com.exnihilo34.oracle.core.ApiError
import com.exnihilo34.oracle.core.AudioOut
import com.exnihilo34.oracle.core.ConversationAudio
import com.exnihilo34.oracle.core.Microphone
import com.exnihilo34.oracle.core.Pcm
import kotlinx.coroutines.CompletableDeferred

/** Asks for a runtime permission through the activity (set by MainActivity). */
object Permissions {
    var asker: (suspend (String) -> Boolean)? = null

    suspend fun ensure(context: Context, permission: String): Boolean {
        if (ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED) return true
        return asker?.invoke(permission) ?: false
    }
}

/** Records 16 kHz mono 16-bit audio on its own thread. */
private class Recorder(private val source: Int, private val effects: Boolean) {
    private var record: AudioRecord? = null
    private var thread: Thread? = null
    @Volatile private var running = false
    private var echo: AcousticEchoCanceler? = null
    private var noise: NoiseSuppressor? = null

    @SuppressLint("MissingPermission")
    fun start(onSamples: (ShortArray, Int) -> Unit) {
        val rate = 16_000
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        if (min <= 0) throw ApiError.Server(0, MIC_BUSY)
        val r = AudioRecord(source, rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min * 2, rate))
        if (r.state != AudioRecord.STATE_INITIALIZED) {
            r.release()
            throw ApiError.Server(0, MIC_BUSY)
        }
        if (effects) {
            if (AcousticEchoCanceler.isAvailable()) echo = AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true }
            if (NoiseSuppressor.isAvailable()) noise = NoiseSuppressor.create(r.audioSessionId)?.apply { enabled = true }
        }
        r.startRecording()
        if (r.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
            r.release()
            throw ApiError.Server(0, MIC_BUSY)
        }
        record = r
        running = true
        thread = Thread({
            val buffer = ShortArray(rate / 10) // 100 ms
            while (running) {
                val n = r.read(buffer, 0, buffer.size)
                if (n > 0) onSamples(buffer, n) else if (n < 0) break
            }
        }, "oracle-mic").apply { start() }
    }

    fun stop() {
        running = false
        thread?.join(500)
        thread = null
        record?.let {
            try {
                it.stop()
            } catch (_: Exception) {
            }
            it.release()
        }
        record = null
        echo?.release(); echo = null
        noise?.release(); noise = null
    }

    companion object {
        const val MIC_BUSY = "This phone's microphone isn't available right now."
    }
}

/** The microphone for voice typing. */
class AndroidMicrophone(private val context: Context) : Microphone {
    private var recorder: Recorder? = null

    override suspend fun allowed() = Permissions.ensure(context, Manifest.permission.RECORD_AUDIO)

    override fun start(onSamples: (ShortArray, Int) -> Unit) {
        val r = Recorder(MediaRecorder.AudioSource.VOICE_RECOGNITION, effects = false)
        r.start(onSamples)
        recorder = r
    }

    override fun stop() {
        recorder?.stop()
        recorder = null
    }
}

/** Plays 16-bit PCM through an AudioTrack. [voiceCall]: on the call stream (echo is removed from the mic). */
class TrackOut(private val voiceCall: Boolean) : AudioOut {
    private var track: AudioTrack? = null
    private var format: Pair<Int, Int>? = null
    private var playing: Thread? = null
    @Volatile private var generation = 0
    private var framesWritten = 0L

    @Synchronized
    override fun play(pcm: Pcm, onDone: () -> Unit) {
        val gen = generation
        val wanted = pcm.sampleRate to pcm.channels
        if (track == null || format != wanted) {
            track?.release()
            val channelMask = if (pcm.channels == 2) AudioFormat.CHANNEL_OUT_STEREO else AudioFormat.CHANNEL_OUT_MONO
            val attributes = AudioAttributes.Builder()
                .setUsage(if (voiceCall) AudioAttributes.USAGE_VOICE_COMMUNICATION else AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
            val min = AudioTrack.getMinBufferSize(pcm.sampleRate, channelMask, AudioFormat.ENCODING_PCM_16BIT)
            track = AudioTrack.Builder()
                .setAudioAttributes(attributes)
                .setAudioFormat(AudioFormat.Builder().setSampleRate(pcm.sampleRate).setChannelMask(channelMask).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                .setTransferMode(AudioTrack.MODE_STREAM)
                .setBufferSizeInBytes(maxOf(min * 2, pcm.sampleRate / 5))
                .build()
            format = wanted
            framesWritten = 0
        }
        val t = track ?: return
        t.play()
        val previous = playing
        playing = Thread({
            previous?.join()
            if (gen != generation) return@Thread
            var at = 0
            val chunk = pcm.sampleRate / 20 * pcm.channels
            while (at < pcm.samples.size && gen == generation) {
                val n = t.write(pcm.samples, at, minOf(chunk, pcm.samples.size - at))
                if (n <= 0) break
                at += n
            }
            // Wait until what was written has been heard (the play head passes its end).
            val target = synchronized(this) { framesWritten += pcm.frames; framesWritten }
            val give = System.nanoTime() + ((pcm.durationMs + 1500) * 1_000_000).toLong()
            while (gen == generation && (t.playbackHeadPosition.toLong() and 0xffffffffL) < target && System.nanoTime() < give) Thread.sleep(10)
            if (gen == generation) onDone()
        }, "oracle-voice").apply { start() }
    }

    @Synchronized
    override fun stop() {
        generation += 1
        framesWritten = 0
        track?.let {
            try {
                it.pause()
                it.flush()
                it.stop()
            } catch (_: Exception) {
            }
        }
    }

    @Synchronized
    override fun close() {
        stop()
        track?.release()
        track = null
        format = null
    }
}

/**
 * A voice conversation's audio: the phone switches to its call mode, so the microphone's echo
 * canceller takes Oracle's voice out of what it hears, and Oracle speaks through the loudspeaker
 * (or headphones when they are in).
 */
class CallAudio(private val context: Context, private val keepScreenOn: (Boolean) -> Unit) : ConversationAudio {
    private val manager = context.getSystemService(AudioManager::class.java)
    private var recorder: Recorder? = null
    private var previousMode = AudioManager.MODE_NORMAL
    override val out: AudioOut = TrackOut(voiceCall = true)

    override suspend fun allowed() = Permissions.ensure(context, Manifest.permission.RECORD_AUDIO)

    override fun start(onAudio: (ShortArray, Int) -> Unit) {
        previousMode = manager.mode
        manager.mode = AudioManager.MODE_IN_COMMUNICATION
        routeToSpeaker()
        val r = Recorder(MediaRecorder.AudioSource.VOICE_COMMUNICATION, effects = true)
        try {
            r.start(onAudio)
        } catch (e: Exception) {
            restore()
            throw e
        }
        recorder = r
    }

    private fun routeToSpeaker() {
        if (Build.VERSION.SDK_INT >= 31) {
            val devices = manager.availableCommunicationDevices
            val headset = devices.firstOrNull {
                it.type == AudioDeviceInfo.TYPE_WIRED_HEADSET || it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                    it.type == AudioDeviceInfo.TYPE_USB_HEADSET || it.type == AudioDeviceInfo.TYPE_BLE_HEADSET
            }
            val speaker = devices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
            (headset ?: speaker)?.let { manager.setCommunicationDevice(it) }
        } else {
            @Suppress("DEPRECATION")
            manager.isSpeakerphoneOn = !manager.isWiredHeadsetOn
        }
    }

    private fun restore() {
        if (Build.VERSION.SDK_INT >= 31) manager.clearCommunicationDevice() else {
            @Suppress("DEPRECATION")
            manager.isSpeakerphoneOn = false
        }
        manager.mode = previousMode
    }

    override fun stop() {
        recorder?.stop()
        recorder = null
        out.close()
        restore()
    }

    override fun keepAwake(on: Boolean) = keepScreenOn(on)
}

/** Waits for one answer from the activity's permission prompt. */
class PermissionRequest(val permission: String) {
    val answer = CompletableDeferred<Boolean>()
}
