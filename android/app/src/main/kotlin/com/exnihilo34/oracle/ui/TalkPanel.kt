package com.exnihilo34.oracle.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.MicOff
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.TalkRules
import com.exnihilo34.oracle.core.TalkState
import com.exnihilo34.oracle.ui.theme.O

/**
 * A voice conversation over the chat: the orb in the middle grows with your voice and Oracle's,
 * the words under it, and the microphone and End buttons. Tap the orb to interrupt or send now;
 * in hold-to-talk mode, hold it while you talk.
 */
@Composable
fun TalkPanel(app: OracleApp) {
    val talk = app.talk
    val state by talk.state.collectAsState()
    BackHandler { talk.end() }
    val motion = motionOn()
    val scale by animateFloatAsState(
        if (motion) TalkRules.orbScale(state.level).toFloat() else 1f,
        animationSpec = tween(90), label = "orb",
    )
    val breathing = rememberInfiniteTransition(label = "breath")
    val breath by breathing.animateFloat(
        initialValue = 0.94f, targetValue = 1.0f,
        animationSpec = infiniteRepeatable(tween(1600), RepeatMode.Reverse), label = "breath",
    )
    val quiet = state.phase == TalkState.Phase.THINKING || state.phase == TalkState.Phase.WRITING || state.phase == TalkState.Phase.STARTING
    val orbColor = when (state.phase) {
        TalkState.Phase.PAUSED -> O.textTertiary
        TalkState.Phase.SPEAKING -> O.accent
        else -> O.accent.copy(alpha = 0.85f)
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(O.bg.copy(alpha = 0.97f))
            .pointerInput(Unit) { detectTapGestures { } },
    ) {
        Column(
            Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                BrandLockup()
                Spacer(Modifier.weight(1f))
                Text(app.session.currentModelName, style = O.caption, color = O.textTertiary, maxLines = 1)
            }
            Spacer(Modifier.weight(1f))
            val orbModifier = Modifier
                .size(200.dp)
                .scale(scale * (if (quiet && motion) breath else 1f))
                .semantics {
                    role = Role.Button
                    contentDescription = state.orbLabel
                    onClick(state.orbLabel) { talk.orbTapped(); true }
                }
                .pointerInput(state.push) {
                    detectTapGestures(
                        onPress = {
                            if (state.push) {
                                talk.holdDown()
                                tryAwaitRelease()
                                talk.holdUp()
                            }
                        },
                        onTap = { if (!state.push) talk.orbTapped() },
                    )
                }
            Box(orbModifier, contentAlignment = Alignment.Center) {
                Canvas(Modifier.fillMaxSize()) {
                    val r = size.minDimension / 2
                    drawCircle(
                        Brush.radialGradient(
                            listOf(orbColor.copy(alpha = 0.55f), orbColor.copy(alpha = 0.18f), orbColor.copy(alpha = 0.04f)),
                            center = center, radius = r,
                        ),
                        radius = r,
                    )
                    drawCircle(orbColor.copy(alpha = 0.7f), radius = r * 0.62f, style = Stroke(width = 1.5.dp.toPx()))
                    drawCircle(orbColor, radius = r * 0.34f)
                }
            }
            Spacer(Modifier.height(36.dp))
            Text(
                state.title, style = O.title, color = O.text, textAlign = TextAlign.Center,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
            Spacer(Modifier.height(8.dp))
            Text(
                state.hint, style = O.sub, color = O.textSecondary, textAlign = TextAlign.Center,
                modifier = Modifier.widthIn(max = 420.dp).heightIn(min = 40.dp),
            )
            if (state.caption.isNotEmpty() && state.hint != state.caption) {
                Spacer(Modifier.height(10.dp))
                Text(
                    state.caption, style = O.body, color = O.text, textAlign = TextAlign.Center,
                    maxLines = 4, modifier = Modifier.widthIn(max = 460.dp),
                )
            }
            Spacer(Modifier.weight(1f))
            Row(horizontalArrangement = Arrangement.spacedBy(40.dp), verticalAlignment = Alignment.CenterVertically) {
                RoundButton(
                    icon = if (state.muted) Icons.Outlined.MicOff else Icons.Outlined.Mic,
                    label = if (state.muted) TalkRules.Words.UNMUTE else TalkRules.Words.MUTE,
                    filled = state.muted,
                ) { talk.toggleMute() }
                RoundButton(icon = Icons.Outlined.Close, label = TalkRules.Words.END, filled = false, danger = true) { talk.end() }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
private fun RoundButton(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, filled: Boolean, danger: Boolean = false, onClick: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier
                .size(60.dp)
                .clip(CircleShape)
                .background(if (filled) O.text else O.surfaceRaised)
                .border(1.dp, if (danger) O.danger.copy(alpha = 0.6f) else O.borderStrong, CircleShape)
                .clickable(onClickLabel = label, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            Icon(icon, label, tint = if (filled) O.bg else if (danger) O.danger else O.text, modifier = Modifier.size(24.dp))
        }
        Spacer(Modifier.height(6.dp))
        Text(label, style = O.caption, color = O.textSecondary, textAlign = TextAlign.Center, modifier = Modifier.widthIn(max = 110.dp))
    }
}
