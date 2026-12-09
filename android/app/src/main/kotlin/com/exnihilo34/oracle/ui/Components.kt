package com.exnihilo34.oracle.ui

import android.provider.Settings
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.exnihilo34.oracle.ui.theme.O
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/** Animations are on (Android's "Remove animations" is off). */
@Composable
fun motionOn(): Boolean {
    val context = LocalContext.current
    return remember { Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) > 0f }
}

/**
 * Oracle's mark: a thin ring with one short "falling glyph" stroke right of centre that enters
 * through the top and fades out before the middle (same geometry as the iPhone app's LogoMark).
 */
@Composable
fun LogoMark(size: Dp = 28.dp, color: Color = O.accent, modifier: Modifier = Modifier) {
    Canvas(modifier.size(size).clearAndSetSemantics {}) {
        val side = min(this.size.width, this.size.height)
        val dpSide = side / density
        val (ringW, offset, over, reach, glyph) = when {
            dpSide <= 18 -> listOf(0.14f, 0.142f, 0.07f, -0.06f, 0.8f)
            dpSide < 32 -> listOf(0.12f, 0.142f, 0.07f, -0.1f, 0.7f)
            else -> listOf(0.095f, 0.142f, 0.064f, -0.13f, 0.7f)
        }
        val rr = (1 - ringW) / 2
        val gw = ringW * glyph
        val heightRatio = 0.5f + rr + over + gw / 2
        val d = side / heightRatio
        val ringWidth = ringW * d
        val radius = rr * d
        val glyphWidth = gw * d
        val top = radius + over * d + glyphWidth / 2
        val markHeight = top + d / 2
        val cx = this.size.width / 2
        val cy = (this.size.height - markHeight) / 2 + top
        drawCircle(color, radius, Offset(cx, cy), style = Stroke(ringWidth))
        val gx = cx + offset * d
        val gt = cy - radius - over * d - glyphWidth / 2
        val gb = cy + reach * d
        val length = gb - gt
        if (length <= 0) return@Canvas
        val dx = gx - cx
        val cross = cy - sqrt(maxOf(0f, radius * radius - dx * dx))
        val solid = ((cross - gt) / length).coerceIn(0f, 1f)
        val mid = solid + (1 - solid) * 0.5f
        drawRoundRect(
            brush = Brush.verticalGradient(
                0f to color, solid to color, mid to color.copy(alpha = 0.43f), 1f to color.copy(alpha = 0f),
                startY = gt, endY = gb,
            ),
            topLeft = Offset(gx - glyphWidth / 2, gt),
            size = Size(glyphWidth, length),
            cornerRadius = androidx.compose.ui.geometry.CornerRadius(glyphWidth / 2),
        )
    }
}

/** The mark plus the "Oracle" wordmark. */
@Composable
fun BrandLockup(modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        LogoMark(18.dp)
        Spacer(Modifier.width(6.dp))
        Text("Oracle", style = O.wordmark, color = O.text)
    }
}

/** A small dot that gently pulses (a reply on its way, a council seat writing). */
@Composable
fun PulsingDot(color: Color = O.accent, size: Dp = 8.dp, modifier: Modifier = Modifier) {
    val on = motionOn()
    val alpha = if (on) {
        val transition = rememberInfiniteTransition(label = "pulse")
        transition.animateFloat(0.35f, 1f, infiniteRepeatable(tween(900, easing = LinearEasing), RepeatMode.Reverse), label = "a").value
    } else 1f
    Box(modifier.size(size).alpha(alpha).background(color, CircleShape))
}

/** Text that softly breathes while something is happening. */
@Composable
fun ShimmerText(text: String, style: TextStyle, color: Color = O.textSecondary, active: Boolean = true, maxLines: Int = 3, modifier: Modifier = Modifier) {
    val on = motionOn() && active
    val alpha = if (on) {
        val transition = rememberInfiniteTransition(label = "shimmer")
        val phase by transition.animateFloat(0f, (2 * Math.PI).toFloat(), infiniteRepeatable(tween(1800, easing = LinearEasing)), label = "p")
        0.55f + 0.45f * (0.5f + 0.5f * sin(phase))
    } else 1f
    Text(text, style = style, color = color, maxLines = maxLines, modifier = modifier.alpha(alpha))
}

/** A slim progress bar. */
@Composable
fun ProgressLine(value: Double, color: Color = O.warning, modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(2.dp).clip(CircleShape).background(O.active)) {
        Box(Modifier.fillMaxWidth(value.coerceIn(0.0, 1.0).toFloat()).height(2.dp).background(color))
    }
}

/** A quiet round icon button (44 dp touch target). */
@Composable
fun IconAction(
    icon: ImageVector,
    label: String,
    modifier: Modifier = Modifier,
    tint: Color = O.textSecondary,
    size: Dp = 20.dp,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    Box(
        modifier
            .size(44.dp)
            .clip(CircleShape)
            .clickable(enabled = enabled, role = Role.Button, onClickLabel = label, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Icon(icon, contentDescription = label, tint = if (enabled) tint else tint.copy(alpha = 0.4f), modifier = Modifier.size(size))
    }
}

/** A filled accent button. */
@Composable
fun PrimaryButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    Box(
        modifier
            .heightIn(min = 48.dp)
            .clip(O.r12)
            .background(if (enabled) O.accent else O.accent.copy(alpha = 0.35f))
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 18.dp, vertical = 12.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(text, color = O.onAccent, style = O.callout.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.SemiBold))
    }
}

/** An outlined quiet button. */
@Composable
fun QuietButton(text: String, modifier: Modifier = Modifier, color: Color = O.text, enabled: Boolean = true, onClick: () -> Unit) {
    Box(
        modifier
            .heightIn(min = 44.dp)
            .clip(O.r12)
            .border(1.dp, O.borderStrong, O.r12)
            .clickable(enabled = enabled, role = Role.Button, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 10.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(text, color = if (enabled) color else color.copy(alpha = 0.4f), style = O.callout)
    }
}

/** A rounded group of rows, like a settings card. */
@Composable
fun Card(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(O.r12)
            .background(O.surface)
            .border(1.dp, O.border, O.r12),
    ) { content() }
}

/** A heading over a group. */
@Composable
fun SectionHeading(text: String, modifier: Modifier = Modifier) {
    Text(
        text.uppercase(),
        style = O.caption.copy(letterSpacing = 0.6.sp),
        color = O.textTertiary,
        modifier = modifier.padding(start = 4.dp, top = 20.dp, bottom = 8.dp),
    )
}

/** One row in a card: a title, an optional line under it, and something on the right. */
@Composable
fun CardRow(
    title: String,
    modifier: Modifier = Modifier,
    detail: String = "",
    titleColor: Color = O.text,
    icon: ImageVector? = null,
    onClick: (() -> Unit)? = null,
    trailing: @Composable (() -> Unit)? = null,
) {
    Row(
        modifier
            .fillMaxWidth()
            .heightIn(min = 52.dp)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        if (icon != null) Icon(icon, null, tint = O.textSecondary, modifier = Modifier.size(20.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = O.callout, color = titleColor)
            if (detail.isNotEmpty()) Text(detail, style = O.foot, color = O.textTertiary)
        }
        trailing?.invoke()
    }
}

@Composable
fun Divider(modifier: Modifier = Modifier, inset: Dp = 14.dp) {
    Box(modifier.fillMaxWidth().padding(start = inset).height(1.dp).background(O.border))
}

/**
 * The very faint falling glyphs behind the Connect screen: sparse columns of katakana and digits
 * drifting down in the accent colour, faded out behind the centre. Still under "Remove animations".
 */
@Composable
fun GlyphRain(modifier: Modifier = Modifier) {
    val glyphs = remember { "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜ0123456789".map { it.toString() } }
    val measurer: TextMeasurer = rememberTextMeasurer(cacheSize = 64)
    val on = motionOn()
    var time by remember { mutableLongStateOf(0L) }
    LaunchedEffect(on) {
        if (!on) return@LaunchedEffect
        val start = withFrameMillis { it }
        var last = 0L
        while (true) {
            withFrameMillis { now ->
                if (now - last >= 42) { // at most 24 fps
                    last = now
                    time = now - start
                }
            }
        }
    }
    val style = TextStyle(fontFamily = O.mono, fontSize = 14.sp, color = O.accent)
    Canvas(modifier.fillMaxSize().alpha(0.3f).clearAndSetSemantics {}) {
        val cell = 20.dp.toPx()
        val columns = (size.width / cell).toInt() + 1
        val rows = (size.height / cell).toInt() + 2
        val t = time / 1000.0 + 37.0
        val center = Offset(size.width / 2, size.height / 2)
        val reachPx = 520.dp.toPx()
        for (column in 0 until columns) {
            val seed = hash(column)
            if (seed % 100 >= 40) continue
            val speed = 1.6 + (seed % 7) * 0.35
            val trail = 7 + seed % 9
            val span = (rows + trail + 8 + seed % 14).toDouble()
            val head = (t * speed + (seed % 97)) % span
            val headRow = head.toInt()
            val x = column * cell + cell / 2
            for (step in 0 until trail) {
                val row = headRow - step
                if (row < 0 || row >= rows) continue
                val fade = 1.0 - step.toDouble() / trail
                var alpha = if (step == 0) 0.6 else 0.34 * fade
                val y = row * cell + cell / 2
                val dist = (Offset(x, y) - center).getDistance() / reachPx
                val mask = ((dist - 0.32) / (1 - 0.32)).coerceIn(0.0, 1.0)
                alpha *= mask
                if (alpha <= 0.01) continue
                val flicker = (t * 1.5).toInt() + step
                val glyph = glyphs[hash(column * 31 + row * 17 + flicker) % glyphs.size]
                val layout = measurer.measure(glyph, style)
                drawText(layout, topLeft = Offset(x - layout.size.width / 2f, y - layout.size.height / 2f), alpha = alpha.toFloat())
            }
        }
    }
}

private fun hash(value: Int): Int {
    var x = value.toLong() + -0x61c8864680b583ebL
    x = (x xor (x ushr 30)) * -0x40a7b892e31b1a47L
    x = (x xor (x ushr 27)) * -0x6b2fb644ecceee15L
    x = x xor (x ushr 31)
    return java.lang.Long.remainderUnsigned(x, 1_000_003L).toInt()
}

/** A pill-shaped chip. */
@Composable
fun Chip(text: String, modifier: Modifier = Modifier, selected: Boolean = false, icon: ImageVector? = null, onClick: () -> Unit) {
    Row(
        modifier
            .heightIn(min = 36.dp)
            .clip(RoundedCornerShape(18.dp))
            .background(if (selected) O.accentSubtle else O.surface)
            .border(1.dp, if (selected) O.accent.copy(alpha = 0.4f) else O.border, RoundedCornerShape(18.dp))
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(icon, null, tint = if (selected) O.accent else O.textSecondary, modifier = Modifier.size(16.dp))
            Spacer(Modifier.width(6.dp))
        }
        Text(text, style = O.sub, color = if (selected) O.accent else O.textSecondary, maxLines = 1)
    }
}
