@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class, androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.exnihilo34.oracle.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Menu
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDrawerState
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ChatController
import com.exnihilo34.oracle.core.Connection
import com.exnihilo34.oracle.core.Features
import com.exnihilo34.oracle.core.ProjectText
import com.exnihilo34.oracle.core.Session
import com.exnihilo34.oracle.core.StatusSummary
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.launch

const val SCREEN_BANNER = "Oracle is controlling the PC."
const val SCREEN_COMPOSER_LINE = "Oracle is controlling the PC. You can send again when it has finished."

fun toneColor(tone: StatusSummary.Tone) = when (tone) {
    StatusSummary.Tone.READY -> O.accent
    StatusSummary.Tone.BUSY -> O.warning
    StatusSummary.Tone.PROBLEM -> O.danger
    StatusSummary.Tone.IDLE -> O.textTertiary
}

/** The chat screen with its drawer. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MainScreen(app: OracleApp, nav: Nav) {
    val session = app.session
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val chat by session.chat.collectAsState()
    var ask by remember { mutableStateOf<ChatAsk?>(null) }
    val wide = LocalConfiguration.current.screenWidthDp >= 840
    val keyboard = LocalSoftwareKeyboardController.current
    val focus = LocalFocusManager.current
    // Opening the chats puts the keyboard away, so it never covers the bottom of the drawer.
    LaunchedEffect(drawer.targetValue) {
        if (drawer.targetValue == DrawerValue.Open) {
            focus.clearFocus()
            keyboard?.hide()
        }
    }

    val sidebar: @Composable () -> Unit = {
        Sidebar(app, onClose = { scope.launch { drawer.close() } }, onAsk = { ask = it }, nav = nav)
    }
    if (wide) {
        // A Pixel Fold or tablet: the chats stay beside the chat.
        Row(Modifier.fillMaxSize()) {
            Box(Modifier.width(300.dp)) { sidebar() }
            Box(Modifier.fillMaxHeight().width(1.dp).background(O.border))
            ChatPane(app, chat, nav, onMenu = null)
        }
    } else {
        ModalNavigationDrawer(
            drawerState = drawer,
            drawerContent = {
                ModalDrawerSheet(drawerContainerColor = O.sidebar, drawerShape = androidx.compose.foundation.shape.RoundedCornerShape(topEnd = 16.dp, bottomEnd = 16.dp), modifier = Modifier.widthIn(max = 320.dp)) {
                    sidebar()
                }
            },
        ) {
            ChatPane(app, chat, nav, onMenu = { scope.launch { drawer.open() } })
        }
    }
    ChatAskDialogs(app, ask) { ask = null }
}

@Composable
private fun ChatPane(app: OracleApp, chat: ChatController, nav: Nav, onMenu: (() -> Unit)?) {
    val session = app.session
    val state by session.state.collectAsState()
    val chatState by chat.state.collectAsState()
    val talk by app.talk.state.collectAsState()
    val summary = Session.summary(state)
    val draft = remember(chatState.viewId) { Draft() }
    val scope = rememberCoroutineScope()

    Box(Modifier.fillMaxSize().background(O.bg)) {
        Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding()) {
            // Top bar.
            Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                if (onMenu != null) IconAction(Icons.Outlined.Menu, "Chats", onClick = onMenu) else Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f).padding(horizontal = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    val title = if (chatState.isEmpty) "" else chatState.displayTitle
                    if (title.isNotEmpty()) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            if (chatState.starred) {
                                Icon(Icons.Outlined.Star, null, tint = O.textTertiary, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(4.dp))
                            }
                            Text(title, style = O.title.copy(fontSize = O.callout.fontSize), maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.semantics { heading() })
                        }
                    } else {
                        BrandLockup()
                    }
                    if (!summary.isQuiet) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(6.dp).clip(androidx.compose.foundation.shape.CircleShape).background(toneColor(summary.tone)))
                            Spacer(Modifier.width(6.dp))
                            Text(summary.text, style = O.caption, color = O.textSecondary, maxLines = 1)
                        }
                    }
                    session.projectName(chatState.projectId)?.let { name ->
                        Row(
                            Modifier.clip(O.r8).clickable { nav.push(Route.Project(chatState.projectId)) }.padding(horizontal = 6.dp, vertical = 2.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Outlined.Folder, null, tint = O.textTertiary, modifier = Modifier.size(12.dp))
                            Spacer(Modifier.width(4.dp))
                            Text(name, style = O.caption, maxLines = 1)
                        }
                    }
                }
                IconAction(Icons.Outlined.Edit, "New chat") { session.newChat(chatState.projectId.takeIf { chatState.isEmpty }.orEmpty()) }
            }
            AnimatedVisibility(state.connection == Connection.RECONNECTING) {
                Banner("Reconnecting to your PC…", O.warning)
            }
            AnimatedVisibility(session.screenActive) {
                Banner(SCREEN_BANNER, O.warning, action = "Stop") { scope.launch { session.stopScreen() } }
            }
            Box(Modifier.weight(1f)) {
                if (chatState.isEmpty) {
                    EmptyChat(app, chatState.projectId, draft)
                } else {
                    Conversation(app, chat, nav)
                }
            }
            if (chatState.kind == "thread" && chatState.threadQuestion.isNotEmpty() && !chatState.isGenerating) {
                ThreadQuestion(chatState.threadQuestion, chatState.threadOptions) { answer -> scope.launch { chat.answerThread(answer) } }
            }
            Composer(app, chat, draft)
        }
        if (talk.active) TalkPanel(app)
    }
}

@Composable
fun Banner(text: String, color: androidx.compose.ui.graphics.Color, action: String? = null, onAction: () -> Unit = {}) {
    Row(
        Modifier.fillMaxWidth().background(color.copy(alpha = 0.1f)).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PulsingDot(color, 7.dp)
        Spacer(Modifier.width(10.dp))
        Text(text, style = O.sub, color = O.text, modifier = Modifier.weight(1f))
        if (action != null) {
            Text(action, style = O.callout, color = color, modifier = Modifier.clip(O.r8).clickable(onClick = onAction).padding(horizontal = 10.dp, vertical = 6.dp))
        }
    }
}

@Composable
private fun ThreadQuestion(question: String, options: List<String>, onAnswer: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clip(O.r12).background(O.surface).padding(12.dp)) {
        Text("This thread asks", style = O.caption)
        Text(question, style = O.callout)
        if (options.isNotEmpty()) {
            Spacer(Modifier.size(8.dp))
            androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                options.forEach { option -> Chip(option) { onAnswer(option) } }
            }
        }
    }
}

/** A new chat: the mark, a greeting that resolves from glyphs, and suggestions. */
@Composable
private fun EmptyChat(app: OracleApp, projectId: String, draft: Draft) {
    val settings by app.session.settings.collectAsState()
    val greeting = remember(settings.userName) { app.session.greeting() }
    val suggestions = listOf(
        Triple("Explain a concept", Icons.Outlined.Edit, "Explain this in simple terms: "),
        Triple("Write code", Icons.Outlined.Edit, "Write code that "),
        Triple("Summarize text", Icons.Outlined.Edit, "Summarize this text:\n\n"),
        Triple("Brainstorm ideas", Icons.Outlined.Edit, "Brainstorm ideas for "),
    )
    Column(
        Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        LogoMark(28.dp)
        Spacer(Modifier.size(16.dp))
        DecodeText(greeting)
        app.session.projectName(projectId)?.let { name ->
            Spacer(Modifier.size(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Folder, null, tint = O.textTertiary, modifier = Modifier.size(14.dp))
                Spacer(Modifier.width(6.dp))
                Text(name, style = O.sub)
            }
        }
        Spacer(Modifier.size(24.dp))
        androidx.compose.foundation.layout.FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            suggestions.forEach { (label, _, prompt) ->
                Chip(label) { draft.text = prompt; draft.focusRequests++ }
            }
        }
    }
}

/** The greeting: letters resolve from random glyphs, left to right, in about 450 ms. */
@Composable
private fun DecodeText(text: String) {
    val glyphs = "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜ0123456789"
    val motion = motionOn()
    var elapsed by remember(text) { mutableStateOf(if (motion) 0L else 450L) }
    LaunchedEffect(text) {
        if (!motion) return@LaunchedEffect
        val start = androidx.compose.runtime.withFrameMillis { it }
        while (elapsed < 450) {
            androidx.compose.runtime.withFrameMillis { elapsed = it - start }
        }
    }
    val progress = (elapsed / 450f).coerceIn(0f, 1f)
    val revealed = (text.length * progress).toInt()
    val tick = (elapsed * 30 / 1000).toInt()
    val shown = androidx.compose.ui.text.buildAnnotatedString {
        append(text.take(revealed))
        withStyle(androidx.compose.ui.text.SpanStyle(color = O.textTertiary, fontFamily = O.mono)) {
            for (i in revealed until text.length) append(if (text[i] == ' ') ' ' else glyphs[(i * 7 + tick * 13) % glyphs.length])
        }
    }
    Text(
        shown, style = O.largeTitle, textAlign = androidx.compose.ui.text.style.TextAlign.Center,
        modifier = Modifier.semantics { heading(); contentDescription = text },
    )
}

/** What is typed in the message box (kept per chat on screen). */
class Draft {
    var text by mutableStateOf("")
    var images by mutableStateOf(listOf<String>())
    var focusRequests by mutableStateOf(0)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ChatAskDialogs(app: OracleApp, ask: ChatAsk?, dismiss: () -> Unit) {
    val session = app.session
    val scope = rememberCoroutineScope()
    when (ask) {
        is ChatAsk.Rename -> {
            var text by remember(ask) { mutableStateOf(if (ask.chat.title == "New chat") "" else ask.chat.title) }
            AlertDialog(
                onDismissRequest = dismiss,
                containerColor = O.surfaceRaised,
                title = { Text("Rename chat") },
                text = {
                    Column {
                        Text("Give this chat a short, clear name.", style = O.sub)
                        Spacer(Modifier.size(12.dp))
                        OutlinedTextField(text, { text = it }, singleLine = true, colors = oracleFieldColors(), shape = O.r12)
                    }
                },
                confirmButton = {
                    TextButton(onClick = { session.rename(ask.chat.id, ask.chat.title, text); dismiss() }, enabled = text.isNotBlank()) { Text("Save", color = O.accent) }
                },
                dismissButton = { TextButton(onClick = dismiss) { Text("Cancel", color = O.textSecondary) } },
            )
        }
        is ChatAsk.Delete -> AlertDialog(
            onDismissRequest = dismiss,
            containerColor = O.surfaceRaised,
            title = { Text("Delete chat?") },
            text = { Text("“${ask.chat.displayTitle}” will be deleted from your PC and all your devices.", style = O.sub) },
            confirmButton = { TextButton(onClick = { session.delete(ask.chat.id); dismiss() }) { Text("Delete", color = O.danger) } },
            dismissButton = { TextButton(onClick = dismiss) { Text("Cancel", color = O.textSecondary) } },
        )
        is ChatAsk.Move -> {
            val projects by session.projects.state.collectAsState()
            ModalBottomSheet(onDismissRequest = dismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = O.surfaceRaised) {
                Column(Modifier.padding(horizontal = 16.dp).padding(bottom = 24.dp)) {
                    Text("Move “${ask.chat.displayTitle}”", style = O.title)
                    Spacer(Modifier.size(12.dp))
                    LazyColumn {
                        if (ask.chat.projectId.isNotEmpty()) {
                            item {
                                CardRow("Out of the project", detail = "It goes back to your chats") {
                                    scope.launch { session.moveChat(ask.chat.id, "") }
                                    dismiss()
                                }
                            }
                        }
                        items(projects.list.filter { it.id != ask.chat.projectId }, key = { it.id }) { project ->
                            CardRow(project.displayName, icon = Icons.Outlined.Folder, detail = project.description, onClick = {
                                scope.launch { session.moveChat(ask.chat.id, project.id) }
                                dismiss()
                            })
                        }
                        if (projects.list.isEmpty()) item { Text(ProjectText.EMPTY, style = O.sub) }
                    }
                }
            }
        }
        null -> {}
    }
}

val Session.hasProjectsNow: Boolean get() = has(Features.PROJECTS)
