package com.exnihilo34.oracle.core

/**
 * The context size of the current model: how much of the chat it can see at once (docs/API.md,
 * "Context size"). Same rules and words as ui/context.js on the PC and ContextSize.swift.
 * The size belongs to the model: POST /api/models/context {id, contextSize} (0 Auto, -1 Max).
 */
object ContextSize {
    const val TITLE = "Context size"
    const val AUTO = 0
    const val MAX = -1
    const val FOOTNOTE = "How much of the chat the model can see at once, for this model in every chat. " +
        "Bigger uses more memory. Changing it reloads the model."
    val SIZES = listOf(8192, 16384, 32768, 65536, 131072, 262144)

    data class Row(val value: Int, val label: String, val help: String)

    /** 16384 -> "16K", 1048576 -> "1M", 0 -> "". */
    fun short(tokens: Int?): String {
        val n = tokens ?: 0
        if (n <= 0) return ""
        if (n >= 1_048_576 && n % 1_048_576 == 0) return "${n / 1_048_576}M"
        if (n >= 1024) return "${Math.round(n / 1024.0)}K"
        return n.toString()
    }

    /** The chosen value: Auto for anything the PC sends that isn't Max or a size. */
    fun setting(raw: Int?): Int = if (raw == MAX || (raw ?: 0) > 0) raw!! else AUTO

    fun label(value: Int, max: Int = 0): String = when {
        value == MAX -> if (max > 0) "Max (${short(max)})" else "Max"
        value > 0 -> short(value)
        else -> "Auto"
    }

    /** The detail line of the Tools sheet: "Auto · 16K now", "32K", "Max (128K)". */
    fun detail(setting: Int, max: Int, live: Int?): String {
        val chosen = label(setting(setting), max)
        val now = short(live)
        return if (now.isNotEmpty() && now != chosen && !chosen.contains("($now)")) "$chosen · $now now" else chosen
    }

    private fun help(n: Int) = when {
        n <= 8192 -> "Least memory, short chats"
        n <= 16384 -> "Everyday chats"
        n <= 32768 -> "Long chats, web search, files"
        n <= 65536 -> "Long documents, more memory"
        else -> "Very long, lots of memory"
    }

    /** Auto, the sizes below the model's maximum (all when it isn't known), the current choice, Max. */
    fun rows(setting: Int, max: Int): List<Row> {
        val sizes = SIZES.filter { max <= 0 || it < max }.toMutableList()
        if (setting > 0 && setting !in sizes && (max <= 0 || setting < max)) { sizes += setting; sizes.sort() }
        return listOf(Row(AUTO, "Auto", "Fits this computer")) +
            sizes.map { Row(it, short(it), help(it)) } +
            Row(MAX, label(MAX, max), "The most this model takes")
    }

    /** The ticked row: an exact size at the model's maximum ticks Max. */
    fun checked(setting: Int, max: Int): Int = if (setting > 0 && max > 0 && setting >= max) MAX else setting(setting)

    fun changed(value: Int, max: Int, modelName: String, loaded: Boolean, notice: String): String = when {
        notice.isNotEmpty() -> notice
        loaded -> "Reloading ${modelName.ifEmpty { "the model" }} with a context size of ${label(value, max)}…"
        else -> "Context size ${label(value, max)}. It applies when ${modelName.ifEmpty { "the model" }} loads."
    }
}
