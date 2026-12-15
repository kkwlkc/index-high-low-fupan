package com.fupan.android

import com.fupan.android.domain.logic.TradeCalendarLogic
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

class TradeCalendarLogicTest {
    // 2026-12-07(一) ~ 2026-12-18(五)，人为把 12-15(二) 设为休市日，用于验证节假日而不是简单周末近似
    private val calendar = setOf(
        "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
        "2026-12-14", "2026-12-16", "2026-12-17", "2026-12-18",
    )

    private fun d(text: String): LocalDate = LocalDate.parse(text)

    @Test
    fun holidayInsideCalendarCoverageIsNotTradingDay() {
        assertFalse(TradeCalendarLogic.isTradingDay(d("2026-12-15"), calendar))
        assertTrue(TradeCalendarLogic.isTradingDay(d("2026-12-16"), calendar))
        assertFalse(TradeCalendarLogic.isTradingDay(d("2026-12-13"), calendar)) // 周日
    }

    @Test
    fun outsideCalendarFallsBackToWeekday() {
        assertFalse(TradeCalendarLogic.isTradingDay(d("2027-03-06"), calendar)) // 周六
        assertTrue(TradeCalendarLogic.isTradingDay(d("2027-03-08"), calendar)) // 周一
        assertTrue(TradeCalendarLogic.isTradingDay(d("2024-01-02"), calendar)) // 日历起点之前，按周一~五
        // 空日历完全回退周一至周五：2026-12-15 是周二，按工作日放行
        assertTrue(TradeCalendarLogic.isTradingDay(d("2026-12-15"), emptySet<LocalDate>()))
        assertTrue(TradeCalendarLogic.isTradingDay(d("2026-12-15"), emptyList<String>()))
        assertFalse(TradeCalendarLogic.isTradingDay(d("2026-12-19"), emptyList<String>()))
    }

    @Test
    fun latestTradingDaySkipsWeekendAndHoliday() {
        assertEquals(d("2026-12-14"), TradeCalendarLogic.latestTradingDay(d("2026-12-15"), calendar))
        assertEquals(d("2026-12-18"), TradeCalendarLogic.latestTradingDay(d("2026-12-20"), calendar))
        assertEquals(d("2026-12-11"), TradeCalendarLogic.latestTradingDay(d("2026-12-13"), calendar))
    }

    @Test
    fun recentTradingDaysReturnsAscendingWindow() {
        val recent = TradeCalendarLogic.recentTradingDays(d("2026-12-18"), 3, calendar)
        assertEquals(listOf(d("2026-12-16"), d("2026-12-17"), d("2026-12-18")), recent)
        val onHoliday = TradeCalendarLogic.recentTradingDays(d("2026-12-15"), 3, calendar)
        assertEquals(listOf(d("2026-12-10"), d("2026-12-11"), d("2026-12-14")), onHoliday)
    }

    @Test
    fun tableDaysAlwaysHasAtLeastRecentTradingDaysAndDropsDirtyRecords() {
        val dirty = listOf("2026-12-15", "2026-12-13", "not-a-date", "2026-12-29")
        val days = TradeCalendarLogic.tableDays(dirty, calendar, d("2026-12-18"), minDays = 3)
        assertEquals(listOf(d("2026-12-16"), d("2026-12-17"), d("2026-12-18")), days)
        assertFalse(days.contains(d("2026-12-15")))
        assertFalse(days.contains(d("2026-12-29")))
    }

    @Test
    fun tableDaysExtendsToEarliestRecordAndExcludesHolidayInBetween() {
        val recorded = listOf("2026-12-08", "2026-12-15") // 12-15 是休市脏记录
        val days = TradeCalendarLogic.tableDays(recorded, calendar, d("2026-12-18"), minDays = 2)
        assertEquals(
            listOf(
                "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
                "2026-12-14", "2026-12-16", "2026-12-17", "2026-12-18",
            ).map(::d),
            days,
        )
    }

    @Test
    fun tableDaysOnNonTradingTodayEndsAtLatestTradingDay() {
        val days = TradeCalendarLogic.tableDays(emptyList(), calendar, d("2026-12-15"), minDays = 2)
        assertEquals(listOf(d("2026-12-11"), d("2026-12-14")), days)
    }

    @Test
    fun cleanTradingDatesFiltersDirtyRecords() {
        val clean = TradeCalendarLogic.cleanTradingDates(
            listOf("2026-12-15", "2026-12-11", "2026-12-11", "bad", "2026-12-12"),
            calendar,
        )
        assertEquals(listOf(d("2026-12-11")), clean)
    }

    @Test
    fun weekdayChinese() {
        assertEquals("周一", TradeCalendarLogic.weekdayCn(d("2026-12-14")))
        assertEquals("周五", TradeCalendarLogic.weekdayCn(d("2026-12-18")))
        assertEquals("周日", TradeCalendarLogic.weekdayCn(d("2026-12-20")))
    }
}
