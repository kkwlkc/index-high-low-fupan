package com.fupan.android.data.sync

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.workDataOf
import java.time.DayOfWeek
import java.time.Duration
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit

/**
 * WorkManager 周期任务：工作日北京时间 15:30 / 17:15 / 21:45 之后静默检查 manifest 并更新 Room。
 * 约束：有网络连接时执行；周末由 Worker 直接跳过。
 */
object SyncScheduler {
    private val SHANGHAI: ZoneId = ZoneId.of("Asia/Shanghai")
    private val SLOTS: List<LocalTime> = listOf(
        LocalTime.of(15, 30),
        LocalTime.of(17, 15),
        LocalTime.of(21, 45),
    )

    fun schedule(context: Context) {
        val workManager = WorkManager.getInstance(context.applicationContext)
        val now = ZonedDateTime.now(SHANGHAI)
        SLOTS.forEachIndexed { index, time ->
            val delayMs = initialDelayMillis(now, time, SHANGHAI)
            val request = PeriodicWorkRequestBuilder<SyncWorker>(24, TimeUnit.HOURS)
                .setInitialDelay(delayMs, TimeUnit.MILLISECONDS)
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build(),
                )
                .setInputData(workDataOf("slot" to index))
                .addTag("fupan_sync")
                .build()
            workManager.enqueueUniquePeriodicWork(
                "fupan_sync_v1_$index",
                ExistingPeriodicWorkPolicy.KEEP,
                request,
            )
        }
    }

    /** 计算从 now 到下一个「工作日 target 时刻」的毫秒数（纯函数，便于测试）。 */
    fun initialDelayMillis(now: ZonedDateTime, target: LocalTime, zone: ZoneId): Long {
        val localNow = now.withZoneSameInstant(zone)
        var date = localNow.toLocalDate()
        var candidate = ZonedDateTime.of(date, target, zone)
        while (candidate.isBefore(localNow) ||
            candidate.dayOfWeek == DayOfWeek.SATURDAY ||
            candidate.dayOfWeek == DayOfWeek.SUNDAY
        ) {
            date = date.plusDays(1)
            candidate = ZonedDateTime.of(date, target, zone)
        }
        return Duration.between(localNow, candidate).toMillis().coerceAtLeast(1_000L)
    }
}
