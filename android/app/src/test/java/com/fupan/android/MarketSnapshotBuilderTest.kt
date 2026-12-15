package com.fupan.android

import com.fupan.android.domain.logic.MarketSnapshotBuilder
import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import org.junit.Assert.assertEquals
import org.junit.Test

class MarketSnapshotBuilderTest {
    private val date = "2026-12-11"

    @Test
    fun buildsFullSnapshotInSpecifiedFormat() {
        val market = MarketDay(date, 1.234, 3500, 1500, 50, 5, 45, 3, 10, 20, 6, 3, 2, 5)
        val hs300 = IndexDay("000300", date, 10, 2, 12.3, emptyList(), emptyList())
        val zz2000 = IndexDay("932000", date, 20, 5, null, emptyList(), emptyList())
        val block = BlockDay(date, 12, 4, emptyList(), emptyList())
        val margin = MarginDay(date, 100.0, 200.0, 300.0, 600.0, 12.34)
        val text = MarketSnapshotBuilder.build(date, market, hs300, zz2000, block, margin)
        assertEquals(
            "成交 1.23万亿 ｜ 涨停 50 / 跌停 3 / 炸板 10 / 最高 5板 ｜ " +
                "沪深300新高 10/新低 2 · 中证2000新高 20/新低 5 ｜ OBV强势板块 12个 ｜ 两融 +12.34亿",
            text,
        )
    }

    @Test
    fun missingFieldsRenderDashes() {
        val text = MarketSnapshotBuilder.build(date, null, null, null, null, null)
        assertEquals(
            "成交 - ｜ 涨停 - / 跌停 - / 炸板 - / 最高 -板 ｜ " +
                "沪深300新高 -/新低 - · 中证2000新高 -/新低 - ｜ OBV强势板块 - ｜ 两融 -",
            text,
        )
    }

    @Test
    fun negativeAndMissingMarginChange() {
        val block = BlockDay(date, 0, 0, emptyList(), emptyList())
        val negative = MarginDay(date, 1.0, 2.0, 3.0, 6.0, -5.6)
        assertEquals(
            "成交 - ｜ 涨停 - / 跌停 - / 炸板 - / 最高 -板 ｜ " +
                "沪深300新高 -/新低 - · 中证2000新高 -/新低 - ｜ OBV强势板块 0个 ｜ 两融 -5.60亿",
            MarketSnapshotBuilder.build(date, null, null, null, block, negative),
        )
        val incomplete = MarginDay(date, 1.0, 2.0, null, null, null)
        val text = MarketSnapshotBuilder.build(date, null, null, null, null, incomplete)
        assertEquals(true, text.endsWith("两融 -"))
    }
}
