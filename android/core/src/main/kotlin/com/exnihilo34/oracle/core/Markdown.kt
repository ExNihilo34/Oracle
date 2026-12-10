package com.exnihilo34.oracle.core

/** One item of a bullet, numbered or task list. */
data class MdListItem(val id: Int, val level: Int, val ordinal: Int?, val checked: Boolean?, val text: String)

sealed class MdBlock {
    data class Heading(val level: Int, val text: String) : MdBlock()
    data class Paragraph(val text: String) : MdBlock()
    data class Code(val language: String, val code: String) : MdBlock()
    data class ListBlock(val items: List<MdListItem>) : MdBlock()
    data class Quote(val text: String) : MdBlock()
    data class Table(val header: List<String>, val rows: List<List<String>>) : MdBlock()
    object Rule : MdBlock()
}

/** A run of inline text with its styles. [link] is set for a link that may be followed. */
data class MdSpan(
    val text: String,
    val bold: Boolean = false,
    val italic: Boolean = false,
    val strike: Boolean = false,
    val code: Boolean = false,
    val link: String? = null,
)

/**
 * A small, forgiving markdown parser for model output (a port of the iPhone app's MarkdownParser):
 * headings, paragraphs, fenced code (an unclosed fence while streaming runs to the end), lists,
 * quotes, GFM tables and rules. Never interprets HTML and never loads a picture.
 */
object Markdown {
    fun parse(source: String): List<MdBlock> {
        val lines = source.replace("\r\n", "\n").split("\n")
        val out = mutableListOf<MdBlock>()
        val paragraph = mutableListOf<String>()
        val items = mutableListOf<MdListItem>()
        val quote = mutableListOf<String>()

        fun flushParagraph() {
            if (paragraph.isNotEmpty()) {
                out += MdBlock.Paragraph(paragraph.joinToString("\n")); paragraph.clear()
            }
        }
        fun flushList() {
            if (items.isNotEmpty()) {
                out += MdBlock.ListBlock(items.toList()); items.clear()
            }
        }
        fun flushQuote() {
            if (quote.isNotEmpty()) {
                out += MdBlock.Quote(quote.joinToString("\n")); quote.clear()
            }
        }
        fun flushAll() {
            flushParagraph(); flushList(); flushQuote()
        }

        var index = 0
        while (index < lines.size) {
            val line = lines[index]
            val trimmed = line.trim()

            val fence = fenceMarker(trimmed)
            if (fence != null) {
                flushAll()
                val info = trimmed.drop(fence.length).trim()
                val language = info.split(" ").firstOrNull().orEmpty()
                val ch = fence[0]
                val body = mutableListOf<String>()
                index += 1
                while (index < lines.size) {
                    val candidate = lines[index].trim()
                    if (candidate.length >= fence.length && candidate.all { it == ch }) break
                    body += lines[index]
                    index += 1
                }
                out += MdBlock.Code(language, body.joinToString("\n"))
                index += 1
                continue
            }

            if (trimmed.isEmpty()) {
                flushParagraph(); flushQuote()
                if (items.isNotEmpty()) {
                    val next = nextNonBlank(lines, index)
                    if (next == null || listItemInfo(next) == null) flushList()
                }
                index += 1
                continue
            }

            val heading = headingInfo(trimmed)
            if (heading != null) {
                flushAll()
                out += MdBlock.Heading(heading.first, heading.second)
                index += 1
                continue
            }

            if (isRule(trimmed)) {
                flushAll()
                out += MdBlock.Rule
                index += 1
                continue
            }

            if (trimmed.contains("|") && index + 1 < lines.size && isTableSeparator(lines[index + 1])) {
                flushAll()
                val header = tableCells(trimmed)
                val rows = mutableListOf<List<String>>()
                index += 2
                while (index < lines.size) {
                    val row = lines[index].trim()
                    if (row.isEmpty() || !row.contains("|")) break
                    rows += tableCells(row)
                    index += 1
                }
                out += MdBlock.Table(header, rows)
                continue
            }

            if (trimmed.startsWith(">")) {
                flushParagraph(); flushList()
                var text = trimmed.drop(1)
                if (text.startsWith(" ")) text = text.drop(1)
                quote += text
                index += 1
                continue
            }

            val info = listItemInfo(line)
            if (info != null) {
                flushParagraph(); flushQuote()
                var text = info.third
                var checked: Boolean? = null
                if (text.startsWith("[ ] ")) {
                    checked = false; text = text.drop(4)
                } else if (text.startsWith("[x] ") || text.startsWith("[X] ")) {
                    checked = true; text = text.drop(4)
                }
                items += MdListItem(items.size, info.first, info.second, checked, text)
                index += 1
                continue
            }

            if (items.isNotEmpty() && (line.startsWith(" ") || line.startsWith("\t"))) {
                val last = items.removeAt(items.size - 1)
                items += last.copy(text = last.text + " " + trimmed)
                index += 1
                continue
            }

            flushList(); flushQuote()
            paragraph += line
            index += 1
        }
        flushAll()
        return out
    }

    fun fenceMarker(trimmed: String): String? {
        for (ch in listOf('`', '~')) {
            if (trimmed.startsWith("$ch$ch$ch")) return trimmed.takeWhile { it == ch }
        }
        return null
    }

    fun headingInfo(trimmed: String): Pair<Int, String>? {
        val level = trimmed.takeWhile { it == '#' }.length
        if (level !in 1..6) return null
        val rest = trimmed.drop(level)
        if (rest.isEmpty()) return level to ""
        if (rest[0] != ' ') return null
        return level to rest.trim().trimEnd('#').trim()
    }

    fun isRule(trimmed: String): Boolean {
        val compact = trimmed.filter { it != ' ' }
        if (compact.length < 3) return false
        val first = compact[0]
        if (first != '-' && first != '*' && first != '_') return false
        return compact.all { it == first }
    }

    /** (level, ordinal, text) of a list item line. */
    fun listItemInfo(line: String): Triple<Int, Int?, String>? {
        val indent = line.takeWhile { it == ' ' || it == '\t' }
        val spaces = indent.sumOf { if (it == '\t') 4 else 1 as Int }
        val rest = line.drop(indent.length)
        if (rest.isEmpty()) return null
        val level = minOf(spaces / 2, 4)
        val first = rest[0]
        if (first == '-' || first == '*' || first == '+') {
            if (rest.length < 2 || rest[1] != ' ') return null
            return Triple(level, null, rest.drop(2))
        }
        val digits = rest.takeWhile { it in '0'..'9' }
        if (digits.isEmpty() || digits.length > 9) return null
        val after = rest.drop(digits.length)
        if (after.isEmpty() || (after[0] != '.' && after[0] != ')')) return null
        if (after.length < 2 || after[1] != ' ') return null
        return Triple(level, digits.toInt(), after.drop(2))
    }

    fun isTableSeparator(line: String): Boolean {
        val t = line.trim()
        if (!t.contains('-') || !(t.contains('|') || t.contains(':'))) return false
        return t.all { it == '|' || it == '-' || it == ':' || it == ' ' }
    }

    fun tableCells(line: String): List<String> {
        var t = line.trim()
        if (t.startsWith("|")) t = t.drop(1)
        if (t.endsWith("|")) t = t.dropLast(1)
        return t.split("|").map { it.trim() }
    }

    private fun nextNonBlank(lines: List<String>, after: Int): String? {
        for (i in after + 1 until lines.size) if (lines[i].isNotBlank()) return lines[i]
        return null
    }

    // ------------------------------------------------------------ Inline

    /**
     * Inline markdown as styled runs: **bold**, *italic*, ~~strike~~, `code`, [label](url) and
     * <https://…>. [allowed]: the live link rule while a reply is written (only these addresses
     * stay links; any other is shown as "label (address)"); null: every http, https and mailto
     * link stays a link. Pictures (![alt](url)) are shown as their alt text and never loaded.
     */
    fun inline(source: String, allowed: Set<String>? = null): List<MdSpan> {
        val out = mutableListOf<MdSpan>()
        parseInline(source, Style(), allowed, out)
        // Join neighbours with the same style.
        val merged = mutableListOf<MdSpan>()
        for (span in out) {
            val last = merged.lastOrNull()
            if (last != null && last.copy(text = "") == span.copy(text = "")) merged[merged.size - 1] = last.copy(text = last.text + span.text)
            else if (span.text.isNotEmpty()) merged += span
        }
        return merged
    }

    private data class Style(val bold: Boolean = false, val italic: Boolean = false, val strike: Boolean = false, val link: String? = null)

    private fun span(text: String, s: Style, code: Boolean = false) = MdSpan(text, s.bold, s.italic, s.strike, code, s.link)

    private fun linkAllowed(url: String, allowed: Set<String>?): Boolean? {
        val scheme = url.substringBefore(':', "").lowercase()
        if (scheme != "http" && scheme != "https" && scheme != "mailto") return null
        if (allowed == null) return true
        return LinkRule.isAllowed(url, allowed)
    }

    private fun parseInline(text: String, style: Style, allowed: Set<String>?, out: MutableList<MdSpan>) {
        val plain = StringBuilder()
        fun flush() {
            if (plain.isNotEmpty()) {
                out += span(plain.toString(), style); plain.clear()
            }
        }
        var i = 0
        while (i < text.length) {
            val c = text[i]
            // Escapes.
            if (c == '\\' && i + 1 < text.length && text[i + 1] in "\\`*_{}[]()#+-.!|~<>") {
                plain.append(text[i + 1]); i += 2; continue
            }
            // Code.
            if (c == '`') {
                val ticks = text.drop(i).takeWhile { it == '`' }.length
                val close = text.indexOf("`".repeat(ticks), i + ticks)
                if (close > 0) {
                    flush()
                    var code = text.substring(i + ticks, close)
                    if (code.length >= 2 && code.startsWith(" ") && code.endsWith(" ") && code.isNotBlank()) code = code.substring(1, code.length - 1)
                    out += span(code, style, code = true)
                    i = close + ticks
                    continue
                }
                plain.append(text, i, i + ticks); i += ticks; continue
            }
            // Autolink.
            if (c == '<') {
                val close = text.indexOf('>', i + 1)
                if (close > 0) {
                    val inner = text.substring(i + 1, close)
                    if ((inner.startsWith("http://") || inner.startsWith("https://")) && !inner.contains(' ')) {
                        flush()
                        addLink(inner, inner, style, allowed, out)
                        i = close + 1
                        continue
                    }
                }
            }
            // Picture: its alt text only.
            if (c == '!' && i + 1 < text.length && text[i + 1] == '[') {
                val link = linkAt(text, i + 1)
                if (link != null) {
                    flush()
                    parseInline(link.first, style, allowed, out)
                    i = link.third
                    continue
                }
            }
            // Link.
            if (c == '[') {
                val link = linkAt(text, i)
                if (link != null) {
                    flush()
                    val (label, url, end) = link
                    val ok = linkAllowed(url, allowed)
                    when (ok) {
                        true -> parseInline(label, style.copy(link = url), allowed, out)
                        false -> {
                            parseInline(label, style, allowed, out)
                            out += span(" (", style); out += span(url, style, code = true); out += span(")", style)
                        }
                        null -> parseInline(label, style, allowed, out)
                    }
                    i = end
                    continue
                }
            }
            // Emphasis.
            if (c == '*' || c == '_' || c == '~') {
                val run = text.drop(i).takeWhile { it == c }.length
                val n = if (c == '~') (if (run >= 2) 2 else 0) else minOf(run, 3)
                if (n > 0) {
                    val marker = c.toString().repeat(n)
                    val opensWord = i + n < text.length && !text[i + n].isWhitespace()
                    val intraword = c == '_' && i > 0 && text[i - 1].isLetterOrDigit()
                    if (opensWord && !intraword) {
                        val close = findClose(text, i + n, marker, c)
                        if (close > 0) {
                            flush()
                            val inner = text.substring(i + n, close)
                            val next = when {
                                c == '~' -> style.copy(strike = true)
                                n == 3 -> style.copy(bold = true, italic = true)
                                n == 2 -> style.copy(bold = true)
                                else -> style.copy(italic = true)
                            }
                            parseInline(inner, next, allowed, out)
                            i = close + n
                            continue
                        }
                    }
                    plain.append(text, i, i + run); i += run; continue
                }
            }
            // A bare web address in the text.
            if ((c == 'h') && (text.startsWith("https://", i) || text.startsWith("http://", i)) && (i == 0 || !text[i - 1].isLetterOrDigit()) && style.link == null) {
                var end = i
                while (end < text.length && !text[end].isWhitespace() && text[end] != '<' && text[end] != '>') end++
                while (end > i && text[end - 1] in ".,;:!?)\"'") end--
                val url = text.substring(i, end)
                if (url.length > 8) {
                    flush()
                    addLink(url, url, style, allowed, out)
                    i = end
                    continue
                }
            }
            plain.append(c)
            i += 1
        }
        flush()
    }

    private fun addLink(label: String, url: String, style: Style, allowed: Set<String>?, out: MutableList<MdSpan>) {
        when (linkAllowed(url, allowed)) {
            true -> out += span(label, style.copy(link = url))
            else -> out += span(label, style)
        }
    }

    /** [label](url) starting at [start] ('['): (label, url, index after it), or null. */
    private fun linkAt(text: String, start: Int): Triple<String, String, Int>? {
        var depth = 0
        var i = start
        var labelEnd = -1
        while (i < text.length) {
            when (text[i]) {
                '\\' -> i++
                '[' -> depth++
                ']' -> {
                    depth--
                    if (depth == 0) {
                        labelEnd = i; break
                    }
                }
            }
            i++
        }
        if (labelEnd < 0 || labelEnd + 1 >= text.length || text[labelEnd + 1] != '(') return null
        var j = labelEnd + 2
        var parens = 1
        while (j < text.length) {
            if (text[j] == '(') parens++
            if (text[j] == ')') {
                parens--
                if (parens == 0) break
            }
            j++
        }
        if (j >= text.length) return null
        var url = text.substring(labelEnd + 2, j).trim()
        // [label](url "title")
        val space = url.indexOf(' ')
        if (space > 0) url = url.substring(0, space)
        url = url.removePrefix("<").removeSuffix(">")
        return Triple(text.substring(start + 1, labelEnd), url, j + 1)
    }

    private fun findClose(text: String, from: Int, marker: String, c: Char): Int {
        var i = from
        while (i < text.length) {
            val at = text.indexOf(marker, i)
            if (at < 0) return -1
            val run = text.drop(at).takeWhile { it == c }.length
            // In a longer run ("***" closing "**"), the closing marker is its last characters.
            val close = at + run - marker.length
            val before = text[close - 1]
            val afterIndex = close + marker.length
            val after = if (afterIndex < text.length) text[afterIndex] else ' '
            if (close > from && !before.isWhitespace() && !(c == '_' && after.isLetterOrDigit())) return close
            i = at + run
        }
        return -1
    }
}
