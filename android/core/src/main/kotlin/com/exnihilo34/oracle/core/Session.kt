package com.exnihilo34.oracle.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import java.util.Calendar
import kotlin.math.min
import kotlin.math.pow

/** Where the app keeps the pairing (the token is encrypted by the Android side). */
interface Store {
    var server: String
    var deviceName: String
    var userName: String
    var token: String?
}

/** An in-memory store (tests). */
class MemoryStore : Store {
    override var server = ""
    override var deviceName = ""
    override var userName = ""
    override var token: String? = null
}

enum class Phase { CONNECT, MAIN }
enum class Connection { CONNECTING, ONLINE, RECONNECTING }

/** One line on the server and model state (top bar, composer). */
data class StatusSummary(val text: String, val tone: Tone, val progress: Double? = null, val isQuiet: Boolean = false) {
    enum class Tone { READY, BUSY, PROBLEM, IDLE }
}

/** A group of chats in the drawer (Starred, Today, Yesterday, ...). */
data class ChatSection(val id: String, val title: String, val chats: List<ChatSummary>)

/** A short message at the bottom of the screen; one with an action (Undo) stays longer. */
data class Toast(val id: Long, val text: String, val error: Boolean = false, val actionLabel: String? = null, val action: (() -> Unit)? = null)

/** What the main screens draw from the session. */
data class SessionState(
    val status: OracleStatus? = null,
    val connection: Connection = Connection.CONNECTING,
    val chats: List<ChatSummary> = emptyList(),
    val chatsLoaded: Boolean = false,
    val chatsError: String? = null,
    val models: List<AIModel> = emptyList(),
    val modelsLoaded: Boolean = false,
    val modelsError: String? = null,
    val currentModelId: String = "",
) {
    /** The models as the lists show them: the current one takes its live state from the status. */
    val modelRows: List<AIModel>
        get() {
            val live = status?.model ?: return models
            if (live.id.isEmpty() || live.state.isEmpty()) return models
            return models.map { if (it.id == live.id) it.copy(state = live.state, progress = live.progress) else it }
        }
}

/**
 * App-wide state: the pairing, the status stream, chats and models. A port of the iPhone app's
 * AppModel. Everything runs on [scope]'s dispatcher (the main thread in the app).
 */
class Session(
    private val store: Store,
    val platform: Platform,
    private val scope: CoroutineScope,
    /** The name this phone gives itself when pairing, e.g. "Pixel 9". */
    private val phoneName: () -> String,
) {
    private val _phase = MutableStateFlow(Phase.CONNECT)
    val phase: StateFlow<Phase> = _phase

    private val _state = MutableStateFlow(SessionState())
    val state: StateFlow<SessionState> = _state

    private val _settings = MutableStateFlow(OracleSettings(userName = store.userName))
    val settings: StateFlow<OracleSettings> = _settings

    private val _toast = MutableStateFlow<Toast?>(null)
    val toast: StateFlow<Toast?> = _toast

    /** A message for the Connect screen, e.g. after the PC forgot this phone. */
    private val _connectNotice = MutableStateFlow<String?>(null)
    val connectNotice: StateFlow<String?> = _connectNotice

    var api: ApiClient? = null
        private set

    val serverAddress: String get() = store.server
    val deviceName: String get() = store.deviceName

    val projects = Projects(this, scope)

    private val _chat: MutableStateFlow<ChatController>
    /** The chat on screen (a new, empty chat until the first message is sent). */
    val chat: StateFlow<ChatController>

    private var started = false
    private var eventsJob: Job? = null
    private var pollJob: Job? = null
    private var toastJob: Job? = null
    private var toastSeq = 0L

    /** Called on every status (the app's updater and voice parts listen). */
    var onStatus: ((OracleStatus) -> Unit)? = null

    init {
        _chat = MutableStateFlow(ChatController(this, scope))
        chat = _chat
        val url = ServerAddress.normalize(store.server)
        val token = store.token
        if (url != null && !token.isNullOrEmpty()) {
            api = ApiClient(url, token)
            _phase.value = Phase.MAIN
        }
    }

    // ------------------------------------------------------------ Lifecycle

    /** Starts the status stream, chat list polling and the first loads. Safe to call repeatedly. */
    fun start() {
        if (_phase.value != Phase.MAIN || api == null || started) return
        started = true
        startEvents()
        startPolling()
        scope.launch { refreshChats() }
        scope.launch { loadModels() }
        scope.launch { loadSettings() }
    }

    /** The app came back to the foreground: streams may have been cut off. */
    fun becameActive() {
        if (_phase.value != Phase.MAIN || api == null) return
        if (!started) {
            start()
            return
        }
        startEvents()
        scope.launch { refreshChats() }
        chat.value.resume()
    }

    private fun startEvents() {
        eventsJob?.cancel()
        val api = api ?: return
        eventsJob = scope.launch {
            var attempt = 0
            while (isActive) {
                try {
                    api.events("/api/events").collect { payload ->
                        if (receiveStatus(payload)) attempt = 0
                    }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiError.Unauthorized) {
                    handleUnauthorized()
                    return@launch
                } catch (_: Throwable) {
                    // Network trouble: reconnect with backoff.
                }
                if (!isActive) return@launch
                if (_state.value.connection != Connection.RECONNECTING) _state.update { it.copy(connection = Connection.RECONNECTING) }
                attempt += 1
                val seconds = min(10.0, 0.5 * 2.0.pow(min(attempt, 5)))
                delay((seconds * 1000).toLong())
            }
        }
    }

    private fun startPolling() {
        pollJob?.cancel()
        pollJob = scope.launch {
            while (isActive) {
                delay(20_000)
                refreshChats()
            }
        }
    }

    /** Takes one status event. Returns false for a payload the app can't read. */
    fun receiveStatus(payload: String): Boolean {
        val decoded = try {
            OracleStatus.from(J.obj(payload) ?: return false)
        } catch (_: Throwable) {
            return false
        }
        val previous = _state.value.status
        _state.update { it.copy(status = decoded, connection = Connection.ONLINE, currentModelId = decoded.model.id) }
        if (decoded.has(Features.PROJECTS) && previous?.has(Features.PROJECTS) != true) {
            scope.launch { projects.refreshList() }
        }
        if (decoded.has(Features.TOOLS) && previous?.has(Features.TOOLS) != true) {
            scope.launch { loadSettings() }
        }
        if (Features.screenRunning(previous) && !Features.screenRunning(decoded)) {
            chat.value.screenRunEnded()
        }
        val modelChanged = previous?.model?.id != decoded.model.id || previous?.model?.state != decoded.model.state
        if (modelChanged && _state.value.modelsLoaded) scope.launch { loadModels() }
        if (previous != null && previous.threadsVersion != decoded.threadsVersion) {
            projects.threadsChanged()
        }
        onStatus?.invoke(decoded)
        return true
    }

    // ------------------------------------------------------------ Pairing and signing out

    suspend fun pair(address: String, code: String) {
        val url = ServerAddress.normalize(address) ?: throw ApiError.InvalidAddress
        val client = ApiClient(url, null)
        val name = phoneName().ifBlank { "Android phone" }
        val request = body("code" to ServerAddress.formatCode(code), "name" to name, "kind" to "app")
        val response = try {
            client.sendObject("POST", "/api/pair", request)
        } catch (e: ApiError.Unreachable) {
            // The first request on a new network can fail while Tailscale wakes up: once more.
            delay(1500)
            client.sendObject("POST", "/api/pair", request)
        }
        val token = response.str("token")
        if (token.isEmpty()) throw ApiError.InvalidResponse
        store.token = token
        store.server = url
        store.deviceName = response.objOrNull("device")?.str("name")?.ifEmpty { null } ?: name
        api = ApiClient(url, token)
        _connectNotice.value = null
        platform.haptic("success")
        _phase.value = Phase.MAIN
        start()
    }

    /** Signs out here and asks the PC to forget this phone. */
    suspend fun signOut() {
        var removedOnPc = true
        api?.let { client ->
            try {
                withTimeout(10_000) { client.call("POST", "/api/logout", body()) }
            } catch (_: ApiError.Unauthorized) {
                // The PC had already forgotten this phone.
            } catch (_: Throwable) {
                removedOnPc = false
            }
        }
        tearDown()
        store.token = null
        _connectNotice.value = if (removedOnPc) null else SIGNED_OUT_OFFLINE
        _phase.value = Phase.CONNECT
    }

    /** The PC no longer accepts our token: back to the Connect screen. */
    fun handleUnauthorized() {
        if (_phase.value != Phase.MAIN) return
        tearDown()
        store.token = null
        _connectNotice.value = ApiError.Unauthorized.message
        _phase.value = Phase.CONNECT
    }

    private fun tearDown() {
        eventsJob?.cancel(); eventsJob = null
        pollJob?.cancel(); pollJob = null
        chat.value.detach()
        api?.invalidate()
        api = null
        started = false
        _state.value = SessionState()
        projects.reset()
        _chat.value = ChatController(this, scope)
    }

    // ------------------------------------------------------------ Errors and toasts

    /** Shows a plain-English message for an error (or signs out on 401). Returns the message. */
    fun report(e: Throwable, toast: Boolean = true): String? {
        if (e is CancellationException) return null
        if (e is ApiError.Unauthorized) {
            handleUnauthorized()
            return null
        }
        if (e !is ApiError) platform.logError(e)
        val message = (e as? ApiError)?.message ?: "Something went wrong. Please try again."
        if (toast) toast(message, error = true)
        return message
    }

    fun toast(text: String, error: Boolean = false, actionLabel: String? = null, action: (() -> Unit)? = null, ms: Long = 4000) {
        val shown = Toast(++toastSeq, text, error, actionLabel, action)
        _toast.value = shown
        platform.announce(text)
        toastJob?.cancel()
        toastJob = scope.launch {
            delay(maxOf(1000, ms))
            if (_toast.value?.id == shown.id) _toast.value = null
        }
    }

    fun runToastAction() {
        val action = _toast.value?.action ?: return
        dismissToast()
        action()
    }

    fun dismissToast() {
        toastJob?.cancel()
        _toast.value = null
    }

    // ------------------------------------------------------------ Chats

    suspend fun refreshChats() {
        val api = api ?: return
        try {
            val list = api.getList("/api/chats").mapNotNull { (it as? kotlinx.serialization.json.JsonObject)?.let(ChatSummary::from) }
            _state.update { it.copy(chats = list.filter { c -> !projects.hidesChat(c.id) }, chatsLoaded = true, chatsError = null) }
            chat.value.syncSummary(list)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            val message = report(e, toast = false)
            if (!_state.value.chatsLoaded) _state.update { it.copy(chatsError = message) }
        }
        if (has(Features.PROJECTS)) projects.refreshList()
    }

    suspend fun retryChats() {
        _state.update { it.copy(chatsError = null) }
        refreshChats()
    }

    /** A new, empty chat; with a project id, one that will be made in that project. */
    fun newChat(projectId: String = "") {
        val current = chat.value
        if (current.state.value.isEmpty && current.state.value.projectId == projectId) return
        current.detach()
        _chat.value = ChatController(this, scope, projectId = projectId).also { it.applyCouncilDefault(_settings.value.councilDefault) }
    }

    fun openChat(id: String) {
        val current = chat.value
        if (current.state.value.chatId == id) {
            current.reloadIfIdle()
            return
        }
        current.detach()
        val controller = ChatController(this, scope, chatId = id)
        _state.value.chats.firstOrNull { it.id == id }?.let {
            controller.setTitle(it.title)
            controller.setStarred(it.starred)
        }
        _chat.value = controller
        scope.launch { controller.load() }
    }

    fun didCreateChat(created: Chat) {
        if (_state.value.chats.none { it.id == created.id }) {
            _state.update { it.copy(chats = listOf(ChatSummary.of(created)) + it.chats) }
        }
    }

    /** Removes a chat made for a first message that then couldn't be sent. */
    fun discardChat(id: String) {
        _state.update { it.copy(chats = it.chats.filter { c -> c.id != id }) }
        val api = api ?: return
        scope.launch {
            try {
                api.call("DELETE", "/api/chats/$id")
            } catch (_: Throwable) {
            }
            refreshChats()
        }
    }

    suspend fun setStarred(id: String, starred: Boolean) {
        val api = api ?: return
        try {
            val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("starred" to starred)))
            if (chat.value.state.value.chatId == id) chat.value.setStarred(updated.starred)
            platform.haptic("selection")
            refreshChats()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    fun rename(id: String, oldTitle: String, newTitle: String) {
        val title = newTitle.trim()
        val api = api ?: return
        if (title.isEmpty() || title == oldTitle) return
        scope.launch {
            try {
                val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("title" to title)))
                if (chat.value.state.value.chatId == id) chat.value.setTitle(updated.title)
                refreshChats()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                report(e)
            }
        }
    }

    fun delete(id: String) {
        val api = api ?: return
        scope.launch {
            try {
                api.call("DELETE", "/api/chats/$id")
                _state.update { it.copy(chats = it.chats.filter { c -> c.id != id }) }
                if (chat.value.state.value.chatId == id) {
                    chat.value.detach()
                    _chat.value = ChatController(this@Session, scope)
                }
                toast("Chat deleted")
                refreshChats()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                report(e)
            }
        }
    }

    /** Moves a chat into a project ("" takes it out of its project). */
    suspend fun moveChat(id: String, projectId: String) {
        val api = api ?: return
        try {
            val updated = Chat.from(api.sendObject("PATCH", "/api/chats/$id", body("projectId" to projectId)))
            if (chat.value.state.value.chatId == id) chat.value.didMove(updated.projectId)
            _state.update { s -> s.copy(chats = s.chats.map { if (it.id == id) it.copy(projectId = updated.projectId) else it }) }
            val name = projectName(updated.projectId)
            toast(if (name != null) "Moved to $name" else "Moved out of the project")
            refreshChats()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    fun projectName(id: String): String? {
        if (id.isEmpty() || !has(Features.PROJECTS)) return null
        return projects.state.value.list.firstOrNull { it.id == id }?.displayName
    }

    /** Stops the screen run on the PC (any paired device may; the phone can never start one). */
    suspend fun stopScreen() {
        val api = api ?: return
        try {
            api.call("POST", "/api/screen/stop")
            platform.haptic("selection")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    fun chatSections(query: String, nowMs: Long = System.currentTimeMillis()): List<ChatSection> =
        sections(_state.value.chats, query, nowMs)

    // ------------------------------------------------------------ Models

    suspend fun loadModels() {
        val api = api ?: return
        if (_state.value.models.isEmpty()) _state.update { it.copy(modelsError = null) }
        try {
            val response = api.getObject("/api/models")
            val models = response.list("models", objects(AIModel::from))
            _state.update { it.copy(models = models, currentModelId = response.str("current"), modelsLoaded = true, modelsError = null) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            val message = report(e, toast = false)
            _state.update { it.copy(modelsError = message) }
        }
    }

    suspend fun selectModel(model: AIModel) {
        val api = api ?: return
        if (model.id == _state.value.currentModelId && (model.state == "loaded" || model.state == "loading")) return
        try {
            api.call("POST", "/api/models/select", body("id" to model.id))
            _state.update { it.copy(currentModelId = model.id) }
            platform.haptic("selection")
            toast("Switching to ${model.displayName}")
            loadModels()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    /** The Context size row: change the current model's context size (it reloads). */
    suspend fun setContextSize(value: Int) {
        val api = api ?: return
        val model = status?.model ?: return
        if (model.id.isEmpty()) return
        try {
            val res = api.sendObject("POST", "/api/models/context", body("id" to model.id, "contextSize" to value))
            platform.haptic("selection")
            val loaded = model.state in setOf("loaded", "loading", "sleeping")
            toast(ContextSize.changed(value, model.contextMax, model.displayName, loaded, res.str("notice")))
            loadModels()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    suspend fun unloadModel() {
        val api = api ?: return
        try {
            api.call("POST", "/api/models/unload")
            toast("Model unloaded. Your PC's graphics memory is free.")
            loadModels()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    /** Reads the settings the app shows (it changes none). */
    suspend fun loadSettings() {
        val api = api ?: return
        try {
            val loaded = OracleSettings.from(api.getObject("/api/settings"))
            val clean = loaded.copy(userName = loaded.userName.trim())
            store.userName = clean.userName
            _settings.value = clean
            chat.value.applyCouncilDefault(clean.councilDefault)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Throwable) {
        }
    }

    // ------------------------------------------------------------ Oracle's voice

    suspend fun installSpeech() {
        val api = api ?: return
        try {
            api.call("POST", "/api/speech/install")
            toast(TalkRules.Words.readInstalling(0.0))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    suspend fun installTalk(parts: List<TalkRules.Part>) {
        val api = api ?: return
        try {
            for (part in parts) api.call("POST", if (part.what == "voice") "/api/voice/install" else "/api/speech/install")
            toast(TalkRules.Words.installing(0.0))
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            report(e)
        }
    }

    // ------------------------------------------------------------ Derived state

    val status: OracleStatus? get() = _state.value.status

    /** What this PC's Oracle can do. Projects also need the list to have answered. */
    fun has(feature: String): Boolean {
        val s = status ?: return false
        if (!s.has(feature)) return false
        if (feature == Features.PROJECTS && projects.state.value.unavailable) return false
        return true
    }

    /** The Council button shows: the PC has councils and its switch is on. */
    val councilShown: Boolean get() = has(Features.COUNCIL) && _settings.value.council

    val screenActive: Boolean get() = Features.screenRunning(status)

    val effortOffer: Effort.Offer get() = Effort.offer(status?.model?.thinking, status?.model?.effort)

    val currentModelName: String
        get() {
            val s = _state.value
            s.status?.model?.displayName?.takeIf { it.isNotEmpty() }?.let { return it }
            s.models.firstOrNull { it.id == s.currentModelId }?.let { return it.displayName }
            return s.currentModelId
        }

    val hasModel: Boolean get() = status?.let { it.model.id.isNotEmpty() || _state.value.currentModelId.isNotEmpty() } ?: true

    val displayName: String get() = store.userName.ifEmpty { store.deviceName.ifEmpty { "This phone" } }

    fun greeting(hour: Int = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)): String {
        val part = when (hour) {
            in 5..11 -> "Good morning"
            in 12..17 -> "Good afternoon"
            else -> "Good evening"
        }
        val name = _settings.value.userName.ifEmpty { store.userName }
        return if (name.isEmpty()) part else "$part, $name"
    }

    companion object {
        const val SIGNED_OUT_OFFLINE = "You're signed out on this phone, but your PC couldn't be reached, so it still lists this phone. To remove it, open Oracle on your PC → Settings → Connect iPhone."

        fun summary(state: SessionState): StatusSummary {
            if (state.connection == Connection.RECONNECTING) return StatusSummary("Reconnecting…", StatusSummary.Tone.BUSY, isQuiet = true)
            val status = state.status ?: return StatusSummary("Connecting…", StatusSummary.Tone.IDLE, isQuiet = true)
            if (status.serverState == "error") return StatusSummary("Oracle needs attention on your PC", StatusSummary.Tone.PROBLEM)
            if (status.firstRun || status.engine.state == "missing") return StatusSummary("Finish setup on your PC", StatusSummary.Tone.BUSY)
            val model = status.model
            val name = model.displayName
            if (name.isEmpty()) return StatusSummary("No model chosen", StatusSummary.Tone.IDLE, isQuiet = true)
            return when (model.state) {
                "loading" -> StatusSummary("Loading $name · ${Format.percent(model.progress)}", StatusSummary.Tone.BUSY, model.progress, isQuiet = true)
                "failed" -> StatusSummary("$name didn't load", StatusSummary.Tone.PROBLEM)
                "downloading" -> StatusSummary("Downloading $name", StatusSummary.Tone.BUSY)
                "unloaded", "sleeping" -> StatusSummary(name, StatusSummary.Tone.IDLE, isQuiet = true)
                else -> StatusSummary(name, StatusSummary.Tone.READY, isQuiet = true)
            }
        }

        /** The drawer's groups: Starred, then by day. Project chats and threads are listed on their project. */
        fun sections(chats: List<ChatSummary>, query: String, nowMs: Long): List<ChatSection> {
            val needle = query.trim()
            val own = chats.filter { it.isPlain }
            val filtered = if (needle.isEmpty()) own.filter { it.inSidebar } else own.filter {
                it.title.contains(needle, ignoreCase = true) || it.preview.contains(needle, ignoreCase = true)
            }
            val out = mutableListOf<ChatSection>()
            val starred = filtered.filter { it.starred }
            if (starred.isNotEmpty()) out += ChatSection("starred", "Starred", starred)
            val cal = Calendar.getInstance().apply {
                timeInMillis = nowMs
                set(Calendar.HOUR_OF_DAY, 0); set(Calendar.MINUTE, 0); set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
            }
            val today = cal.timeInMillis
            fun daysBack(n: Int) = (cal.clone() as Calendar).apply { add(Calendar.DAY_OF_YEAR, -n) }.timeInMillis
            val bounds = listOf(today, daysBack(1), daysBack(7), daysBack(30))
            val titles = listOf("Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older")
            val buckets = List(5) { mutableListOf<ChatSummary>() }
            for (c in filtered) {
                if (c.starred) continue
                val date = c.updatedAt ?: Long.MIN_VALUE
                val index = bounds.indexOfFirst { date >= it }.let { if (it < 0) 4 else it }
                buckets[index] += c
            }
            titles.forEachIndexed { i, t -> if (buckets[i].isNotEmpty()) out += ChatSection(t, t, buckets[i]) }
            return out
        }
    }
}
