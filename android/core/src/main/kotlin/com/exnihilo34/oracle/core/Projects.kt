package com.exnihilo34.oracle.core

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.io.File
import java.util.Base64
import java.util.UUID

/** One file on its way to the PC. They go one after the other. */
data class Upload(
    val id: String = UUID.randomUUID().toString(),
    val projectId: String,
    val name: String,
    /** A copy of the chosen file in the app's cache (null when it couldn't be read). */
    val file: File?,
    val size: Long,
    val phase: Phase,
    val progress: Double = 0.0,
    val error: String = "",
    val tries: Int = 0,
    val holdUntil: Long = 0,
    val resent: Boolean = false,
) {
    enum class Phase { WAITING, UPLOADING, REFUSED, INTERRUPTED }

    val statusText: String
        get() = when (phase) {
            Phase.UPLOADING -> "Uploading… ${Math.round(progress.coerceIn(0.0, 1.0) * 100)} %"
            Phase.INTERRUPTED -> error.ifEmpty { ProjectText.INTERRUPTED }
            Phase.REFUSED -> error
            Phase.WAITING -> ProjectText.WAITING
        }
}

data class ProjectsState(
    val list: List<ProjectSummary> = emptyList(),
    val listLoaded: Boolean = false,
    val listError: String? = null,
    /** The PC answered the list with 404 or 501: it has no projects. */
    val unavailable: Boolean = false,
    val project: Project? = null,
    val openId: String? = null,
    val isLoading: Boolean = false,
    val loadError: String? = null,
    val isGone: Boolean = false,
    val uploads: List<Upload> = emptyList(),
)

/** Writes the JSON body of an upload ({"name": ..., "data": base64}) piece by piece. */
object UploadBody {
    const val CHUNK_BYTES = 3 * 256 * 1024

    fun write(name: String, source: File, destination: File, chunkBytes: Int = CHUNK_BYTES) {
        destination.outputStream().buffered().use { out ->
            out.write(("{\"name\":" + JsonPrimitive(name).toString() + ",\"data\":\"").toByteArray())
            val encoder = Base64.getEncoder()
            source.inputStream().use { input ->
                val buffer = ByteArray(maxOf(3, chunkBytes - chunkBytes % 3))
                var carry = ByteArray(0)
                while (true) {
                    val read = input.read(buffer)
                    if (read <= 0) break
                    val bytes = carry + buffer.copyOf(read)
                    val whole = bytes.size - bytes.size % 3
                    out.write(encoder.encode(bytes.copyOf(whole)))
                    carry = bytes.copyOfRange(whole, bytes.size)
                }
                if (carry.isNotEmpty()) out.write(encoder.encode(carry))
            }
            out.write("\"}".toByteArray())
        }
    }
}

/**
 * Projects on the phone (docs/API.md "Projects"): the list, the open project and the uploads.
 * A port of the iPhone app's ProjectsModel.
 */
class Projects(private val session: Session, private val scope: CoroutineScope) {
    private val _state = MutableStateFlow(ProjectsState())
    val state: StateFlow<ProjectsState> = _state

    private var pollJob: Job? = null
    private var uploadJob: Job? = null
    private var runningUpload: String? = null
    private val pendingDeletes = mutableMapOf<String, Set<String>>()
    private val deleteJobs = mutableMapOf<String, Job>()

    /** Where copies of chosen files and upload bodies go (the app sets its cache folder). */
    var cacheDir: File = File(System.getProperty("java.io.tmpdir"))

    fun reset() {
        pollJob?.cancel(); pollJob = null
        uploadJob?.cancel(); uploadJob = null
        runningUpload = null
        deleteJobs.values.forEach { it.cancel() }
        deleteJobs.clear()
        pendingDeletes.clear()
        _state.value.uploads.forEach(::removeCopy)
        _state.value = ProjectsState()
    }

    // ------------------------------------------------------------ The list

    suspend fun refreshList() {
        val api = session.api ?: return
        if (session.status?.has(Features.PROJECTS) != true) return
        try {
            val items = api.getList("/api/projects").mapNotNull { (it as? JsonObject)?.let(ProjectSummary::from) }
                .filter { it.id !in pendingDeletes }
            _state.update { it.copy(list = items, listLoaded = true, listError = null, unavailable = false) }
            val open = session.chat.value.state.value
            if (open.isEmpty && open.projectId.isNotEmpty() && items.none { it.id == open.projectId }) leaveGoneProject(open.projectId)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            val code = e.statusCode()
            if (code == 404 || code == 501) {
                _state.update { it.copy(unavailable = true, listLoaded = true) }
            } else {
                val message = session.report(e, toast = false)
                if (!_state.value.listLoaded) _state.update { it.copy(listError = message) }
            }
        }
    }

    suspend fun retryList() {
        _state.update { it.copy(listError = null) }
        refreshList()
    }

    /** All chats of a project from the chat list (ordinary chats, its own chat and threads). */
    fun chats(projectId: String): List<ChatSummary> = session.state.value.chats.filter { it.projectId == projectId }

    fun hidesChat(id: String): Boolean = pendingDeletes.values.any { id in it }

    /** A thread changed or a project chat reply started or ended. */
    fun threadsChanged() {
        scope.launch {
            session.refreshChats()
            if (_state.value.openId != null) load()
        }
    }

    suspend fun create(name: String, description: String = ""): Project? {
        val api = session.api ?: return null
        val clean = name.trim()
        if (clean.isEmpty()) return null
        return try {
            val created = Project.from(api.sendObject("POST", "/api/projects", body("name" to clean, "description" to description.trim())))
            session.platform.haptic("success")
            refreshList()
            created
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            session.report(e)
            null
        }
    }

    /** Changes a project (name, description, star, instructions). True when the PC kept it. */
    suspend fun patch(id: String, change: JsonObject): Boolean {
        val api = session.api ?: return false
        return try {
            val updated = Project.from(api.sendObject("PATCH", "/api/projects/$id", change))
            _state.update { s ->
                s.copy(
                    project = if (s.openId == id) updated else s.project,
                    list = s.list.map { if (it.id == id) it.copy(name = updated.name, description = updated.description, starred = updated.starred) else it },
                )
            }
            refreshList()
            true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (e.statusCode() == 404 && _state.value.openId == id) _state.update { it.copy(isGone = true) }
            session.report(e)
            false
        }
    }

    /** Deletes a project after the Undo time (10 s). [withChats]: its chats go too. */
    fun delete(summary: ProjectSummary, withChats: Boolean, onLeaveProject: () -> Unit = {}) {
        val id = summary.id
        if (id in pendingDeletes) return
        val chatIds = chats(id).map { it.id }.toSet()
        pendingDeletes[id] = if (withChats) chatIds else emptySet()
        val index = _state.value.list.indexOfFirst { it.id == id }
        _state.update { it.copy(list = it.list.filter { p -> p.id != id }) }
        if (_state.value.openId == id) onLeaveProject()
        val openChat = session.chat.value.state.value.chatId
        if (withChats && openChat != null && openChat in chatIds) session.newChat()
        leaveGoneProject(id)
        scope.launch { session.refreshChats() }
        deleteJobs[id] = scope.launch {
            delay(ProjectText.UNDO_MS)
            finishDelete(id, withChats)
        }
        session.toast(ProjectText.DELETED, actionLabel = "Undo", action = { undoDelete(summary, index) }, ms = ProjectText.UNDO_MS)
    }

    private fun undoDelete(summary: ProjectSummary, index: Int) {
        if (summary.id !in pendingDeletes) return
        deleteJobs.remove(summary.id)?.cancel()
        pendingDeletes.remove(summary.id)
        _state.update { s ->
            if (s.list.any { it.id == summary.id }) s
            else s.copy(list = s.list.toMutableList().apply { add(index.coerceIn(0, size), summary) })
        }
        scope.launch { session.refreshChats() }
    }

    /** Tells the PC. While Oracle controls the PC (423) it tries again every 5 s for 10 minutes. */
    private suspend fun finishDelete(id: String, withChats: Boolean) {
        val api = session.api ?: return
        var attempts = 0
        while (true) {
            try {
                api.call("DELETE", "/api/projects/$id?chats=${if (withChats) "delete" else "keep"}")
                break
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                val code = e.statusCode()
                if (code == 423 && attempts < 120) {
                    attempts += 1
                    delay(5000)
                    continue
                }
                if (code == 404) break
                pendingDeletes.remove(id)
                deleteJobs.remove(id)
                session.report(ApiError.Server(0, "The project couldn't be deleted. ${e.message ?: ""}".trim()))
                session.refreshChats()
                return
            }
        }
        pendingDeletes.remove(id)
        deleteJobs.remove(id)
        _state.value.uploads.filter { it.projectId == id }.forEach { cancelUpload(it.id) }
        session.refreshChats()
    }

    private fun leaveGoneProject(id: String) {
        val chat = session.chat.value
        val s = chat.state.value
        if (s.isEmpty && id.isNotEmpty() && s.projectId == id) chat.didMove("")
    }

    // ------------------------------------------------------------ The open project

    fun open(id: String) {
        if (_state.value.openId != id) _state.update { it.copy(project = null, isGone = false, loadError = null) }
        _state.update { it.copy(openId = id) }
        scope.launch { load() }
    }

    fun close(id: String) {
        if (_state.value.openId != id) return
        pollJob?.cancel(); pollJob = null
        _state.update { it.copy(openId = null) }
    }

    suspend fun load() {
        val id = _state.value.openId ?: return
        val api = session.api ?: return
        if (_state.value.project?.id != id) _state.update { it.copy(isLoading = true) }
        try {
            val fetched = Project.from(api.getObject("/api/projects/$id"))
            if (_state.value.openId != id) return
            _state.update { s ->
                s.copy(
                    project = fetched, isLoading = false, loadError = null, isGone = false,
                    list = s.list.map {
                        if (it.id == id) it.copy(name = fetched.name, description = fetched.description, starred = fetched.starred, files = fetched.files.size, chats = fetched.chats)
                        else it
                    },
                )
            }
            if (fetched.stillReading) poll(id)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (_state.value.openId != id) return
            if (e.statusCode() == 404) {
                _state.update { s -> s.copy(isLoading = false, isGone = true, list = s.list.filter { it.id != id }) }
                leaveGoneProject(id)
            } else {
                val message = session.report(e, toast = _state.value.project != null)
                _state.update { it.copy(isLoading = false, loadError = message) }
            }
        }
    }

    private fun poll(id: String) {
        if (pollJob != null) return
        pollJob = scope.launch {
            delay(1000)
            pollJob = null
            if (_state.value.openId == id) load()
        }
    }

    suspend fun setInstructions(text: String): Boolean {
        val id = _state.value.openId ?: return false
        return patch(id, body("instructions" to text))
    }

    suspend fun deleteFile(file: ProjectFile) {
        val id = _state.value.openId ?: return
        val api = session.api ?: return
        try {
            api.call("DELETE", "/api/projects/$id/files/${file.id}")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Throwable) {
            if (e.statusCode() != 404) {
                session.report(e)
                return
            }
        }
        _state.update { s ->
            val p = s.project
            if (p != null && p.id == id) s.copy(project = p.copy(files = p.files.filter { it.id != file.id })) else s
        }
        session.toast("File removed")
        load()
        refreshList()
    }

    /** One piece of a file's text (at most 20,000 characters from [offset]). */
    suspend fun text(projectId: String, fileId: String, offset: Int): FileTextPage {
        val api = session.api ?: throw ApiError.Unreachable
        return FileTextPage.from(api.getObject("/api/projects/$projectId/files/$fileId/text?offset=$offset&limit=20000"))
    }

    // ------------------------------------------------------------ Uploads

    fun uploads(projectId: String) = _state.value.uploads.filter { it.projectId == projectId }

    /**
     * Adds files the app copied into the cache. [copy] is null when the file couldn't be read;
     * [size] is the original size (-1 when unknown).
     */
    fun addFile(projectId: String, name: String, copy: File?, size: Long) {
        val clean = name.ifBlank { "file" }
        val upload = when {
            size == 0L -> Upload(projectId = projectId, name = clean, file = null, size = 0, phase = Upload.Phase.REFUSED, error = ProjectText.EMPTY_FILE)
            size > ProjectText.MAX_FILE_BYTES -> Upload(projectId = projectId, name = clean, file = null, size = size, phase = Upload.Phase.REFUSED, error = ProjectText.TOO_LARGE)
            copy == null -> Upload(projectId = projectId, name = clean, file = null, size = maxOf(0, size), phase = Upload.Phase.REFUSED, error = ProjectText.UNREADABLE)
            else -> Upload(projectId = projectId, name = clean, file = copy, size = maxOf(0, size, copy.length()), phase = Upload.Phase.WAITING)
        }
        if (upload.file == null) copy?.let { it.parentFile?.deleteRecursively() }
        _state.update { it.copy(uploads = it.uploads + upload) }
        pump()
    }

    fun cancelUpload(id: String) {
        val upload = _state.value.uploads.firstOrNull { it.id == id } ?: return
        _state.update { s -> s.copy(uploads = s.uploads.filter { it.id != id }) }
        removeCopy(upload)
        if (runningUpload == id) {
            uploadJob?.cancel(); uploadJob = null
            runningUpload = null
        }
        pump()
    }

    fun retryUpload(id: String) {
        val upload = _state.value.uploads.firstOrNull { it.id == id } ?: return
        if (upload.phase != Upload.Phase.INTERRUPTED) return
        change(id) { it.copy(phase = Upload.Phase.WAITING, progress = 0.0, error = "", tries = 0, resent = false) }
        pump()
    }

    private fun pump() {
        if (runningUpload != null) return
        val now = System.currentTimeMillis()
        val next = _state.value.uploads.firstOrNull { it.phase == Upload.Phase.WAITING && it.holdUntil <= now } ?: return
        runningUpload = next.id
        uploadJob = scope.launch {
            try {
                send(next.id)
            } finally {
                if (runningUpload == next.id) {
                    runningUpload = null
                    uploadJob = null
                }
            }
            pump()
        }
    }

    private fun change(id: String, f: (Upload) -> Upload) {
        _state.update { s -> s.copy(uploads = s.uploads.map { if (it.id == id) f(it) else it }) }
    }

    private suspend fun send(id: String) {
        val upload = _state.value.uploads.firstOrNull { it.id == id } ?: return
        val api = session.api ?: return
        val source = upload.file
        if (source == null) {
            change(id) { it.copy(phase = Upload.Phase.REFUSED, error = ProjectText.UNREADABLE) }
            return
        }
        change(id) { it.copy(phase = Upload.Phase.UPLOADING, progress = 0.0) }
        val bodyFile = File(cacheDir, "upload-${UUID.randomUUID()}.json")
        try {
            val written = withContext(Dispatchers.IO) {
                try {
                    UploadBody.write(upload.name, source, bodyFile)
                    true
                } catch (_: Throwable) {
                    false
                }
            }
            if (!written) {
                change(id) { it.copy(phase = Upload.Phase.REFUSED, error = ProjectText.UNREADABLE) }
                return
            }
            val file = ProjectFile.from(api.upload("/api/projects/${upload.projectId}/files", bodyFile) { fraction ->
                scope.launch { change(id) { it.copy(progress = fraction) } }
            })
            val done = _state.value.uploads.firstOrNull { it.id == id } ?: return
            _state.update { s -> s.copy(uploads = s.uploads.filter { it.id != id }) }
            removeCopy(done)
            if (file != null) {
                _state.update { s ->
                    val p = s.project
                    if (s.openId == upload.projectId && p != null && p.id == upload.projectId) {
                        s.copy(project = p.copy(files = listOf(file) + p.files.filter { it.id != file.id }))
                    } else s
                }
            }
            if (_state.value.openId == upload.projectId) load()
            refreshList()
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiError.Unauthorized) {
            change(id) { it.copy(phase = Upload.Phase.INTERRUPTED, error = "") }
            session.handleUnauthorized()
        } catch (e: ApiError.Server) {
            when {
                e.status == 409 && e.text == ProjectText.UPLOAD_BUSY -> {
                    val tries = upload.tries + 1
                    if (tries <= 30) {
                        change(id) { it.copy(tries = tries) }
                        sendAgainSoon(id)
                    } else {
                        change(id) { it.copy(phase = Upload.Phase.REFUSED, error = e.text) }
                    }
                }
                e.status == 408 -> change(id) { it.copy(phase = Upload.Phase.INTERRUPTED, error = "") }
                e.status == 423 -> change(id) { it.copy(phase = Upload.Phase.INTERRUPTED, error = e.text) }
                else -> {
                    change(id) { it.copy(phase = Upload.Phase.REFUSED, error = e.text.ifEmpty { ProjectText.REFUSED_FALLBACK }) }
                    if (e.status == 404) {
                        _state.value.uploads.filter { it.projectId == upload.projectId && it.phase == Upload.Phase.WAITING }.forEach { other ->
                            change(other.id) { it.copy(phase = Upload.Phase.REFUSED, error = ProjectText.GONE) }
                        }
                    }
                }
            }
        } catch (e: ApiError.Unreachable) {
            if (!upload.resent) {
                change(id) { it.copy(resent = true) }
                sendAgainSoon(id)
            } else {
                change(id) { it.copy(phase = Upload.Phase.INTERRUPTED, error = "") }
            }
        } catch (_: Throwable) {
            change(id) { it.copy(phase = Upload.Phase.INTERRUPTED, error = "") }
        } finally {
            bodyFile.delete()
        }
    }

    private fun sendAgainSoon(id: String) {
        change(id) { it.copy(phase = Upload.Phase.WAITING, progress = 0.0, holdUntil = System.currentTimeMillis() + 1500) }
        scope.launch {
            delay(1600)
            pump()
        }
    }

    private fun removeCopy(upload: Upload) {
        upload.file?.parentFile?.takeIf { it.name.startsWith("pick-") }?.deleteRecursively() ?: upload.file?.delete()
    }
}
