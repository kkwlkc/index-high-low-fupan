package com.fupan.android.domain.logic

import com.fupan.android.domain.model.OperationRecord
import java.time.LocalDate

/** 操作评分走势图数据口径：剔除非交易日/未来日期脏记录，再按全局图表周期截取。 */
object OperationChartLogic {
    fun filterForPeriod(
        records: List<OperationRecord>,
        today: LocalDate,
        calendarRaw: List<String>,
        periodDays: Int?,
    ): List<OperationRecord> {
        val calendar = TradeCalendarLogic.parseCalendar(calendarRaw)
        val valid = records.mapNotNull { rec ->
            val day = TradeCalendarLogic.parseDate(rec.date) ?: return@mapNotNull null
            if (day.isAfter(today) || !TradeCalendarLogic.isTradingDay(day, calendar)) null else rec
        }.sortedBy { it.date }
        if (periodDays == null) return valid
        val recent = TradeCalendarLogic.recentTradingDays(today, periodDays, calendar)
        val cutoff = recent.firstOrNull()?.toString() ?: return valid.takeLast(periodDays)
        return valid.filter { it.date >= cutoff }
    }
}
