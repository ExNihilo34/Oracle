package com.exnihilo34.oracle.core

import kotlin.test.Test
import kotlin.test.assertEquals

class ContextSizeTest {
    @Test
    fun shortSizes() {
        assertEquals("16K", ContextSize.short(16384))
        assertEquals("40K", ContextSize.short(40960))
        assertEquals("1M", ContextSize.short(1_048_576))
        assertEquals("", ContextSize.short(0))
        assertEquals("", ContextSize.short(null))
    }

    @Test
    fun rowsFollowTheModelsMaximum() {
        assertEquals(listOf(0, 8192, 16384, 32768, -1), ContextSize.rows(0, 40960).map { it.value })
        assertEquals("Max (40K)", ContextSize.rows(0, 40960).last().label)
        assertEquals(listOf(0) + ContextSize.SIZES + -1, ContextSize.rows(0, 0).map { it.value })
        assert(ContextSize.rows(12000, 131072).any { it.value == 12000 })
    }

    @Test
    fun tickedRowAndWords() {
        assertEquals(-1, ContextSize.checked(131072, 131072))
        assertEquals(32768, ContextSize.checked(32768, 131072))
        assertEquals(0, ContextSize.checked(-5, 131072))
        assertEquals("Auto · 16K now", ContextSize.detail(0, 131072, 16384))
        assertEquals("32K", ContextSize.detail(32768, 131072, 32768))
        assertEquals("Max (128K)", ContextSize.detail(-1, 131072, 131072))
        assertEquals("Reloading Qwen with a context size of 32K…", ContextSize.changed(32768, 0, "Qwen", true, ""))
        assertEquals("Later.", ContextSize.changed(32768, 0, "Qwen", true, "Later."))
    }
}
