package com.fupan.android.domain.logic

import java.time.DayOfWeek
import java.time.LocalDate

/**
 * 交易日历纯逻辑：与桌面端 core/db_cal.py 口径一致。
 * 日历覆盖范围内的日期严格按日历判断（识别节假日）；超出日历覆盖范围时回退到周一至周五。
 */
object TradeCalendarLogic {
    fun parseDate(value: String?): LocalDate? =
        try {
            if (value.isNullOrBlank()) null else LocalDate.parse(value.trim().take(10))
        } catch (_: Exception) {
            null
        }

    fun parseCalendar(raw: Collection<String>): Set<LocalDate> =
        raw.mapNotNull { parseDate(it) }.toSortedSet()

    fun isWeekday(date: LocalDate): Boolean =
        date.dayOfWeek != DayOfWeek.SATURDAY && date.dayOfWeek != DayOfWeek.SUNDAY

    fun isTradingDay(date: LocalDate, calendar: Set<LocalDate>): Boolean {
        if (calendar.isEmpty()) return isWeekday(date)
        val min = calendar.first()
        val max = calendar.last()
        if (date < min || date > max) return isWeekday(date)
        return date in calendar
    }

    fun isTradingDay(date: LocalDate, calendarRaw: Collection<String>): Boolean =
        isTradingDay(date, parseCalendar(calendarRaw))

    fun weekdayCn(date: LocalDate): String = "周" + "一二三四五六日"[date.dayOfWeek.value - 1]

    /** 截至 today（含）的最近一个交易日。 */
    fun latestTradingDay(today: LocalDate, calendar: Set<LocalDate>): LocalDate {
        if (calendar.isNotEmpty() && !today.isBefore(calendar.first()) && !today.isAfter(calendar.last())) {
            calendar.filter { !it.isAfter(today) }.maxOrNull()?.let { return it }
        }
        var cursor = today
        var guard = 0
        while (!isTradingDay(cursor, calendar) && guard < 4000) {
            cursor = cursor.minusDays(1)
            guard++
        }
        return cursor
    }

    fun latestTradingDay(today: LocalDate, calendarRaw: Collection<String>): LocalDate =
        latestTradingDay(today, parseCalendar(calendarRaw))

    fun previousTradingDay(date: LocalDate, calendar: Set<LocalDate>): LocalDate =
        latestTradingDay(date.minusDays(1), calendar)

    /** 截至 today（含）的最近 count 个交易日，升序返回。 */
    fun recentTradingDays(today: LocalDate, count: Int, calendar: Set<LocalDate>): List<LocalDate> {
        val need = count.coerceAtLeast(1)
        val out = ArrayList<LocalDate>(need)
        var cursor = today
        var guard = 0
        while (out.size < need && guard < 4000) {
            if (isTradingDay(cursor, calendar)) out.add(cursor)
            cursor = cursor.minusDays(1)
            guard++
        }
        out.reverse()
        return out
    }

    fun recentTradingDays(today: LocalDate, count: Int, calendarRaw: Collection<String>): List<LocalDate> =
        recentTradingDays(today, count, parseCalendar(calendarRaw))

    /** [start, end] 内的交易日（升序）。区间一般不超过数年，逐日遍历足够轻量。 */
    fun tradingDaysBetween(start: LocalDate, end: LocalDate, calendar: Set<LocalDate>): List<LocalDate> {
        if (start > end) return emptyList()
        val out = ArrayList<LocalDate>()
        var cursor = start
        while (!cursor.isAfter(end)) {
            if (isTradingDay(cursor, calendar)) out.add(cursor)
            cursor = cursor.plusDays(1)
        }
        return out
    }

    /**
     * 操作评分记录表的交易日集合：
     * - 至少包含截至 today 的最近 minDays 个交易日（漏评日也列出，便于补录）；
     * - 若存在更早的合法记录，起点前移到最早记录；
     * - 非交易日/周末/节假日脏记录一律剔除（日历覆盖范围内严格按日历）。
     */
    fun tableDays(
        recordedDates: Collection<String>,
        calendarRaw: Collection<String>,
        today: LocalDate,
        minDays: Int = 20,
    ): List<LocalDate> {
        val calendar = parseCalendar(calendarRaw)
        val validRecords = recordedDates.mapNotNull { parseDate(it) }
            .filter { !it.isAfter(today) && isTradingDay(it, calendar) }
        val recent = recentTradingDays(today, minDays, calendar)
        var start = recent.firstOrNull() ?: today
        val earliest = validRecords.minOrNull()
        if (earliest != null && earliest.isBefore(start)) start = earliest
        val days = LinkedHashSet<LocalDate>()
        days.addAll(tradingDaysBetween(start, today, calendar))
        // 日历边界外/近似回退时，合法记录本身也保证出现在表中
        days.addAll(validRecords.filter { !it.isAfter(today) })
        return days.sorted()
    }

    /** 剔除落在非交易日上的脏评分记录日期。 */
    fun cleanTradingDates(recordedDates: Collection<String>, calendarRaw: Collection<String>): List<LocalDate> {
        val calendar = parseCalendar(calendarRaw)
        return recordedDates.mapNotNull { parseDate(it) }
            .filter { isTradingDay(it, calendar) }
            .distinct()
            .sorted()
    }
}
