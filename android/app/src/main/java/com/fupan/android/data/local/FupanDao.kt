package com.fupan.android.data.local

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow

@Dao
interface FupanDao {
    // ---------------- 大盘 ----------------
    @Query("SELECT * FROM market_days ORDER BY date ASC")
    fun observeMarketDays(): Flow<List<MarketDayEntity>>

    @Query("SELECT * FROM market_days ORDER BY date ASC")
    suspend fun getMarketDays(): List<MarketDayEntity>

    @Query("DELETE FROM market_days")
    suspend fun clearMarketDays()

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertMarketDays(items: List<MarketDayEntity>)

    // ---------------- 大盘明细（按日缓存） ----------------
    @Query("SELECT * FROM market_detail WHERE date = :date ORDER BY kind ASC, ordinal ASC")
    suspend fun getMarketDetail(date: String): List<MarketDetailEntity>

    @Query("DELETE FROM market_detail WHERE date = :date")
    suspend fun clearMarketDetail(date: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertMarketDetail(items: List<MarketDetailEntity>)

    // ---------------- 指数 ----------------
    @Query("SELECT * FROM index_days WHERE index_code = :code ORDER BY date ASC")
    fun observeIndexDays(code: String): Flow<List<IndexDayEntity>>

    @Query("SELECT * FROM index_days ORDER BY index_code ASC, date ASC")
    suspend fun getAllIndexDays(): List<IndexDayEntity>

    @Query("DELETE FROM index_days WHERE index_code = :code")
    suspend fun clearIndexDays(code: String)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertIndexDays(items: List<IndexDayEntity>)

    // ---------------- 板块 ----------------
    @Query("SELECT * FROM block_days ORDER BY date ASC")
    fun observeBlockDays(): Flow<List<BlockDayEntity>>

    @Query("SELECT * FROM block_days ORDER BY date ASC")
    suspend fun getBlockDays(): List<BlockDayEntity>

    @Query("DELETE FROM block_days")
    suspend fun clearBlockDays()

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertBlockDays(items: List<BlockDayEntity>)

    // ---------------- 两融 ----------------
    @Query("SELECT * FROM margin_days ORDER BY date ASC")
    fun observeMarginDays(): Flow<List<MarginDayEntity>>

    @Query("SELECT * FROM margin_days ORDER BY date ASC")
    suspend fun getMarginDays(): List<MarginDayEntity>

    @Query("DELETE FROM margin_days")
    suspend fun clearMarginDays()

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertMarginDays(items: List<MarginDayEntity>)

    // ---------------- 操作评分（仅手机本地） ----------------
    @Query("SELECT * FROM operation_records ORDER BY date ASC")
    fun observeOperationRecords(): Flow<List<OperationRecordEntity>>

    @Query("SELECT * FROM operation_records ORDER BY date ASC")
    suspend fun getOperationRecords(): List<OperationRecordEntity>

    @Query("SELECT * FROM operation_records WHERE date = :date LIMIT 1")
    suspend fun getOperationRecord(date: String): OperationRecordEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertOperationRecord(record: OperationRecordEntity)

    @Query("DELETE FROM operation_records WHERE date = :date")
    suspend fun deleteOperationRecord(date: String): Int

    // ---------------- 交易日历 / manifest 元数据 ----------------
    @Query("SELECT * FROM trade_calendar ORDER BY date ASC")
    fun observeCalendar(): Flow<List<TradeCalendarEntity>>

    @Query("SELECT date FROM trade_calendar ORDER BY date ASC")
    suspend fun getCalendarDates(): List<String>

    @Query("DELETE FROM trade_calendar")
    suspend fun clearCalendar()

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertCalendar(items: List<TradeCalendarEntity>)

    @Query("SELECT value FROM app_meta WHERE meta_key = :key LIMIT 1")
    suspend fun getMeta(key: String): String?

    @Query("SELECT value FROM app_meta WHERE meta_key = :key LIMIT 1")
    fun observeMeta(key: String): Flow<String?>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun putMeta(meta: AppMetaEntity)
}
