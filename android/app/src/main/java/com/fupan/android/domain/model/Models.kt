package com.fupan.android.domain.model

import androidx.room.ColumnInfo

const val DEFAULT_JSDELIVR = "https://cdn.jsdelivr.net/gh/kkwlkc/index-high-low-fupan@gh-pages/"
const val DEFAULT_GITHUB_PAGES = "https://kkwlkc.github.io/index-high-low-fupan/"

enum class ChartPeriod(val label: String, val days: Int?) {
    D30("30日", 30),
    D60("60日", 60),
    D90("90日", 90),
    ALL("全部", null);

    companion object {
        fun fromName(name: String?): ChartPeriod =
            entries.firstOrNull { it.name == name } ?: D30
    }
}

data class ManifestFile(
    val bytes: Long = 0L,
    val sha256: String = "",
)

data class ManifestInfo(
    val version: String = "",
    val updatedAt: String = "",
    val latestTradingDate: String = "",
    val tradeCalendar: List<String> = emptyList(),
    val files: Map<String, ManifestFile> = emptyMap(),
    val detailDates: List<String> = emptyList(),
    val warnings: List<String> = emptyList(),
)

data class MarketDay(
    val date: String,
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
    val highLb: Int,
)

data class StockRef(
    val code: String,
    val name: String,
)

data class ZtStock(
    val code: String,
    val name: String,
    val lbDays: Int,
    val xtype: String,
)

data class MarketDetail(
    val date: String,
    val zt: List<ZtStock>,
    val dt: List<StockRef>,
    val zb: List<StockRef>,
)

data class IndexDay(
    val indexCode: String,
    val date: String,
    val highCount: Int,
    val lowCount: Int,
    val basis: Double?,
    val high: List<StockRef>,
    val low: List<StockRef>,
)

/** 指数逐日轻量投影：列表流只查计数/基差，不读取 high_json / low_json。 */
data class IndexDaySummary(
    @ColumnInfo(name = "index_code") val indexCode: String,
    val date: String,
    @ColumnInfo(name = "high_count") val highCount: Int,
    @ColumnInfo(name = "low_count") val lowCount: Int,
    val basis: Double?,
)

data class IndexDayDetail(
    val code: String,
    val date: String,
    val high: List<StockRef>,
    val low: List<StockRef>,
)

/** 板块逐日轻量投影：列表流只查计数，不读取 strong_names_json / above60_names_json。 */
data class BlockDaySummary(
    val date: String,
    @ColumnInfo(name = "obv_strong") val obvStrong: Int,
    @ColumnInfo(name = "obv_strong_above60") val obvStrongAbove60: Int,
)

data class BlockDayNames(
    val date: String,
    val strongNames: List<String>,
    val above60Names: List<String>,
)

data class BlockDay(
    val date: String,
    val obvStrong: Int,
    val obvStrongAbove60: Int,
    val strongNames: List<String>,
    val above60Names: List<String>,
)

data class MarginDay(
    val date: String,
    val sh: Double?,
    val sz: Double?,
    val bj: Double?,
    val total: Double?,
    val chg: Double?,
)

data class OperationRecord(
    val date: String,
    val total: Int,
    val verdict: String,
    val scores: Map<String, Int>,
    val kind: String,
    val ts: String,
)

data class UserPrefs(
    val lastTab: String = "market",
    val indexSubTab: String = "000016",
    val chartPeriod: ChartPeriod = ChartPeriod.D30,
    val jsdelivrBase: String = DEFAULT_JSDELIVR,
    val githubPagesBase: String = DEFAULT_GITHUB_PAGES,
    val customMirror: String = "",
    val trialKind: String = "参与性（实际买入）",
    val syncedHashes: Map<String, String> = emptyMap(),
    val lastSyncByModule: Map<String, String> = emptyMap(),
    val lastSyncAt: Long = 0L,
)

sealed interface MarketDetailUiState {
    data object Idle : MarketDetailUiState
    data class Loading(val date: String) : MarketDetailUiState
    data class Ready(
        val detail: MarketDetail,
        val fromCache: Boolean,
    ) : MarketDetailUiState

    data class Error(val date: String, val message: String) : MarketDetailUiState
}

data class ImportOutcome(
    val success: Boolean,
    val message: String,
    val imported: Int = 0,
    val rejected: Int = 0,
    val nonTrading: Int = 0,
)

data class SyncOutcome(
    val success: Boolean,
    val message: String,
    val updatedFiles: Int = 0,
    val warnings: List<String> = emptyList(),
    val baseUrl: String? = null,
    val hasChanges: Boolean = false,
)

data class ExportFile(
    val fileName: String,
    val mimeType: String,
    val bytes: ByteArray,
)
