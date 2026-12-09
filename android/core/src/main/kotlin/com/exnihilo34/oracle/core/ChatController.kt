package com.exnihilo34.oracle.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.min
import kotlin.math.pow

/** How a turn started: the screen goes to it (here), only when at the end (elsewhere), or at once (opened). */
enum class TurnStart { HERE, ELSEWHERE, OPENED }

/** What the chat screen draws. Immutable: a new one is published after every change. */
data class ChatState(
    val viewId: Long = 0,
    val chatId: String? = null,
    val title: String = "",
    val starred: Boolean = false,
    /** The messages as they are on screen (a reply being written out shows the part shown so far). */
    val messages: List<ChatMessage> = emptyList(),
    val isLoading: Boolean = false,
    val loadError: String? = null,
    val isGenerating: Boolean = false,
    val isSending: Boolean = false,
    val projectId: String = "",
    val tools: ChatTools = ChatTools(),
    /** The chat's thinking level ("" = Auto). */
    val effort: String = "",
    /** The chat's council style ("" = Off). */
    val council: String = "",
    val queue: List<QueuedMessage> = emptyList(),
    val draftWeb: Boolean? = null,
    val kind: String = "",
    val threadState: String = "",
    val threadQuestion: String = "",
    val threadOptions: List<String> = emptyList(),
    val turnAnchor: String? = null,
    val turnCount: Int = 0,
    val turnStart: TurnStart = TurnStart.HERE,
    /** Gates of steps per message, for "answer follows steps". */
    val gates: Map<String, Map<String, StepGate>> = emptyMap(),
) {
    val isEmpty: Boolean get() = chatId == null && messages.isEmpty()
    val displayTitle: String get() = title.trim().ifEmpty { "New chat" }
    val lastAssistantId: String? get() = messages.lastOrNull()?.takeIf { !it.isUser }?.id

    /** Answer text has come after the last step on screen. */
    fun answerFollowsSteps(message: ChatMessage): Boolean {
        val last = message.steps.lastOrNull() ?: return message.content.isNotEmpty()
        val gate = gates[message.id]?.get(last.id) ?: return message.content.isNotEmpty()
        return message.content.length > gate.content
    }
}

/** Platform hooks: the clock, whether to write replies out letter by letter, haptics, accessibility. */
interface Platform {
    fun nowMs(): Double
    /** Not with reduce-motion, not while the app is in the background. */
    fun typesOut(): Boolean
    fun haptic(kind: String) {}
    fun announce(text: String) {}
    /** Writes an unexpected error to the device's log (Android: logcat, tag "Oracle"). */
    fun logError(e: Throwable) {}
}

/**
 * The chat on screen: its messages and the live reply stream (GET /api/chats/{id}/stream). A port of
 * the iPhone app's ChatController, with the same rules (turns, queue, typewriter, message actions).
 * Everything runs on [scope]'s dispatcher (the main thread on Android).
 */
class ChatController(
    private val session: Session,
    private val scope: CoroutineScope,
    chatId: String? = null,
    projectId: String = "",
) {
    private val viewId = nextViewId++
    private val _state = MutableStateFlow(ChatState(viewId = viewId, chatId = chatId, projectId = projectId, isLoading = chatId != null))
    val state: StateFlow<ChatState> = _state

    var chatId: String? = chatId
        private set
    private var title = ""
    private var starred = false
    private var messages: List<ChatMessage> = emptyList()
    private var isLoading = chatId != null
    private var loadError: String? = null
    private var isGenerating = false
    private var isSending = false
    var projectId = projectId
        private set
    private var tools = ChatTools()
    private var effort = ""
    private var council = ""
    private var queue: List<QueuedMessage> = emptyList()
    private var draftWeb: Boolean? = null
    private var kind = ""
    private var threadState = ""
    private var threadQuestion = ""
    private var threadOptions: List<String> = emptyList()
    private var turnAnchor: String? = null
    private var turnCount = 0
    private var turnStart = TurnStart.HERE

    /** Learns about every change to the last reply (a voice conversation says its sentences). */
    var onReply: ((ChatMessage, Boolean) -> Unit)? = null

    private var streamJob: Job? = null
    private var detached = false
    private var replyCount = 0
    private var reloadAfterSend = false
    private var fetching = 0
    private var loadWhenShown = false
    private var followNext = false
    private var turnOnLoad: TurnStart? = null
    private var showAtOnce = false
    private var streamedText = false
    private var announceWhenShown = false

    // Typewriter
    private var typedId: String? = null
    private var typedContent = ""
    private var typedReasoning = ""
    private var contentReveal = Reveal("", 0.0)
    private var reasoningReveal = Reveal("", 0.0)
    private var typingJob: Job? = null
    private var lastTick = 0.0
    private var stepGates: MutableMap<String, MutableMap<String, StepGate>> = mutableMapOf()
    private var saidSteps = mutableMapOf<String, String>()

    private val platform get() = session.platform

    // ------------------------------------------------------------ publishing

    private fun publish() {
        _state.value = ChatState(
            viewId = viewId, chatId = chatId, title = title, starred = starred, messages = visibleMessages(),
            isLoading = isLoading, loadError = loadError, isGenerating = isGenerating, isSending = isSending,
            projectId = projectId, tools = tools, effort = effort, council = council, queue = queue, draftWeb = draftWeb,
            kind = kind, threadState = threadState, threadQuestion = threadQuestion, threadOptions = threadOptions,
            turnAnchor = turnAnchor, turnCount = turnCount, turnStart = turnStart,
            gates = stepGates.mapValues { it.value.toMap() },
        )
    }

    private fun visibleMessages(): List<ChatMessage> {
        val id = typedId ?: return messages
        val index = messages.indexOfLast { it.id == id }
        if (index < 0) return messages
        val list = messages.toMutableList()
        var m = list[index].copy(content = typedContent, reasoning = typedReasoning, pending = true)
        val gates = stepGates[id]
        if (gates != null && m.steps.isNotEmpty()) {
            m = m.copy(steps = StepMerge.visibleSteps(m.steps, gates, typedContent.length, typedReasoning.length))
        }
        list[index] = m
        return list
    }

    // ------------------------------------------------------------ derived

    val isEmpty: Boolean get() = chatId == null && messages.isEmpty()

    /** While a reply is being written, a message can wait in the chat's queue (PCs with "queue"). */
    val canQueue: Boolean get() = isGenerating && chatId != null && session.has(Features.QUEUE)

    fun canSend(hasDraft: Boolean): Boolean {
        if (isSending) return false
        if (session.screenActive) return false
        if (isGenerating && !canQueue) return false
        return hasDraft
    }

    /** The chat's web switch (or, for a chat not made yet, what it will start with). */
    val webSwitch: Boolean
        get() {
            if (!session.has(Features.TOOLS)) return false
            if (chatId == null) return draftWeb ?: session.settings.value.webSearchDefault
            return tools.web
        }

    val webOn: Boolean get() = webSwitch && session.settings.value.webSearch != false

    private val effortField: String? get() = if (session.has(Features.EFFORT)) Effort.level(effort) else null

    /** The council style the button shows ("off" when the chat has none). */
    val councilStyle: String get() = Council.style(council)

    private val councilField: String? get() = if (session.councilShown) councilStyle else null

    // ------------------------------------------------------------ loading

    suspend fun load() {
        val id = chatId ?: return
        val api = session.api ?: return
        fetching++
        try {
            if (messages.isEmpty()) isLoading = true
            loadError = null
            publish()
            val before = replyCount
            val chat = try {
                Chat.from(api.getObject("/api/chats/$id"))
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                if (detached) return
                isLoading = false
                loadError = session.report(e, toast = messages.isNotEmpty())
                publish()
                return
            }
            if (detached || chatId != id) return
            isLoading = false
            if (isSending) {
                reloadAfterSend = true
                publish()
                return
            }
            if (replyCount != before) {
                fetching--
                try {
                    load()
                } finally {
                    fetching++
                }
                return
            }
            apply(chat)
            val inProgress = chat.generating || chat.messages.any { it.pending }
            if (inProgress) {
                startStream()
            } else {
                streamJob?.cancel()
                streamJob = null
                isGenerating = false
            }
            publish()
        } finally {
            fetching--
        }
    }

    private fun apply(chat: Chat) {
        showAll()
        val shown = messages.map { it.id }.toSet()
        val opening = messages.isEmpty()
        title = chat.title
        starred = chat.starred
        projectId = chat.projectId
        kind = chat.kind
        threadState = chat.threadState
        threadQuestion = chat.threadQuestion
        threadOptions = chat.threadOptions
        tools = chat.tools
        effort = chat.effort
        council = chat.council
        queue = chat.queue
        stepGates = mutableMapOf()
        messages = chat.messages.filter { it.role != "system" }
        isGenerating = chat.generating || messages.any { it.pending }
        val asked = turnOnLoad
        turnOnLoad = null
        val lastUser = messages.lastOrNull { it.isUser }
        if (isGenerating && lastUser != null && lastUser.id !in shown) {
            startTurn(lastUser.id, if (opening) TurnStart.OPENED else (asked ?: TurnStart.ELSEWHERE))
        } else if (turnAnchor != null && messages.none { it.id == turnAnchor }) {
            turnAnchor = null
        }
        onReplies()
    }

    private fun startTurn(messageId: String, start: TurnStart = TurnStart.HERE) {
        turnAnchor = messageId
        turnStart = start
        turnCount++
    }

    private fun renameAnchor(old: String, new: String) {
        if (turnAnchor == old) turnAnchor = new
    }

    /** Keeps the title, star and project in sync with the chat list. */
    fun syncSummary(list: List<ChatSummary>) {
        val id = chatId ?: return
        val summary = list.firstOrNull { it.id == id } ?: return
        var changed = false
        if (title != summary.title && summary.title.isNotEmpty()) { title = summary.title; changed = true }
        if (starred != summary.starred) { starred = summary.starred; changed = true }
        if (projectId != summary.projectId) { projectId = summary.projectId; changed = true }
        if (changed) publish()
        if (summary.generating && !isGenerating && !isSending && !isLoading && !loadPlanned) resume()
    }

    private val loadPlanned: Boolean get() = fetching > 0 || loadWhenShown

    fun screenRunEnded() {
        if (chatId == null || queue.isEmpty()) return
        scope.launch {
            delay(2000)
            if (queue.isNotEmpty() && !isGenerating && !isSending && !loadPlanned) resume()
        }
    }

    fun didMove(to: String) {
        projectId = to
        publish()
    }

    fun setTitle(value: String) { title = value; publish() }
    fun setStarred(value: Boolean) { starred = value; publish() }

    /** The app came back to the front, or the chat should be fetched again. */
    fun resume() {
        if (chatId == null || detached || isSending) return
        scope.launch { load() }
    }

    fun reloadIfIdle() {
        if (isGenerating || isLoading) return
        resume()
    }

    /** Stops listening (the reply keeps being written on the PC). */
    fun detach() {
        detached = true
        loadWhenShown = false
        followNext = false
        onReply = null
        showAll()
        streamJob?.cancel()
        streamJob = null
    }

    // ------------------------------------------------------------ sending

    /**
     * Sends the person's message (or queues it while a reply is written). Returns true when it
     * reached the PC; the composer gives the text back otherwise.
     */
    suspend fun send(text: String, images: List<String>): Boolean {
        val trimmed = text.trim()
        if (!canSend(trimmed.isNotEmpty() || images.isNotEmpty())) return false
        if (isGenerating) return queueMessage(trimmed, images)
        return deliver(trimmed, images, spoken = false)
    }

    /** Something said in a voice conversation. [onAssistant] learns the id of its reply. */
    suspend fun sendSpoken(text: String, onAssistant: (String) -> Unit): Boolean {
        if (isSending || session.screenActive) return false
        return deliver(text, emptyList(), spoken = true, onAssistant = onAssistant)
    }

    private suspend fun deliver(text: String, images: List<String>, spoken: Boolean, onAssistant: ((String) -> Unit)? = null): Boolean {
        val api = session.api ?: return false
        isSending = true
        platform.haptic("send")
        val local = ChatMessage.localUser(text, images).copy(spoken = spoken)
        messages = messages + local
        startTurn(local.id)
        publish()
        var createdHere = false
        try {
            if (chatId == null) {
                val request = body(
                    "title" to "", "systemPrompt" to "",
                    "projectId" to if (session.has(Features.PROJECTS) && projectId.isNotEmpty()) projectId else null,
                    // Always to a PC with tools: it applies its "on in new chats" setting only when `tools` is there.
                    "tools" to if (session.has(Features.TOOLS)) body("web" to draftWeb) else null,
                )
                val created = Chat.from(api.sendObject("POST", "/api/chats", request))
                chatId = created.id
                title = created.title
                projectId = created.projectId
                tools = created.tools
                if (council.isEmpty()) council = created.council
                createdHere = true
                session.didCreateChat(created)
            }
            val id = chatId ?: throw ApiError.InvalidResponse
            val response = SendResponse.from(
                api.sendObject(
                    "POST", "/api/chats/$id/send",
                    body(
                        "content" to text, "images" to images, "effort" to effortField,
                        "spoken" to if (spoken && session.has(Features.TALK)) true else null,
                        "council" to councilField,
                    ),
                ),
            )
            response.message?.let { saved ->
                messages = messages.map { if (it.id == local.id) saved else it }
                renameAnchor(local.id, saved.id)
            }
            if (response.assistantId.isNotEmpty() && messages.none { it.id == response.assistantId }) {
                messages = messages + ChatMessage.pendingAssistant(response.assistantId, session.currentModelName)
            }
            onAssistant?.invoke(response.assistantId)
            replyCount++
            isSending = false
            startStream()
            publish()
            scope.launch { session.refreshChats() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            messages = messages.filter { it.id != local.id }
            if (turnAnchor == local.id) turnAnchor = null
            if (createdHere) {
                chatId?.let { orphan ->
                    chatId = null
                    title = ""
                    session.discardChat(orphan)
                }
            }
            if (chatId == null && e is ApiError.Server && e.status == 404 && e.text == ProjectText.GONE) {
                projectId = ""
            } else if (chatId != null && e.statusCode() == 409) {
                reloadAfterSend = true
            }
            isSending = false
            publish()
            session.report(e)
            if (reloadAfterSend) {
                reloadAfterSend = false
                scope.launch { load() }
            }
            return false
        }
        if (reloadAfterSend) {
            reloadAfterSend = false
            scope.launch { load() }
        }
        return true
    }

    suspend fun stop() {
        val id = chatId ?: return
        val api = session.api ?: return
        showAtOnce = true
        showAll()
        publish()
        try {
            api.call("POST", "/api/chats/$id/stop")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            showAtOnce = false
            session.report(e)
        }
    }

    /**
     * Writes a reply again. [force] "web_search" makes its first step a web search; [level] is the
     * thinking level for it; [reply] an older reply (it and what came after it stay as a version).
     */
    suspend fun retry(force: String? = null, level: String? = null, reply: ChatMessage? = null) {
        val id = chatId ?: return
        val api = session.api ?: return
        if (isGenerating || isSending) return
        var at = messages.size
        while (at > 0 && !messages[at - 1].isUser) at--
        var messageId: String? = null
        if (reply != null) {
            val index = messages.indexOfFirst { it.id == reply.id }
            if (index in 0 until at) {
                at = index
                messageId = reply.id
            }
        }
        val request = body(
            "force" to if (force != null && session.has(Features.TOOLS)) force else null,
            "effort" to if (session.has(Features.EFFORT)) (level?.let { Effort.level(it) } ?: Effort.level(effort)) else null,
            "messageId" to messageId,
            "council" to if (session.councilShown && reply == null) councilStyle else null,
        )
        isSending = true
        publish()
        try {
            val response = api.sendObject("POST", "/api/chats/$id/regenerate", request)
            val assistantId = response.str("assistantId")
            if (session.has(Features.EFFORT) && level != null && Effort.isLevel(level)) effort = if (level == "auto") "" else level
            showAll()
            val cut = min(at, messages.size)
            val removed = messages.subList(cut, messages.size).toList()
            messages = messages.subList(0, cut).toList()
            if (assistantId.isNotEmpty()) {
                var placeholder = ChatMessage.pendingAssistant(assistantId, session.currentModelName)
                val first = removed.firstOrNull()
                if (first != null && removed.any { it.content.isNotEmpty() }) {
                    val count = min(10, maxOf(first.versionCount, 1) + 1)
                    placeholder = placeholder.copy(versionCount = count, version = count - 1)
                }
                messages = messages + placeholder
            }
            messages.lastOrNull { it.isUser }?.let { startTurn(it.id) }
            replyCount++
            platform.haptic("send")
            isSending = false
            startStream()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            session.report(e)
        } finally {
            isSending = false
            publish()
        }
    }

    suspend fun searchWeb() = retry(force = "web_search")

    // ------------------------------------------------------------ switches

    suspend fun setWeb(on: Boolean) {
        val id = chatId
        if (id == null) {
            draftWeb = on
            publish()
            return
        }
        val api = session.api ?: return
        val previous = tools
        tools = tools.copy(web = on)
        publish()
        try {
            val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("tools" to body("web" to on))))
            if (chatId == id) tools = updated.tools
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (chatId == id) tools = previous
            session.report(e)
        }
        publish()
    }

    suspend fun setEffort(level: String) {
        if (!Effort.isLevel(level)) return
        val stored = if (level == "auto") "" else level
        val id = chatId
        if (id == null) {
            effort = stored
            publish()
            return
        }
        val api = session.api ?: return
        val previous = effort
        effort = stored
        platform.haptic("selection")
        publish()
        try {
            val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("effort" to level)))
            if (chatId == id) effort = updated.effort
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (chatId == id) effort = previous
            session.report(e)
        }
        publish()
    }

    suspend fun setCouncil(style: String) {
        if (!Council.isStyle(style)) return
        val stored = if (style == "off") "" else style
        val id = chatId
        if (id == null) {
            council = stored.ifEmpty { "off" }
            publish()
            return
        }
        val api = session.api ?: return
        val previous = council
        council = stored
        platform.haptic("selection")
        publish()
        try {
            val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("council" to style)))
            if (chatId == id) council = updated.council
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (chatId == id) council = previous
            session.report(e)
        }
        publish()
    }

    /** A chat not made yet starts with the PC's councilDefault (until the person chooses). */
    fun applyCouncilDefault(style: String) {
        if (chatId == null && council.isEmpty()) {
            council = if (style == "off") "" else style
            publish()
        }
    }

    // ------------------------------------------------------------ the queue

    private suspend fun queueMessage(text: String, images: List<String>): Boolean {
        val id = chatId ?: return false
        val api = session.api ?: return false
        isSending = true
        platform.haptic("send")
        publish()
        try {
            val response = QueueResponse.from(
                api.sendObject("POST", "/api/chats/$id/queue", body("content" to text, "images" to images, "effort" to effortField, "council" to councilField)),
            )
            isSending = false
            queue = response.queue
            publish()
            if (response.sent != null) {
                replyCount++
                reloadAfterSend = false
                turnOnLoad = TurnStart.HERE
                load()
                return true
            }
            platform.announce(QueueText.QUEUED)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            isSending = false
            publish()
            session.report(e)
            return false
        }
        if (reloadAfterSend) {
            reloadAfterSend = false
            scope.launch { load() }
        }
        return true
    }

    suspend fun sendQueuedNow(item: QueuedMessage) {
        val id = chatId ?: return
        val api = session.api ?: return
        if (isGenerating) {
            showAtOnce = true
            showAll()
            publish()
        }
        try {
            api.send("POST", "/api/chats/$id/queue/${item.id}/send")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            showAtOnce = false
            session.report(e)
            if (e.statusCode() == 404) load()
            return
        }
        queue = queue.filter { it.id != item.id }
        replyCount++
        platform.haptic("send")
        turnOnLoad = TurnStart.HERE
        load()
    }

    suspend fun editQueued(item: QueuedMessage, content: String): Boolean {
        val id = chatId ?: return false
        val api = session.api ?: return false
        return try {
            queue = QueueResponse.from(api.sendObject("PATCH", "/api/chats/$id/queue/${item.id}", body("content" to content))).queue
            publish()
            true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            session.report(e)
            if (e.statusCode() == 404) {
                load(); true
            } else false
        }
    }

    suspend fun removeQueued(item: QueuedMessage) {
        val id = chatId ?: return
        val api = session.api ?: return
        try {
            queue = QueueResponse.from(api.sendObject("DELETE", "/api/chats/$id/queue/${item.id}")).queue
            publish()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            session.report(e)
        }
    }

    // ------------------------------------------------------------ message actions (2.2)

    fun actions(message: ChatMessage): MessageRules.Actions {
        val newest = message.id == _state.value.lastAssistantId
        if (!session.has(Features.MESSAGES)) {
            return MessageRules.Actions(
                copy = message.content.isNotEmpty() && (!message.isUser || MessageRules.ownMessage(message)),
                retry = !message.isUser && !message.pending && newest,
            )
        }
        return MessageRules.actions(message, chatId, kind, isGenerating || isSending, newest)
    }

    suspend fun edit(message: ChatMessage, newText: String): Boolean {
        val id = chatId ?: return false
        val api = session.api ?: return false
        if (isGenerating || isSending) return false
        val text = newText.trim()
        if (text.isEmpty() && message.images.isEmpty()) {
            session.toast(MessageRules.Words.EMPTY_EDIT, error = true)
            return false
        }
        val index = messages.indexOfFirst { it.id == message.id }
        if (index < 0) return true
        val before = messages
        val count = min(10, maxOf(message.versionCount, 1) + 1)
        val local = ChatMessage.localUser(text, message.images).copy(versionCount = count, version = count - 1)
        showAll()
        messages = messages.subList(0, index) + local + ChatMessage.pendingAssistant(ChatMessage.placeholderId(), session.currentModelName)
        startTurn(local.id)
        isSending = true
        isGenerating = true
        platform.haptic("send")
        publish()
        return try {
            val response = SendResponse.from(api.sendObject("POST", "/api/chats/$id/messages/${message.id}/edit", body("content" to text, "effort" to effortField)))
            response.message?.let { saved ->
                messages = messages.map { if (it.id == local.id) saved else it }
                renameAnchor(local.id, saved.id)
            }
            if (response.assistantId.isNotEmpty()) {
                val i = messages.indexOfLast { it.pending && !it.isUser }
                if (i >= 0) messages = messages.toMutableList().also { it[i] = it[i].copy(id = response.assistantId) }
            }
            replyCount++
            isSending = false
            startStream()
            publish()
            scope.launch { session.refreshChats() }
            true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            messages = before
            isSending = false
            isGenerating = false
            publish()
            session.report(e)
            if (e.statusCode() == 404 || e.statusCode() == 409) load()
            false
        }
    }

    suspend fun delete(message: ChatMessage) {
        val id = chatId ?: return
        val api = session.api ?: return
        if (isGenerating || isSending) return
        val before = messages
        messages = MessageRules.without(message, messages)
        publish()
        try {
            val chat = Chat.from(api.sendObject("DELETE", "/api/chats/$id/messages/${message.id}"))
            if (chatId == id) apply(chat)
            publish()
            session.toast(MessageRules.Words.DELETED)
            scope.launch { session.refreshChats() }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (chatId == id) messages = before
            publish()
            session.report(e)
            if (e.statusCode() == 404) load()
        }
    }

    suspend fun showVersion(message: ChatMessage, index: Int) {
        val id = chatId ?: return
        val api = session.api ?: return
        if (isGenerating || isSending) return
        val versions = MessageRules.versions(message) ?: return
        if (index !in 0 until versions.count || index == versions.index) return
        platform.haptic("selection")
        try {
            val chat = Chat.from(api.sendObject("POST", "/api/chats/$id/messages/${message.id}/version", body("version" to index)))
            if (chatId == id) {
                apply(chat)
                publish()
                platform.announce(MessageRules.Versions(versions.count, index).label)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            session.report(e)
            if (e.statusCode() == 404) load()
        }
    }

    suspend fun react(message: ChatMessage, value: String, reasons: List<String> = emptyList(), note: String = ""): Boolean {
        val id = chatId ?: return false
        val api = session.api ?: return false
        val b = MessageRules.reactionBody(value, reasons, note)
        val previous = messages.firstOrNull { it.id == message.id }?.reaction
        setReaction(message.id, b.value?.let { Reaction(it, b.reasons.orEmpty(), b.note.orEmpty()) })
        return try {
            val request = body("value" to (b.value ?: NULL), "reasons" to b.reasons, "note" to b.note)
            val answer = api.sendObject("PUT", "/api/chats/$id/messages/${message.id}/reaction", request)
            answer.objOrNull("message")?.let(ChatMessage::from)?.let { saved -> if (chatId == id) setReaction(message.id, saved.reaction) }
            true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (chatId == id) setReaction(message.id, previous)
            session.report(e)
            false
        }
    }

    private fun setReaction(id: String, reaction: Reaction?) {
        messages = messages.map { if (it.id == id) it.copy(reaction = reaction) else it }
        publish()
    }

    /** Answers a thread's question (2.1): a message in its chat. */
    suspend fun answerThread(answer: String): Boolean = deliver(answer.trim(), emptyList(), spoken = false)

    private fun onReplies() {
        val callback = onReply ?: return
        val last = messages.lastOrNull() ?: return
        if (last.isUser) return
        callback(last, !last.pending)
    }

    // ------------------------------------------------------------ streaming

    private fun startStream() {
        val id = chatId ?: return
        val api = session.api ?: return
        if (detached) return
        streamJob?.cancel()
        isGenerating = true
        streamedText = false
        showAtOnce = false
        val path = "/api/chats/$id/stream"
        streamJob = scope.launch {
            var attempt = 0
            while (isActive) {
                var finished = false
                try {
                    api.events(path).collect { payload ->
                        if (finished) return@collect
                        val o = J.obj(payload) ?: return@collect
                        val event = StreamEvent.from(o)
                        attempt = 0
                        if (handle(event)) {
                            finished = true
                            throw StreamDone
                        }
                    }
                } catch (_: StreamDoneException) {
                } catch (e: CancellationException) {
                    throw e
                } catch (_: ApiError.Unauthorized) {
                    session.handleUnauthorized()
                    return@launch
                } catch (e: ApiError.Server) {
                    if (e.status in 400..499) {
                        streamRejected(e)
                        return@launch
                    }
                } catch (_: Throwable) {
                    // Network trouble: reconnect below.
                }
                if (!isActive) return@launch
                if (finished) {
                    streamFinished()
                    return@launch
                }
                attempt++
                delay((min(8.0, 0.5 * 2.0.pow(min(attempt, 4))) * 1000).toLong())
            }
        }
    }

    private class StreamDoneException : RuntimeException() {
        override fun fillInStackTrace(): Throwable = this
    }

    private val StreamDone = StreamDoneException()

    /** Applies one stream event. Returns true when nothing more will come for this reply. */
    private fun handle(event: StreamEvent): Boolean {
        when (event.type) {
            "snapshot" -> {
                queue = event.queue
                val message = event.message ?: run { publish(); return false }
                showAll()
                stepGates.remove(message.id)
                placeFromNewConnection(message)
                isGenerating = message.pending
                publish()
                return !message.pending
            }
            "delta" -> {
                val index = streamingIndex(event.messageId)
                beginTyping(messages[index])
                var m = messages[index]
                if (event.content.isNotEmpty()) {
                    m = m.copy(content = m.content + event.content)
                    streamedText = true
                }
                if (event.reasoning.isNotEmpty()) m = m.copy(reasoning = m.reasoning + event.reasoning)
                messages = messages.toMutableList().also { it[index] = m }
                isGenerating = true
                if (event.content.isNotEmpty()) onReply?.invoke(m, false)
                if (typedId == null) publish()
                return false
            }
            "step" -> {
                val step = event.step ?: return false
                val index = streamingIndex(event.messageId)
                val m = messages[index]
                val gates = stepGates.getOrPut(m.id) { mutableMapOf() }
                if (step.id !in gates) gates[step.id] = StepGate(m.content.length, m.reasoning.length)
                messages = messages.toMutableList().also {
                    it[index] = m.copy(steps = StepMerge.merge(step, m.steps), sources = StepMerge.mergeSources(event.sources, m.sources), pending = true)
                }
                isGenerating = true
                announce(step, m.id)
                publish()
                return false
            }
            "council" -> {
                val record = event.council ?: return false
                val index = streamingIndex(event.messageId)
                messages = messages.toMutableList().also { it[index] = it[index].copy(council = record, pending = true) }
                isGenerating = true
                publish()
                return false
            }
            "councilText" -> {
                val index = messages.indexOfFirst { it.id == event.messageId }
                if (index < 0) return false
                val record = messages[index].council ?: return false
                val updated = Council.applyText(record, event.turnId, event.at, event.add) ?: return false
                messages = messages.toMutableList().also { it[index] = it[index].copy(council = updated) }
                publish()
                return false
            }
            "queue" -> {
                queue = event.queue
                publish()
                return false
            }
            "done" -> {
                queue = event.queue
                if (event.next != null) followNext = true
                val message = event.message
                if (message != null) {
                    settleTyping(message)
                    upsert(message)
                } else {
                    finishPending(event.messageId, "")
                }
                isGenerating = false
                onReplies()
                publish()
                return true
            }
            "error" -> {
                queue = event.queue
                val message = event.message
                if (message != null) {
                    settleTyping(message)
                    upsert(message)
                } else {
                    finishPending(event.messageId, event.error.ifEmpty { "Something went wrong while writing the reply." })
                }
                isGenerating = false
                onReplies()
                publish()
                return true
            }
            "idle" -> {
                queue = event.queue
                showAll()
                event.message?.takeIf { !it.isUser }?.let { placeFromNewConnection(it) }
                finishPending("", "")
                onReplies()
                publish()
                return true
            }
            else -> return false
        }
    }

    private fun streamFinished() {
        isGenerating = false
        streamJob = null
        showAtOnce = false
        if (typedId == null) announceFinishedReply() else announceWhenShown = true
        if (followNext) {
            followNext = false
            turnOnLoad = TurnStart.ELSEWHERE
            if (typedId == null) scope.launch { load() } else loadWhenShown = true
        }
        publish()
        scope.launch { session.refreshChats() }
    }

    private fun announce(step: ToolStep, messageId: String) {
        val words = StepMerge.announcement(step)
        val key = "${step.status}|$words"
        val slot = "$messageId/${step.id}"
        if (saidSteps[slot] == key) return
        saidSteps[slot] = key
        if (words.isNotEmpty()) platform.announce(words)
    }

    private fun streamRejected(e: ApiError) {
        val text = if (e.statusCode == 404) "This chat isn't on your PC anymore. It may have been deleted on another device." else e.message.orEmpty()
        finishPending("", text)
        streamJob = null
        publish()
    }

    private fun announceFinishedReply() {
        if (!streamedText) return
        val last = messages.lastOrNull() ?: return
        if (last.isUser) return
        streamedText = false
        platform.announce(
            when {
                last.wasStopped -> "Reply stopped"
                last.error.isNotEmpty() -> "The reply couldn't be finished"
                else -> "Reply finished"
            },
        )
    }

    // ------------------------------------------------------------ the typewriter

    private val typesOut: Boolean get() = !showAtOnce && platform.typesOut()

    private fun beginTyping(message: ChatMessage) {
        if (typedId == message.id) return
        showAll()
        if (!typesOut) return
        val now = platform.nowMs()
        contentReveal = Reveal(message.content, now)
        reasoningReveal = Reveal(message.reasoning, now)
        typedId = message.id
        typedContent = message.content
        typedReasoning = message.reasoning
        lastTick = now
        typingJob = scope.launch {
            while (isActive) {
                delay(16)
                if (!typeOn()) return@launch
            }
        }
    }

    private fun typeOn(): Boolean {
        val id = typedId
        val message = messages.lastOrNull { it.id == id }
        if (id == null || message == null) {
            showAll(); publish(); return false
        }
        val now = platform.nowMs()
        if (now - lastTick > Typewriter.STALL_MS || !typesOut) {
            showAll(); publish(); return false
        }
        lastTick = now
        val ended = !message.pending
        contentReveal.step(message.content, now, ended)
        reasoningReveal.step(message.reasoning, now, ended || message.content.isNotEmpty())
        if (ended && contentReveal.isComplete(message.content) && reasoningReveal.isComplete(message.reasoning)) {
            showAll(); publish(); return false
        }
        val content = contentReveal.visible(message.content)
        val reasoning = reasoningReveal.visible(message.reasoning)
        if (content.length != typedContent.length || reasoning.length != typedReasoning.length) {
            typedContent = content
            typedReasoning = reasoning
            publish()
        }
        return true
    }

    private fun showAll() {
        typingJob?.cancel()
        typingJob = null
        typedId = null
        if (announceWhenShown) {
            announceWhenShown = false
            announceFinishedReply()
        }
        if (loadWhenShown) {
            loadWhenShown = false
            scope.launch { load() }
        }
    }

    private fun settleTyping(final: ChatMessage) {
        val id = typedId ?: return
        val follows = final.id == id && !final.wasStopped && final.content.startsWith(typedContent) && final.reasoning.startsWith(typedReasoning)
        if (!follows) showAll()
    }

    private fun placeFromNewConnection(message: ChatMessage) {
        if (!StreamRules.missedReply(message, messages)) {
            upsert(message)
            return
        }
        messages = messages + message
        scope.launch { load() }
    }

    private fun upsert(message: ChatMessage) {
        val index = messages.indexOfFirst { it.id == message.id }
        messages = when {
            index >= 0 -> messages.toMutableList().also { it[index] = message }
            message.role == "assistant" && messages.any { it.pending && !it.isUser } -> {
                val i = messages.indexOfLast { it.pending && !it.isUser }
                messages.toMutableList().also { it[i] = message }
            }
            else -> messages + message
        }
    }

    private fun streamingIndex(id: String): Int {
        if (id.isNotEmpty()) {
            val i = messages.indexOfFirst { it.id == id }
            if (i >= 0) return i
        } else {
            val i = messages.indexOfLast { it.pending && !it.isUser }
            if (i >= 0) return i
        }
        messages = messages + ChatMessage.pendingAssistant(id.ifEmpty { ChatMessage.placeholderId() }, session.currentModelName)
        return messages.size - 1
    }

    private fun finishPending(id: String, error: String) {
        messages = messages.map { m ->
            if (m.pending && (id.isEmpty() || m.id == id)) m.copy(pending = false, error = if (error.isNotEmpty()) error else m.error) else m
        }
        isGenerating = false
    }

    companion object {
        private var nextViewId = 1L
    }
}

/** Pure rules of the reply stream. */
object StreamRules {
    /** A new connection's reply isn't on screen while another there still waits: the stream missed an end. */
    fun missedReply(message: ChatMessage, messages: List<ChatMessage>): Boolean {
        if (message.role != "assistant" || message.id.isEmpty() || messages.any { it.id == message.id }) return false
        return messages.any { it.pending && !it.isUser }
    }
}
