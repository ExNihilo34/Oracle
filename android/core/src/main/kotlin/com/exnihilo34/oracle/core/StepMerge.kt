package com.exnihilo34.oracle.core

import java.net.URI

/**
 * What a reply did with its tools, as pure functions. The same as the iPhone app's StepMerge.swift
 * and the web app's ui/steps.js: keep them in step.
 */
object StepMerge {
    const val FAILED_PHRASE = "Web search didn't work"
    const val SCREEN_WAITING = "Waiting for your answer on the bar at the bottom of the screen."

    /** A step event's step put into a list: replaces the one with the same id (keeping its old place), or is added. */
    fun merge(step: ToolStep, into: List<ToolStep>): List<ToolStep> {
        if (step.id.isEmpty()) return into
        val list = into.toMutableList()
        val index = list.indexOfFirst { it.id == step.id }
        if (index >= 0) {
            list[index] = if (step.at == null) step.copy(at = list[index].at) else step
        } else {
            list.add(step)
        }
        return list
    }

    /** A step event's sources put into a reply's: one with a number already there replaces it. */
    fun mergeSources(incoming: List<Source>, into: List<Source>): List<Source> {
        val list = into.toMutableList()
        for (source in incoming) {
            if (source.n < 1) continue
            val index = list.indexOfFirst { it.n == source.n }
            if (index >= 0) list[index] = source else list.add(source)
        }
        return list
    }

    /** One per number (the last wins), by number. */
    fun ordered(sources: List<Source>): List<Source> {
        val byNumber = LinkedHashMap<Int, Source>()
        for (s in sources) if (s.n >= 1) byNumber[s.n] = s
        return byNumber.keys.sorted().mapNotNull { byNumber[it] }
    }

    /** The steps on screen while a reply is written out: a step waits until what came before it is shown. */
    fun visibleSteps(steps: List<ToolStep>, gates: Map<String, StepGate>, contentShown: Int, reasoningShown: Int): List<ToolStep> =
        steps.filter { step -> gates[step.id]?.isOpen(contentShown, reasoningShown) ?: true }

    sealed class TimelineItem(open val id: String) {
        data class Thinking(override val id: String, val text: String) : TimelineItem(id)
        data class Step(override val id: String, val step: ToolStep) : TimelineItem(id)
    }

    /** The thinking cut where each step began (`Step.at` counts code points), with the steps in between. */
    fun timeline(reasoning: String, steps: List<ToolStep>): List<TimelineItem> {
        val points = reasoning.codePointCount(0, reasoning.length)
        val items = mutableListOf<TimelineItem>()
        var from = 0
        fun think(upTo: Int) {
            val stop = maxOf(from, minOf(points, upTo))
            if (stop > from) {
                val a = reasoning.offsetByCodePoints(0, from)
                val b = reasoning.offsetByCodePoints(0, stop)
                val text = reasoning.substring(a, b)
                if (text.isNotBlank()) items.add(TimelineItem.Thinking("t$from", text))
            }
            from = maxOf(from, stop)
        }
        steps.forEachIndexed { index, step ->
            val at = step.at?.let { maxOf(from, minOf(points, it)) } ?: from
            think(at)
            items.add(TimelineItem.Step("s$index-${step.id}", step))
        }
        think(points)
        return items
    }

    fun activeLabel(step: ToolStep): String {
        if (step.status == "waiting") return if (step.kind == "screen") SCREEN_WAITING else "Waiting for your answer on the bar…"
        val text = step.title.trim().ifEmpty { "Using a tool" }
        return if (text.endsWith("…") || text.endsWith(".")) text else "$text…"
    }

    fun summaryText(steps: List<ToolStep>, thinkingMs: Int): String {
        val parts = mutableListOf<String>()
        if (thinkingMs > 0) parts.add("Thought for ${maxOf(1, Math.round(thinkingMs / 1000.0).toInt())} s")
        fun finished(kind: String) = steps.count { it.kind == kind && it.shownStatus == "done" }
        val found = finished("search")
        if (found > 0) parts.add(if (found == 1) "Searched the web" else "Searched the web $found times")
        else if (steps.any { it.kind == "search" && it.shownStatus == "error" }) parts.add(FAILED_PHRASE)
        val pages = finished("page")
        if (pages > 0) parts.add(if (pages == 1) "Read a page" else "Read $pages pages")
        if (finished("files") > 0) parts.add("Looked in the project files")
        val actions = steps.count { it.kind == "screen" && it.acted }
        if (actions > 0) parts.add(if (actions == 1) "1 screen action" else "$actions screen actions")
        return parts.joinToString(" · ")
    }

    data class SummaryPart(val text: String, val failed: Boolean)

    fun summaryParts(summary: String): List<SummaryPart> =
        summary.split(" · ").filter { it.isNotEmpty() }.map { SummaryPart(it, it == FAILED_PHRASE) }

    data class WorkLabel(val text: String, val live: Boolean)

    fun workLabel(stepsSummary: String, live: Boolean, steps: List<ToolStep>, writing: Boolean, thinkingMs: Int): WorkLabel {
        val last = steps.lastOrNull()
        if (live && last != null && last.isActive) return WorkLabel(activeLabel(last), true)
        if (live && !writing) return WorkLabel("Thinking…", true)
        val own = if (live) "" else stepsSummary.trim()
        val summary = own.ifEmpty { summaryText(steps, thinkingMs) }
        if (summary.isNotEmpty()) return WorkLabel(summary, false)
        return WorkLabel(last?.title?.trim()?.ifEmpty { null } ?: "Used a tool", false)
    }

    /** The icon name of a step's kind (the app maps it to a Material icon). */
    fun iconKind(steps: List<ToolStep>): String = (steps.firstOrNull { it.isActive } ?: steps.firstOrNull())?.kind ?: ""

    fun announcement(step: ToolStep): String {
        if (step.status == "stopped") return ""
        val title = step.title.trim()
        if (step.failed) return listOf(title, step.error.trim()).filter { it.isNotEmpty() }.joinToString(". ")
        return title
    }

    data class ChipPlan(val chips: List<Source>, val more: Int)

    fun chipPlan(sources: List<Source>): ChipPlan {
        val all = ordered(sources)
        var chips = all.filter { it.read || it.cited }
        if (chips.isEmpty()) chips = all.take(3)
        return ChipPlan(chips, all.size - chips.size)
    }

    fun moreLabel(count: Int) = if (count == 1) "+1 result" else "+$count results"

    fun sourceName(source: Source): String {
        if (source.kind == "file") {
            val name = source.title.trim().ifEmpty { "File" }
            val place = source.place.trim()
            return if (place.isEmpty()) name else "$name, $place"
        }
        source.site.trim().takeIf { it.isNotEmpty() }?.let { return it }
        hostOf(source.url).takeIf { it.isNotEmpty() }?.let { return it }
        return source.title.trim().ifEmpty { "Web page" }
    }

    fun webUrl(source: Source): String? = if (source.kind == "web") SafeLink.web(source.url) else null

    fun hostOf(raw: String): String {
        val host = try {
            URI(raw.trim()).host
        } catch (_: Exception) {
            null
        } ?: return ""
        val lower = host.lowercase()
        return if (lower.startsWith("www.")) lower.drop(4) else lower
    }
}

/** The only addresses the app ever opens from text it was sent. */
object SafeLink {
    /** An http or https address with a host, or null. */
    fun web(raw: String): String? {
        val text = raw.trim()
        return try {
            val uri = URI(text)
            val scheme = uri.scheme?.lowercase()
            if ((scheme == "http" || scheme == "https") && !uri.host.isNullOrEmpty()) text else null
        } catch (_: Exception) {
            null
        }
    }

    fun mayOpen(raw: String): Boolean {
        if (raw.trim().lowercase().startsWith("mailto:")) return true
        return web(raw) != null
    }
}
