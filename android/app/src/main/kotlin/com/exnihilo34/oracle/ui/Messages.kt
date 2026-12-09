@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class, androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.exnihilo34.oracle.ui

import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Article
import androidx.compose.material.icons.automirrored.outlined.VolumeUp
import androidx.compose.material.icons.outlined.ChevronLeft
import androidx.compose.material.icons.outlined.ChevronRight
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Mouse
import androidx.compose.material.icons.outlined.Psychology
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Stop
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.filled.ThumbDown
import androidx.compose.material.icons.filled.ThumbUp
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ChatController
import com.exnihilo34.oracle.core.ChatMessage
import com.exnihilo34.oracle.core.Council
import com.exnihilo34.oracle.core.CouncilRecord
import com.exnihilo34.oracle.core.CouncilTurn
import com.exnihilo34.oracle.core.Effort
import com.exnihilo34.oracle.core.Features
import com.exnihilo34.oracle.core.Format
import com.exnihilo34.oracle.core.MessageRules
import com.exnihilo34.oracle.core.SafeLink
import com.exnihilo34.oracle.core.Source
import com.exnihilo34.oracle.core.StepMerge
import com.exnihilo34.oracle.core.TalkRules
import com.exnihilo34.oracle.core.ToolStep
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.launch

/** One message as the list draws it. */
data class MessageRow(
    val message: ChatMessage,
    val showModelLabel: Boolean,
    val isLast: Boolean,
    val writing: Boolean = false,
    val allowedLinks: Set<String>? = null,
    val actions: MessageRules.Actions = MessageRules.Actions(),
    val readAloud: Boolean = false,
    val reading: Boolean = false,
)

/** What Oracle sent itself in a project chat or a thread: a quiet note, not the person's bubble. */
@Composable
fun OracleNote(message: ChatMessage) {
    Column(
        Modifier.fillMaxWidth().border(1.dp, O.textTertiary.copy(alpha = 0.35f), O.r18).padding(horizontal = 16.dp, vertical = 10.dp),
    ) {
        Text(message.oracleLabel, style = O.foot.copy(fontWeight = FontWeight.SemiBold), color = O.textSecondary)
        if (message.via != "oracle:go-on" && message.content.isNotEmpty()) {
            Spacer(Modifier.height(4.dp))
            Text(message.content, style = O.sub)
        }
    }
}

/** Your message: a surface bubble on the right, photos above it. Long press: Copy, Edit, Delete. */
@Composable
fun UserBubble(row: MessageRow, controller: ChatController, busy: Boolean) {
    val message = row.message
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var menu by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxWidth().padding(start = 48.dp), horizontalAlignment = Alignment.End) {
        Box {
            Column(
                horizontalAlignment = Alignment.End,
                modifier = Modifier.clip(O.r18).combinedClickableCompat({}) { menu = true }.semantics { contentDescription = "You: ${message.content}" },
            ) {
                if (message.images.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        message.images.forEach { DataImage(it, Modifier.size(120.dp).clip(O.r12)) }
                    }
                    if (message.content.isNotEmpty()) Spacer(Modifier.height(6.dp))
                }
                if (message.content.isNotEmpty()) {
                    Text(
                        message.content, style = O.body,
                        modifier = Modifier.clip(O.r18).background(O.surface).padding(horizontal = 16.dp, vertical = 10.dp),
                    )
                }
            }
            DropdownMenu(menu, { menu = false }, containerColor = O.surfaceRaised) {
                if (row.actions.copy) MenuItem("Copy", Icons.Outlined.ContentCopy) { menu = false; copyToClipboard(context, message.content) }
                if (row.actions.edit) MenuItem("Edit", Icons.Outlined.Edit) { menu = false; editing = true }
                if (row.actions.delete) MenuItem("Delete", Icons.Outlined.Delete, O.danger) {
                    menu = false
                    deleting = MessageRules.deleteText(controller.state.value.messages, message)
                }
            }
        }
        if (row.actions.versions) {
            MessageRules.versions(message)?.let { v ->
                VersionSwitcher(v, busy) { index -> scope.launch { controller.showVersion(message, index) } }
            }
        }
    }
    if (editing) {
        EditSheet(message.content, onDismiss = { editing = false }) { text ->
            editing = false
            scope.launch { controller.edit(message, text) }
        }
    }
    deleting?.let { text ->
        ConfirmDelete(text, onDismiss = { deleting = null }) {
            deleting = null
            scope.launch { controller.delete(message) }
        }
    }
}

@Composable
fun MenuItem(text: String, icon: ImageVector, color: Color = O.text, onClick: () -> Unit) {
    DropdownMenuItem(text = { Text(text, color = color) }, leadingIcon = { Icon(icon, null, tint = color) }, onClick = onClick)
}

@Composable
private fun ConfirmDelete(text: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = O.surfaceRaised,
        title = { Text(MessageRules.Words.DELETE_TITLE) },
        text = { Text(text, style = O.sub) },
        confirmButton = { TextButton(onClick = onConfirm) { Text("Delete", color = O.danger) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = O.textSecondary) } },
    )
}

@Composable
fun VersionSwitcher(versions: MessageRules.Versions, busy: Boolean, onShow: (Int) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        IconAction(Icons.Outlined.ChevronLeft, "Earlier version", size = 18.dp, enabled = !busy && versions.index > 0) { onShow(versions.index - 1) }
        Text(versions.text, style = O.meta, modifier = Modifier.semantics { contentDescription = versions.label })
        IconAction(Icons.Outlined.ChevronRight, "Later version", size = 18.dp, enabled = !busy && versions.index < versions.count - 1) { onShow(versions.index + 1) }
    }
}

@Composable
private fun EditSheet(original: String, onDismiss: () -> Unit, onSend: (String) -> Unit) {
    var text by remember { mutableStateOf(original) }
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = O.surfaceRaised) {
        Column(Modifier.padding(horizontal = 16.dp).padding(bottom = 24.dp)) {
            Text(MessageRules.Words.EDIT_TITLE, style = O.title)
            Spacer(Modifier.height(6.dp))
            Text(MessageRules.Words.EDIT_HINT, style = O.sub)
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(text, { text = it }, colors = oracleFieldColors(), shape = O.r12, modifier = Modifier.fillMaxWidth().heightIn(min = 120.dp, max = 320.dp))
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                QuietButton("Cancel", Modifier.weight(1f), onClick = onDismiss)
                PrimaryButton("Send", Modifier.weight(1f), enabled = text.isNotBlank() && text.trim() != original.trim()) { onSend(text) }
            }
        }
    }
}

/** A picture from a data URL (never fetched from anywhere). */
@Composable
fun DataImage(dataUrl: String, modifier: Modifier) {
    val bitmap = remember(dataUrl) {
        try {
            val comma = dataUrl.indexOf(',')
            val bytes = Base64.decode(dataUrl.substring(comma + 1), Base64.DEFAULT)
            val options = BitmapFactory.Options().apply { inSampleSize = 2 }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)?.asImageBitmap()
        } catch (_: Exception) {
            null
        }
    }
    if (bitmap != null) Image(bitmap, "Photo", modifier, contentScale = ContentScale.Crop)
    else Box(modifier.background(O.surface))
}

/** Oracle's reply: council, work or thinking, the answer, sources, notices and the action row. */
@Composable
fun AssistantMessage(row: MessageRow, app: OracleApp, controller: ChatController, isGenerating: Boolean, onOpenFile: (Source) -> Unit) {
    val message = row.message
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var workOpen by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<String?>(null) }
    var feedback by remember { mutableStateOf<String?>(null) }
    var readSetup by remember { mutableStateOf(false) }
    val session = app.session

    fun retry() {
        scope.launch { if (row.isLast) controller.retry() else controller.retry(reply = message) }
    }

    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (row.showModelLabel) Text(message.modelName, style = O.caption)
        if (message.council != null) CouncilCard(message, message.council!!, row.allowedLinks)
        val work = if (message.council != null) Council.workMessage(message) else message
        if (work.steps.isNotEmpty()) {
            WorkRow(work, row.writing, workOpen) { workOpen = !workOpen }
        } else if (message.reasoning.isNotEmpty()) {
            ThinkingRow(message)
        }
        if (message.content.isNotEmpty()) {
            Box {
                MarkdownView(
                    message.content, allowed = row.allowedLinks,
                    modifier = Modifier.combinedClickableCompat({}) { if (!message.pending) menu = true },
                )
                DropdownMenu(menu, { menu = false }, containerColor = O.surfaceRaised) {
                    if (row.actions.copy) MenuItem("Copy", Icons.Outlined.ContentCopy) { menu = false; copyToClipboard(context, message.content) }
                    if (row.actions.retry) MenuItem("Retry", Icons.Outlined.Refresh) { menu = false; retry() }
                    if (row.actions.delete) MenuItem("Delete", Icons.Outlined.Delete, O.danger) {
                        menu = false
                        deleting = MessageRules.deleteText(controller.state.value.messages, message)
                    }
                }
            }
        }
        if (message.pending) {
            Waiting(message.content.isEmpty() && message.reasoning.isEmpty() && message.steps.isEmpty(), app)
        } else {
            if (message.sources.isNotEmpty()) SourcesRow(message.sources, onMore = { workOpen = true }, onOpenFile = onOpenFile)
            if (message.notices.isNotEmpty()) message.notices.forEach { NoticeLine(it) }
            val screenStopped = message.wasStopped && message.notices.any { it.startsWith("Screen control stopped:") }
            when {
                message.wasStopped -> if (!screenStopped) Text("Stopped", style = O.foot)
                message.error.isNotEmpty() -> {
                    val level = if (session.has(Features.EFFORT) && Effort.isLevel(message.retryEffort)) message.retryEffort else ""
                    ReplyError(message.error, canRetry = row.isLast && !isGenerating, level = level) { chosen ->
                        scope.launch { controller.retry(level = chosen) }
                    }
                }
                message.truncated -> Text(
                    "This reply was cut off because the chat reached the model's context size. Start a new chat, or raise the context size in the model's settings on your PC.",
                    style = O.foot, color = O.textSecondary,
                )
            }
            val failed = row.isLast && message.error.isNotEmpty() && !message.wasStopped
            val offersSearch = row.isLast && message.error.isEmpty() && message.content.isNotEmpty() && message.steps.isEmpty() &&
                session.has(Features.TOOLS) && session.settings.value.webSearch != false
            ActionRow(
                row, retries = row.actions.retry && !failed, offersSearch = offersSearch && !isGenerating,
                onCopy = { copyToClipboard(context, message.content) },
                onRead = {
                    val reader = app.reader
                    if (row.reading) {
                        reader.stop()
                    } else {
                        val speech = session.status?.speech
                        when (TalkRules.speechAction(session.status?.features.orEmpty(), speech)) {
                            "speak" -> reader.read(message)
                            "setup" -> readSetup = true
                            "wait" -> session.toast(TalkRules.Words.readInstalling(speech?.progress ?: 0.0))
                            "off" -> session.toast(TalkRules.Words.OFF)
                            else -> session.toast(speech?.message?.ifEmpty { null } ?: TalkRules.Words.UNAVAILABLE, error = true)
                        }
                    }
                },
                onThumb = { value ->
                    if (message.reaction?.value == value) {
                        scope.launch { controller.react(message, "") }
                    } else if (value == "up") {
                        scope.launch { if (controller.react(message, "up")) feedback = "up" }
                    } else {
                        feedback = "down"
                    }
                },
                onRetry = { retry() },
                onSearch = { scope.launch { controller.searchWeb() } },
                onVersion = { index -> scope.launch { controller.showVersion(message, index) } },
                busy = isGenerating,
            )
            if (message.stats != null && row.isLast) {
                val stats = Format.stats(message)
                if (stats.isNotEmpty()) Text(stats, style = O.meta)
            }
        }
    }
    deleting?.let { text ->
        ConfirmDelete(text, onDismiss = { deleting = null }) {
            deleting = null
            scope.launch { controller.delete(message) }
        }
    }
    feedback?.let { value ->
        FeedbackSheet(
            value,
            onSkip = {
                feedback = null
                if (value == "down") scope.launch { controller.react(message, "down") }
            },
            onSave = { reasons, note ->
                feedback = null
                scope.launch {
                    if (controller.react(message, value, reasons, note) && (value == "down" || note.isNotBlank())) session.toast(MessageRules.Words.THANKS)
                }
            },
        )
    }
    if (readSetup) {
        val speech = session.status?.speech
        AlertDialog(
            onDismissRequest = { readSetup = false },
            containerColor = O.surfaceRaised,
            title = { Text(TalkRules.Words.READ_SETUP_TITLE) },
            text = {
                val failed = if (speech?.state == "failed") speech.message else ""
                Text(listOf(failed, TalkRules.Words.readSetupMessage(speech?.downloadMB ?: 0)).filter { it.isNotEmpty() }.joinToString(" "), style = O.sub)
            },
            confirmButton = { TextButton(onClick = { readSetup = false; scope.launch { session.installSpeech() } }) { Text("Download", color = O.accent) } },
            dismissButton = { TextButton(onClick = { readSetup = false }) { Text("Not now", color = O.textSecondary) } },
        )
    }
}

@Composable
private fun Waiting(showLoading: Boolean, app: OracleApp) {
    val state by app.session.state.collectAsState()
    val model = state.status?.model
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.heightIn(min = 24.dp).semantics { contentDescription = "Oracle is writing" }) {
        PulsingDot()
        if (showLoading && model?.state == "loading") {
            Spacer(Modifier.width(10.dp))
            Text("Loading ${model.displayName} · ${Format.percent(model.progress)}", style = O.foot)
        }
    }
}

@Composable
private fun NoticeLine(text: String) {
    Row {
        Text("·", style = O.foot, modifier = Modifier.padding(end = 6.dp))
        Text(text, style = O.foot, color = O.textSecondary)
    }
}

@Composable
private fun ReplyError(text: String, canRetry: Boolean, level: String, onRetry: (String?) -> Unit) {
    Column(
        Modifier.fillMaxWidth().clip(O.r12).background(O.danger.copy(alpha = 0.08f)).border(1.dp, O.danger.copy(alpha = 0.25f), O.r12).padding(12.dp),
    ) {
        Text(text, style = O.sub, color = O.text)
        if (canRetry) {
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (level.isNotEmpty()) Chip(Effort.retryLabel(level), selected = true) { onRetry(level) }
                Chip("Retry", icon = Icons.Outlined.Refresh) { onRetry(null) }
            }
        }
    }
}

@Composable
private fun ActionRow(
    row: MessageRow,
    retries: Boolean,
    offersSearch: Boolean,
    busy: Boolean,
    onCopy: () -> Unit,
    onRead: () -> Unit,
    onThumb: (String) -> Unit,
    onRetry: () -> Unit,
    onSearch: () -> Unit,
    onVersion: (Int) -> Unit,
) {
    val message = row.message
    val reaction = message.reaction?.value.orEmpty()
    Column {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(start = 0.dp)) {
            val tint = O.textTertiary
            if (row.actions.copy && message.content.isNotEmpty()) IconAction(Icons.Outlined.ContentCopy, "Copy", tint = tint, size = 18.dp, onClick = onCopy)
            if (row.readAloud) IconAction(if (row.reading) Icons.Outlined.Stop else Icons.AutoMirrored.Outlined.VolumeUp, if (row.reading) "Stop reading" else "Read aloud", tint = if (row.reading) O.accent else tint, size = 18.dp, onClick = onRead)
            if (row.actions.react) {
                IconAction(if (reaction == "up") Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp, if (reaction == "up") "Take back good response" else "Good response", tint = if (reaction == "up") O.accent else tint, size = 18.dp) { onThumb("up") }
                IconAction(if (reaction == "down") Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown, if (reaction == "down") "Take back bad response" else "Bad response", tint = if (reaction == "down") O.warning else tint, size = 18.dp) { onThumb("down") }
            }
            if (retries) IconAction(Icons.Outlined.Refresh, "Retry", tint = tint, size = 18.dp, enabled = !busy, onClick = onRetry)
            if (row.actions.versions) MessageRules.versions(message)?.let { VersionSwitcher(it, busy, onVersion) }
        }
        if (offersSearch) {
            Chip("Search the web for this", icon = Icons.Outlined.Language, modifier = Modifier.padding(top = 4.dp), onClick = onSearch)
        }
    }
}

@Composable
private fun FeedbackSheet(value: String, onSkip: () -> Unit, onSave: (List<String>, String) -> Unit) {
    val picked = remember { mutableStateMapOf<String, Boolean>() }
    var note by remember { mutableStateOf("") }
    ModalBottomSheet(onDismissRequest = onSkip, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = O.surfaceRaised) {
        Column(Modifier.padding(horizontal = 16.dp).padding(bottom = 24.dp)) {
            Text(if (value == "up") MessageRules.Words.UP_TITLE else MessageRules.Words.DOWN_TITLE, style = O.title)
            Spacer(Modifier.height(12.dp))
            if (value == "down") {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    MessageRules.reasons.forEach { reason ->
                        Chip(reason, selected = picked[reason] == true) { picked[reason] = picked[reason] != true }
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
            OutlinedTextField(
                note, { if (it.length <= MessageRules.MAX_NOTE) note = it },
                placeholder = { Text(if (value == "up") MessageRules.Words.UP_PLACEHOLDER else MessageRules.Words.DOWN_PLACEHOLDER) },
                colors = oracleFieldColors(), shape = O.r12, modifier = Modifier.fillMaxWidth().heightIn(min = 96.dp),
            )
            Spacer(Modifier.height(8.dp))
            Text(MessageRules.Words.LEARNS, style = O.foot)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                QuietButton("Skip", Modifier.weight(1f), onClick = onSkip)
                PrimaryButton("Save", Modifier.weight(1f)) { onSave(picked.filterValues { it }.keys.toList(), note) }
            }
        }
    }
}

// ---------------------------------------------------------------- Thinking and the work row

@Composable
private fun ThinkingRow(message: ChatMessage) {
    var open by remember { mutableStateOf(false) }
    val thinking = message.pending && message.content.isEmpty()
    val title = if (thinking) "Thinking…" else Format.thinkingTitle(message)
    Column {
        DisclosureRow(Icons.Outlined.Lightbulb, open, { open = !open }) {
            if (thinking) ShimmerText(title, O.sub) else Text(title, style = O.sub)
        }
        AnimatedVisibility(open) {
            RuledColumn { Text(message.reasoning, style = O.sub) }
        }
    }
}

@Composable
private fun DisclosureRow(icon: ImageVector, open: Boolean, onToggle: () -> Unit, badge: String = "", label: @Composable () -> Unit) {
    val angle by animateFloatAsState(if (open) 90f else 0f, label = "chevron")
    Row(
        Modifier.clip(O.r8).clickable(onClick = onToggle).heightIn(min = 40.dp).padding(end = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = O.textTertiary, modifier = Modifier.size(16.dp))
        Spacer(Modifier.width(8.dp))
        Box(Modifier.weight(1f, fill = false)) { label() }
        if (badge.isNotEmpty()) {
            Spacer(Modifier.width(8.dp))
            Text(badge, style = O.caption.copy(fontWeight = FontWeight.Medium), modifier = Modifier.border(1.dp, O.border, CircleShape).padding(horizontal = 6.dp, vertical = 1.dp))
        }
        Spacer(Modifier.width(4.dp))
        Icon(Icons.Outlined.ChevronRight, if (open) "Hide" else "Show", tint = O.textTertiary, modifier = Modifier.size(16.dp).rotate(angle))
    }
}

@Composable
private fun RuledColumn(content: @Composable () -> Unit) {
    Row(Modifier.height(IntrinsicSize.Min).padding(top = 4.dp)) {
        Box(Modifier.width(2.dp).fillMaxHeight().background(O.borderStrong))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) { content() }
    }
}

fun stepIcon(kind: String): ImageVector = when (kind) {
    "web", "search", "web_search" -> Icons.Outlined.Search
    "read", "page", "fetch" -> Icons.AutoMirrored.Outlined.Article
    "files", "file", "project" -> Icons.Outlined.Description
    "screen" -> Icons.Outlined.Mouse
    "council" -> Icons.Outlined.Groups
    "thinking" -> Icons.Outlined.Psychology
    else -> Icons.Outlined.Build
}

@Composable
private fun WorkRow(message: ChatMessage, writing: Boolean, open: Boolean, onToggle: () -> Unit) {
    val label = StepMerge.workLabel(message.stepsSummary, message.pending, message.steps, writing, message.stats?.thinkingMs ?: 0)
    Column {
        DisclosureRow(stepIcon(StepMerge.iconKind(message.steps)), open, onToggle) {
            if (label.live) {
                ShimmerText(label.text, O.sub)
            } else {
                val parts = StepMerge.summaryParts(label.text)
                Text(
                    buildAnnotatedString {
                        parts.forEachIndexed { i, part ->
                            if (i > 0) withStyle(androidx.compose.ui.text.SpanStyle(color = O.textTertiary)) { append(" · ") }
                            withStyle(androidx.compose.ui.text.SpanStyle(color = if (part.failed) O.warning else O.textSecondary)) { append(part.text) }
                        }
                        if (parts.isEmpty()) append(label.text)
                    },
                    style = O.sub, maxLines = 3,
                )
            }
        }
        AnimatedVisibility(open) {
            RuledColumn {
                StepMerge.timeline(message.reasoning, message.steps).forEach { item ->
                    when (item) {
                        is StepMerge.TimelineItem.Thinking -> Text(item.text, style = O.sub)
                        is StepMerge.TimelineItem.Step -> StepLine(item.step)
                    }
                }
                val sources = StepMerge.ordered(message.sources)
                if (sources.isNotEmpty()) SourceList(sources)
            }
        }
    }
}

@Composable
private fun StepLine(step: ToolStep) {
    val status = step.shownStatus
    val result = when {
        status == "stopped" -> "Stopped"
        step.failed -> ""
        else -> step.result.trim()
    }
    Row(verticalAlignment = Alignment.Top) {
        Icon(stepIcon(step.kind), null, tint = if (step.failed) O.warning else O.textTertiary, modifier = Modifier.padding(top = 2.dp).size(16.dp))
        Spacer(Modifier.width(8.dp))
        Column(Modifier.weight(1f)) {
            Row {
                Text(step.title.trim().ifEmpty { "Used a tool" }, style = O.sub.copy(color = O.text), modifier = Modifier.weight(1f, fill = false))
                if (result.isNotEmpty()) {
                    Spacer(Modifier.width(8.dp))
                    Text(result, style = O.foot, maxLines = 1)
                }
            }
            if (step.detail.isNotBlank()) Text(step.detail.trim(), style = O.foot, maxLines = 3, overflow = TextOverflow.Ellipsis)
            if (status == "waiting" && step.ask.isNotBlank() && step.ask.trim() != step.detail.trim()) Text(step.ask.trim(), style = O.foot, color = O.warning)
            if (step.failed && step.error.isNotBlank()) Text(step.error.trim(), style = O.foot, color = O.warning)
        }
        if (step.isActive) PulsingDot(size = 6.dp, modifier = Modifier.padding(top = 6.dp))
    }
}

@Composable
private fun SourceList(sources: List<Source>) {
    val uri = LocalUriHandler.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        sources.forEach { source ->
            val url = StepMerge.webUrl(source)
            Row(
                Modifier.fillMaxWidth().clip(O.r8).then(if (url != null) Modifier.clickable { uri.openUri(url) } else Modifier).padding(vertical = 4.dp),
            ) {
                Text("${source.n}", style = O.meta, modifier = Modifier.widthIn(min = 20.dp))
                Column(Modifier.weight(1f)) {
                    Text(source.title.ifEmpty { StepMerge.sourceName(source) }, style = O.sub.copy(color = O.text), maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(StepMerge.sourceName(source), style = O.caption, maxLines = 1)
                }
            }
        }
    }
}

/** The chips under a reply: the sources it read or cited, then "+n results". */
@Composable
private fun SourcesRow(sources: List<Source>, onMore: () -> Unit, onOpenFile: (Source) -> Unit) {
    val plan = StepMerge.chipPlan(sources)
    val uri = LocalUriHandler.current
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        plan.chips.forEach { source ->
            val url = StepMerge.webUrl(source)
            Row(
                Modifier
                    .heightIn(min = 32.dp)
                    .clip(RoundedCornerShape(16.dp))
                    .background(O.surface)
                    .border(1.dp, O.border, RoundedCornerShape(16.dp))
                    .clickable {
                        when {
                            url != null -> uri.openUri(url)
                            source.kind == "file" -> onOpenFile(source)
                            else -> onMore()
                        }
                    }
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("${source.n}", style = O.meta, color = O.accent)
                Spacer(Modifier.width(6.dp))
                Text(StepMerge.sourceName(source), style = O.foot, color = O.textSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 180.dp))
            }
        }
        if (plan.more > 0) Chip(StepMerge.moreLabel(plan.more), onClick = onMore)
    }
}

// ---------------------------------------------------------------- Council

/** The council of a reply: what it did, opened to the Magi's votes or the Triumvirate's outcome and every turn. */
@Composable
private fun CouncilCard(message: ChatMessage, record: CouncilRecord, links: Set<String>?) {
    var open by remember { mutableStateOf(false) }
    val turnChoice = remember { mutableStateMapOf<String, Boolean>() }
    val label = Council.label(message)
    val badge = Council.badge(record, label)
    Column {
        DisclosureRow(Icons.Outlined.Groups, open, { open = !open }, badge = badge) {
            if (label.live) ShimmerText(label.text, O.sub) else Text(label.text, style = O.sub, maxLines = 3)
        }
        AnimatedVisibility(open) {
            val live = Council.isLive(message)
            RuledColumn {
                if (record.style == "magi") MagiBlock(record)
                else Council.triView(record, message.steps)?.let { TriBlock(it, record, label.text) }
                record.turns.forEach { turn ->
                    val isOpen = turnChoice[turn.id] ?: (live && turn.status == "running")
                    TurnRow(turn, record, Council.turnTitle(turn, record, message.steps), live, links, isOpen) { turnChoice[turn.id] = !isOpen }
                }
                val foot = Council.footLine(record)
                if (foot.isNotEmpty()) Text(foot, style = O.foot)
            }
        }
    }
}

@Composable
private fun TurnRow(turn: CouncilTurn, record: CouncilRecord, title: String, live: Boolean, links: Set<String>?, open: Boolean, onToggle: () -> Unit) {
    val context = LocalContext.current
    val writing = turn.isActive && live
    val canOpen = turn.text.isNotEmpty() || turn.isActive
    val shownTitle = if (writing && !title.endsWith("…")) "$title…" else title
    val meta = buildList {
        add(Council.turnMeta(turn, record))
        if (turn.status in setOf("error", "skipped", "stopped") && turn.error.isNotEmpty()) add(turn.error)
        if (turn.cut) add("ran out of room")
    }.filter { it.isNotEmpty() }.joinToString(" · ")
    Column {
        Row(
            Modifier.fillMaxWidth().clip(O.r8).clickable(enabled = canOpen, onClick = onToggle).heightIn(min = 44.dp).padding(vertical = 6.dp),
            verticalAlignment = Alignment.Top,
        ) {
            TurnDot(turn.shownStatus, turn.vote == "deny", writing)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                if (writing) ShimmerText(shownTitle, O.sub.copy(color = O.text), O.text) else Text(shownTitle, style = O.sub.copy(color = O.text))
                if (meta.isNotEmpty()) Text(meta, style = O.foot, color = if (turn.status == "error") O.warning else O.textTertiary, maxLines = 3)
            }
            if (canOpen) Icon(Icons.Outlined.ChevronRight, null, tint = O.textTertiary, modifier = Modifier.size(16.dp).rotate(if (open) 90f else 0f))
        }
        if (open && canOpen) {
            Column(Modifier.padding(start = 18.dp, bottom = 6.dp)) {
                if (turn.text.isEmpty()) {
                    Text(if (turn.thinking) "Thinking…" else if (turn.status == "waiting") "Waiting for its turn…" else "Writing…", style = O.foot)
                } else {
                    MarkdownView(Council.turnMarkdown(turn.text, turn.kind), allowed = links, style = O.callout)
                    if (!turn.isActive) {
                        Row(
                            Modifier.clip(O.r8).clickable { copyToClipboard(context, turn.text) }.heightIn(min = 40.dp).padding(end = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Outlined.ContentCopy, null, tint = O.textSecondary, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("Copy", style = O.foot, color = O.textSecondary)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TurnDot(status: String, denied: Boolean, live: Boolean) {
    val m = Modifier.padding(top = 6.dp).size(8.dp)
    when (status) {
        "running" -> if (live) PulsingDot(O.accent, 8.dp, m) else Box(m.background(O.accent, CircleShape))
        "waiting" -> Box(m.border(1.5.dp, O.borderStrong, CircleShape))
        "skipped" -> Box(m.border(1.5.dp, O.textTertiary, CircleShape))
        "error", "stopped" -> Box(m.background(O.warning, CircleShape))
        else -> Box(m.background(if (denied) O.danger else O.accent, CircleShape))
    }
}

@Composable
private fun MagiBlock(record: CouncilRecord) {
    val tiles = Council.magiTiles(record)
    val result = Council.magiResult(record)
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (tiles.isNotEmpty()) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.height(IntrinsicSize.Min)) {
                tiles.forEach { tile ->
                    val voteColor = when (tile.vote) {
                        "approve" -> O.accent
                        "deny" -> O.danger
                        else -> O.textSecondary
                    }
                    val edge = when (tile.vote) {
                        "approve" -> O.accent.copy(alpha = 0.4f)
                        "deny" -> O.danger.copy(alpha = 0.45f)
                        else -> O.border
                    }
                    Column(
                        Modifier.weight(1f).fillMaxHeight().clip(O.r12).background(O.surface).border(1.dp, edge, O.r12).padding(8.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Text(tile.seat.name, style = O.sub.copy(color = O.text, fontWeight = FontWeight.SemiBold), maxLines = 1)
                        val role = listOf(tile.seat.roleLabel, tile.seat.modelText).filter { it.isNotEmpty() }.joinToString(" · ")
                        if (role.isNotEmpty()) Text(role, style = O.caption, maxLines = 2)
                        val voteText = (if (tile.vote == "approve") "✓ " else if (tile.vote == "deny") "✕ " else "") + tile.voteText
                        if (tile.status == "running" && tile.vote.isEmpty()) ShimmerText(voteText, O.foot.copy(fontWeight = FontWeight.SemiBold), voteColor)
                        else Text(voteText, style = O.foot.copy(fontWeight = FontWeight.SemiBold), color = voteColor)
                        if (tile.stakes.isNotEmpty()) Text("Stakes: ${Council.stakesWord(tile.stakes).lowercase()}", style = O.caption, color = if (tile.stakes == "critical") O.warning else O.textTertiary)
                    }
                }
            }
        }
        if (result.title.isNotEmpty()) {
            val color = when (result.result) {
                "approved" -> O.accent
                "denied" -> O.danger
                else -> O.warning
            }
            Text(
                buildAnnotatedString {
                    withStyle(androidx.compose.ui.text.SpanStyle(color = color, fontWeight = FontWeight.SemiBold)) { append(result.title) }
                    if (result.detail.isNotEmpty()) withStyle(androidx.compose.ui.text.SpanStyle(color = O.textSecondary)) { append(" · ${result.detail}") }
                },
                style = O.foot,
            )
        }
    }
}

@Composable
private fun TriBlock(view: Council.TriView, record: CouncilRecord, rowLabel: String) {
    val tierColor = when (view.tier) {
        1 -> O.warning
        2 -> O.danger
        else -> O.textSecondary
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (view.title.isNotEmpty() && view.title != rowLabel) {
            Text(view.title, style = O.sub.copy(fontWeight = FontWeight.SemiBold), color = if (view.open.isEmpty()) O.text else O.warning)
        }
        if (view.showsTier) {
            val tier = Council.tierWords(view.tier)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(tier.label, style = O.caption.copy(fontWeight = FontWeight.SemiBold), color = tierColor, modifier = Modifier.border(1.dp, tierColor.copy(alpha = 0.4f), CircleShape).padding(horizontal = 6.dp, vertical = 2.dp))
                Spacer(Modifier.width(6.dp))
                Text(tier.help, style = O.foot, color = O.textSecondary)
            }
        }
        if (view.open.isNotEmpty()) TriList("Open issues", view.open)
        if (view.questions.isNotEmpty()) TriList("Questions for you", view.questions)
        val same = Council.sameModelLine(record)
        if (same.isNotEmpty()) Text("ⓘ $same", style = O.caption)
    }
}

@Composable
private fun TriList(heading: String, items: List<String>) {
    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(heading, style = O.caption.copy(fontWeight = FontWeight.SemiBold), color = O.textSecondary)
        items.forEach { Text("•  $it", style = O.foot, color = O.text) }
    }
}

/** A source that is a project file opens its text. */
fun fileRoute(projectId: String, source: Source): Route? =
    if (source.kind == "file" && source.fileId.isNotEmpty() && projectId.isNotEmpty()) Route.FileText(projectId, source.fileId, source.title.ifEmpty { "File" }) else null

/** For SafeLink use in other files. */
fun safeWeb(url: String): String? = SafeLink.web(url)
