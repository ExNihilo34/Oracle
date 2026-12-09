@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.exnihilo34.oracle.ui

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ChatSummary
import com.exnihilo34.oracle.core.Format
import com.exnihilo34.oracle.core.Project
import com.exnihilo34.oracle.core.ProjectFile
import com.exnihilo34.oracle.core.ProjectSummary
import com.exnihilo34.oracle.core.ProjectText
import com.exnihilo34.oracle.core.ThreadText
import com.exnihilo34.oracle.core.Upload
import com.exnihilo34.oracle.core.body
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

/** Opens a chat from a project screen: back to the chat, with it open. */
private fun openChat(app: OracleApp, nav: Nav, id: String) {
    app.session.openChat(id)
    nav.clear()
}

private fun newChatIn(app: OracleApp, nav: Nav, projectId: String) {
    app.session.newChat(projectId)
    nav.clear()
}

// ---------------------------------------------------------------- the list

@Composable
fun ProjectsScreen(app: OracleApp, nav: Nav) {
    val projects = app.session.projects
    val state by projects.state.collectAsState()
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
    var creating by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<ProjectSummary?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { projects.refreshList() }

    TopScreen("Projects", onBack = { nav.pop() }, actions = {
        IconAction(Icons.Outlined.Add, "New project") { creating = true }
    }) {
        PullToRefreshBox(
            isRefreshing = refreshing,
            onRefresh = { scope.launch { refreshing = true; projects.refreshList(); refreshing = false } },
            modifier = Modifier.fillMaxSize(),
        ) {
            LazyColumn(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
                item {
                    Column(Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = 16.dp)) {
                        OutlinedTextField(
                            query, { query = it }, singleLine = true,
                            placeholder = { Text("Search projects", color = O.textTertiary) },
                            leadingIcon = { Icon(Icons.Outlined.Search, null, tint = O.textTertiary) },
                            colors = oracleFieldColors(), shape = O.r12,
                            modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
                        )
                    }
                }
                val shown = ProjectText.filter(state.list, query).sortedWith(compareByDescending<ProjectSummary> { it.starred }.thenByDescending { it.updatedAt ?: 0 })
                when {
                    state.unavailable -> item { EmptyNote("Projects need Oracle 2.0 or newer on your PC.") }
                    !state.listLoaded && state.listError == null -> item { Box(Modifier.padding(32.dp)) { PulsingDot(O.accent, 8.dp) } }
                    state.listError != null && state.list.isEmpty() -> item {
                        Column(Modifier.padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(state.listError.orEmpty(), style = O.sub)
                            Spacer(Modifier.height(10.dp))
                            QuietButton("Try again") { scope.launch { projects.retryList() } }
                        }
                    }
                    state.list.isEmpty() -> item {
                        Column(Modifier.padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(Icons.Outlined.Folder, null, tint = O.textTertiary, modifier = Modifier.size(32.dp))
                            Spacer(Modifier.height(12.dp))
                            Text(ProjectText.EMPTY, style = O.sub, color = O.textSecondary)
                            Spacer(Modifier.height(16.dp))
                            PrimaryButton("New project") { creating = true }
                        }
                    }
                    shown.isEmpty() -> item { EmptyNote(ProjectText.noMatch(query)) }
                    else -> items(shown, key = { it.id }) { project ->
                        ProjectListRow(
                            project,
                            onOpen = { nav.push(Route.Project(project.id)) },
                            onStar = { scope.launch { projects.patch(project.id, body("starred" to !project.starred)) } },
                            onDelete = { deleting = project },
                        )
                    }
                }
            }
        }
    }
    if (creating) {
        CreateProjectDialog(onDismiss = { creating = false }) { name, description ->
            creating = false
            scope.launch { projects.create(name, description)?.let { nav.push(Route.Project(it.id)) } }
        }
    }
    deleting?.let { project ->
        DeleteProjectDialog(project, onDismiss = { deleting = null }) { withChats ->
            deleting = null
            projects.delete(project, withChats)
        }
    }
}

@Composable
private fun EmptyNote(text: String) {
    Text(text, style = O.sub, color = O.textSecondary, modifier = Modifier.padding(32.dp))
}

@Composable
private fun ProjectListRow(project: ProjectSummary, onOpen: () -> Unit, onStar: () -> Unit, onDelete: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    Row(
        Modifier
            .widthIn(max = 640.dp)
            .fillMaxWidth()
            .clickable(onClick = onOpen)
            .padding(start = 20.dp, end = 8.dp, top = 12.dp, bottom = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Outlined.Folder, null, tint = O.textSecondary, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(project.displayName, style = O.callout, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                if (project.starred) {
                    Spacer(Modifier.width(6.dp))
                    Icon(Icons.Outlined.Star, "Starred", tint = O.textTertiary, modifier = Modifier.size(14.dp))
                }
            }
            if (project.description.isNotBlank()) Text(project.description, style = O.foot, color = O.textSecondary, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(ProjectText.metaLine(project.files, project.chats, Format.ago(project.updatedAt)), style = O.caption, color = O.textTertiary)
        }
        Box {
            IconAction(Icons.Outlined.MoreVert, "More for ${project.displayName}") { menu = true }
            DropdownMenu(menu, { menu = false }, containerColor = O.surfaceRaised) {
                MenuItem(if (project.starred) "Unstar" else "Star", if (project.starred) Icons.Outlined.StarOutline else Icons.Outlined.Star) { menu = false; onStar() }
                MenuItem("Delete", Icons.Outlined.Delete, O.danger) { menu = false; onDelete() }
            }
        }
    }
}

@Composable
private fun CreateProjectDialog(onDismiss: () -> Unit, onCreate: (String, String) -> Unit) {
    var name by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = O.surfaceRaised,
        title = { Text("New project") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(name, { name = it }, singleLine = true, label = { Text("Name") }, colors = oracleFieldColors(), shape = O.r12)
                OutlinedTextField(description, { description = it }, label = { Text(ProjectText.DESCRIPTION_LABEL) }, maxLines = 4, colors = oracleFieldColors(), shape = O.r12)
                Text(ProjectText.DESCRIPTION_HELP, style = O.foot, color = O.textTertiary)
            }
        },
        confirmButton = { TextButton(onClick = { onCreate(name, description) }, enabled = name.isNotBlank()) { Text("Create", color = O.accent) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = O.textSecondary) } },
    )
}

@Composable
private fun DeleteProjectDialog(project: ProjectSummary, onDismiss: () -> Unit, onDelete: (Boolean) -> Unit) {
    var withChats by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = O.surfaceRaised,
        title = { Text("Delete “${project.displayName}”?") },
        text = {
            Column {
                Text("Its instructions and files are deleted. You can undo this for 10 seconds.", style = O.sub)
                if (project.chats > 0) {
                    Spacer(Modifier.height(10.dp))
                    ChoiceRow("Keep its chats", "They move to your chats", chosen = !withChats) { withChats = false }
                    ChoiceRow("Delete its chats too", ProjectText.plural(project.chats, "chat"), chosen = withChats) { withChats = true }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onDelete(withChats) }) { Text("Delete", color = O.danger) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = O.textSecondary) } },
    )
}

// ---------------------------------------------------------------- one project

/** Copies a picked document into the app's cache so it can be sent in pieces. */
private suspend fun copyPicked(context: Context, uri: Uri, cache: File): Triple<String, File?, Long> = withContext(Dispatchers.IO) {
    var name = "file"
    var size = -1L
    try {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                c.getString(0)?.let { name = it }
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        if (size == 0L || size > ProjectText.MAX_FILE_BYTES) return@withContext Triple(name, null, size)
        val dir = File(cache, "pick-" + UUID.randomUUID()).apply { mkdirs() }
        val target = File(dir, name.replace('/', '_'))
        context.contentResolver.openInputStream(uri)?.use { input -> target.outputStream().use { input.copyTo(it) } }
            ?: return@withContext Triple(name, null, size)
        Triple(name, target, if (size < 0) target.length() else size)
    } catch (e: Exception) {
        Triple(name, null, size)
    }
}

@Composable
fun ProjectScreen(app: OracleApp, nav: Nav, id: String) {
    val session = app.session
    val projects = session.projects
    val state by projects.state.collectAsState()
    val sessionState by session.state.collectAsState()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var renaming by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<ProjectSummary?>(null) }
    var removing by remember { mutableStateOf<ProjectFile?>(null) }
    var menu by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }

    DisposableEffect(id) {
        projects.open(id)
        onDispose { projects.close(id) }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        scope.launch {
            for (uri in uris) {
                val (name, copy, size) = copyPicked(context, uri, projects.cacheDir)
                projects.addFile(id, name, copy, size)
            }
        }
    }
    val project = state.project?.takeIf { it.id == id }
    val summary = state.list.firstOrNull { it.id == id }
    val title = project?.displayName ?: summary?.displayName ?: "Project"
    val gone = state.isGone && state.openId == id

    TopScreen(title, onBack = { nav.pop() }, actions = {
        if (project != null && !gone) {
            IconAction(Icons.Outlined.Edit, "New chat in this project") { newChatIn(app, nav, id) }
            Box {
                IconAction(Icons.Outlined.MoreVert, "More") { menu = true }
                DropdownMenu(menu, { menu = false }, containerColor = O.surfaceRaised) {
                    MenuItem(if (project.starred) "Unstar" else "Star", if (project.starred) Icons.Outlined.StarOutline else Icons.Outlined.Star) {
                        menu = false
                        scope.launch { projects.patch(id, body("starred" to !project.starred)) }
                    }
                    MenuItem("Rename", Icons.Outlined.Edit) { menu = false; renaming = true }
                    MenuItem("Delete", Icons.Outlined.Delete, O.danger) {
                        menu = false
                        deleting = summary ?: ProjectSummary(id, project.name, project.description, project.starred, project.updatedAt, project.files.size, project.chats)
                    }
                }
            }
        }
    }) {
        when {
            gone -> Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                Text(ProjectText.GONE, style = O.sub)
                Spacer(Modifier.height(12.dp))
                QuietButton("Back to Projects") { nav.pop() }
            }
            project != null -> PullToRefreshBox(
                isRefreshing = refreshing,
                onRefresh = { scope.launch { refreshing = true; projects.load(); session.refreshChats(); refreshing = false } },
                modifier = Modifier.fillMaxSize(),
            ) {
                CardsColumn {
                    ProjectBody(app, nav, project, sessionState.chats.filter { it.projectId == id && !projects.hidesChat(it.id) }, state.uploads.filter { it.projectId == id },
                        onAdd = { pick.launch(arrayOf("*/*")) }, onRemove = { removing = it })
                }
            }
            state.loadError != null && state.openId == id -> Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Couldn't open this project", style = O.title)
                Spacer(Modifier.height(6.dp))
                Text(state.loadError.orEmpty(), style = O.sub)
                Spacer(Modifier.height(12.dp))
                QuietButton("Try again") { scope.launch { projects.load() } }
            }
            else -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { PulsingDot(O.accent, 8.dp) }
        }
    }
    if (renaming && project != null) {
        var text by remember { mutableStateOf(project.name) }
        AlertDialog(
            onDismissRequest = { renaming = false },
            containerColor = O.surfaceRaised,
            title = { Text("Rename project") },
            text = { OutlinedTextField(text, { text = it }, singleLine = true, colors = oracleFieldColors(), shape = O.r12) },
            confirmButton = {
                TextButton(onClick = { renaming = false; scope.launch { projects.patch(id, body("name" to text.trim())) } }, enabled = text.isNotBlank()) { Text("Save", color = O.accent) }
            },
            dismissButton = { TextButton(onClick = { renaming = false }) { Text("Cancel", color = O.textSecondary) } },
        )
    }
    deleting?.let { p ->
        DeleteProjectDialog(p, onDismiss = { deleting = null }) { withChats ->
            deleting = null
            projects.delete(p, withChats) { nav.pop() }
        }
    }
    removing?.let { file ->
        AlertDialog(
            onDismissRequest = { removing = null },
            containerColor = O.surfaceRaised,
            title = { Text("Remove “${file.displayName}”?") },
            text = { Text("The model won't read it any more. The file on your phone isn't touched.", style = O.sub) },
            confirmButton = { TextButton(onClick = { removing = null; scope.launch { projects.deleteFile(file) } }) { Text("Remove", color = O.danger) } },
            dismissButton = { TextButton(onClick = { removing = null }) { Text("Cancel", color = O.textSecondary) } },
        )
    }
}

@Composable
private fun ProjectBody(
    app: OracleApp,
    nav: Nav,
    project: Project,
    chats: List<ChatSummary>,
    uploads: List<Upload>,
    onAdd: () -> Unit,
    onRemove: (ProjectFile) -> Unit,
) {
    val projects = app.session.projects
    Spacer(Modifier.height(4.dp))
    if (project.description.isNotBlank()) {
        Text(project.description.trim(), style = O.sub, color = O.textSecondary, modifier = Modifier.padding(horizontal = 4.dp, vertical = 6.dp))
    }
    Card { CardRow(ProjectText.PLACEHOLDER, icon = Icons.Outlined.Edit, onClick = { newChatIn(app, nav, project.id) }) }

    val own = chats.filter { it.kind == "project-chat" }
    val threads = chats.filter { it.kind == "thread" }
    if (own.isNotEmpty() || threads.isNotEmpty()) {
        SectionHeading("Project chat and threads")
        Card {
            (own + threads).forEachIndexed { i, chat ->
                if (i > 0) Divider()
                CardRow(
                    if (chat.kind == "project-chat") "Project chat" else chat.displayTitle,
                    detail = if (chat.kind == "thread") ThreadText.label(chat.threadState) else "Starts threads and gets their reports",
                    onClick = { openChat(app, nav, chat.id) },
                ) { if (chat.generating) PulsingDot(O.accent, 6.dp) }
            }
        }
    }

    SectionHeading("Chats")
    Card {
        val plain = chats.filter { it.isPlain }
        if (plain.isEmpty()) {
            Text(ProjectText.NO_CHATS, style = O.sub, color = O.textSecondary, modifier = Modifier.padding(14.dp))
        } else {
            plain.forEachIndexed { i, chat ->
                if (i > 0) Divider()
                CardRow(chat.displayTitle, detail = Format.ago(chat.updatedAt), onClick = { openChat(app, nav, chat.id) }) {
                    if (chat.generating) PulsingDot(O.accent, 6.dp)
                }
            }
        }
    }

    SectionHeading("Instructions")
    Card {
        val preview = ProjectText.instructionsPreview(project.instructions)
        if (preview.isEmpty()) {
            CardRow(ProjectText.ADD_INSTRUCTIONS, detail = ProjectText.INSTRUCTIONS_HELP, onClick = { nav.push(Route.Instructions(project.id)) })
        } else {
            CardRow(preview, onClick = { nav.push(Route.Instructions(project.id)) })
        }
    }

    SectionHeading("Files")
    Card {
        ProjectText.capacity(project.knowledge, project.files)?.let { cap ->
            Column(Modifier.padding(14.dp)) {
                Text(cap.text, style = O.foot, color = if (cap.warn) O.warning else O.textSecondary)
                if (cap.bar) {
                    Spacer(Modifier.height(6.dp))
                    ProgressLine(cap.fill, if (cap.warn) O.warning else O.accent, Modifier.fillMaxWidth())
                }
            }
            Divider()
        }
        if (project.files.isEmpty() && uploads.isEmpty()) {
            Text(ProjectText.NO_FILES, style = O.sub, color = O.textSecondary, modifier = Modifier.padding(14.dp))
        }
        project.files.forEach { file ->
            val line = ProjectText.fileLine(file)
            CardRow(
                file.displayName, icon = Icons.Outlined.Description,
                detail = line.text,
                onClick = if (file.status == "ready") ({ nav.push(Route.FileText(project.id, file.id, file.displayName)) }) else null,
            ) {
                if (file.status == "processing") PulsingDot(O.warning, 6.dp)
                IconAction(Icons.Outlined.Close, "Remove ${file.displayName}", size = 16.dp) { onRemove(file) }
            }
            Divider()
        }
        uploads.forEach { upload ->
            CardRow(
                upload.name, icon = Icons.Outlined.Description, detail = upload.statusText,
                titleColor = if (upload.phase == Upload.Phase.REFUSED) O.textTertiary else O.text,
            ) {
                if (upload.phase == Upload.Phase.INTERRUPTED) IconAction(Icons.Outlined.Refresh, "Try again", size = 16.dp) { projects.retryUpload(upload.id) }
                IconAction(Icons.Outlined.Close, if (upload.phase == Upload.Phase.UPLOADING) "Stop uploading" else "Remove", size = 16.dp) { projects.cancelUpload(upload.id) }
            }
            if (upload.phase == Upload.Phase.UPLOADING) ProgressLine(upload.progress, O.accent, Modifier.fillMaxWidth().padding(horizontal = 14.dp))
            Divider()
        }
        CardRow("Add files", icon = Icons.Outlined.Add, titleColor = O.accent, onClick = onAdd)
    }
    Footnote("PDF, Word, PowerPoint, Excel, EPUB, HTML and text files, up to 20 MB each. They are kept on your PC.")
}

// ---------------------------------------------------------------- instructions and file text

@Composable
fun InstructionsScreen(app: OracleApp, nav: Nav, id: String) {
    val projects = app.session.projects
    val state by projects.state.collectAsState()
    val scope = rememberCoroutineScope()
    val project = state.project?.takeIf { it.id == id }
    var text by remember(project?.id) { mutableStateOf(project?.instructions.orEmpty()) }
    var saving by remember { mutableStateOf(false) }
    val changed = project != null && text != project.instructions
    TopScreen("Instructions", onBack = { nav.pop() }, actions = {
        TextButton(
            onClick = {
                saving = true
                scope.launch {
                    if (projects.setInstructions(text)) nav.pop()
                    saving = false
                }
            },
            enabled = changed && !saving,
        ) { Text("Save", color = if (changed && !saving) O.accent else O.textTertiary) }
    }) {
        Column(Modifier.fillMaxSize().imePadding().padding(16.dp)) {
            Text(ProjectText.INSTRUCTIONS_HELP, style = O.sub, color = O.textSecondary)
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(
                text, { text = it },
                placeholder = { Text("For example: Answer as a patient tutor. Use British spelling.", color = O.textTertiary) },
                colors = oracleFieldColors(), shape = O.r12,
                modifier = Modifier.fillMaxWidth().weight(1f).heightIn(min = 200.dp),
            )
        }
    }
}

@Composable
fun FileTextScreen(app: OracleApp, nav: Nav, route: Route.FileText) {
    val projects = app.session.projects
    val scope = rememberCoroutineScope()
    val pages = remember(route) { mutableStateListOf<String>() }
    var next by remember(route) { mutableStateOf(0) }
    var total by remember(route) { mutableStateOf(-1) }
    var error by remember(route) { mutableStateOf<String?>(null) }
    var loading by remember(route) { mutableStateOf(false) }
    val list = rememberLazyListState()

    suspend fun more() {
        if (loading || (total >= 0 && next >= total)) return
        loading = true
        try {
            val page = projects.text(route.projectId, route.fileId, next)
            pages.add(page.text)
            next = page.offset + page.text.length
            total = page.total
            error = null
        } catch (e: Exception) {
            error = if (e.message?.contains("404") == true) ProjectText.FILE_GONE else (app.session.report(e, toast = false) ?: "Couldn't read this file.")
        } finally {
            loading = false
        }
    }
    LaunchedEffect(route) { more() }
    LaunchedEffect(list) {
        snapshotFlow { list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 }.collect { last ->
            if (last >= pages.size - 1 && pages.isNotEmpty()) more()
        }
    }
    TopScreen(route.name, onBack = { nav.pop() }) {
        LazyColumn(state = list, modifier = Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            item { Text(ProjectText.VIEW_TEXT_LINE, style = O.foot, color = O.textTertiary, modifier = Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(16.dp)) }
            items(pages.size) { i ->
                SelectionContainer {
                    Text(pages[i], style = O.code.copy(color = O.text), modifier = Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = 16.dp))
                }
            }
            item {
                Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
                    when {
                        error != null -> Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(error.orEmpty(), style = O.sub)
                            Spacer(Modifier.height(8.dp))
                            QuietButton("Try again") { scope.launch { more() } }
                        }
                        loading -> PulsingDot(O.accent, 8.dp)
                        total >= 0 && next >= total -> Text("End of the text · ${Format.number(total)} characters", style = O.caption, color = O.textTertiary)
                    }
                }
            }
        }
    }
}

