package com.exnihilo34.oracle.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * Oracle's look (docs/dev/WEB_UI.md, the iPhone app's Theme.swift): dark, quiet, one green accent,
 * no glows. Monospace only for the wordmark, small meta text, code and the pairing code.
 */
object O {
    val bg = Color(0xFF0D0F0E)
    val sidebar = Color(0xFF111412)
    val surface = Color(0xFF161A17)
    val surfaceRaised = Color(0xFF1B201C)
    val codeBg = Color(0xFF0A0C0B)
    val hover = Color.White.copy(alpha = 0.05f)
    val active = Color.White.copy(alpha = 0.08f)
    val border = Color.White.copy(alpha = 0.08f)
    val borderStrong = Color.White.copy(alpha = 0.14f)
    val text = Color(0xFFE8ECE9)
    val textSecondary = Color(0xFFA7B0AA)
    val textTertiary = Color(0xFF828D86)
    val accent = Color(0xFF3DD68C)
    val accentHover = Color(0xFF5FE0A2)
    val accentPressed = Color(0xFF2FBF7A)
    val accentSubtle = Color(0xFF3DD68C).copy(alpha = 0.12f)
    val onAccent = Color(0xFF06140D)
    val warning = Color(0xFFE5B454)
    val danger = Color(0xFFF07A72)

    val r6 = RoundedCornerShape(6.dp)
    val r8 = RoundedCornerShape(8.dp)
    val r12 = RoundedCornerShape(12.dp)
    val r16 = RoundedCornerShape(16.dp)
    val r18 = RoundedCornerShape(18.dp)
    val r22 = RoundedCornerShape(22.dp)

    val mono = FontFamily.Monospace
    val wordmark = TextStyle(fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Medium, fontSize = 16.sp, letterSpacing = 0.3.sp)
    val meta = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 11.sp, color = textTertiary)
    val code = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 13.sp, lineHeight = 19.sp, color = text)

    val body = TextStyle(fontSize = 16.sp, lineHeight = 24.sp, color = text)
    val callout = TextStyle(fontSize = 15.sp, lineHeight = 21.sp, color = text)
    val sub = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, color = textSecondary)
    val foot = TextStyle(fontSize = 13.sp, lineHeight = 18.sp, color = textTertiary)
    val caption = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, color = textTertiary)
    val title = TextStyle(fontSize = 17.sp, fontWeight = FontWeight.SemiBold, color = text)
    val largeTitle = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.SemiBold, color = text, lineHeight = 32.sp)
}

@Composable
fun OracleTheme(content: @Composable () -> Unit) {
    val scheme = darkColorScheme(
        primary = O.accent,
        onPrimary = O.onAccent,
        primaryContainer = O.accentSubtle,
        onPrimaryContainer = O.accent,
        secondary = O.textSecondary,
        onSecondary = O.bg,
        background = O.bg,
        onBackground = O.text,
        surface = O.bg,
        onSurface = O.text,
        surfaceVariant = O.surface,
        onSurfaceVariant = O.textSecondary,
        surfaceContainerLowest = O.codeBg,
        surfaceContainerLow = O.sidebar,
        surfaceContainer = O.surface,
        surfaceContainerHigh = O.surfaceRaised,
        surfaceContainerHighest = O.surfaceRaised,
        outline = O.borderStrong,
        outlineVariant = O.border,
        error = O.danger,
        onError = O.bg,
        scrim = Color.Black.copy(alpha = 0.6f),
        inverseSurface = O.text,
        inverseOnSurface = O.bg,
    )
    val base = Typography()
    val typography = Typography(
        bodyLarge = base.bodyLarge.copy(fontSize = 16.sp, lineHeight = 24.sp),
        bodyMedium = base.bodyMedium.copy(fontSize = 15.sp, lineHeight = 21.sp),
        titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold, fontSize = 20.sp),
        titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
    )
    MaterialTheme(colorScheme = scheme, typography = typography, content = content)
}
