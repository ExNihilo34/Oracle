package com.exnihilo34.oracle.core

import java.text.BreakIterator
import kotlin.math.exp

/**
 * The letter-by-letter reveal of a reply while it is being written: the same pacing and constants
 * as the web app (ui/typewriter.js) and the iPhone app (Typewriter.swift).
 *
 * Letters are shown at the rate r = max(floorRate, a, b / T): b is the backlog, a the model's own
 * speed (smoothed), T = catchUpMs. When the reply has ended, the rest is on screen finishMs later.
 */
object Typewriter {
    const val FLOOR_RATE = 30.0
    const val CATCH_UP_MS = 200.0
    const val RATE_WINDOW_MS = 600.0
    const val FINISH_MS = 250.0
    const val SNAP_CHARACTERS = 2000
    const val STALL_MS = 400.0
    const val MAX_FRAME_MS = 100.0

    fun paceStep(backlog: Double, dtMs: Double, rate: Double = 0.0, finishMs: Double = Double.POSITIVE_INFINITY): Double {
        if (backlog <= 0 || dtMs <= 0) return 0.0
        if (finishMs <= dtMs) return backlog
        val steady = maxOf(FLOOR_RATE, rate) * dtMs / 1000
        val catchUp = backlog * (1 - exp(-dtMs / CATCH_UP_MS))
        val finish = if (finishMs.isFinite()) backlog * dtMs / finishMs else 0.0
        return minOf(backlog, maxOf(steady, maxOf(catchUp, finish)))
    }

    fun arrivalRate(rate: Double, arrived: Double, dtMs: Double): Double =
        rate * exp(-maxOf(0.0, dtMs) / RATE_WINDOW_MS) + arrived * 1000 / RATE_WINDOW_MS
}

/**
 * Where a tool step came in while a reply was being written: how long its text and thinking were
 * then (UTF-16 units, as [Reveal] counts). A step appears once everything before it is on screen.
 */
data class StepGate(val content: Int, val reasoning: Int) {
    fun isOpen(content: Int, reasoning: Int) = content >= this.content && reasoning >= this.reasoning
}

/**
 * How much of one text is on screen. The text may only grow at its end. The cut never falls inside
 * a character (an emoji with its modifiers), a run of markers ("**", "```"), a code fence line or a
 * table row, or the hidden part of a link ("](https://…)").
 */
class Reveal(text: String, now: Double) {
    /** The part on screen, in UTF-16 units (always at a character boundary). */
    var shown: Int = text.length
        private set
    private var seen = text.length
    private var carry = 0.0
    private var rate = 0.0
    private var last = now
    private var deadline = 0.0

    fun isComplete(text: String) = shown >= text.length

    fun visible(text: String): String = if (isComplete(text)) text else text.substring(0, shown)

    fun showAll(text: String) {
        shown = text.length
        seen = shown
        carry = 0.0
    }

    fun step(text: String, now: Double, ended: Boolean) {
        val total = text.length
        val elapsed = maxOf(0.0, now - last)
        last = now
        if (shown > total) shown = total
        if (seen > total) seen = total
        val arrived = if (seen < total) characters(text, seen, total) else 0
        rate = Typewriter.arrivalRate(rate, arrived.toDouble(), elapsed)
        seen = total
        if (shown >= total) {
            carry = 0.0
            return
        }
        if (total - shown > Typewriter.SNAP_CHARACTERS * 4) {
            showAll(text)
            return
        }
        val backlog = characters(text, shown, total)
        if (backlog > Typewriter.SNAP_CHARACTERS) {
            showAll(text)
            return
        }
        if (!ended) deadline = 0.0 else if (deadline == 0.0) deadline = now + Typewriter.FINISH_MS
        val dt = minOf(Typewriter.MAX_FRAME_MS, elapsed)
        val timeLeft = if (ended) deadline - now + dt else Double.POSITIVE_INFINITY
        val budget = carry + Typewriter.paceStep(backlog.toDouble(), dt, rate, timeLeft)
        val whole = budget.toInt()
        if (whole < 1) {
            carry = budget
            return
        }
        var index = shown
        var taken = 0
        var waiting = false
        while (taken < whole && index < total) {
            val end = unitEnd(text, index, ended)
            if (end == null) {
                waiting = true
                break
            }
            taken += characters(text, index, end)
            index = end
        }
        shown = index
        carry = if (!waiting && taken == whole) budget - whole else 0.0
    }

    companion object {
        private fun breaker(text: String): BreakIterator = BreakIterator.getCharacterInstance().also { it.setText(text) }

        /** Characters (grapheme clusters) between two offsets. */
        fun characters(text: String, from: Int, to: Int): Int {
            if (to <= from) return 0
            val it = breaker(text)
            var count = 0
            var pos = if (it.isBoundary(from)) from else it.following(from)
            while (pos != BreakIterator.DONE && pos < to) {
                pos = it.next()
                count++
            }
            return count
        }

        private fun nextChar(text: String, index: Int): Int {
            val it = breaker(text)
            val n = it.following(index)
            return if (n == BreakIterator.DONE) text.length else n
        }

        private fun isNewline(c: Char) = c == '\n' || c == '\r'

        /** The end of the unit that starts at [index], or null to wait for more text. */
        fun unitEnd(text: String, index: Int, ended: Boolean): Int? {
            val first = text[index]
            val next = nextChar(text, index)
            if (index == 0 || isNewline(text[index - 1])) {
                var b = index
                while (b < text.length && (text[b] == ' ' || text[b] == '\t')) b++
                val body = text.substring(b)
                if (body.startsWith("```") || body.startsWith("~~~") || body.startsWith("|")) {
                    val lineEnd = text.indexOf('\n', b)
                    return if (lineEnd >= 0) lineEnd + 1 else if (ended) text.length else null
                }
                if (!ended && body.isNotEmpty() && (body[0] == '`' || body[0] == '~') && body.length <= 2 && body.all { it == body[0] }) {
                    return null
                }
            }
            if (first == '*' || first == '_' || first == '~' || first == '`') {
                var end = index + 1
                while (end < text.length && text[end] == first) end++
                if (end == text.length) return if (ended) end else null
                return if (isNewline(text[end])) end else nextChar(text, end)
            }
            if (first == ']') {
                if (next >= text.length) return if (ended) next else null
                if (text[next] == '(') {
                    val lineEnd = text.indexOf('\n', index).let { if (it < 0) text.length else it }
                    val close = text.indexOf(')', next)
                    if (close in next until lineEnd) return close + 1
                    if (lineEnd == text.length && !ended) return null
                }
                return next
            }
            if (next >= text.length && !ended && mayGrow(text.substring(index, next))) return null
            return next
        }

        private fun mayGrow(character: String): Boolean = character.codePoints().anyMatch { cp ->
            cp == 0x200D || cp in 0x1F1E6..0x1F1FF || cp in 0x1F300..0x1FAFF || cp in 0x2600..0x27BF || cp == 0xFE0F
        }
    }
}
