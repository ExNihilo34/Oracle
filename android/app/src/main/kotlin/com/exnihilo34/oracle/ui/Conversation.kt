package com.exnihilo34.oracle.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ChatController
import com.exnihilo34.oracle.core.LinkRule
import com.exnihilo34.oracle.core.TalkRules
import com.exnihilo34.oracle.core.TurnStart
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.launch

/**
 * The messages of the open chat. When you send, your message moves to the top and the reply grows
 * below it; the list never follows the end of the reply, so you can read while it is written.
 * "Jump to latest" takes you to the end.
 */
@Composable
fun Conversation(app: OracleApp, chat: ChatController, nav: Nav) {
    val state by chat.state.collectAsState()
    val session = app.session
    val status by session.state.collectAsState()
    val readingId by app.reader.readingId.collectAsState()
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val messages = state.messages
    val features = status.status?.features.orEmpty()
    val readShown = TalkRules.readAloudShown(features, status.status?.speech)
    val linksApply = LinkRule.applies(state.projectId, messages)
    val allowed = remember(messages, linksApply) { if (linksApply) LinkRule.allowed(messages) else null }

    val lastIndex = messages.size - 1
    val awayFromEnd by remember(lastIndex) {
        derivedStateOf {
            val info = list.layoutInfo
            val last = info.visibleItemsInfo.firstOrNull { it.index == lastIndex }
            lastIndex >= 0 && (last == null || last.offset + last.size > info.viewportEndOffset + 24)
        }
    }

    suspend fun jumpToLatest() {
        if (lastIndex < 0) return
        list.scrollToItem(lastIndex)
        val info = list.layoutInfo
        val last = info.visibleItemsInfo.firstOrNull { it.index == lastIndex } ?: return
        val overflow = last.offset + last.size - info.viewportEndOffset + 12
        if (overflow > 0) list.animateScrollBy(overflow.toFloat())
    }

    // A turn: go to it (sent here or just opened); one from another device only when at the end.
    LaunchedEffect(state.turnCount, state.viewId) {
        val anchor = state.turnAnchor ?: run {
            if (messages.isNotEmpty()) jumpToLatest()
            return@LaunchedEffect
        }
        val index = messages.indexOfFirst { it.id == anchor }
        if (index < 0) return@LaunchedEffect
        when (state.turnStart) {
            TurnStart.OPENED -> list.scrollToItem(index)
            TurnStart.HERE -> list.animateScrollToItem(index)
            TurnStart.ELSEWHERE -> if (!awayFromEnd) list.animateScrollToItem(index)
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val room = maxHeight
        if (state.isLoading && messages.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { PulsingDot(O.accent, 8.dp) }
        } else if (state.loadError != null && messages.isEmpty()) {
            Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                Text(state.loadError.orEmpty(), style = O.sub, color = O.textSecondary)
                Spacer(Modifier.height(12.dp))
                QuietButton("Try again") { scope.launch { chat.load() } }
            }
        }
        LazyColumn(
            state = list,
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            itemsIndexed(messages, key = { _, m -> m.id }) { index, message ->
                val previousModel = messages.take(index).lastOrNull { !it.isUser }?.modelName
                val isLast = index == messages.size - 1
                val row = MessageRow(
                    message = message,
                    showModelLabel = !message.isUser && message.modelName.isNotEmpty() && previousModel != null && previousModel != message.modelName,
                    isLast = isLast,
                    writing = message.pending && isLast,
                    allowedLinks = if (message.pending) allowed else null,
                    actions = chat.actions(message),
                    readAloud = readShown && !message.isUser,
                    reading = readingId == message.id,
                )
                Box(Modifier.widthIn(max = 760.dp).fillMaxWidth()) {
                    when {
                        message.isUser && message.isFromOracle -> OracleNote(message)
                        message.isUser -> UserBubble(row, chat, state.isGenerating)
                        else -> AssistantMessage(row, app, chat, state.isGenerating) { source ->
                            fileRoute(state.projectId, source)?.let { nav.push(it) }
                        }
                    }
                }
            }
            // Room below the newest turn, so your message can sit at the top while the reply grows.
            item(key = "room") {
                Spacer(Modifier.height(if (state.turnAnchor != null) (room - 160.dp).coerceAtLeast(0.dp) else 8.dp))
            }
        }
        AnimatedVisibility(
            visible = awayFromEnd && messages.isNotEmpty(),
            enter = fadeIn(), exit = fadeOut(),
            modifier = Modifier.align(Alignment.BottomCenter).padding(bottom = 12.dp),
        ) {
            Row(
                Modifier
                    .clip(O.r18)
                    .background(O.surfaceRaised)
                    .border(1.dp, O.borderStrong, O.r18)
                    .clickable { scope.launch { jumpToLatest() } }
                    .padding(horizontal = 14.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Outlined.ArrowDownward, null, tint = O.textSecondary, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Jump to latest", style = O.sub, color = O.text)
            }
        }
    }
}
