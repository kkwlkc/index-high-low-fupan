package com.fupan.android.data.local

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "market_days")
data class MarketDayEntity(
    @PrimaryKey val date: String,
    val amount: Double?,
    val red: Int,
    val green: Int,
    val zt: Int,
    val yizi: Int,
    val fzt: Int,
    val dt: Int,
    val zhaban: Int,
    val lb: Int,
    val lb2: Int,
    val lb3: Int,
    val lb3p: Int,
    @ColumnInfo(name = "high_lb") val highLb: Int,
)

@Entity(tableName = "market_detail", primaryKeys = ["date", "kind", "code"])
data class MarketDetailEntity(
    val date: String,
    val kind: String,
    val code: String,
    val name: String,
    @ColumnInfo(name = "lb_days") val lbDays: Int,
    val xtype: String,
    val ordinal: Int,
)

@Entity(tableName = "index_days", primaryKeys = ["index_code", "date"])
data class IndexDayEntity(
    @ColumnInfo(name = "index_code") val indexCode: String,
    val date: String,
    @ColumnInfo(name = "high_count") val highCount: Int,
    @ColumnInfo(name = "low_count") val lowCount: Int,
    val basis: Double?,
    @ColumnInfo(name = "high_json") val highJson: String,
    @ColumnInfo(name = "low_json") val lowJson: String,
)

@Entity(tableName = "block_days")
data class BlockDayEntity(
    @PrimaryKey val date: String,
    @ColumnInfo(name = "obv_strong") val obvStrong: Int,
    @ColumnInfo(name = "obv_strong_above60") val obvStrongAbove60: Int,
    @ColumnInfo(name = "strong_names_json") val strongNamesJson: String,
    @ColumnInfo(name = "above60_names_json") val above60NamesJson: String,
)

@Entity(tableName = "margin_days")
data class MarginDayEntity(
    @PrimaryKey val date: String,
    val sh: Double?,
    val sz: Double?,
    val bj: Double?,
    val total: Double?,
    val chg: Double?,
)

@Entity(tableName = "operation_records")
data class OperationRecordEntity(
    @PrimaryKey val date: String,
    val total: Int,
    val verdict: String,
    val mood: Int,
    val trend: Int,
    val volume: Int,
    val direction: Int,
    val profit: Int,
    val kind: String,
    val ts: String,
)

@Entity(tableName = "trade_calendar")
data class TradeCalendarEntity(
    @PrimaryKey val date: String,
)

@Entity(tableName = "app_meta")
data class AppMetaEntity(
    @PrimaryKey @ColumnInfo(name = "meta_key") val key: String,
    val value: String,
)
