package com.exnihilo34.oracle.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.Phase
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.flow.MutableStateFlow

/** Where the app is, over the main chat screen. */
sealed class Route {
    object Settings : Route()
    object Projects : Route()
    data class Project(val id: String) : Route()
    data class Instructions(val id: String) : Route()
    data class FileText(val projectId: String, val fileId: String, val name: String) : Route()
}

/** The screens on top of the chat, last one shown. */
class Nav {
    val stack = mutableStateListOf<Route>()
    fun push(route: Route) {
        if (stack.lastOrNull() != route) stack.add(route)
    }
    fun pop() {
        if (stack.isNotEmpty()) stack.removeAt(stack.size - 1)
    }
    fun clear() = stack.clear()
    fun replaceAll(vararg routes: Route) {
        stack.clear(); stack.addAll(routes)
    }
}

@Composable
fun OracleRoot(app: OracleApp, openUpdates: MutableStateFlow<Boolean>) {
    val phase by app.session.phase.collectAsState()
    val nav = remember { Nav() }
    val wantsUpdates by openUpdates.collectAsState()
    LaunchedEffect(phase) {
        if (phase == Phase.MAIN) app.session.start() else nav.clear()
    }
    LaunchedEffect(wantsUpdates) {
        if (wantsUpdates) {
            if (phase == Phase.MAIN) nav.replaceAll(Route.Settings)
            openUpdates.value = false
        }
    }
    val covered = nav.stack.isNotEmpty() && phase == Phase.MAIN
    Box(Modifier.fillMaxSize().background(O.bg)) {
        // A screen on top hides the chat from TalkBack too.
        AnimatedContent(phase, modifier = if (covered) Modifier.clearAndSetSemantics {} else Modifier, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "phase") { shown ->
            when (shown) {
                Phase.CONNECT -> ConnectScreen(app)
                Phase.MAIN -> MainScreen(app, nav)
            }
        }
        val route = nav.stack.lastOrNull()
        if (route != null && phase == Phase.MAIN) {
            BackHandler { nav.pop() }
            Box(Modifier.fillMaxSize().background(O.bg)) {
                when (route) {
                    Route.Settings -> SettingsScreen(app, nav)
                    Route.Projects -> ProjectsScreen(app, nav)
                    is Route.Project -> ProjectScreen(app, nav, route.id)
                    is Route.Instructions -> InstructionsScreen(app, nav, route.id)
                    is Route.FileText -> FileTextScreen(app, nav, route)
                }
            }
        }
        ToastHost(app, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun ToastHost(app: OracleApp, modifier: Modifier) {
    val toast by app.session.toast.collectAsState()
    AnimatedVisibility(
        visible = toast != null,
        enter = fadeIn() + slideInVertically { it / 2 },
        exit = fadeOut() + slideOutVertically { it / 2 },
        modifier = modifier.navigationBarsPadding().imePadding().padding(bottom = 96.dp, start = 16.dp, end = 16.dp),
    ) {
        val shown = toast ?: return@AnimatedVisibility
        Row(
            Modifier
                .widthIn(max = 520.dp)
                .clip(O.r12)
                .background(O.surfaceRaised)
                .border(1.dp, O.borderStrong, O.r12)
                .clickable { app.session.dismissToast() }
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                if (shown.error) Icons.Outlined.ErrorOutline else Icons.Outlined.CheckCircle, null,
                tint = if (shown.error) O.danger else O.accent, modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.size(10.dp))
            Text(shown.text, style = O.sub, color = O.text, modifier = Modifier.weight(1f, fill = false))
            shown.actionLabel?.let { label ->
                Spacer(Modifier.size(12.dp))
                Text(
                    label, style = O.callout, color = O.accent,
                    modifier = Modifier.clip(O.r8).clickable { app.session.runToastAction() }.padding(horizontal = 8.dp, vertical = 6.dp),
                )
            }
        }
    }
}

/** Fills width helper for screens on top. */
val FullWidth = Modifier.fillMaxWidth()
