package com.exnihilo34.oracle.platform

import com.exnihilo34.oracle.core.ChatMessage
import com.exnihilo34.oracle.core.Session
import com.exnihilo34.oracle.core.Speaker
import com.exnihilo34.oracle.core.TalkRules
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** "Read aloud" on a reply: Oracle's voice through the phone's media speaker. Tap again to stop. */
class ReadAloud(private val session: Session, private val scope: CoroutineScope, private val clock: () -> Double) {
    private val _readingId = MutableStateFlow<String?>(null)
    val readingId: StateFlow<String?> = _readingId
    private var speaker: Speaker? = null

    fun read(message: ChatMessage) {
        if (_readingId.value == message.id) {
            stop(); return
        }
        stop()
        val api = session.api ?: return
        val list = TalkRules.sentences(message.content, done = true)
        if (list.isEmpty()) {
            session.toast(TalkRules.Words.NOTHING_TO_READ)
            return
        }
        val s = Speaker(api, scope, TrackOut(voiceCall = false), clock)
        val id = message.id
        s.onState = { state -> if (state == Speaker.State.IDLE && _readingId.value == id) stop() }
        s.onError = { text, fatal -> if (fatal) session.toast(text, error = true) }
        speaker = s
        _readingId.value = id
        val language = TalkRules.scriptLanguage(message.content)
        list.forEach { s.say(it, language) }
        s.end()
    }

    fun stop() {
        val s = speaker
        speaker = null
        _readingId.value = null
        s?.onState = null
        s?.close()
    }
}
