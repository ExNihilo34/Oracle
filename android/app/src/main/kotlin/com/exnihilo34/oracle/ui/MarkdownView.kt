package com.exnihilo34.oracle.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.exnihilo34.oracle.core.Markdown
import com.exnihilo34.oracle.core.MdBlock
import com.exnihilo34.oracle.ui.theme.O

/**
 * A reply's markdown drawn with native text: blocks from the core parser, inline styles as an
 * AnnotatedString. Never interprets HTML and never loads a picture. [allowed]: the live link
 * rule while a reply is written (null: every http, https and mailto link stays a link).
 */
@Composable
fun MarkdownView(text: String, modifier: Modifier = Modifier, allowed: Set<String>? = null, style: TextStyle = O.body) {
    val blocks = remember(text) { Markdown.parse(text) }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        blocks.forEach { block -> MdBlockView(block, allowed, style) }
    }
}

fun inlineText(source: String, allowed: Set<String>?): AnnotatedString {
    val spans = Markdown.inline(source, allowed)
    return buildAnnotatedString {
        for (span in spans) {
            val style = SpanStyle(
                fontWeight = if (span.bold) FontWeight.SemiBold else null,
                fontStyle = if (span.italic) FontStyle.Italic else null,
                textDecoration = if (span.strike) TextDecoration.LineThrough else null,
                fontFamily = if (span.code) O.mono else null,
                fontSize = if (span.code) 14.sp else androidx.compose.ui.unit.TextUnit.Unspecified,
                background = if (span.code) O.surface else androidx.compose.ui.graphics.Color.Unspecified,
            )
            val link = span.link
            if (link != null) {
                withLink(LinkAnnotation.Url(link, TextLinkStyles(SpanStyle(color = O.accent, textDecoration = TextDecoration.Underline)))) {
                    withStyle(style) { append(span.text) }
                }
            } else {
                withStyle(style) { append(span.text) }
            }
        }
    }
}

@Composable
private fun MdBlockView(block: MdBlock, allowed: Set<String>?, style: TextStyle) {
    when (block) {
        is MdBlock.Heading -> {
            val size = when (block.level) {
                1 -> 22.sp
                2 -> 19.sp
                3 -> 17.sp
                else -> 16.sp
            }
            Text(
                inlineText(block.text, allowed),
                style = style.copy(fontSize = size, fontWeight = FontWeight.SemiBold, lineHeight = size * 1.3f),
                modifier = Modifier.padding(top = if (block.level <= 2) 6.dp else 2.dp).semantics { heading() },
            )
        }
        is MdBlock.Paragraph -> Text(inlineText(block.text, allowed), style = style)
        is MdBlock.Code -> CodeBlock(block.language, block.code)
        is MdBlock.ListBlock -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            block.items.forEach { item ->
                Row(Modifier.padding(start = (item.level * 18).dp)) {
                    Box(Modifier.widthIn(min = 22.dp), contentAlignment = Alignment.TopStart) {
                        when {
                            item.checked != null -> Icon(
                                if (item.checked == true) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank, null,
                                tint = if (item.checked == true) O.accent else O.textTertiary, modifier = Modifier.padding(top = 3.dp).size(17.dp),
                            )
                            item.ordinal != null -> Text("${item.ordinal}.", style = style, color = O.textSecondary)
                            else -> Text(if (item.level % 2 == 0) "•" else "◦", style = style, color = O.textSecondary)
                        }
                    }
                    Spacer(Modifier.width(4.dp))
                    Text(inlineText(item.text, allowed), style = style, modifier = Modifier.weight(1f))
                }
            }
        }
        is MdBlock.Quote -> Row(Modifier.height(IntrinsicSize.Min)) {
            Box(Modifier.width(2.dp).fillMaxHeight().background(O.borderStrong))
            Spacer(Modifier.width(12.dp))
            Text(inlineText(block.text, allowed), style = style.copy(color = O.textSecondary), modifier = Modifier.weight(1f))
        }
        is MdBlock.Table -> TableBlock(block, allowed, style)
        MdBlock.Rule -> Box(Modifier.fillMaxWidth().padding(vertical = 4.dp).height(1.dp).background(O.border))
    }
}

@Composable
fun CodeBlock(language: String, code: String) {
    val context = LocalContext.current
    Column(
        Modifier
            .fillMaxWidth()
            .clip(O.r12)
            .background(O.codeBg)
            .border(1.dp, O.border, O.r12),
    ) {
        Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(language.ifEmpty { "code" }, style = O.meta, modifier = Modifier.weight(1f))
            IconAction(Icons.Outlined.ContentCopy, "Copy code", size = 16.dp, tint = O.textTertiary) {
                copyToClipboard(context, code, "Code copied")
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(O.border))
        SelectionContainer {
            Text(
                code,
                style = O.code,
                softWrap = false,
                modifier = Modifier.horizontalScroll(rememberScrollState()).padding(12.dp),
            )
        }
    }
}

@Composable
private fun TableBlock(table: MdBlock.Table, allowed: Set<String>?, style: TextStyle) {
    val columns = maxOf(table.header.size, table.rows.maxOfOrNull { it.size } ?: 0)
    Box(Modifier.clip(O.r8).border(1.dp, O.border, O.r8).horizontalScroll(rememberScrollState())) {
        Column(Modifier.width(IntrinsicSize.Max)) {
            Row(Modifier.fillMaxWidth().background(O.surface)) {
                for (c in 0 until columns) {
                    Text(
                        inlineText(table.header.getOrElse(c) { "" }, allowed),
                        style = style.copy(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
                        modifier = Modifier.widthIn(min = 72.dp, max = 260.dp).padding(horizontal = 10.dp, vertical = 8.dp),
                    )
                }
            }
            table.rows.forEach { row ->
                Box(Modifier.fillMaxWidth().height(1.dp).background(O.border))
                Row {
                    for (c in 0 until columns) {
                        Text(
                            inlineText(row.getOrElse(c) { "" }, allowed),
                            style = style.copy(fontSize = 14.sp),
                            modifier = Modifier.widthIn(min = 72.dp, max = 260.dp).padding(horizontal = 10.dp, vertical = 8.dp),
                        )
                    }
                }
            }
        }
    }
}

/** Copies text, with Android's own "Copied" bubble (Android 13+) or a toast. */
fun copyToClipboard(context: android.content.Context, text: String, label: String = "Copied") {
    val clipboard = context.getSystemService(android.content.ClipboardManager::class.java) ?: return
    clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Oracle", text))
    if (android.os.Build.VERSION.SDK_INT < 33) {
        com.exnihilo34.oracle.OracleApp.instance.session.toast(label)
    }
}
