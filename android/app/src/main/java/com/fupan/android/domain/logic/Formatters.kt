package com.fupan.android.domain.logic

import java.util.Locale

/** 金额/数量显示格式（A 股看盘口径）：缺失显示 "-"，金额千分位保留两位，增减带正负号。 */
object Formatters {
    fun amount(value: Double?): String =
        value?.let { String.format(Locale.US, "%,.2f", it) } ?: "-"

    fun signedAmount(value: Double?): String =
        value?.let { String.format(Locale.US, "%+,.2f", it) } ?: "-"

    fun two(value: Double?): String =
        value?.let { String.format(Locale.US, "%.2f", it) } ?: "-"

    fun signedTwo(value: Double?): String =
        value?.let { String.format(Locale.US, "%+.2f", it) } ?: "-"
}
