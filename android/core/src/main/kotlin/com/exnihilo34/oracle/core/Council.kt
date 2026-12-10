package com.exnihilo34.oracle.core

import kotlinx.serialization.json.JsonObject

// The Council (Oracle 2.3, docs/API.md "The council"): several local models work on a reply
// together. The record a reply carries, and the words and rules, as pure functions. The iPhone app
// has the same in Council.swift and the web app in ui/council.js.

data class CouncilSeat(
    val n: Int,
    val seatId: String = "",
    val name: String = "",
    val role: String = "",
    val roleLabel: String = "",
    val modelId: String = "",
    val modelName: String = "",
    val problem: String = "",
    val standIn: Boolean = false,
) {
    val modelText: String get() = modelName.ifEmpty { modelId }

    companion object {
        fun from(o: JsonObject): CouncilSeat? {
            val n = o.intOrNull("n") ?: return null
            if (n < 0) return null
            return CouncilSeat(n, o.str("id"), o.str("name"), o.str("role"), o.str("roleLabel"), o.str("modelId"), o.str("modelName"), o.str("problem"), o.bool("standIn"))
        }
    }
}

data class CouncilModelRef(val modelId: String = "", val modelName: String = "") {
    val displayName: String get() = modelName.ifEmpty { modelId }

    companion object {
        fun from(o: JsonObject?) = if (o == null) CouncilModelRef() else CouncilModelRef(o.str("modelId"), o.str("modelName"))
    }
}

data class ReviewVerdict(val blockers: Int = 0, val majors: Int = 0, val minors: Int = 0) {
    companion object {
        fun from(o: JsonObject) = ReviewVerdict(maxOf(0, o.int("blockers")), maxOf(0, o.int("majors")), maxOf(0, o.int("minors")))
    }
}

data class CouncilTurn(
    val id: String,
    val kind: String,
    val round: Int = 1,
    val status: String = "done",
    val text: String = "",
    val seat: Int? = null,
    val error: String = "",
    val ms: Int? = null,
    val tokens: Int? = null,
    val thinking: Boolean = false,
    val cut: Boolean = false,
    val vote: String = "",
    val stakes: String = "",
    val verdict: ReviewVerdict? = null,
) {
    val shownStatus: String get() = if (status in STATUSES) status else "done"
    val isActive: Boolean get() = status == "waiting" || status == "running"

    companion object {
        val STATUSES = setOf("waiting", "running", "done", "error", "stopped", "skipped")

        fun from(o: JsonObject): CouncilTurn? {
            val id = o.str("id")
            val kind = o.str("kind")
            if (id.isEmpty() || kind.isEmpty()) return null
            return CouncilTurn(
                id, kind, maxOf(1, o.int("round", 1)), o.str("status"), o.str("text"), o.intOrNull("seat"), o.str("error"),
                o.intOrNull("ms"), o.intOrNull("tokens"), o.bool("thinking"), o.bool("cut"), o.str("vote"), o.str("stakes"),
                o.objOrNull("verdict")?.let(ReviewVerdict::from),
            )
        }
    }
}

data class MagiTally(val round: Int = 1, val approvals: Int = 0, val denials: Int = 0, val of: Int = 3, val stakes: String = "routine", val required: Int = 2, val result: String = "") {
    companion object {
        fun from(o: JsonObject) = MagiTally(o.int("round", 1), o.int("approvals"), o.int("denials"), o.int("of", 3), o.str("stakes", "routine"), o.int("required", 2), o.str("result"))
    }
}

data class MagiState(
    val result: String = "pending",
    val round: Int? = null,
    val approvals: Int? = null,
    val denials: Int? = null,
    val of: Int? = null,
    val stakes: String = "",
    val required: Int? = null,
    val rounds: List<MagiTally> = emptyList(),
) {
    companion object {
        fun from(o: JsonObject) = MagiState(
            o.str("result", "pending"), o.intOrNull("round"), o.intOrNull("approvals"), o.intOrNull("denials"), o.intOrNull("of"),
            o.str("stakes"), o.intOrNull("required"), o.list("rounds", objects(MagiTally::from)),
        )
    }
}

data class TriState(
    val tier: Int = 0,
    val fixRounds: Int = 0,
    val deltaRounds: Int = 0,
    val optimized: Boolean = false,
    val setAside: Boolean = false,
    val open: List<String> = emptyList(),
    val questions: List<String> = emptyList(),
    val state: String = "working",
) {
    companion object {
        fun from(o: JsonObject) = TriState(
            o.int("tier"), o.int("fixRounds"), o.int("deltaRounds"), o.bool("optimized"), o.bool("setAside"),
            o.strings("open"), o.strings("questions"), o.str("state", "working"),
        )
    }
}

/** What a council did for one reply (Message.council). A record of an unknown style counts as none. */
data class CouncilRecord(
    val style: String,
    val seats: List<CouncilSeat> = emptyList(),
    val chair: CouncilModelRef = CouncilModelRef(),
    val turns: List<CouncilTurn> = emptyList(),
    val phase: String = "seats",
    val final: CouncilModelRef? = null,
    val ms: Int? = null,
    val sideBySide: Boolean = false,
    val sameModel: List<String> = emptyList(),
    val routedTo: Int? = null,
    val magi: MagiState? = null,
    val tri: TriState? = null,
    val error: String = "",
) {
    companion object {
        fun from(o: JsonObject): CouncilRecord? {
            val style = o.str("style")
            if (style !in Council.storedStyles) return null
            return CouncilRecord(
                style, o.list("seats", objects(CouncilSeat::from)), CouncilModelRef.from(o.objOrNull("chair")),
                o.list("turns", objects(CouncilTurn::from)), o.str("phase", "seats"), o.objOrNull("final")?.let { CouncilModelRef.from(it) },
                o.intOrNull("ms"), o.bool("sideBySide"), o.strings("sameModel"), o.intOrNull("routedTo"),
                o.objOrNull("magi")?.let(MagiState::from), o.objOrNull("tri")?.let(TriState::from), o.str("error"),
            )
        }
    }
}

data class CouncilLineupSeat(val name: String, val role: String) {
    companion object {
        fun from(o: JsonObject) = CouncilLineupSeat(o.str("name"), o.str("role"))
    }
}

object Council {
    val styles = listOf("off", "merge", "review", "debate", "route", "triumvirate", "magi")
    val storedStyles = styles.drop(1)

    const val TITLE = "Council"
    const val FOOTNOTE = "For this chat. A council takes longer than one model: each seat writes first."
    const val SEATS_ON_PC = "Choose who sits in each style's seats, and their models, on your PC in Settings → Council."

    fun isStyle(value: String) = value in styles
    fun style(stored: String) = if (isStyle(stored)) stored else "off"

    data class Words(val label: String, val help: String)

    fun words(style: String) = when (style) {
        "merge" -> Words("Merge", "Every seat answers; the chair combines")
        "review" -> Words("Review", "Seat 1 drafts; the others critique it")
        "debate" -> Words("Debate", "Seats improve after reading each other")
        "route" -> Words("Route", "The chair picks the best seat each time")
        "triumvirate" -> Words("Triumvirate", "Contract, build, review, fix, optimize")
        "magi" -> Words("Magi", "Three judges vote on the reply")
        else -> Words("Off", "One model answers")
    }

    fun roleLabel(role: String) = when (role) {
        "creative" -> "Creative"; "skeptic" -> "Skeptic"; "expert" -> "Expert"; "teacher" -> "Teacher"
        "custom" -> "Custom"; "builder" -> "Builder"; "reviewer" -> "Reviewer"; "optimizer" -> "Optimizer"
        "scientist" -> "Scientist"; "protector" -> "Protector"; "intuitive" -> "Intuitive"; "chair" -> "Chair"
        else -> "Analyst"
    }

    fun joinNames(names: List<String>): String =
        if (names.size <= 1) names.joinToString("") else names.dropLast(1).joinToString(", ") + " and " + names.last()

    fun lineupLine(lineups: Map<String, List<CouncilLineupSeat>>, style: String): String {
        if (style !in storedStyles) return ""
        val seats = lineups[style].orEmpty()
        if (seats.isEmpty()) return ""
        val names = seats.map { it.name.trim().ifEmpty { roleLabel(it.role) } }
        return "${if (seats.size == 1) "1 seat" else "${seats.size} seats"}: ${joinNames(names)}."
    }

    fun isLive(message: ChatMessage): Boolean {
        val record = message.council ?: return false
        return message.pending && record.phase == "seats"
    }

    fun activeTurn(record: CouncilRecord): CouncilTurn? =
        record.turns.firstOrNull { it.status == "running" } ?: record.turns.firstOrNull { it.status == "waiting" }

    fun seat(record: CouncilRecord, n: Int?): CouncilSeat? {
        if (n == null) return null
        if (n == 0) return CouncilSeat(0, name = "The chair", role = "chair", roleLabel = "Chair", modelId = record.chair.modelId, modelName = record.chair.modelName)
        return record.seats.firstOrNull { it.n == n }
    }

    fun kindWord(kind: String) = when (kind) {
        "draft" -> "Answer"; "critique" -> "Critique"; "revision" -> "Improved answer"; "route" -> "Choice of seat"
        "contract" -> "Contract"; "build" -> "Build"; "review" -> "Review"; "fix" -> "Fixes"; "spot-check" -> "Spot check"
        "optimize" -> "Debug and optimize"; "delta-review" -> "Review of the changes"; "proposal" -> "Proposed reply"
        "vote" -> "Vote"; "amend" -> "Amended reply"
        else -> "Work"
    }

    fun turnTitle(turn: CouncilTurn, record: CouncilRecord, steps: List<ToolStep>): String {
        steps.firstOrNull { it.id == turn.id }?.title?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
        val name = seat(record, turn.seat)?.name.orEmpty()
        return "${name.ifEmpty { "The council" }}: ${kindWord(turn.kind)}"
    }

    fun turnMeta(turn: CouncilTurn, record: CouncilRecord): String {
        val bits = mutableListOf<String>()
        seat(record, turn.seat)?.modelText?.takeIf { it.isNotEmpty() }?.let(bits::add)
        turn.tokens?.takeIf { it > 0 }?.let { bits.add(if (it == 1) "1 token" else "${Format.number(it)} tokens") }
        turn.ms?.takeIf { it > 0 }?.let { bits.add(if (it < 1000) "under 1 s" else "${Math.round(it / 1000.0)} s") }
        return bits.joinToString(" · ")
    }

    fun statusWord(status: String) = when (status) {
        "waiting" -> "Waiting"; "running" -> "Writing"; "error" -> "Didn't work"; "stopped" -> "Stopped"; "skipped" -> "Sat out"
        else -> "Done"
    }

    /** The council's part of a finished reply's summary, as the PC writes it. */
    fun phrase(steps: List<ToolStep>): String {
        val council = steps.filter { it.kind == "council" }
        if (council.isEmpty()) return ""
        for (stage in listOf("tally", "summary", "route")) {
            val found = council.lastOrNull { it.stage == stage && it.status == "done" } ?: continue
            val title = found.title
            return if (stage == "tally") "Magi: " + title.take(1).lowercase() + title.drop(1) else title
        }
        val seats = council.mapNotNull { if (it.status == "done") it.seat else null }.filter { it > 0 }.toSet()
        if (seats.isEmpty()) return ""
        return if (seats.size == 1) "Council of 1" else "Council of ${seats.size}"
    }

    fun withoutCouncil(summary: String, steps: List<ToolStep>): String {
        val council = phrase(steps)
        if (council.isEmpty()) return summary
        if (summary == council) return ""
        val lead = "$council · "
        return if (summary.startsWith(lead)) summary.drop(lead.length) else summary
    }

    /** The reply as its work row sees it: without the council's steps and part of the summary. */
    fun workMessage(message: ChatMessage): ChatMessage {
        if (message.council == null || message.steps.none { it.kind == "council" }) return message
        return message.copy(stepsSummary = withoutCouncil(message.stepsSummary, message.steps), steps = message.steps.filter { it.kind != "council" })
    }

    data class RowLabel(val text: String, val live: Boolean)

    fun label(message: ChatMessage): RowLabel {
        val record = message.council ?: return RowLabel("", false)
        if (isLive(message)) {
            val turn = activeTurn(record)
            if (turn != null) {
                val title = turnTitle(turn, record, message.steps)
                return RowLabel(if (title.endsWith("…") || title.endsWith(".")) title else "$title…", true)
            }
            return RowLabel("${words(record.style).label} council at work…", true)
        }
        val said = phrase(message.steps)
        if (said.isNotEmpty()) return RowLabel(said, false)
        val done = record.turns.mapNotNull { if (it.status == "done") it.seat else null }.filter { it > 0 }.toSet()
        if (done.isNotEmpty()) return RowLabel(if (done.size == 1) "Council of 1" else "Council of ${done.size}", false)
        return RowLabel("${words(record.style).label} council", false)
    }

    fun badge(record: CouncilRecord, label: RowLabel): String {
        if (label.live || label.text.startsWith("Magi") || label.text.startsWith("Triumvirate")) return ""
        return words(record.style).label
    }

    fun footLine(record: CouncilRecord): String {
        val bits = mutableListOf<String>()
        if (record.phase != "seats") record.final?.displayName?.takeIf { it.isNotEmpty() }?.let { bits.add("Final answer by $it") }
        record.ms?.takeIf { it >= 1000 }?.let { bits.add("the council took ${Math.round(it / 1000.0)} s") }
        if (record.sideBySide) bits.add("seats ran side by side")
        val line = bits.joinToString(", ")
        if (line.isEmpty()) return ""
        return line.take(1).uppercase() + line.drop(1) + "."
    }

    /**
     * Adds a "councilText" event's text to its turn. `at` counts Unicode code points (as Python
     * counts). Text the app has already is not added twice; a gap waits for the next record.
     * Returns the new record, or null when nothing changed.
     */
    fun applyText(record: CouncilRecord, turnId: String, at: Int, add: String): CouncilRecord? {
        if (at < 0) return null
        val index = record.turns.indexOfFirst { it.id == turnId }
        if (index < 0) return null
        val have = record.turns[index].text.codePoints().toArray()
        if (at > have.size) return null
        val next = have.copyOfRange(0, at) + add.codePoints().toArray()
        if (next.size <= have.size && have.copyOfRange(0, next.size).contentEquals(next)) return null
        val text = String(next, 0, next.size)
        val turns = record.turns.toMutableList()
        turns[index] = turns[index].copy(text = text, thinking = if (add.isNotEmpty()) false else turns[index].thinking)
        return record.copy(turns = turns)
    }

    fun stakesWord(stakes: String) = when (stakes) {
        "consequential" -> "Consequential"; "critical" -> "Critical"; else -> "Routine"
    }

    data class MagiTile(val seat: CouncilSeat, val turn: CouncilTurn?, val vote: String, val stakes: String, val status: String) {
        val voteText: String
            get() = when {
                vote == "approve" -> "Approve"
                vote == "deny" -> "Deny"
                status == "running" -> "Voting…"
                status == "skipped" -> "Sat out"
                status == "done" -> "No clear vote"
                status == "error" || status == "stopped" -> "No vote"
                else -> "Waiting"
            }
    }

    fun magiTiles(record: CouncilRecord): List<MagiTile> {
        if (record.style != "magi") return emptyList()
        val votes = record.turns.filter { it.kind == "vote" }
        val round = votes.maxOfOrNull { it.round } ?: 0
        return record.seats.map { seat ->
            val turn = votes.lastOrNull { it.seat == seat.n && it.round == round } ?: votes.lastOrNull { it.seat == seat.n }
            var vote = ""
            var stakes = ""
            var status = if (seat.problem.isEmpty()) "waiting" else "skipped"
            if (turn != null) {
                if (turn.status == "done" && (turn.vote == "approve" || turn.vote == "deny")) vote = turn.vote
                if (turn.stakes in setOf("routine", "consequential", "critical")) stakes = turn.stakes
                status = turn.status
            }
            MagiTile(seat, turn, vote, stakes, status)
        }
    }

    data class MagiOutcome(val title: String, val detail: String, val result: String)

    fun magiResult(record: CouncilRecord): MagiOutcome {
        val magi = record.magi
        if (magi == null || magi.result !in setOf("approved", "denied", "none")) return MagiOutcome("", "", magi?.result.orEmpty())
        if (magi.result == "none") return MagiOutcome("No clear vote", "The judges' votes couldn't be read, so the reply was written without them.", "none")
        val of = magi.of ?: 3
        val approvals = magi.approvals ?: 0
        val required = magi.required ?: if (magi.stakes == "critical") of else of / 2 + 1
        val amended = (magi.round ?: 1) > 1
        val title = if (magi.result == "approved") "Approved${if (amended) " on the amended reply" else ""}, $approvals of $of" else "Denied, $approvals of $of approved"
        val need = if (required >= of) "all $of must approve" else "$required of $of must approve"
        return MagiOutcome(title, "${stakesWord(magi.stakes)} stakes: $need.", magi.result)
    }

    fun tierWords(tier: Int) = when (tier) {
        1 -> Words("Tier 1", "Changes you can undo")
        2 -> Words("Tier 2", "Hard to undo")
        else -> Words("Tier 0", "Only informs")
    }

    data class TriView(
        val title: String,
        val tier: Int,
        val open: List<String>,
        val questions: List<String>,
        val optimized: Boolean,
        val setAside: Boolean,
        val state: String,
    ) {
        val showsTier: Boolean get() = state != "unseated" && state != "no-answer"
    }

    fun triView(record: CouncilRecord, steps: List<ToolStep>): TriView? {
        val tri = record.tri
        if (record.style != "triumvirate" || tri == null) return null
        var title = steps.lastOrNull { it.kind == "council" && it.stage == "summary" && it.title.isNotEmpty() }?.title.orEmpty()
        if (title.isEmpty()) {
            title = when (tri.state) {
                "working" -> ""
                "unseated" -> "The Triumvirate couldn't sit"
                "no-answer" -> "The Builder couldn't build an answer"
                "stopped" -> "Stopped"
                else -> "Triumvirate"
            }
        }
        fun list(items: List<String>) = items.filter { it.isNotBlank() }.take(8)
        return TriView(title, if (tri.tier in 0..2) tri.tier else 0, list(tri.open), list(tri.questions), tri.optimized, tri.setAside, tri.state)
    }

    fun sameModelLine(record: CouncilRecord): String {
        val names = record.sameModel.filter { it.isNotEmpty() }
        return if (names.size > 1) "${joinNames(names)} used the same model." else ""
    }

    private val reviewHeads = listOf("FINDINGS", "COVERAGE", "VERDICT")

    fun formHeads(kind: String): List<String>? = when (kind) {
        "contract" -> listOf("GOAL", "CHECKS", "OUT OF SCOPE", "QUESTIONS", "SIDE-EFFECT TIER")
        "build" -> listOf("ANSWER", "ASSUMPTIONS", "CONTRACT CONCERNS")
        "review", "spot-check", "delta-review" -> reviewHeads
        "fix" -> listOf("RESOLUTIONS", "REVISED ANSWER")
        "optimize" -> listOf("DEBUG LOG", "IMPROVEMENTS", "REVISED ANSWER")
        "vote" -> listOf("REASONS", "CONDITIONS", "STAKES", "VOTE")
        else -> null
    }

    private fun sentence(word: String) = word.take(1).uppercase() + word.drop(1).lowercase()

    /** A turn's text for reading: form headings in bold and sentence case, review tags as words. */
    fun turnMarkdown(text: String, kind: String): String {
        val heads = formHeads(kind) ?: return text
        val names = heads.joinToString("|") { Regex.escape(it) }
        val head = Regex("^[ \\t]*(?:#{1,6}[ \\t]+)?[*_]{0,2}($names)[*_]{0,2}[ \\t]*:[*_]{0,2}[ \\t]*(.*)$", setOf(RegexOption.IGNORE_CASE, RegexOption.MULTILINE))
        var out = head.replace(text) { m ->
            val word = sentence(m.groupValues[1])
            val value = m.groupValues[2].trim()
            if (value.isEmpty()) "\n**$word**\n" else {
                val shouted = Regex("^[A-Z]{2,}$").matches(value)
                "\n**$word:** ${if (shouted) sentence(value) else value}\n"
            }
        }
        if (heads == reviewHeads) {
            val severity = Regex("^([ \\t]*(?:[-*+][ \\t]+|\\d+[.)][ \\t]+)?)\\[(BLOCKER|MAJOR|MINOR)][ \\t]*", setOf(RegexOption.IGNORE_CASE, RegexOption.MULTILINE))
            out = severity.replace(out) { m -> "${m.groupValues[1]}**${sentence(m.groupValues[2])}:** " }
        }
        out = out.trimStart('\n')
        return Regex("\\n{3,}").replace(out, "\n\n")
    }
}
