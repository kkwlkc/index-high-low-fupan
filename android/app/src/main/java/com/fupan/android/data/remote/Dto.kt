package com.fupan.android.data.remote

import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.ManifestFile
import com.fupan.android.domain.model.ManifestInfo
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.MarketDetail
import com.fupan.android.domain.model.StockRef
import com.fupan.android.domain.model.ZtStock
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ManifestFileDto(
    val bytes: Long = 0L,
    val sha256: String = "",
) {
    fun toDomain(): ManifestFile = ManifestFile(bytes = bytes, sha256 = sha256)
}

@Serializable
data class ManifestDto(
    val version: String = "",
    @SerialName("updated_at") val updatedAt: String = "",
    @SerialName("latest_trading_date") val latestTradingDate: String = "",
    @SerialName("trade_calendar") val tradeCalendar: List<String> = emptyList(),
    val files: Map<String, ManifestFileDto> = emptyMap(),
    @SerialName("detail_dates") val detailDates: List<String> = emptyList(),
    val warnings: List<String> = emptyList(),
) {
    fun toDomain(): ManifestInfo = ManifestInfo(
        version = version,
        updatedAt = updatedAt,
        latestTradingDate = latestTradingDate,
        tradeCalendar = tradeCalendar,
        files = files.mapValues { it.value.toDomain() },
        detailDates = detailDates,
        warnings = warnings,
    )
}

@Serializable
data class MarketFileDto(
    val days: List<MarketDayDto> = emptyList(),
)

@Serializable
data class MarketDayDto(
    val date: String = "",
    val amount: Double? = null,
    // 兼容早期可能使用 vol 的命名
    val vol: Double? = null,
    val red: Int = 0,
    val green: Int = 0,
    val zt: Int = 0,
    val yizi: Int = 0,
    val fzt: Int = 0,
    val dt: Int = 0,
    val zhaban: Int = 0,
    val lb: Int = 0,
    val lb2: Int = 0,
    val lb3: Int = 0,
    val lb3p: Int = 0,
    @SerialName("high_lb") val highLb: Int = 0,
) {
    fun toDomain(): MarketDay = MarketDay(
        date = date.take(10),
        amount = amount ?: vol,
        red = red,
        green = green,
        zt = zt,
        yizi = yizi,
        fzt = fzt,
        dt = dt,
        zhaban = zhaban,
        lb = lb,
        lb2 = lb2,
        lb3 = lb3,
        lb3p = lb3p,
        highLb = highLb,
    )
}

@Serializable
data class IndexFileDto(
    val code: String = "",
    val name: String = "",
    val future: String = "",
    val days: List<IndexDayDto> = emptyList(),
)

@Serializable
data class IndexDayDto(
    val date: String = "",
    @SerialName("high_count") val highCount: Int? = null,
    @SerialName("low_count") val lowCount: Int? = null,
    val basis: Double? = null,
    val high: List<StockRefDto> = emptyList(),
    val low: List<StockRefDto> = emptyList(),
) {
    fun toDomain(indexCode: String): IndexDay = IndexDay(
        indexCode = indexCode,
        date = date.take(10),
        highCount = highCount ?: high.size,
        lowCount = lowCount ?: low.size,
        basis = basis,
        high = high.map { it.toDomain() },
        low = low.map { it.toDomain() },
    )
}

@Serializable
data class StockRefDto(
    val code: String = "",
    val name: String = "",
) {
    fun toDomain(): StockRef = StockRef(code = code, name = name)
}

@Serializable
data class BlockFileDto(
    val days: List<BlockDayDto> = emptyList(),
)

@Serializable
data class BlockDayDto(
    val date: String = "",
    @SerialName("obv_strong") val obvStrong: Int = 0,
    @SerialName("obv_strong_above60") val obvStrongAbove60: Int = 0,
    @SerialName("obv_strong_names") val strongNames: List<String> = emptyList(),
    @SerialName("obv_above60_names") val above60Names: List<String> = emptyList(),
) {
    fun toDomain(): BlockDay = BlockDay(
        date = date.take(10),
        obvStrong = obvStrong,
        obvStrongAbove60 = obvStrongAbove60,
        strongNames = strongNames,
        above60Names = above60Names,
    )
}

@Serializable
data class MarginFileDto(
    val days: List<MarginDayDto> = emptyList(),
)

@Serializable
data class MarginDayDto(
    val date: String = "",
    val sh: Double? = null,
    val sz: Double? = null,
    val bj: Double? = null,
    val total: Double? = null,
    val chg: Double? = null,
) {
    fun toDomain(): MarginDay {
        // 合计/增减仅在沪深京三市齐全时有值：对残缺数据做二次防御，缺市时连带 chg 一并置空
        val fullTotal = if (sh != null && sz != null && bj != null) total ?: (sh + sz + bj) else null
        return MarginDay(
            date = date.take(10),
            sh = sh,
            sz = sz,
            bj = bj,
            total = fullTotal,
            chg = if (fullTotal != null) chg else null,
        )
    }
}

@Serializable
data class MarketDetailFileDto(
    val date: String = "",
    val zt: List<ZtStockDto> = emptyList(),
    val dt: List<StockRefDto> = emptyList(),
    val zb: List<StockRefDto> = emptyList(),
) {
    fun toDomain(): MarketDetail = MarketDetail(
        date = date.take(10),
        zt = zt.map { it.toDomain() },
        dt = dt.map { it.toDomain() },
        zb = zb.map { it.toDomain() },
    )
}

@Serializable
data class ZtStockDto(
    val code: String = "",
    val name: String = "",
    @SerialName("lb_days") val lbDays: Int = 0,
    val xtype: String = "",
) {
    fun toDomain(): ZtStock = ZtStock(code = code, name = name, lbDays = lbDays, xtype = xtype)
}
