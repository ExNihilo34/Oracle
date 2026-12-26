package com.exnihilo34.oracle.core

import kotlinx.serialization.json.JsonObject

// The JSON shapes of the PC's Oracle (docs/API.md, oracle/schema.py; camelCase keys), read as
// tolerantly as the iPhone app reads them: server strings stay strings, unknown values fall back,
// and a list element that can't be read is left out. A newer or older PC never crashes the app.

// ---------------------------------------------------------------- Status

data class CurrentModel(
    val id: String = "",
    val name: String = "",
    val state: String = "",
    val progress: Double = 0.0,
    val message: String = "",
    val vision: Boolean = false,
    /** Can use tools; null = not known yet (the PC decides when a message is sent). */
    val tools: Boolean? = null,
    val contextSize: Int? = null,
    /** The chosen context size: 0 Auto, -1 Max, else tokens (the Context size row). */
    val contextSetting: Int = 0,
    /** The most context the model takes; 0 = not known. */
    val contextMax: Int = 0,
    /** Can think before it answers; null = not known (every thinking level is offered). */
    val thinking: Boolean? = null,
    /** The thinking levels offered besides "auto"; null = not known (every level). */
    val effort: List<String>? = null,
) {
    val displayName: String get() = name.ifEmpty { id }

    companion object {
        fun from(o: JsonObject?) = if (o == null) CurrentModel() else CurrentModel(
            id = o.str("id"), name = o.str("name"), state = o.str("state"), progress = o.double("progress"),
            message = o.str("message"), vision = o.bool("vision"), tools = o.boolOrNull("tools"),
            contextSize = o.intOrNull("contextSize"), contextSetting = ContextSize.setting(o.intOrNull("contextSetting")),
            contextMax = o.int("contextMax"), thinking = o.boolOrNull("thinking"),
            effort = o.listOrNull("effort") { (it as? kotlinx.serialization.json.JsonPrimitive)?.takeIf { p -> p.isString }?.content },
        )
    }
}

data class DownloadStatus(val id: String, val name: String, val done: Long, val total: Long, val state: String, val error: String) {
    companion object {
        fun from(o: JsonObject) = DownloadStatus(o.str("id"), o.str("name"), o.long("done"), o.long("total"), o.str("state"), o.str("error"))
    }
}

data class EngineStatus(val state: String = "", val version: String = "", val message: String = "", val progress: Double = 0.0) {
    companion object {
        fun from(o: JsonObject?) = if (o == null) EngineStatus() else EngineStatus(o.str("state"), o.str("version"), o.str("message"), o.double("progress"))
    }
}

data class ScreenStatus(
    val enabled: Boolean = false,
    val active: Boolean = false,
    val chatId: String = "",
    val action: Int = 0,
    val maxActions: Int = 0,
    val state: String = "",
    val phase: String = "",
    val ask: String = "",
) {
    companion object {
        fun from(o: JsonObject) = ScreenStatus(
            o.bool("enabled"), o.bool("active"), o.str("chatId"), o.int("action"), o.int("maxActions"),
            o.str("state"), o.str("phase"), o.str("ask"),
        )
    }
}

/** Status.voice: what the microphone button can do on this PC (Oracle 2.2). */
data class VoiceStatus(
    val enabled: Boolean = true,
    /** "missing", "installing", "ready", "failed" or "unavailable". */
    val state: String = "",
    val message: String = "",
    val progress: Double = 0.0,
    val downloadMB: Int = 0,
    val model: String = "",
    val running: Boolean = false,
) {
    companion object {
        fun from(o: JsonObject) = VoiceStatus(
            o.bool("enabled", true), o.str("state"), o.str("message"), o.double("progress"),
            o.int("downloadMB"), o.str("model"), o.bool("running"),
        )
    }
}

/** Status.speech: Oracle's voice on this PC (Oracle 2.2). */
data class SpeechStatus(
    val enabled: Boolean = true,
    val state: String = "",
    val message: String = "",
    val progress: Double = 0.0,
    val downloadMB: Int = 0,
) {
    companion object {
        fun from(o: JsonObject) = SpeechStatus(o.bool("enabled", true), o.str("state"), o.str("message"), o.double("progress"), o.int("downloadMB"))
    }
}

/** Oracle's own updates on the PC (2.1.1). The phone only says what is coming. */
data class PcUpdateStatus(
    val state: String = "",
    val current: String = "",
    val latest: String = "",
    val progress: Double = 0.0,
    val mode: String = "",
    val canInstall: Boolean = false,
    val skipped: Boolean = false,
    val message: String = "",
) {
    /** One plain sentence for Settings, or "" when there is nothing to say. */
    val summary: String
        get() = when (state) {
            "downloading" -> "Downloading Oracle $latest on your PC…"
            "installing" -> "Installing Oracle $latest. Oracle restarts on your PC in a moment."
            "available", "ready" -> when {
                latest.isEmpty() -> ""
                mode == "auto" && canInstall && !skipped -> "Oracle $latest is out. Your PC installs it by itself when Oracle isn't busy."
                else -> "Oracle $latest is out. Install it on your PC: Settings → About."
            }
            else -> ""
        }

    companion object {
        fun from(o: JsonObject) = PcUpdateStatus(
            o.str("state"), o.str("current"), o.str("latest"), o.double("progress"), o.str("mode"),
            o.bool("canInstall"), o.bool("skipped"), o.str("message"),
        )
    }
}

data class OracleStatus(
    val appName: String = "Oracle",
    val appVersion: String = "",
    val engine: EngineStatus = EngineStatus(),
    val serverState: String = "",
    val serverMessage: String = "",
    val model: CurrentModel = CurrentModel(),
    val downloads: List<DownloadStatus> = emptyList(),
    val firstRun: Boolean = false,
    /** What this PC's Oracle can do. Empty on a 1.0.x PC. Never compare version numbers. */
    val features: List<String> = emptyList(),
    val screen: ScreenStatus? = null,
    val voice: VoiceStatus? = null,
    val speech: SpeechStatus? = null,
    val appUpdate: PcUpdateStatus? = null,
    /** Goes up whenever a thread changes or a reply starts or ends in a project chat (2.1). */
    val threadsVersion: Int = 0,
    /** One line about the PC's hardware (Settings). */
    val hardwareText: String = "",
) {
    fun has(feature: String) = features.contains(feature)

    companion object {
        fun from(o: JsonObject): OracleStatus {
            val app = o.objOrNull("app")
            val server = o.objOrNull("server")
            return OracleStatus(
                appName = app?.str("name", "Oracle") ?: "Oracle",
                appVersion = app?.str("version").orEmpty(),
                engine = EngineStatus.from(o.objOrNull("engine")),
                serverState = server?.str("state").orEmpty(),
                serverMessage = server?.str("message").orEmpty(),
                model = CurrentModel.from(o.objOrNull("model")),
                downloads = o.list("downloads", objects(DownloadStatus::from)),
                firstRun = o.bool("firstRun"),
                features = o.strings("features"),
                screen = o.objOrNull("screen")?.let(ScreenStatus::from),
                voice = o.objOrNull("voice")?.let(VoiceStatus::from),
                speech = o.objOrNull("speech")?.let(SpeechStatus::from),
                appUpdate = o.objOrNull("appUpdate")?.let(PcUpdateStatus::from),
                threadsVersion = o.objOrNull("threads")?.int("version") ?: 0,
                hardwareText = o.objOrNull("hardware")?.str("text").orEmpty(),
            )
        }
    }
}

object Features {
    const val TOOLS = "tools"
    const val PROJECTS = "projects"
    const val SCREEN = "screen"
    const val EFFORT = "effort"
    const val QUEUE = "queue"
    const val VOICE = "voice"
    const val TALK = "talk"
    const val MESSAGES = "messages"
    const val THREADS = "threads"
    const val ARTIFACTS = "artifacts"
    const val COUNCIL = "council"
    const val CONTEXT = "context"

    /** Oracle is controlling the PC right now (only on a PC that lists "screen"). */
    fun screenRunning(status: OracleStatus?): Boolean = status != null && status.has(SCREEN) && status.screen?.active == true
}

// ---------------------------------------------------------------- Models

data class AIModel(
    val id: String,
    val name: String = "",
    val quant: String = "",
    val params: String = "",
    val sizeBytes: Long = 0,
    val vision: Boolean = false,
    val state: String = "",
    val progress: Double = 0.0,
    val current: Boolean = false,
    val fit: String = "",
    val fitText: String = "",
    val usable: Boolean = true,
    val problem: String = "",
    val tools: Boolean? = null,
    val thinking: Boolean? = null,
) {
    val displayName: String get() = name.ifEmpty { id }

    companion object {
        fun from(o: JsonObject) = AIModel(
            id = o.str("id"), name = o.str("name"), quant = o.str("quant"), params = o.str("params"),
            sizeBytes = o.long("sizeBytes"), vision = o.bool("vision"), state = o.str("state"),
            progress = o.double("progress"), current = o.bool("current"), fit = o.str("fit"),
            fitText = o.str("fitText"), usable = o.bool("usable", true), problem = o.str("problem"),
            tools = o.boolOrNull("tools"), thinking = o.boolOrNull("thinking"),
        )
    }
}

// ---------------------------------------------------------------- Steps and sources

/** One use of a tool in a reply. A step without an id can't be merged or shown: it is left out. */
data class ToolStep(
    val id: String,
    val kind: String = "",
    val tool: String = "",
    val status: String = "done",
    val title: String = "",
    val detail: String = "",
    val result: String = "",
    val error: String = "",
    val ms: Int? = null,
    /** The length of the reply's thinking when the step began (its place in the work row). */
    val at: Int? = null,
    val ask: String = "",
    val acted: Boolean = false,
    /** Council steps (2.3): the turn's kind ("draft", "vote", "tally", "summary", "route"). */
    val stage: String = "",
    /** Council steps: the seat (0 = the chair). */
    val seat: Int? = null,
) {
    val shownStatus: String get() = if (status in STATUSES) status else "done"
    val isActive: Boolean get() = status == "running" || status == "waiting"
    val failed: Boolean get() = status == "error" || status == "refused"

    companion object {
        val STATUSES = setOf("running", "waiting", "done", "error", "refused", "stopped")

        fun from(o: JsonObject): ToolStep? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return ToolStep(
                id = id, kind = o.str("kind"), tool = o.str("tool"), status = o.str("status"),
                title = o.str("title"), detail = o.str("detail"), result = o.str("result"),
                error = o.str("error"), ms = o.intOrNull("ms"), at = o.intOrNull("at"), ask = o.str("ask"),
                acted = o.bool("acted"), stage = o.str("stage"), seat = o.intOrNull("seat"),
            )
        }
    }
}

/** Something a reply could cite. Only web and file sources numbered from 1 are kept. */
data class Source(
    val n: Int,
    val kind: String = "web",
    val title: String = "",
    val url: String = "",
    val site: String = "",
    val read: Boolean = false,
    val cited: Boolean = false,
    val fileId: String = "",
    /** "page 3", "sheet Costs" (the JSON key is `where`). */
    val place: String = "",
    val quote: String = "",
) {
    companion object {
        fun from(o: JsonObject): Source? {
            val n = o.intOrNull("n") ?: return null
            if (n < 1) return null
            val kind = o.str("kind")
            if (kind != "web" && kind != "file") return null
            return Source(
                n, kind, o.str("title"), o.str("url"), o.str("site"), o.bool("read"), o.bool("cited"),
                o.str("fileId"), o.str("where"), o.str("quote"),
            )
        }
    }
}

// ---------------------------------------------------------------- Chats

data class MessageStats(
    val promptTokens: Int? = null,
    val completionTokens: Int? = null,
    val tokensPerSecond: Double? = null,
    val durationMs: Int? = null,
    val thinkingMs: Int? = null,
    val steps: Int? = null,
) {
    companion object {
        fun from(o: JsonObject) = MessageStats(
            o.intOrNull("promptTokens"), o.intOrNull("completionTokens"), o.doubleOrNull("tokensPerSecond"),
            o.intOrNull("durationMs"), o.intOrNull("thinkingMs"), o.intOrNull("steps"),
        )
    }
}

/** A thumbs up or down on a reply (2.2). */
data class Reaction(val value: String = "", val reasons: List<String> = emptyList(), val note: String = "") {
    companion object {
        fun from(o: JsonObject) = Reaction(o.str("value"), o.strings("reasons"), o.str("note"))
    }
}

/** An artifact a reply made (2.1): shown as its code block, noted with its title. */
data class ArtifactRef(val id: String, val version: Int, val title: String, val kind: String) {
    companion object {
        fun from(o: JsonObject): ArtifactRef? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return ArtifactRef(id, o.int("version", 1), o.str("title"), o.str("kind"))
        }
    }
}

data class ChatMessage(
    val id: String,
    val role: String = "assistant",
    val content: String = "",
    val images: List<String> = emptyList(),
    val reasoning: String = "",
    val modelId: String = "",
    val modelName: String = "",
    val createdAt: Long? = null,
    val stats: MessageStats? = null,
    val pending: Boolean = false,
    val error: String = "",
    /** Cut off because the model's context filled up while it was written. */
    val truncated: Boolean = false,
    val steps: List<ToolStep> = emptyList(),
    val sources: List<Source> = emptyList(),
    val notices: List<String> = emptyList(),
    val stepsSummary: String = "",
    val effort: String = "",
    val retryEffort: String = "",
    /** "" / "pc" / a device id for the person; "oracle:task", "oracle:go-on", ... for Oracle's own. */
    val via: String = "",
    val versionCount: Int = 0,
    val version: Int = 0,
    val reaction: Reaction? = null,
    val spoken: Boolean = false,
    val council: CouncilRecord? = null,
    val artifacts: List<ArtifactRef> = emptyList(),
) {
    val isUser: Boolean get() = role == "user"

    /** A message Oracle sent itself in a project chat or a thread. */
    val isFromOracle: Boolean get() = isUser && via.startsWith("oracle")

    val oracleLabel: String
        get() = when (via) {
            "oracle:task" -> "Task"
            "oracle:report" -> "Report from a thread"
            "oracle:go-on" -> "Oracle asked it to go on"
            else -> "Note from Oracle"
        }

    /** The quiet "stopped by you" state. */
    val wasStopped: Boolean get() = error.trim().lowercase() == "stopped"

    companion object {
        private var localCounter = 0L

        fun from(o: JsonObject): ChatMessage {
            val count = maxOf(0, o.int("versionCount"))
            return ChatMessage(
                id = o.str("id"), role = o.str("role", "assistant"), content = o.str("content"),
                images = o.strings("images"), reasoning = o.str("reasoning"), modelId = o.str("modelId"),
                modelName = o.str("modelName"), createdAt = o.date("createdAt"),
                stats = o.objOrNull("stats")?.let(MessageStats::from), pending = o.bool("pending"),
                error = o.str("error"), truncated = o.bool("truncated"),
                steps = o.list("steps", objects(ToolStep::from)),
                sources = o.list("sources", objects(Source::from)),
                notices = o.strings("notices").filter { it.isNotBlank() }.take(5),
                stepsSummary = o.str("stepsSummary"), effort = o.str("effort"), retryEffort = o.str("retryEffort"),
                via = o.str("via"), versionCount = count, version = maxOf(0, o.int("version", count - 1)),
                reaction = o.objOrNull("reaction")?.let(Reaction::from), spoken = o.bool("spoken"),
                council = o.objOrNull("council")?.let(CouncilRecord::from),
                artifacts = o.list("artifacts", objects(ArtifactRef::from)),
            )
        }

        fun localUser(text: String, images: List<String>, now: Long = System.currentTimeMillis()) = ChatMessage(
            id = "local-" + (++localCounter) + "-" + now, role = "user", content = text, images = images, createdAt = now,
        )

        fun pendingAssistant(id: String, modelName: String) = ChatMessage(
            id = id, role = "assistant", modelName = modelName, pending = true, createdAt = System.currentTimeMillis(),
        )

        fun placeholderId(): String = "pending-" + (++localCounter) + "-" + System.nanoTime()
    }
}

/** The web switch of a chat (Chat.tools; absent = web search off). */
data class ChatTools(val web: Boolean = false, val webBy: String = "") {
    companion object {
        fun from(o: JsonObject?) = if (o == null) ChatTools() else ChatTools(o.bool("web"), o.str("webBy"))
    }
}

/** A message typed while a reply was being written, waiting on the PC. */
data class QueuedMessage(
    val id: String,
    val content: String = "",
    val images: List<String> = emptyList(),
    val via: String = "",
    val effort: String = "",
    val council: String = "",
) {
    companion object {
        fun from(o: JsonObject): QueuedMessage? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return QueuedMessage(id, o.str("content"), o.strings("images"), o.str("via"), o.str("effort"), o.str("council"))
        }
    }
}

data class NextReply(val messageId: String, val assistantId: String)

data class Chat(
    val id: String,
    val title: String = "",
    val systemPrompt: String = "",
    val createdAt: Long? = null,
    val updatedAt: Long? = null,
    val messages: List<ChatMessage> = emptyList(),
    val generating: Boolean = false,
    val starred: Boolean = false,
    val projectId: String = "",
    val tools: ChatTools = ChatTools(),
    val effort: String = "",
    val council: String = "",
    val queue: List<QueuedMessage> = emptyList(),
    /** "" for an ordinary chat; "project-chat" or "thread" for a project's own chats (2.1). */
    val kind: String = "",
    val threadState: String = "",
    val threadQuestion: String = "",
    val threadOptions: List<String> = emptyList(),
) {
    companion object {
        fun from(o: JsonObject): Chat {
            val thread = o.objOrNull("thread")
            return Chat(
                id = o.str("id"), title = o.str("title"), systemPrompt = o.str("systemPrompt"),
                createdAt = o.date("createdAt"), updatedAt = o.date("updatedAt"),
                messages = o.list("messages", objects(ChatMessage::from)), generating = o.bool("generating"),
                starred = o.bool("starred"), projectId = o.str("projectId"), tools = ChatTools.from(o.objOrNull("tools")),
                effort = o.str("effort"), council = o.str("council"), queue = o.list("queue", objects(QueuedMessage::from)),
                kind = o.str("kind"), threadState = thread?.str("state").orEmpty(),
                threadQuestion = thread?.str("question").orEmpty(), threadOptions = thread?.strings("options").orEmpty(),
            )
        }
    }
}

data class ChatSummary(
    val id: String,
    val title: String = "",
    val updatedAt: Long? = null,
    val preview: String = "",
    val generating: Boolean = false,
    val messages: Int = 0,
    val starred: Boolean = false,
    val projectId: String = "",
    val kind: String = "",
    val threadState: String = "",
) {
    /** An ordinary chat of the person (not a project's own chat or a thread). */
    val isPlain: Boolean get() = kind.isEmpty()
    /** In the sidebar while nothing is searched: a project's chats stay on its page, except a starred one. */
    val inSidebar: Boolean get() = isPlain && (projectId.isEmpty() || starred)
    val displayTitle: String get() = title.trim().ifEmpty { "New chat" }

    companion object {
        fun from(o: JsonObject): ChatSummary? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return ChatSummary(
                id, o.str("title"), o.date("updatedAt"), o.str("preview"), o.bool("generating"), o.int("messages"),
                o.bool("starred"), o.str("projectId"), o.str("kind"), o.objOrNull("thread")?.str("state").orEmpty(),
            )
        }

        fun of(chat: Chat) = ChatSummary(
            chat.id, chat.title, chat.updatedAt ?: System.currentTimeMillis(), "", chat.generating, chat.messages.size,
            chat.starred, chat.projectId, chat.kind, chat.threadState,
        )
    }
}

object ThreadText {
    fun label(state: String) = when (state) {
        "queued" -> "Waiting its turn"
        "working" -> "Working"
        "waiting" -> "Needs your answer"
        "review" -> "Ready to look at"
        "done" -> "Done"
        "failed" -> "Failed"
        "stopped" -> "Stopped"
        else -> ""
    }
}

/** One event of GET /api/chats/{id}/stream. */
data class StreamEvent(
    val type: String,
    val messageId: String = "",
    val content: String = "",
    val reasoning: String = "",
    val message: ChatMessage? = null,
    val error: String = "",
    val step: ToolStep? = null,
    val sources: List<Source> = emptyList(),
    val queue: List<QueuedMessage> = emptyList(),
    val next: NextReply? = null,
    /** "council": the whole record of the reply's council (2.3). */
    val council: CouncilRecord? = null,
    /** "councilText": a seat's text grows. */
    val turnId: String = "",
    val at: Int = -1,
    val add: String = "",
) {
    companion object {
        fun from(o: JsonObject): StreamEvent {
            val next = o.objOrNull("next")
            return StreamEvent(
                type = o.str("type"), messageId = o.str("messageId"), content = o.str("content"),
                reasoning = o.str("reasoning"), message = o.objOrNull("message")?.let(ChatMessage::from),
                error = o.str("error"), step = o.objOrNull("step")?.let(ToolStep::from),
                sources = o.list("sources", objects(Source::from)), queue = o.list("queue", objects(QueuedMessage::from)),
                next = next?.let { NextReply(it.str("messageId"), it.str("assistantId")) },
                council = o.objOrNull("council")?.let(CouncilRecord::from),
                turnId = o.str("turnId"), at = o.int("at", -1), add = o.str("add"),
            )
        }
    }
}

// ---------------------------------------------------------------- Devices, settings

data class PairedDevice(val id: String, val name: String, val kind: String) {
    companion object {
        fun from(o: JsonObject) = PairedDevice(o.str("id"), o.str("name"), o.str("kind"))
    }
}

data class SendResponse(val message: ChatMessage?, val assistantId: String) {
    companion object {
        fun from(o: JsonObject) = SendResponse(o.objOrNull("message")?.let(ChatMessage::from), o.str("assistantId"))
    }
}

data class QueueResponse(val queue: List<QueuedMessage>, val sent: SendResponse?) {
    companion object {
        fun from(o: JsonObject) = QueueResponse(o.list("queue", objects(QueuedMessage::from)), o.objOrNull("sent")?.let(SendResponse::from))
    }
}

/** The settings the phone reads (it changes none of the PC-only ones). */
data class OracleSettings(
    val userName: String = "",
    val webSearch: Boolean? = null,
    val webSearchDefault: Boolean = false,
    val talkMode: String = "hands-free",
    val talkInterrupt: Boolean = true,
    /** The Council button (2.3). */
    val council: Boolean = true,
    val councilDefault: String = "off",
    val councilLineups: Map<String, List<CouncilLineupSeat>> = emptyMap(),
) {
    companion object {
        fun from(o: JsonObject): OracleSettings {
            val lineups = mutableMapOf<String, List<CouncilLineupSeat>>()
            o.objOrNull("councilLineups")?.forEach { (style, value) ->
                if (style in Council.storedStyles) {
                    (value as? JsonObject)?.let { lineup -> lineups[style] = lineup.list("seats", objects(CouncilLineupSeat::from)) }
                }
            }
            return OracleSettings(
                userName = o.str("userName"), webSearch = o.boolOrNull("webSearch"),
                webSearchDefault = o.bool("webSearchDefault"),
                talkMode = if (o.str("talkMode") == "push") "push" else "hands-free",
                talkInterrupt = o.bool("talkInterrupt", true), council = o.bool("council", true),
                councilDefault = Council.style(o.str("councilDefault")), councilLineups = lineups,
            )
        }
    }
}

// ---------------------------------------------------------------- Projects

data class ProjectSummary(
    val id: String,
    val name: String = "",
    val description: String = "",
    val starred: Boolean = false,
    val updatedAt: Long? = null,
    val files: Int = 0,
    val chats: Int = 0,
    val threads: Int = 0,
    val review: Int = 0,
) {
    val displayName: String get() = ProjectText.name(name)

    companion object {
        fun from(o: JsonObject): ProjectSummary? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return ProjectSummary(
                id, o.str("name"), o.str("description"), o.bool("starred"), o.date("updatedAt"),
                o.int("files"), o.int("chats"), o.int("threads"), o.int("review"),
            )
        }
    }
}

data class ProjectFile(
    val id: String,
    val name: String = "",
    val kind: String = "",
    val sizeBytes: Long = 0,
    val addedAt: Long? = null,
    val status: String = "",
    val note: String = "",
    val textChars: Int = 0,
    val pages: Int = 0,
) {
    val displayName: String get() = name.trim().ifEmpty { "File" }

    companion object {
        fun from(o: JsonObject): ProjectFile? {
            val id = o.str("id")
            if (id.isEmpty()) return null
            return ProjectFile(
                id, o.str("name"), o.str("kind"), o.long("sizeBytes"), o.date("addedAt"), o.str("status"),
                o.str("note"), o.int("textChars"), o.int("pages"),
            )
        }
    }
}

data class Knowledge(
    val mode: String = "",
    val tokens: Int = 0,
    val budget: Int = 0,
    val contextSize: Int = 0,
    val modelName: String = "",
    val canSearch: Boolean = false,
) {
    companion object {
        fun from(o: JsonObject) = Knowledge(o.str("mode"), o.int("tokens"), o.int("budget"), o.int("contextSize"), o.str("modelName"), o.bool("canSearch"))
    }
}

data class Project(
    val id: String,
    val name: String = "",
    val description: String = "",
    val starred: Boolean = false,
    val updatedAt: Long? = null,
    val chats: Int = 0,
    val instructions: String = "",
    val files: List<ProjectFile> = emptyList(),
    val knowledge: Knowledge? = null,
    /** The project's own chat ("" until it was opened; 2.1). */
    val chatId: String = "",
    /** The project's threads, with their state. */
    val threads: List<ChatSummary> = emptyList(),
) {
    val displayName: String get() = ProjectText.name(name)
    val stillReading: Boolean get() = files.any { it.status == "processing" }

    companion object {
        fun from(o: JsonObject) = Project(
            id = o.str("id"), name = o.str("name"), description = o.str("description"), starred = o.bool("starred"),
            updatedAt = o.date("updatedAt"), chats = o.int("chats"), instructions = o.str("instructions"),
            files = o.list("files", objects(ProjectFile::from)), knowledge = o.objOrNull("knowledge")?.let(Knowledge::from),
            chatId = o.str("chatId"), threads = o.list("threads", objects(ChatSummary::from)),
        )
    }
}

data class FileTextPage(val text: String, val offset: Int, val total: Int) {
    companion object {
        fun from(o: JsonObject) = FileTextPage(o.str("text"), o.int("offset"), o.int("total"))
    }
}

// ---------------------------------------------------------------- Voice typing

/** The answer of POST /api/dictation and of every piece of audio. */
data class DictationResult(val id: String = "", val text: String = "", val partial: String = "", val seconds: Double = 0.0, val language: String = "") {
    companion object {
        fun from(o: JsonObject) = DictationResult(o.str("id"), o.str("text"), o.str("partial"), o.double("seconds"), o.str("language"))
    }
}
