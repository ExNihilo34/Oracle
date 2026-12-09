package com.exnihilo34.oracle.core

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.longOrNull
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/**
 * Tolerant reading of the PC's JSON (the same rules as the iPhone app's Decoding.swift): a missing
 * key, a null or a value of an unexpected type never fails the whole object; the field falls back
 * to its default instead. A list is read element by element and an element that can't be read is
 * left out, so one damaged step or source never costs a message.
 */
object J {
    val parser = Json { ignoreUnknownKeys = true; isLenient = false }

    fun parse(text: String): JsonElement? = try {
        parser.parseToJsonElement(text)
    } catch (_: Exception) {
        null
    }

    fun obj(text: String): JsonObject? = parse(text) as? JsonObject
}

private fun JsonObject.prim(key: String): JsonPrimitive? {
    val value = this[key]
    return if (value is JsonPrimitive && value !is JsonNull) value else null
}

/** A string, or [default] when the key is missing or not a string. */
fun JsonObject.str(key: String, default: String = ""): String {
    val p = prim(key) ?: return default
    return if (p.isString) p.content else default
}

fun JsonObject.strOrNull(key: String): String? {
    val p = prim(key) ?: return null
    return if (p.isString) p.content else null
}

fun JsonObject.bool(key: String, default: Boolean = false): Boolean {
    val p = prim(key) ?: return default
    if (p.isString) return default
    return p.booleanOrNull ?: default
}

fun JsonObject.boolOrNull(key: String): Boolean? {
    val p = prim(key) ?: return null
    if (p.isString) return null
    return p.booleanOrNull
}

/** A whole number (1.0 counts; 1.5 does not, as in Swift). */
fun JsonObject.intOrNull(key: String): Int? {
    val p = prim(key) ?: return null
    if (p.isString) return null
    p.longOrNull?.let { if (it in Int.MIN_VALUE..Int.MAX_VALUE) return it.toInt() }
    val d = p.doubleOrNull ?: return null
    return if (d == Math.floor(d) && !d.isInfinite() && d >= Int.MIN_VALUE && d <= Int.MAX_VALUE) d.toInt() else null
}

fun JsonObject.int(key: String, default: Int = 0): Int = intOrNull(key) ?: default

fun JsonObject.longOrNull(key: String): Long? {
    val p = prim(key) ?: return null
    if (p.isString) return null
    p.longOrNull?.let { return it }
    val d = p.doubleOrNull ?: return null
    return if (d == Math.floor(d) && !d.isInfinite()) d.toLong() else null
}

fun JsonObject.long(key: String, default: Long = 0): Long = longOrNull(key) ?: default

fun JsonObject.doubleOrNull(key: String): Double? {
    val p = prim(key) ?: return null
    if (p.isString) return null
    return p.doubleOrNull
}

fun JsonObject.double(key: String, default: Double = 0.0): Double = doubleOrNull(key) ?: default

fun JsonObject.objOrNull(key: String): JsonObject? = this[key] as? JsonObject

/** A list read element by element; a value that is not a list is an empty list. */
fun <T> JsonObject.list(key: String, read: (JsonElement) -> T?): List<T> {
    val array = this[key] as? JsonArray ?: return emptyList()
    return array.mapNotNull { element ->
        try {
            read(element)
        } catch (_: Exception) {
            null
        }
    }
}

/** As [list], but null when the key is missing or not a list ("absent means not known"). */
fun <T> JsonObject.listOrNull(key: String, read: (JsonElement) -> T?): List<T>? {
    if (this[key] !is JsonArray) return null
    return list(key, read)
}

fun JsonObject.strings(key: String): List<String> =
    list(key) { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }

/** Reads an object element of a list with [read]; anything else is skipped. */
fun <T> objects(read: (JsonObject) -> T?): (JsonElement) -> T? = { element -> (element as? JsonObject)?.let(read) }

fun JsonObject.date(key: String): Long? = IsoDate.parse(strOrNull(key))

/**
 * ISO 8601 dates as Python's `isoformat()` writes them: with or without fractional seconds (any
 * number of digits), with "Z", "+00:00" or no zone (taken as UTC). Returns epoch milliseconds.
 */
object IsoDate {
    fun parse(raw: String?): Long? {
        val text = raw?.trim().orEmpty()
        if (text.isEmpty()) return null
        try {
            return OffsetDateTime.parse(text.replace(' ', 'T'), DateTimeFormatter.ISO_OFFSET_DATE_TIME).toInstant().toEpochMilli()
        } catch (_: Exception) {
        }
        try {
            return Instant.parse(text.replace(' ', 'T')).toEpochMilli()
        } catch (_: Exception) {
        }
        try {
            return LocalDateTime.parse(text.replace(' ', 'T'), DateTimeFormatter.ISO_LOCAL_DATE_TIME).toInstant(ZoneOffset.UTC).toEpochMilli()
        } catch (_: Exception) {
        }
        return null
    }

    fun format(millis: Long): String = DateTimeFormatter.ISO_INSTANT.format(Instant.ofEpochMilli(millis))
}
