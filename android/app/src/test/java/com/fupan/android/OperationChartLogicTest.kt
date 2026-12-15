package com.fupan.android

import com.fupan.android.domain.logic.OperationChartLogic
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.model.OperationRecord
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalDate

class OperationChartLogicTest {
    private val calendar = listOf(
        "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
        "2026-12-14", "2026-12-16", "2026-12-17", "2026-12-18", // 12-15 为休市日
    )

    private fun rec(date: String, total: Int = 6) = OperationRecord(
        date = date,
        total = total,
        verdict = ScoreRules.verdict(total),
        scores = linkedMapOf("mood" to 2, "trend" to 2, "volume" to 1, "direction" to 1, "profit" to 0),
        kind = ScoreRules.KIND_PARTICIPATION,
        ts = "$date 20:00:00",
    )

    @Test
    fun dirtyNonTradingWeekendHolidayAndFutureRecordsAreRemovedAndSorted() {
        val records = listOf(
            rec("2026-12-17"),
            rec("2026-12-15"), // 休市日脏数据
            rec("2026-12-13"), // 周日
            rec("2026-12-19"), // 未来日期（today=12-18）
            rec("bad-date"),
            rec("2026-12-09"),
        )
        val out = OperationChartLogic.filterForPeriod(
            records, today = LocalDate.parse("2026-12-18"), calendarRaw = calendar, periodDays = null,
        )
        assertEquals(listOf("2026-12-09", "2026-12-17"), out.map { it.date })
    }

    @Test
    fun periodKeepsOnlyRecordsInsideLastNTradingDays() {
        val records = listOf(
            rec("2026-12-07"), rec("2026-12-10"), rec("2026-12-14"), rec("2026-12-16"), rec("2026-12-18"),
        )
        val today = LocalDate.parse("2026-12-18")
        // 最近 3 个交易日：12-16、12-17、12-18（12-15 休市）
        val three = OperationChartLogic.filterForPeriod(records, today, calendar, 3)
        assertEquals(listOf("2026-12-16", "2026-12-18"), three.map { it.date })
        val all = OperationChartLogic.filterForPeriod(records, today, calendar, null)
        assertEquals(5, all.size)
    }

    @Test
    fun emptyCalendarFallsBackToWeekdaysAndStillDropsWeekends() {
        val records = listOf(rec("2026-12-18"), rec("2026-12-19"), rec("2026-12-20"))
        val out = OperationChartLogic.filterForPeriod(records, LocalDate.parse("2026-12-20"), emptyList(), null)
        assertEquals(listOf("2026-12-18"), out.map { it.date })
    }
}
