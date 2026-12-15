package com.fupan.android

import com.fupan.android.data.sync.SyncScheduler
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

class SyncSchedulerTest {
    private val zone = ZoneId.of("Asia/Shanghai")
    private val target = LocalTime.of(15, 30)

    private fun at(y: Int, m: Int, d: Int, h: Int, min: Int, sec: Int = 0): ZonedDateTime =
        ZonedDateTime.of(y, m, d, h, min, sec, 0, zone)

    @Test
    fun beforeTargetTimeSchedulesSameWeekday() {
        val delay = SyncScheduler.initialDelayMillis(at(2026, 12, 16, 15, 0), target, zone)
        assertEquals(30 * 60 * 1000L, delay) // 2026-12-16 为周三
    }

    @Test
    fun exactlyAtTargetTimeRunsImmediately() {
        val delay = SyncScheduler.initialDelayMillis(at(2026, 12, 16, 15, 30), target, zone)
        assertEquals(1_000L, delay)
    }

    @Test
    fun afterTargetTimeMovesToNextWeekday() {
        val delay = SyncScheduler.initialDelayMillis(at(2026, 12, 16, 15, 31), target, zone)
        assertEquals((23L * 60 + 59) * 60_000L, delay) // 次日 15:30
    }

    @Test
    fun fridayAfterTargetSkipsWeekendToMonday() {
        val delay = SyncScheduler.initialDelayMillis(at(2026, 12, 18, 22, 0), target, zone)
        // 周五 22:00 → 周一 15:30 = 2 天 17.5 小时
        assertEquals((2 * 24 + 17) * 60 * 60 * 1000L + 30 * 60 * 1000L, delay)
    }

    @Test
    fun weekendNowSchedulesMonday() {
        val delay = SyncScheduler.initialDelayMillis(at(2026, 12, 19, 10, 0), target, zone) // 周六
        // 周六 10:00 → 周一 15:30 = 2 天 5.5 小时
        assertEquals((2L * 24 + 5) * 60 * 60_000L + 30 * 60_000L, delay)
    }
}
