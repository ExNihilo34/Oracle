package com.exnihilo34.oracle.core

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.util.concurrent.Executors
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * Talks to the fake PC (tools/ui_preview.py --remote). Runs only when ORACLE_PREVIEW_URL is set,
 * e.g. ORACLE_PREVIEW_URL=http://127.0.0.1:18484 after
 * `python tools/ui_preview.py --remote --port 18484 --voice ready`.
 */
class PreviewTest {
    private val url = System.getenv("ORACLE_PREVIEW_URL").orEmpty()
    private val executor = Executors.newSingleThreadExecutor()
    private val main = executor.asCoroutineDispatcher()
    private lateinit var scope: CoroutineScope
    private lateinit var session: Session

    private val platform = object : Platform {
        override fun nowMs() = System.nanoTime() / 1e6
        override fun typesOut() = false
    }

    @BeforeTest
    fun setUp() {
        scope = CoroutineScope(SupervisorJob() + main)
        session = Session(MemoryStore(), platform, scope) { "Test Pixel" }
    }

    @AfterTest
    fun tearDown() {
        scope.cancel()
        executor.shutdown()
    }

    private fun preview(block: suspend () -> Unit) {
        if (url.isEmpty()) {
            println("ORACLE_PREVIEW_URL not set: skipped")
            return
        }
        runBlocking { withContext(main) { withTimeout(60_000) { block() } } }
    }

    private suspend fun until(what: String, check: () -> Boolean) {
        val end = System.currentTimeMillis() + 20_000
        while (!check()) {
            if (System.currentTimeMillis() > end) throw AssertionError("timed out waiting for $what")
            delay(50)
        }
    }

    private suspend fun paired() {
        session.pair(url, "abcd efgh")
        assertEquals(Phase.MAIN, session.phase.value)
        until("status") { session.state.value.status != null }
        until("chats") { session.state.value.chatsLoaded }
    }

    @Test
    fun pairsAndLoads() = preview {
        paired()
        assertTrue(session.state.value.chats.isNotEmpty())
        until("models") { session.state.value.modelsLoaded }
        assertTrue(session.state.value.models.isNotEmpty())
        assertTrue(Session.sections(session.state.value.chats, "", System.currentTimeMillis()).isNotEmpty())
    }

    @Test
    fun sendsAMessageAndStreamsTheReply() = preview {
        paired()
        session.newChat()
        val chat = session.chat.value
        assertTrue(chat.send("Hello from the Android tests", emptyList()))
        until("reply") {
            val s = chat.state.value
            !s.isGenerating && s.messages.size >= 2 && s.messages.last().content.isNotEmpty()
        }
        val s = chat.state.value
        assertNotNull(s.chatId)
        assertTrue(s.messages.first().isUser)
        assertTrue(session.state.value.chats.any { it.id == s.chatId })
        // Opening it again shows the same messages from the PC.
        session.newChat()
        session.openChat(s.chatId!!)
        val reopened = session.chat.value
        until("reload") { !reopened.state.value.isLoading && reopened.state.value.messages.size == s.messages.size }
        session.delete(s.chatId!!)
        until("deleted") { session.state.value.chats.none { it.id == s.chatId } }
    }

    @Test
    fun projectsCanBeMadeAndFilled() = preview {
        paired()
        until("projects") { session.projects.state.value.listLoaded }
        val project = session.projects.create("Android test project", "made by tests")
        assertNotNull(project)
        session.projects.open(project.id)
        until("project") { session.projects.state.value.project?.id == project.id }
        val dir = kotlin.io.path.createTempDirectory("pick-").toFile()
        val file = java.io.File(dir, "notes.txt").apply { writeText("Oracle on Android.\n".repeat(50)) }
        session.projects.addFile(project.id, "notes.txt", file, file.length())
        until("upload") { session.projects.state.value.uploads.isEmpty() }
        until("file listed") { session.projects.state.value.project?.files?.any { it.name == "notes.txt" } == true }
        assertTrue(session.projects.setInstructions("Answer briefly."))
        assertEquals("Answer briefly.", session.projects.state.value.project?.instructions)
    }

    @Test
    fun voiceTypingWritesWhatWasSaid() = preview {
        paired()
        val dictation = Dictation(session, scope, LoudMicrophone())
        var error = ""
        dictation.start { error = it }
        assertEquals("", error)
        until("listening") { dictation.state.value.phase == DictationState.Phase.LISTENING }
        until("words") { dictation.state.value.spoken.isNotEmpty() }
        val text = dictation.finish()
        assertTrue(text.isNotEmpty(), "heard nothing")
        assertEquals(DictationState.Phase.IDLE, dictation.state.value.phase)
    }

    @Test
    fun oraclesVoiceIsAWavFile() = preview {
        paired()
        val data = session.api!!.bytes("POST", "/api/speech", body("text" to "Hello there."), "audio/wav")
        val pcm = Pcm.fromWav(data)
        assertTrue(pcm.durationMs > 50)
    }

    @Test
    fun signOutGoesBackToConnect() = preview {
        paired()
        session.signOut()
        assertEquals(Phase.CONNECT, session.phase.value)
        assertEquals(null, session.api)
    }
}

/** A microphone that "talks": loud audio, as the fake PC hears three words a second of it. */
class LoudMicrophone : Microphone {
    @Volatile private var running = false
    override suspend fun allowed() = true
    override fun start(onSamples: (ShortArray, Int) -> Unit) {
        running = true
        Thread {
            val buffer = ShortArray(1600) { (if (it % 2 == 0) 12000 else -12000).toShort() }
            while (running) {
                onSamples(buffer, buffer.size)
                Thread.sleep(100)
            }
        }.start()
    }
    override fun stop() { running = false }
}
