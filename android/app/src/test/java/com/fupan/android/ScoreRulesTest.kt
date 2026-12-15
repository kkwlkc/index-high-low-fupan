package com.fupan.android

import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.logic.ScoreTier
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class ScoreRulesTest {
    private fun scores(mood: Int, trend: Int, volume: Int, direction: Int, profit: Int) =
        mapOf("mood" to mood, "trend" to trend, "volume" to volume, "direction" to direction, "profit" to profit)

    @Test
    fun fiveDimensionsInFixedOrder() {
        assertEquals(listOf("mood", "trend", "volume", "direction", "profit"), ScoreRules.KEYS)
        assertEquals(5, ScoreRules.DIMENSIONS.size)
        assertEquals(10, ScoreRules.MAX_SCORE)
        assertTrue(ScoreRules.DIMENSIONS.all { it.options.map { o -> o.score } == listOf(2, 1, 0) })
    }

    @Test
    fun verdictBoundariesMatchDesktopRules() {
        assertEquals("观望", ScoreRules.verdict(0))
        assertEquals("观望", ScoreRules.verdict(1))
        assertEquals("试错(5%)", ScoreRules.verdict(2))
        assertEquals("试错(5%)", ScoreRules.verdict(4))
        assertEquals("投入(10-20%)", ScoreRules.verdict(5))
        assertEquals("投入(10-20%)", ScoreRules.verdict(10))
        assertEquals("投入", ScoreRules.shortVerdict(7))
    }

    @Test
    fun tierAndAdvice() {
        assertEquals(ScoreTier.HIGH, ScoreRules.tier(5))
        assertEquals(ScoreTier.MID, ScoreRules.tier(2))
        assertEquals(ScoreTier.LOW, ScoreRules.tier(1))
        assertEquals("投入：仓位占总体 10-20%", ScoreRules.advice(5, ScoreRules.KIND_JUDGEMENT))
        assertTrue(ScoreRules.advice(3, ScoreRules.KIND_JUDGEMENT).contains("判断性试错仅模拟买入"))
        assertTrue(ScoreRules.advice(3, ScoreRules.KIND_JUDGEMENT).contains("一半"))
        assertEquals("试错：仓位占总体 5%", ScoreRules.advice(3, ScoreRules.KIND_PARTICIPATION))
        assertTrue(ScoreRules.advice(0, ScoreRules.KIND_PARTICIPATION).startsWith("观望"))
    }

    @Test
    fun completenessAndTotals() {
        val full = scores(2, 2, 1, 1, 0)
        assertTrue(ScoreRules.isComplete(full))
        assertEquals(6, ScoreRules.total(full))
        assertFalse(ScoreRules.isComplete(full - "profit"))
        assertFalse(ScoreRules.isComplete(full + ("mood" to 3)))
        assertFalse(ScoreRules.isComplete(full + ("extra" to 1)))
        assertEquals(6, ScoreRules.partialTotal(full - "profit"))
        assertEquals(0, ScoreRules.partialTotal(mapOf("mood" to 9)))
        assertThrows(IllegalArgumentException::class.java) { ScoreRules.total(full - "profit") }
    }

    @Test
    fun labelsAndKindNormalization() {
        assertEquals("强", ScoreRules.optionLabel("mood", 2))
        assertEquals("弱", ScoreRules.optionLabel("mood", 0))
        assertEquals("增量", ScoreRules.optionLabel("volume", 2))
        assertEquals("-", ScoreRules.optionLabel("mood", null))
        assertEquals("-", ScoreRules.optionLabel("unknown", 2))
        assertEquals(ScoreRules.KIND_PARTICIPATION, ScoreRules.normalizeKind("非法方式"))
        assertEquals(ScoreRules.KIND_JUDGEMENT, ScoreRules.normalizeKind(ScoreRules.KIND_JUDGEMENT))
    }
}
