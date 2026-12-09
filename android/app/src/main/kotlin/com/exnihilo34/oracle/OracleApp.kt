package com.exnihilo34.oracle

import android.app.Application
import android.os.Build
import android.provider.Settings
import com.exnihilo34.oracle.core.Dictation
import com.exnihilo34.oracle.core.Session
import com.exnihilo34.oracle.core.Talk
import com.exnihilo34.oracle.core.TalkRules
import com.exnihilo34.oracle.platform.AndroidMicrophone
import com.exnihilo34.oracle.platform.AndroidPlatform
import com.exnihilo34.oracle.platform.AndroidStore
import com.exnihilo34.oracle.platform.CallAudio
import com.exnihilo34.oracle.platform.ReadAloud
import com.exnihilo34.oracle.platform.Updater
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

/** The app's single session with the PC, kept for the life of the process. */
class OracleApp : Application() {
    lateinit var store: AndroidStore
    lateinit var platform: AndroidPlatform
    lateinit var session: Session
    lateinit var updater: Updater
    lateinit var dictation: Dictation
    lateinit var talk: Talk
    lateinit var reader: ReadAloud
    /** A pairing link waiting to fill in the Connect screen. */
    val pairing = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    /** Set by the activity: keeps the screen on during a voice conversation. */
    var keepScreenOn: (Boolean) -> Unit = {}

    override fun onCreate() {
        super.onCreate()
        instance = this
        store = AndroidStore(this)
        platform = AndroidPlatform(this)
        session = Session(store, platform, scope) { phoneName() }
        session.projects.cacheDir = cacheDir
        updater = Updater(this, store, scope)
        dictation = Dictation(session, scope, AndroidMicrophone(this))
        reader = ReadAloud(session, scope) { platform.nowMs() }
        talk = Talk(session, scope, CallAudio(this) { keepScreenOn(it) })
        session.onStatus = { status ->
            if (talk.state.value.active) {
                val action = TalkRules.talkAction(status.features, status.voice, status.speech)
                talk.statusChanged(action, status.voice?.message?.ifEmpty { null } ?: status.speech?.message.orEmpty())
            }
        }
        Updater.schedule(this)
    }

    /** In the middle of something an update would cut off. */
    fun busy(): Boolean = talk.state.value.active || dictation.state.value.isActive || session.chat.value.state.value.isGenerating

    /** "Pixel 9 Pro" (the phone's own name when the person gave it one). */
    private fun phoneName(): String {
        val named = Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME)
        if (!named.isNullOrBlank()) return named
        val model = Build.MODEL.orEmpty()
        return if (model.startsWith(Build.MANUFACTURER, ignoreCase = true)) model else "${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }} $model".trim()
    }

    companion object {
        lateinit var instance: OracleApp
            private set
    }
}
