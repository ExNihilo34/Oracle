package com.exnihilo34.oracle.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.DriveFileMove
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.DriveFileRenameOutline
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material.icons.outlined.StarOutline
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ChatSummary
import com.exnihilo34.oracle.core.Features
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.launch

/** What a long press on a chat asked for. */
sealed class ChatAsk {
    data class Rename(val chat: ChatSummary) : ChatAsk()
    data class Delete(val chat: ChatSummary) : ChatAsk()
    data class Move(val chat: ChatSummary) : ChatAsk()
}

/** The drawer: new chat, search, Projects, the chats by day, and Settings. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sidebar(app: OracleApp, onClose: () -> Unit, onAsk: (ChatAsk) -> Unit, nav: Nav) {
    val session = app.session
    val state by session.state.collectAsState()
    val settings by session.settings.collectAsState()
    val chat by session.chat.collectAsState()
    val chatState by chat.state.collectAsState()
    var query by remember { mutableStateOf("") }
    var refreshing by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val sections = remember(state.chats, query) { session.chatSections(query) }
    val hasProjects = state.status?.has(Features.PROJECTS) == true && session.has(Features.PROJECTS)

    Column(Modifier.fillMaxHeight().background(O.sidebar).statusBarsPadding().navigationBarsPadding()) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            BrandLockup(Modifier.weight(1f))
            IconAction(Icons.Outlined.Edit, "New chat") {
                session.newChat()
                onClose()
            }
        }
        // Search.
        Row(
            Modifier.padding(horizontal = 12.dp).fillMaxWidth().clip(O.r12).background(O.surface).heightIn(min = 44.dp).padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Outlined.Search, null, tint = O.textTertiary, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Box(Modifier.weight(1f)) {
                if (query.isEmpty()) Text("Search chats", style = O.callout, color = O.textTertiary)
                BasicTextField(query, { query = it }, singleLine = true, textStyle = O.callout, cursorBrush = SolidColor(O.accent), modifier = Modifier.fillMaxWidth())
            }
            if (query.isNotEmpty()) IconAction(Icons.Outlined.Close, "Clear search", size = 16.dp) { query = "" }
        }
        if (hasProjects) {
            Spacer(Modifier.height(6.dp))
            DrawerItem("Projects", Icons.Outlined.Folder) {
                onClose()
                nav.push(Route.Projects)
            }
        }
        Spacer(Modifier.height(4.dp))
        PullToRefreshBox(
            isRefreshing = refreshing,
            onRefresh = {
                refreshing = true
                scope.launch {
                    session.refreshChats()
                    refreshing = false
                }
            },
            modifier = Modifier.weight(1f),
        ) {
            when {
                !state.chatsLoaded && state.chatsError != null -> Column(Modifier.fillMaxSize().padding(20.dp)) {
                    Text(state.chatsError.orEmpty(), style = O.sub)
                    Spacer(Modifier.height(12.dp))
                    QuietButton("Try again") { scope.launch { session.retryChats() } }
                }
                !state.chatsLoaded -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                    CircularProgressIndicator(Modifier.padding(24.dp).size(22.dp), color = O.textTertiary, strokeWidth = 2.dp)
                }
                sections.isEmpty() -> Box(Modifier.fillMaxSize().padding(20.dp)) {
                    Text(if (query.isEmpty()) "Your chats will appear here." else "No chats match \"$query\".", style = O.sub)
                }
                else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 12.dp)) {
                    sections.forEach { section ->
                        item(key = "h-" + section.id) {
                            Text(section.title, style = O.caption, color = O.textTertiary, modifier = Modifier.padding(start = 20.dp, top = 16.dp, bottom = 4.dp))
                        }
                        items(section.chats, key = { section.id + it.id }) { summary ->
                            ChatRow(summary, selected = summary.id == chatState.chatId, hasProjects = hasProjects, onAsk = onAsk, app = app) {
                                session.openChat(summary.id)
                                onClose()
                            }
                        }
                    }
                }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(O.border))
        Row(
            Modifier.fillMaxWidth().clickable { onClose(); nav.push(Route.Settings) }.padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val name = settings.userName.ifEmpty { session.displayName }
            Box(Modifier.size(32.dp).clip(CircleShape).background(O.accentSubtle), contentAlignment = Alignment.Center) {
                Text(name.take(1).uppercase(), style = O.callout, color = O.accent)
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(name, style = O.callout, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(sessionSummary(app), style = O.caption, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Icon(Icons.Outlined.Settings, "Settings", tint = O.textSecondary, modifier = Modifier.size(20.dp))
        }
    }
}

@Composable
private fun sessionSummary(app: OracleApp): String {
    val state by app.session.state.collectAsState()
    return com.exnihilo34.oracle.core.Session.summary(state).text
}

@Composable
private fun DrawerItem(text: String, icon: androidx.compose.ui.graphics.vector.ImageVector, onClick: () -> Unit) {
    Row(
        Modifier.padding(horizontal = 8.dp).fillMaxWidth().clip(O.r8).clickable(onClick = onClick).heightIn(min = 44.dp).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = O.textSecondary, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(12.dp))
        Text(text, style = O.callout)
    }
}

@OptIn(ExperimentalFoundationApi::class)
fun Modifier.combinedClickableCompat(onClick: () -> Unit, onLong: (() -> Unit)? = null): Modifier =
    this.combinedClickable(onClick = onClick, onLongClick = onLong)

@Composable
private fun ChatRow(summary: ChatSummary, selected: Boolean, hasProjects: Boolean, app: OracleApp, onAsk: (ChatAsk) -> Unit, onClick: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Box {
        Row(
            Modifier
                .padding(horizontal = 8.dp)
                .fillMaxWidth()
                .clip(O.r8)
                .background(if (selected) O.active else androidx.compose.ui.graphics.Color.Transparent)
                .combinedClickableCompat(onClick) { menu = true }
                .heightIn(min = 44.dp)
                .padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(summary.displayTitle, style = O.callout, color = if (selected) O.text else O.textSecondary, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            if (summary.generating) PulsingDot(size = 7.dp)
        }
        DropdownMenu(menu, onDismissRequest = { menu = false }, containerColor = O.surfaceRaised) {
            DropdownMenuItem(
                text = { Text(if (summary.starred) "Unstar" else "Star") },
                leadingIcon = { Icon(if (summary.starred) Icons.Outlined.StarOutline else Icons.Outlined.Star, null) },
                onClick = { menu = false; scope.launch { app.session.setStarred(summary.id, !summary.starred) } },
            )
            DropdownMenuItem(
                text = { Text("Rename") }, leadingIcon = { Icon(Icons.Outlined.DriveFileRenameOutline, null) },
                onClick = { menu = false; onAsk(ChatAsk.Rename(summary)) },
            )
            if (hasProjects) {
                DropdownMenuItem(
                    text = { Text(if (summary.projectId.isEmpty()) "Move to project" else "Move…") },
                    leadingIcon = { Icon(Icons.AutoMirrored.Outlined.DriveFileMove, null) },
                    onClick = { menu = false; onAsk(ChatAsk.Move(summary)) },
                )
            }
            DropdownMenuItem(
                text = { Text("Delete", color = O.danger) }, leadingIcon = { Icon(Icons.Outlined.Delete, null, tint = O.danger) },
                onClick = { menu = false; onAsk(ChatAsk.Delete(summary)) },
            )
        }
    }
}
