package com.fupan.android.domain.logic

import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import java.util.Locale

/** 评分弹窗顶部的当日客观盘面快照条（纯本地 Room 瞬时匹配，不联网，缺项显示 "-"）。 */
object MarketSnapshotBuilder {
    fun build(
        date: String,
        market: MarketDay?,
        hs300: IndexDay?,
        zz2000: IndexDay?,
        block: BlockDay?,
        margin: MarginDay?,
    ): String {
        val amount = market?.amount?.let { String.format(Locale.US, "%.2f万亿", it) } ?: "-"
        val zt = market?.zt?.toString() ?: "-"
        val dt = market?.dt?.toString() ?: "-"
        val zhaban = market?.zhaban?.toString() ?: "-"
        val high = market?.highLb?.toString() ?: "-"
        val hsHigh = hs300?.highCount?.toString() ?: "-"
        val hsLow = hs300?.lowCount?.toString() ?: "-"
        val zzHigh = zz2000?.highCount?.toString() ?: "-"
        val zzLow = zz2000?.lowCount?.toString() ?: "-"
        val blockText = block?.let { "${it.obvStrong}个" } ?: "-"
        val marginText = margin?.chg?.let { String.format(Locale.US, "%+.2f亿", it) } ?: "-"
        return "成交 $amount ｜ 涨停 $zt / 跌停 $dt / 炸板 $zhaban / 最高 ${high}板 ｜ " +
            "沪深300新高 $hsHigh/新低 $hsLow · 中证2000新高 $zzHigh/新低 $zzLow ｜ " +
            "OBV强势板块 $blockText ｜ 两融 $marginText"
    }
}
