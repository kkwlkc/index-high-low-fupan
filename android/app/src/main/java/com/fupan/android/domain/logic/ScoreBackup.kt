package com.fupan.android.domain.logic

import com.fupan.android.domain.model.OperationRecord
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/** 与桌面版 复盘_评分记录.json 完全一致的记录结构。 */
@Serializable
data class ScoreRecordDto(
    val date: String = "",
    val total: Int = 0,
    val verdict: String = "",
    val scores: Map<String, Int> = emptyMap(),
    val kind: String = "",
    val ts: String = "",
)

data class ScoreImportResult(
    val records: List<OperationRecord>,
    val rejected: Int = 0,
    val nonTrading: Int = 0,
    val error: String? = null,
)

/**
 * 评分记录 JSON 编解码：
 * - 导出为 JSON 数组（按日期升序），字段固定为 date/total/verdict/scores/kind/ts，桌面版可直接读取；
 * - 导入时容错解析，校验 5 项分值、重算 total/verdict、剔除非法及非交易日脏数据、同日去重保留后者。
 */
object ScoreBackup {
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
        prettyPrint = true
    }

    fun encode(records: Collection<OperationRecord>): String {
        val sorted = records.sortedBy { it.date }.map { rec ->
            ScoreRecordDto(
                date = rec.date,
                total = rec.total,
                verdict = rec.verdict,
                scores = ScoreRules.KEYS.associateWith { key -> rec.scores[key] ?: 0 },
                kind = ScoreRules.normalizeKind(rec.kind),
                ts = rec.ts,
            )
        }
        return json.encodeToString(sorted)
    }

    fun decode(
        text: String,
        calendarRaw: Collection<String> = emptyList(),
        nowText: String = "",
    ): ScoreImportResult {
        val raw = try {
            json.decodeFromString<List<ScoreRecordDto>>(text.trim().removePrefix("\uFEFF"))
        } catch (e: Exception) {
            return ScoreImportResult(
                records = emptyList(),
                error = "JSON 格式不正确：${e.message ?: e.javaClass.simpleName}",
            )
        }
        val calendar = TradeCalendarLogic.parseCalendar(calendarRaw)
        val byDate = LinkedHashMap<String, OperationRecord>()
        var rejected = 0
        var nonTrading = 0
        for (dto in raw) {
            val date = TradeCalendarLogic.parseDate(dto.date)
            if (date == null) {
                rejected++
                continue
            }
            val normalizedScores = LinkedHashMap<String, Int>()
            var valid = true
            for (key in ScoreRules.KEYS) {
                val value = dto.scores[key]
                if (value == null || !ScoreRules.isValidScore(value)) {
                    valid = false
                    break
                }
                normalizedScores[key] = value
            }
            if (!valid || dto.scores.keys.any { it !in ScoreRules.KEYS }) {
                rejected++
                continue
            }
            if (!TradeCalendarLogic.isTradingDay(date, calendar)) {
                nonTrading++
                continue
            }
            val total = ScoreRules.total(normalizedScores)
            val dateText = date.toString()
            byDate.remove(dateText)
            byDate[dateText] = OperationRecord(
                date = dateText,
                total = total,
                verdict = ScoreRules.verdict(total),
                scores = normalizedScores,
                kind = ScoreRules.normalizeKind(dto.kind),
                ts = dto.ts.ifBlank { nowText },
            )
        }
        return ScoreImportResult(
            records = byDate.values.sortedBy { it.date },
            rejected = rejected,
            nonTrading = nonTrading,
        )
    }
}
