package com.exnihilo34.oracle.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.BuildConfig
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.Connection
import com.exnihilo34.oracle.core.Format
import com.exnihilo34.oracle.platform.UpdateState
import com.exnihilo34.oracle.ui.theme.O
import kotlinx.coroutines.launch

/** A screen on top of the chat: a back arrow, a title, and what scrolls under it. */
@Composable
fun TopScreen(title: String, onBack: () -> Unit, actions: @Composable () -> Unit = {}, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().background(O.bg).statusBarsPadding().navigationBarsPadding()) {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconAction(Icons.AutoMirrored.Outlined.ArrowBack, "Back", onClick = onBack)
            Text(title, style = O.title, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = 4.dp).semantics { heading() })
            actions()
        }
        content()
    }
}

/** A scrolling column of cards, at most 640 dp wide. */
@Composable
fun CardsColumn(content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 32.dp)) { content() }
    }
}

@Composable
fun ValueRow(title: String, value: String, valueColor: androidx.compose.ui.graphics.Color = O.textSecondary) {
    CardRow(title) {
        Text(value, style = O.sub, color = valueColor, textAlign = TextAlign.End, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 220.dp))
    }
}

@Composable
fun Footnote(text: String) {
    Text(text, style = O.foot, color = O.textTertiary, modifier = Modifier.padding(start = 4.dp, top = 8.dp, end = 4.dp))
}

@Composable
fun SettingsScreen(app: OracleApp, nav: Nav) {
    val session = app.session
    val state by session.state.collectAsState()
    val update by app.updater.state.collectAsState()
    val scope = rememberCoroutineScope()
    var signingOut by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { session.loadModels() }
    val status = state.status

    TopScreen("Settings", onBack = { nav.pop() }) {
        CardsColumn {
            SectionHeading("Connection")
            Card {
                ValueRow("Server", session.serverAddress)
                Divider()
                ValueRow("This device", session.deviceName.ifEmpty { "This phone" })
                Divider()
                val (text, color) = when (state.connection) {
                    Connection.ONLINE -> "Connected" to O.accent
                    Connection.RECONNECTING -> "Reconnecting…" to O.warning
                    Connection.CONNECTING -> "Connecting…" to O.warning
                }
                CardRow("Status") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        androidx.compose.foundation.layout.Box(Modifier.size(7.dp).clip(CircleShape).background(color))
                        Spacer(Modifier.width(6.dp))
                        Text(text, style = O.sub, color = O.textSecondary)
                    }
                }
            }

            SectionHeading("Models")
            Card {
                when {
                    state.modelsError != null && state.models.isEmpty() -> Column(Modifier.padding(14.dp)) {
                        Text(state.modelsError.orEmpty(), style = O.sub, color = O.danger)
                        Spacer(Modifier.height(8.dp))
                        QuietButton("Try again") { scope.launch { session.loadModels() } }
                    }
                    state.models.isEmpty() -> Text(
                        if (state.modelsLoaded) "No models on your PC yet. On your PC, open Oracle → Settings → Models → Download." else "Loading models…",
                        style = O.sub, modifier = Modifier.padding(14.dp),
                    )
                    else -> state.modelRows.forEachIndexed { i, model ->
                        if (i > 0) Divider()
                        val current = model.id == state.currentModelId
                        CardRow(
                            model.displayName,
                            titleColor = if (model.usable) O.text else O.textTertiary,
                            detail = listOf(
                                Format.modelDetail(model),
                                when (model.state) { "loaded" -> "Loaded"; "loading" -> "Loading ${Format.percent(model.progress)}"; else -> "" },
                                model.problem.ifEmpty { model.fitText },
                            ).filter { it.isNotEmpty() }.joinToString(" · "),
                            onClick = if (model.usable && !current) ({ scope.launch { session.selectModel(model) } }) else null,
                        ) {
                            if (model.state == "loaded") {
                                QuietButton("Unload", color = O.textSecondary) { scope.launch { session.unloadModel() } }
                            } else if (current) {
                                PulsingDot(O.accent, 7.dp)
                            }
                        }
                    }
                }
            }
            Footnote("Unloading frees your PC's graphics memory, for example before playing a game. Oracle loads the model again when you send a message.")

            SectionHeading("Your PC")
            Card {
                ValueRow("Hardware", status?.hardwareText?.ifEmpty { null } ?: "Unknown")
                status?.engine?.version?.takeIf { it.isNotEmpty() }?.let {
                    Divider()
                    ValueRow("llama.cpp", it)
                }
                status?.appVersion?.takeIf { it.isNotEmpty() }?.let {
                    Divider()
                    ValueRow("Oracle on your PC", it)
                }
                status?.appUpdate?.summary?.takeIf { it.isNotEmpty() }?.let {
                    Divider()
                    Text(it, style = O.foot, color = O.textSecondary, modifier = Modifier.padding(14.dp))
                }
            }

            SectionHeading("Updates for this app")
            UpdatesCard(app, update)

            SectionHeading("About")
            Card {
                Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    LogoMark(28.dp)
                    Spacer(Modifier.width(12.dp))
                    Column {
                        Text("Oracle for Android", style = O.callout)
                        Text("Private AI that runs on your own PC.", style = O.foot, color = O.textSecondary)
                    }
                }
                Divider()
                ValueRow("App version", BuildConfig.VERSION_NAME)
            }

            Spacer(Modifier.height(20.dp))
            Card { CardRow("Sign out", titleColor = O.danger, onClick = { signingOut = true }) }
            Footnote("Signing out removes this phone from Oracle. Your chats stay on your PC.")
        }
    }
    if (signingOut) {
        AlertDialog(
            onDismissRequest = { signingOut = false },
            containerColor = O.surfaceRaised,
            title = { Text("Sign out?") },
            text = { Text("This phone will be removed from Oracle on your PC. To connect again you'll need a new pairing code.", style = O.sub) },
            confirmButton = {
                TextButton(onClick = {
                    signingOut = false
                    nav.clear()
                    scope.launch { session.signOut() }
                }) { Text("Sign out", color = O.danger) }
            },
            dismissButton = { TextButton(onClick = { signingOut = false }) { Text("Cancel", color = O.textSecondary) } },
        )
    }
}

/** This app's own updates from GitHub: how they install, and the newest version. */
@Composable
private fun UpdatesCard(app: OracleApp, update: UpdateState) {
    val updater = app.updater
    val modes = listOf(
        "auto" to "Install by itself (recommended)",
        "ask" to "Ask before installing",
        "off" to "Don't check",
    )
    Card {
        val line = when (update.phase) {
            UpdateState.Phase.CHECKING -> "Checking for updates…"
            UpdateState.Phase.UP_TO_DATE -> "Oracle is up to date."
            UpdateState.Phase.AVAILABLE -> "Version ${update.release?.version} is available."
            UpdateState.Phase.DOWNLOADING -> "Downloading version ${update.release?.version}… ${Format.percent(update.progress)}"
            UpdateState.Phase.READY -> "Version ${update.release?.version} is ready to install."
            UpdateState.Phase.INSTALLING -> "Installing…"
            UpdateState.Phase.FAILED -> update.message.ifEmpty { "The update check didn't work. Try again later." }
            UpdateState.Phase.IDLE -> if (update.lastCheck > 0) "Last checked ${Format.ago(update.lastCheck)}." else "Oracle checks GitHub for a new version a few times a day."
        }
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(line, style = O.sub, color = if (update.phase == UpdateState.Phase.FAILED) O.danger else O.text)
            if (update.phase == UpdateState.Phase.DOWNLOADING) ProgressLine(update.progress, O.accent, Modifier.fillMaxWidth())
            if (update.message.isNotEmpty() && update.phase != UpdateState.Phase.FAILED) Text(update.message, style = O.foot, color = O.textSecondary)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                when (update.phase) {
                    UpdateState.Phase.AVAILABLE, UpdateState.Phase.READY -> {
                        PrimaryButton("Install now") { updater.installNow() }
                        QuietButton("Skip this version", color = O.textSecondary) { updater.skip() }
                    }
                    UpdateState.Phase.CHECKING, UpdateState.Phase.DOWNLOADING, UpdateState.Phase.INSTALLING -> {}
                    else -> QuietButton("Check now") { updater.check(userAsked = true) }
                }
            }
            if (!updater.canInstall()) {
                Text(
                    "To install updates, allow Oracle to install apps: tap below, then switch on \"Allow from this source\".",
                    style = O.foot, color = O.warning,
                )
                QuietButton("Allow installing updates") { updater.openInstallPermission() }
            }
        }
        Divider()
        modes.forEach { (mode, label) ->
            ChoiceRow(label, "", chosen = update.mode == mode) { updater.setMode(mode) }
        }
    }
    Footnote("Updates come only from this app's releases on GitHub and must carry the same signature as the app you have.")
}
