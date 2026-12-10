package com.exnihilo34.oracle.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class MarkdownTest {
    @Test
    fun blocksAreFound() {
        val blocks = Markdown.parse(
            """
            # Title ##
            Some **bold** text
            on two lines.

            - one
            - [x] two
              more of two
            1. first

            > quoted
            ---
            | a | b |
            |---|:-:|
            | 1 | 2 |
            ```kotlin
            val x = 1
            """.trimIndent(),
        )
        assertEquals(MdBlock.Heading(1, "Title"), blocks[0])
        assertEquals(MdBlock.Paragraph("Some **bold** text\non two lines."), blocks[1])
        val list = blocks[2] as MdBlock.ListBlock
        assertEquals(3, list.items.size)
        assertEquals(true, list.items[1].checked)
        assertEquals("two more of two", list.items[1].text)
        assertEquals(1, list.items[2].ordinal)
        assertEquals(MdBlock.Quote("quoted"), blocks[3])
        assertEquals(MdBlock.Rule, blocks[4])
        assertEquals(MdBlock.Table(listOf("a", "b"), listOf(listOf("1", "2"))), blocks[5])
        assertEquals(MdBlock.Code("kotlin", "val x = 1"), blocks[6])
    }

    @Test
    fun inlineStyles() {
        val spans = Markdown.inline("Hi **bold *both*** and `co*de*` ~~gone~~ snake_case_name")
        assertEquals("Hi bold both and co*de* gone snake_case_name", spans.joinToString("") { it.text })
        assertTrue(spans.first { it.text == "bold " }.bold)
        assertTrue(spans.first { it.text == "both" }.let { it.bold && it.italic })
        assertTrue(spans.first { it.text == "co*de*" }.code)
        assertTrue(spans.first { it.text == "gone" }.strike)
    }

    @Test
    fun linksFollowTheRule() {
        val open = Markdown.inline("See [the docs](https://example.com/a) or https://example.org.")
        assertEquals("https://example.com/a", open.first { it.text == "the docs" }.link)
        assertEquals("https://example.org", open.first { it.text == "https://example.org" }.link)
        val refused = Markdown.inline("See [x](https://evil.example/)", allowed = emptySet())
        assertEquals("See x (https://evil.example/)", refused.joinToString("") { it.text })
        assertNull(refused.firstOrNull { it.link != null })
        val script = Markdown.inline("[x](javascript:alert(1))")
        assertNull(script.firstOrNull { it.link != null })
        val picture = Markdown.inline("![a cat](https://example.com/cat.png)")
        assertEquals("a cat", picture.joinToString("") { it.text })
        assertNull(picture.firstOrNull { it.link != null })
    }
}
