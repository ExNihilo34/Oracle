@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.exnihilo34.oracle.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DataArray
import androidx.compose.material.icons.outlined.GraphicEq
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.Photo
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.AIModel
import com.exnihilo34.oracle.core.ChatController
import com.exnihilo34.oracle.core.Council
import com.exnihilo34.oracle.core.DictationState
import com.exnihilo34.oracle.core.ContextSize
import com.exnihilo34.oracle.core.Effort
import com.exnihilo34.oracle.core.Features
import com.exnihilo34.oracle.core.Format
import com.exnihilo34.oracle.core.ProjectText
import com.exnihilo34.oracle.core.QueueText
import com.exnihilo34.oracle.core.QueuedMessage
import com.exnihilo34.oracle.core.TalkRules
import com.exnihilo34.oracle.core.VoiceText
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream

const val NO_PICTURES = "This model can't see pictures."
const val NO_TOOLS = "This model can't use tools."
const val WEB_MASTER_OFF = "Web search is turned off on your PC: Settings → Tools."
const val WEB_NOTE = "The words the model searches for go to a search service (Parallel, Exa or Tavily unless you set your own), and the sites it reads see your internet address, as when you browse. Your chats stay on this PC. The PC does the searching."
private const val MAX_IMAGES = 8

/** A bottom sheet in Oracle's colours, with a title. */
@Composable
fun OracleSheet(title: String, onDismiss: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = O.surfaceRaised,
        contentColor = O.text,
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 28.dp),
        ) {
            Text(title, style = O.title, modifier = Modifier.padding(bottom = 12.dp))
            content()
        }
    }
}

/** A row with a check mark when chosen, for the pickers. */
@Composable
fun ChoiceRow(title: String, detail: String, chosen: Boolean, enabled: Boolean = true, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 56.dp)
            .clip(O.r12)
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = O.body, color = if (enabled) O.text else O.textTertiary)
            if (detail.isNotEmpty()) Text(detail, style = O.foot, color = if (enabled) O.textSecondary else O.textTertiary)
        }
        if (chosen) Icon(Icons.Outlined.Check, "Chosen", tint = O.accent, modifier = Modifier.size(20.dp))
    }
}

/** Turns a picked photo into a JPEG data URL, at most 1600 pixels on its long side. */
suspend fun encodeImage(context: Context, uri: Uri): String? = withContext(Dispatchers.IO) {
    try {
        val source = ImageDecoder.createSource(context.contentResolver, uri)
        val bitmap = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            val w = info.size.width
            val h = info.size.height
            val long = maxOf(w, h)
            if (long > 1600) {
                val scale = 1600.0 / long
                decoder.setTargetSize(maxOf(1, (w * scale).toInt()), maxOf(1, (h * scale).toInt()))
            }
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
        }
        val out = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, 85, out)
        bitmap.recycle()
        "data:image/jpeg;base64," + Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    } catch (e: Exception) {
        null
    }
}

/**
 * The message box pinned to the bottom of the chat, the waiting messages above it, and the quiet
 * line under it. During a voice conversation the panel over the chat takes over.
 */
@Composable
fun Composer(app: OracleApp, chat: ChatController, draft: Draft) {
    val session = app.session
    val state by chat.state.collectAsState()
    val sessionState by session.state.collectAsState()
    val settings by session.settings.collectAsState()
    val dictation by app.dictation.state.collectAsState()
    val status = sessionState.status
    val features = status?.features.orEmpty()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val focus = remember { FocusRequester() }
    val focusManager = LocalFocusManager.current
    var focused by remember { mutableStateOf(false) }
    var sheet by remember { mutableStateOf<String?>(null) }
    var draftBefore by remember { mutableStateOf("") }
    var voiceSetup by remember { mutableStateOf(false) }
    var talkParts by remember { mutableStateOf<List<TalkRules.Part>>(emptyList()) }
    var talkSetup by remember { mutableStateOf(false) }

    val hasDraft = draft.text.isNotBlank() || draft.images.isNotEmpty()
    val hasModel = session.hasModel
    val vision = status?.model?.vision == true
    val modelLoading = status?.model?.state == "loading"

    val pickPhotos = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(4)) { uris ->
        scope.launch {
            for (uri in uris) {
                if (draft.images.size >= MAX_IMAGES) break
                encodeImage(context, uri)?.let { draft.images = draft.images + it }
                    ?: session.toast("That picture couldn't be read.", error = true)
            }
        }
    }
    fun addPhotos() {
        if (!vision) {
            session.toast("This model can't see images. Choose a model with vision to add photos.")
            return
        }
        pickPhotos.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }

    LaunchedEffect(draft.focusRequests) {
        if (draft.focusRequests > 0) runCatching { focus.requestFocus() }
    }
    LaunchedEffect(dictation.spoken, dictation.phase) {
        if (dictation.isActive) draft.text = VoiceText.compose(draftBefore, dictation.spoken)
    }
    DisposableEffect(Unit) { onDispose { app.dictation.cancel() } }

    fun send() {
        val text = draft.text
        val images = draft.images
        if (!chat.canSend(text.isNotBlank() || images.isNotEmpty()) || !hasModel) return
        draft.text = ""
        draft.images = emptyList()
        scope.launch {
            if (!chat.send(text, images) && draft.text.isEmpty() && draft.images.isEmpty()) {
                draft.text = text
                draft.images = images
            }
        }
    }

    fun micTapped() {
        val voice = status?.voice
        when (VoiceText.action(features, voice)) {
            "record" -> {
                draftBefore = draft.text
                focusManager.clearFocus()
                app.dictation.finishedEarly = { text -> draft.text = VoiceText.compose(draftBefore, text) }
                scope.launch { app.dictation.start { message -> session.toast(message, error = true, ms = 6000) } }
            }
            "setup" -> voiceSetup = true
            "wait" -> session.toast(VoiceText.installing(voice?.progress ?: 0.0))
            "off" -> session.toast(VoiceText.OFF)
        }
    }

    fun finishDictation(andSend: Boolean) {
        scope.launch {
            val spoken = app.dictation.finish()
            draft.text = VoiceText.compose(draftBefore, spoken)
            if (andSend) send()
        }
    }

    fun talkTapped() {
        val voice = status?.voice
        val speech = status?.speech
        when (TalkRules.talkAction(features, voice, speech)) {
            "talk" -> {
                if (!hasModel) { sheet = "models"; return }
                if (session.screenActive) { session.toast(SCREEN_COMPOSER_LINE); return }
                focusManager.clearFocus()
                session.platform.haptic("send")
                app.reader.stop()
                scope.launch { app.talk.start(chat) }
            }
            "setup" -> { talkParts = TalkRules.missingParts(voice, speech); talkSetup = true }
            "wait" -> session.toast(TalkRules.Words.installing(TalkRules.installProgress(voice, speech)))
            "off" -> session.toast(TalkRules.Words.OFF)
            else -> session.toast(
                listOf(speech?.message.orEmpty(), voice?.message.orEmpty()).firstOrNull { it.isNotEmpty() } ?: TalkRules.Words.UNAVAILABLE,
                error = true,
            )
        }
    }

    val placeholder = if (state.isEmpty && state.projectId.isNotEmpty() && session.has(Features.PROJECTS)) ProjectText.PLACEHOLDER else "How can I help you today?"
    val talkOffered = TalkRules.talkShown(features, status?.voice, status?.speech) && !hasDraft && !state.isGenerating && !state.isSending
    val border by animateColorAsState(if (focused) O.borderStrong else O.border, label = "border")

    Column(
        Modifier.fillMaxWidth().padding(horizontal = 10.dp).padding(top = 4.dp, bottom = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        if (session.has(Features.QUEUE) && state.queue.isNotEmpty()) {
            QueueRows(chat, state.queue, state.isGenerating)
            Spacer(Modifier.height(6.dp))
        }
        Column(
            Modifier
                .widthIn(max = 768.dp)
                .fillMaxWidth()
                .clip(O.r22)
                .background(O.surface)
                .border(1.dp, border, O.r22)
                .padding(start = 8.dp, end = 4.dp, top = 12.dp, bottom = 4.dp),
        ) {
            if (draft.images.isNotEmpty()) {
                Row(Modifier.horizontalScroll(rememberScrollState()).padding(start = 6.dp, bottom = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    draft.images.forEachIndexed { index, image ->
                        Box {
                            DataImage(image, Modifier.size(56.dp).clip(O.r12).border(1.dp, O.border, O.r12))
                            Box(
                                Modifier
                                    .align(Alignment.TopEnd)
                                    .offset(x = 6.dp, y = (-6).dp)
                                    .size(22.dp)
                                    .clip(CircleShape)
                                    .background(O.surfaceRaised)
                                    .border(1.dp, O.borderStrong, CircleShape)
                                    .clickable { draft.images = draft.images.filterIndexed { i, _ -> i != index } }
                                    .semantics { contentDescription = "Remove photo" },
                                contentAlignment = Alignment.Center,
                            ) { Icon(Icons.Outlined.Close, null, tint = O.text, modifier = Modifier.size(12.dp)) }
                        }
                    }
                }
            }
            Box(Modifier.fillMaxWidth().padding(horizontal = 8.dp).heightIn(min = 24.dp)) {
                if (draft.text.isEmpty()) Text(placeholder, style = O.body, color = O.textTertiary)
                BasicTextField(
                    value = draft.text,
                    onValueChange = { draft.text = it },
                    enabled = !dictation.isActive,
                    textStyle = O.body.copy(color = O.text),
                    cursorBrush = SolidColor(O.accent),
                    maxLines = 8,
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                    modifier = Modifier
                        .fillMaxWidth()
                        .focusRequester(focus)
                        .onFocusChanged { focused = it.isFocused }
                        .semantics { contentDescription = "Message" },
                )
            }
            Spacer(Modifier.height(6.dp))
            if (dictation.isActive) {
                DictationBar(
                    dictation,
                    canSend = hasModel && !state.isGenerating,
                    onCancel = { app.dictation.cancel(); draft.text = draftBefore },
                    onDone = { finishDictation(false) },
                    onSend = { finishDictation(true) },
                )
            } else {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconAction(Icons.Outlined.Add, "Add pictures and tools") {
                        if (session.has(Features.TOOLS) || session.has(Features.EFFORT) || session.has(Features.CONTEXT) || session.councilShown) sheet = "tools" else addPhotos()
                    }
                    Spacer(Modifier.weight(1f))
                    if (chat.webOn) {
                        IconAction(Icons.Outlined.Language, "Web search is on", tint = O.accent, size = 18.dp) { sheet = "tools" }
                    }
                    if (session.councilShown && chat.councilStyle != "off") {
                        IconAction(Icons.Outlined.Groups, "Council: ${Council.words(chat.councilStyle).label}", tint = O.accent, size = 18.dp) { sheet = "council" }
                    }
                    ModelButton(
                        label = session.currentModelName.ifEmpty { "Choose model" },
                        progress = if (modelLoading) status?.model?.progress else null,
                        modifier = Modifier.weight(1f, fill = false),
                    ) { sheet = "models" }
                    if (VoiceText.shown(features, status?.voice)) {
                        IconAction(Icons.Outlined.Mic, "Voice typing", onClick = ::micTapped)
                    }
                    if (chat.canQueue && hasDraft) {
                        IconAction(Icons.Outlined.Schedule, QueueText.QUEUE_BUTTON, onClick = ::send)
                    }
                    when {
                        talkOffered -> TalkButton(::talkTapped)
                        state.isGenerating -> StopButton { scope.launch { chat.stop() } }
                        else -> SendButton(enabled = chat.canSend(hasDraft) && hasModel, onClick = ::send)
                    }
                }
            }
        }
        ComposerNote(app, chat, modelLoading, onModels = { sheet = "models" })
    }

    when (sheet) {
        "tools" -> ToolsSheet(app, chat, onDismiss = { sheet = null }, onPhotos = { sheet = null; addPhotos() }, onOpen = { sheet = it })
        "models" -> ModelSheet(app) { sheet = null }
        "effort" -> EffortSheet(app, chat) { sheet = null }
        "context" -> ContextSheet(app) { sheet = null }
        "council" -> CouncilSheet(app, chat, settings.councilLineups) { sheet = null }
    }
    if (voiceSetup) {
        AlertDialog(
            onDismissRequest = { voiceSetup = false },
            containerColor = O.surfaceRaised,
            title = { Text(VoiceText.SETUP_TITLE) },
            text = { Text(VoiceText.setupMessage(status?.voice?.downloadMB ?: 0), style = O.sub) },
            confirmButton = {
                TextButton(onClick = {
                    voiceSetup = false
                    scope.launch {
                        try {
                            session.api?.call("POST", "/api/voice/install")
                            session.toast(VoiceText.installing(0.0))
                        } catch (e: Exception) {
                            session.report(e)
                        }
                    }
                }) { Text("Set up", color = O.accent) }
            },
            dismissButton = { TextButton(onClick = { voiceSetup = false }) { Text("Not now", color = O.textSecondary) } },
        )
    }
    if (talkSetup) {
        val failed = listOfNotNull(
            status?.voice?.takeIf { it.state == "failed" && it.message.isNotEmpty() }?.message,
            status?.speech?.takeIf { it.state == "failed" && it.message.isNotEmpty() }?.message,
        )
        val words = TalkRules.Words.setupMessage(TalkRules.partsText(talkParts))
        AlertDialog(
            onDismissRequest = { talkSetup = false },
            containerColor = O.surfaceRaised,
            title = { Text(TalkRules.Words.SETUP_TITLE) },
            text = { Text(if (failed.isEmpty()) words else failed.joinToString(" ") + " " + words, style = O.sub) },
            confirmButton = {
                TextButton(onClick = {
                    talkSetup = false
                    val parts = talkParts
                    scope.launch { session.installTalk(parts) }
                }) { Text("Set up", color = O.accent) }
            },
            dismissButton = { TextButton(onClick = { talkSetup = false }) { Text("Not now", color = O.textSecondary) } },
        )
    }
}

@Composable
private fun ModelButton(label: String, progress: Double?, modifier: Modifier, onClick: () -> Unit) {
    Row(
        modifier
            .heightIn(min = 44.dp)
            .widthIn(max = 190.dp)
            .clip(O.r12)
            .clickable(onClickLabel = "Choose a model", onClick = onClick)
            .padding(horizontal = 8.dp)
            .semantics { contentDescription = "Model: $label" },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = O.foot, color = O.textSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
        if (progress != null) {
            Spacer(Modifier.width(4.dp))
            Text(Format.percent(progress), style = O.meta, color = O.warning)
        }
        Icon(Icons.Outlined.KeyboardArrowDown, null, tint = O.textSecondary, modifier = Modifier.size(16.dp))
    }
}

@Composable
private fun SendButton(enabled: Boolean, onClick: () -> Unit) {
    val fill by animateColorAsState(if (enabled) O.accent else O.active, label = "send")
    Box(Modifier.size(44.dp).clip(CircleShape).clickable(enabled = enabled, onClickLabel = "Send", onClick = onClick), contentAlignment = Alignment.Center) {
        Box(Modifier.size(32.dp).clip(CircleShape).background(fill), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.ArrowUpward, "Send", tint = if (enabled) O.onAccent else O.textTertiary, modifier = Modifier.size(18.dp))
        }
    }
}

@Composable
private fun StopButton(onClick: () -> Unit) {
    Box(Modifier.size(44.dp).clip(CircleShape).clickable(onClickLabel = "Stop", onClick = onClick).semantics { contentDescription = "Stop" }, contentAlignment = Alignment.Center) {
        Box(Modifier.size(32.dp).clip(CircleShape).background(O.text), contentAlignment = Alignment.Center) {
            Box(Modifier.size(10.dp).clip(androidx.compose.foundation.shape.RoundedCornerShape(2.dp)).background(O.bg))
        }
    }
}

@Composable
private fun TalkButton(onClick: () -> Unit) {
    Box(Modifier.size(44.dp).clip(CircleShape).clickable(onClickLabel = TalkRules.Words.TALK, onClick = onClick), contentAlignment = Alignment.Center) {
        Box(Modifier.size(32.dp).clip(CircleShape).background(O.accent), contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.GraphicEq, TalkRules.Words.TALK, tint = O.onAccent, modifier = Modifier.size(18.dp))
        }
    }
}

/** Voice typing: a live level meter, the clock, and Cancel, Done and Send. */
@Composable
private fun DictationBar(state: DictationState, canSend: Boolean, onCancel: () -> Unit, onDone: () -> Unit, onSend: () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        IconAction(Icons.Outlined.Close, "Cancel voice typing", onClick = onCancel)
        Canvas(Modifier.weight(1f).height(28.dp).padding(horizontal = 6.dp)) {
            val bars = state.levels
            val gap = 3.dp.toPx()
            val w = ((size.width - gap * (bars.size - 1)) / bars.size).coerceAtLeast(1f)
            bars.forEachIndexed { i, level ->
                val h = (size.height * (0.12f + 0.88f * level.toFloat())).coerceAtMost(size.height)
                drawRoundRect(
                    color = if (state.phase == DictationState.Phase.LISTENING) O.accent else O.textTertiary,
                    topLeft = Offset(i * (w + gap), (size.height - h) / 2),
                    size = Size(w, h),
                    cornerRadius = CornerRadius(w / 2, w / 2),
                )
            }
        }
        Text(
            if (state.phase == DictationState.Phase.FINISHING) VoiceText.FINISHING else VoiceText.clock(state.seconds),
            style = O.meta, color = O.textSecondary,
        )
        IconAction(Icons.Outlined.Check, "Done", tint = O.text, onClick = onDone)
        SendButton(enabled = canSend, onClick = onSend)
    }
}

/** The quiet line under the message box. */
@Composable
private fun ComposerNote(app: OracleApp, chat: ChatController, loading: Boolean, onModels: () -> Unit) {
    val session = app.session
    val status = session.status
    val modifier = Modifier.fillMaxWidth().padding(top = 6.dp, start = 12.dp, end = 12.dp)
    when {
        session.screenActive -> Text(SCREEN_COMPOSER_LINE, style = O.caption, color = O.textSecondary, textAlign = TextAlign.Center, modifier = modifier)
        loading && status != null -> Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Loading ${status.model.displayName} · ${Format.percent(status.model.progress)}", style = O.caption, color = O.textTertiary, maxLines = 1)
            Spacer(Modifier.height(4.dp))
            ProgressLine(status.model.progress, O.warning, Modifier.width(220.dp))
        }
        !session.hasModel -> Text(
            "Choose a model to start chatting.", style = O.caption, color = O.textSecondary, textAlign = TextAlign.Center,
            modifier = modifier.clickable(onClick = onModels),
        )
        chat.state.value.isEmpty -> Text(
            if (chat.webOn) "Runs on your PC. Web search is on: search words go to the internet." else "Runs privately on your PC.",
            style = O.caption, color = O.textTertiary, textAlign = TextAlign.Center, modifier = modifier,
        )
        else -> Spacer(Modifier.height(2.dp))
    }
}

/** Messages that wait for the reply to finish: Send now, Edit, Remove. */
@Composable
private fun QueueRows(chat: ChatController, queue: List<QueuedMessage>, generating: Boolean) {
    val scope = rememberCoroutineScope()
    var editing by remember { mutableStateOf<QueuedMessage?>(null) }
    Column(Modifier.widthIn(max = 768.dp).fillMaxWidth().clip(O.r16).background(O.surface).border(1.dp, O.border, O.r16).padding(10.dp)) {
        Text(QueueText.label(queue.size, generating), style = O.caption, color = O.textTertiary)
        queue.forEach { item ->
            Row(Modifier.fillMaxWidth().padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(QueueText.preview(item), style = O.sub, color = O.text, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Text(QueueText.SEND_NOW, style = O.foot, color = O.accent, modifier = Modifier.clip(O.r8).clickable { scope.launch { chat.sendQueuedNow(item) } }.padding(8.dp))
                Text(QueueText.EDIT, style = O.foot, color = O.textSecondary, modifier = Modifier.clip(O.r8).clickable { editing = item }.padding(8.dp))
                Text(QueueText.REMOVE, style = O.foot, color = O.danger, modifier = Modifier.clip(O.r8).clickable { scope.launch { chat.removeQueued(item) } }.padding(8.dp))
            }
        }
    }
    editing?.let { item ->
        var text by remember(item.id) { mutableStateOf(item.content) }
        AlertDialog(
            onDismissRequest = { editing = null },
            containerColor = O.surfaceRaised,
            title = { Text(QueueText.EDIT_TITLE) },
            text = { OutlinedTextField(text, { text = it }, colors = oracleFieldColors(), shape = O.r12, maxLines = 8) },
            confirmButton = {
                TextButton(onClick = { editing = null; scope.launch { chat.editQueued(item, text) } }, enabled = text.isNotBlank()) { Text("Save", color = O.accent) }
            },
            dismissButton = { TextButton(onClick = { editing = null }) { Text("Cancel", color = O.textSecondary) } },
        )
    }
}

/** The "+" sheet: pictures, the web search switch, Thinking and Council. */
@Composable
private fun ToolsSheet(app: OracleApp, chat: ChatController, onDismiss: () -> Unit, onPhotos: () -> Unit, onOpen: (String) -> Unit) {
    val session = app.session
    val settings by session.settings.collectAsState()
    val chatState by chat.state.collectAsState()
    val scope = rememberCoroutineScope()
    var note by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { session.loadSettings() }
    val status = session.status
    val vision = status?.model?.vision == true
    OracleSheet("Add pictures and tools", onDismiss) {
        Card {
            CardRow(
                "Add pictures", icon = Icons.Outlined.Photo, detail = if (vision) "" else NO_PICTURES,
                titleColor = if (vision) O.text else O.textTertiary,
                onClick = if (vision) onPhotos else null,
            )
        }
        if (session.has(Features.TOOLS)) {
            SectionHeading("Tools")
            val blocked = when {
                settings.webSearch == false -> WEB_MASTER_OFF
                status?.model?.tools == false -> NO_TOOLS
                else -> null
            }
            Card {
                CardRow(
                    "Web search", icon = Icons.Outlined.Language,
                    detail = blocked ?: "Look things up on the internet",
                    titleColor = if (blocked == null) O.text else O.textTertiary,
                ) {
                    Switch(
                        checked = chat.webSwitch && settings.webSearch != false,
                        enabled = blocked == null,
                        onCheckedChange = { on ->
                            if (on) note = true
                            session.platform.haptic("selection")
                            scope.launch { chat.setWeb(on) }
                        },
                        colors = SwitchDefaults.colors(checkedTrackColor = O.accent, checkedThumbColor = O.onAccent, uncheckedTrackColor = O.active, uncheckedBorderColor = O.borderStrong),
                    )
                }
                if (note && chat.webSwitch) Text(WEB_NOTE, style = O.foot, color = O.textSecondary, modifier = Modifier.padding(horizontal = 14.dp).padding(bottom = 12.dp))
            }
        }
        if (session.has(Features.EFFORT) || session.councilShown) SectionHeading("For this chat")
        if (session.has(Features.EFFORT) || session.councilShown) {
            Card {
                if (session.has(Features.EFFORT)) {
                    val offer = session.effortOffer
                    CardRow(
                        Effort.TITLE, icon = Icons.Outlined.Lightbulb,
                        detail = if (offer.canThink) Effort.label(Effort.shown(chatState.effort, offer)) else Effort.NO_THINKING,
                        onClick = { onOpen("effort") },
                    )
                }
                if (session.councilShown) {
                    CardRow(
                        Council.TITLE, icon = Icons.Outlined.Groups,
                        detail = Council.words(chat.councilStyle).let { "${it.label} · ${it.help}" },
                        onClick = { onOpen("council") },
                    )
                }
                CardRow("Model", icon = Icons.Outlined.Memory, detail = session.currentModelName.ifEmpty { "Choose model" }, onClick = { onOpen("models") })
            }
        }
        val model = session.status?.model
        if (session.has(Features.CONTEXT) && model != null && model.id.isNotEmpty()) {
            SectionHeading("For this model")
            Card {
                val live = if (model.state == "loaded" || model.state == "sleeping") model.contextSize else null
                CardRow(
                    ContextSize.TITLE, icon = Icons.Outlined.DataArray,
                    detail = ContextSize.detail(model.contextSetting, model.contextMax, live),
                    onClick = { onOpen("context") },
                )
            }
        }
    }
}

/** Thinking levels for this chat. */
@Composable
private fun EffortSheet(app: OracleApp, chat: ChatController, onDismiss: () -> Unit) {
    val state by chat.state.collectAsState()
    val scope = rememberCoroutineScope()
    val offer = app.session.effortOffer
    val current = Effort.shown(state.effort, offer)
    OracleSheet(Effort.TITLE, onDismiss) {
        if (!offer.canThink) {
            Text(Effort.NO_THINKING, style = O.sub)
        } else {
            offer.levels.forEach { level ->
                ChoiceRow(Effort.label(level), Effort.help(level), chosen = level == current) {
                    onDismiss()
                    if (level != current) scope.launch { chat.setEffort(level) }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(Effort.FOOTNOTE, style = O.foot, color = O.textTertiary)
    }
}

/** The context size of the current model (it reloads when it changes). */
@Composable
private fun ContextSheet(app: OracleApp, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    val model = app.session.status?.model ?: return
    val current = ContextSize.checked(model.contextSetting, model.contextMax)
    OracleSheet(ContextSize.TITLE, onDismiss) {
        ContextSize.rows(model.contextSetting, model.contextMax).forEach { row ->
            ChoiceRow(row.label, row.help, chosen = row.value == current) {
                onDismiss()
                if (row.value != current) scope.launch { app.session.setContextSize(row.value) }
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(ContextSize.FOOTNOTE, style = O.foot, color = O.textTertiary)
    }
}

/** How this chat's replies are written: one model, or a council in one of its styles. */
@Composable
private fun CouncilSheet(app: OracleApp, chat: ChatController, lineups: Map<String, List<com.exnihilo34.oracle.core.CouncilLineupSeat>>, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    val current = chat.councilStyle
    OracleSheet(Council.TITLE, onDismiss) {
        Council.styles.forEach { style ->
            val words = Council.words(style)
            ChoiceRow(words.label, words.help, chosen = style == current) {
                onDismiss()
                if (style != current) scope.launch { chat.setCouncil(style) }
            }
        }
        Spacer(Modifier.height(8.dp))
        val seats = Council.lineupLine(lineups, current)
        if (seats.isNotEmpty()) Text(seats, style = O.foot, color = O.textSecondary)
        Text(Council.FOOTNOTE, style = O.foot, color = O.textTertiary)
        Spacer(Modifier.height(4.dp))
        Text(Council.SEATS_ON_PC, style = O.foot, color = O.textTertiary)
    }
}

/** The models on the PC: tap one to load it. */
@Composable
fun ModelSheet(app: OracleApp, onDismiss: () -> Unit) {
    val session = app.session
    val state by session.state.collectAsState()
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { session.loadModels() }
    OracleSheet("Models", onDismiss) {
        val rows = state.modelRows
        when {
            !state.modelsLoaded && state.modelsError == null -> Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) { PulsingDot(O.accent, 8.dp) }
            state.modelsError != null && rows.isEmpty() -> Column {
                Text(state.modelsError.orEmpty(), style = O.sub)
                Spacer(Modifier.height(8.dp))
                QuietButton("Try again") { scope.launch { session.loadModels() } }
            }
            rows.isEmpty() -> Text("No models on your PC yet. Add one in Oracle on your PC (Models → Add a model).", style = O.sub)
            else -> rows.forEach { model -> ModelRow(model, model.id == (state.currentModelId.ifEmpty { session.status?.model?.id.orEmpty() })) {
                onDismiss()
                scope.launch { session.selectModel(model) }
            } }
        }
        if (session.status?.model?.id?.isNotEmpty() == true) {
            Spacer(Modifier.height(12.dp))
            QuietButton("Unload model (frees the PC's graphics memory)", color = O.textSecondary) {
                onDismiss()
                scope.launch { session.unloadModel() }
            }
        }
    }
}

@Composable
private fun ModelRow(model: AIModel, current: Boolean, onClick: () -> Unit) {
    val detail = listOf(
        Format.modelDetail(model),
        if (model.vision) "Sees pictures" else "",
        when (model.state) { "loading" -> "Loading ${Format.percent(model.progress)}"; "downloading" -> "Downloading ${Format.percent(model.progress)}"; else -> "" },
        model.problem.ifEmpty { model.fitText },
    ).filter { it.isNotEmpty() }.joinToString(" · ")
    ChoiceRow(model.displayName, detail, chosen = current, enabled = model.usable, onClick = onClick)
}

