package com.fupan.android.data.sync

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.fupan.android.FupanApp
import java.time.DayOfWeek
import java.time.ZoneId
import java.time.ZonedDateTime

/** 后台静默同步 Worker：周末跳过，失败最多重试 2 次；不打扰用户。 */
class SyncWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result {
        val now = ZonedDateTime.now(ZoneId.of("Asia/Shanghai"))
        if (now.dayOfWeek == DayOfWeek.SATURDAY || now.dayOfWeek == DayOfWeek.SUNDAY) {
            return Result.success(workDataOf("skipped" to "weekend"))
        }
        val app = applicationContext as? FupanApp ?: return Result.failure()
        return try {
            val outcome = app.container.repository.syncCore(force = false)
            if (outcome.success) {
                Result.success(workDataOf("message" to outcome.message))
            } else if (runAttemptCount < 2) {
                Result.retry()
            } else {
                Result.success(workDataOf("message" to outcome.message))
            }
        } catch (e: Exception) {
            if (runAttemptCount < 2) Result.retry() else Result.success()
        }
    }
}
