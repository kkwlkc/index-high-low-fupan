package com.fupan.android

import com.fupan.android.domain.logic.ScoreBackup
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.model.OperationRecord
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ScoreBackupTest {
    private val calendar = listOf(
        "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
        "2026-12-14", "2026-12-16", // 2026-12-15 为测试用休市日（不在日历中）
    )

    private fun record(date: String, total: Int = 6): OperationRecord {
        // 按总分构造一致的五项分值（每项 2/1/0），确保 encode/decode 往返可比
        val scores = LinkedHashMap<String, Int>()
        var left = total.coerceIn(0, 10)
        for (key in ScoreRules.KEYS) {
            val value = left.coerceAtMost(2)
            scores[key] = value
            left -= value
        }
        return OperationRecord(
            date = date,
            total = total,
            verdict = ScoreRules.verdict(total),
            scores = scores,
            kind = ScoreRules.KIND_PARTICIPATION,
            ts = "2026-12-11 20:01:02",
        )
    }

    @Test
    fun encodeProducesDesktopCompatibleArrayAndExactFieldSet() {
        val jsonText = ScoreBackup.encode(listOf(record("2026-12-11"), record("2026-12-10")))
        val arr = Json.parseToJsonElement(jsonText).jsonArray
        assertEquals(2, arr.size)
        // 升序输出
        assertEquals("2026-12-10", arr[0].jsonObject.getValue("date").jsonPrimitive.content)
        val obj = arr[1].jsonObject
        assertEquals(setOf("date", "total", "verdict", "scores", "kind", "ts"), obj.keys)
        assertEquals("6", obj.getValue("total").jsonPrimitive.content)
        assertEquals("投入(10-20%)", obj.getValue("verdict").jsonPrimitive.content)
        assertEquals(
            listOf("mood", "trend", "volume", "direction", "profit"),
            obj.getValue("scores").jsonObject.keys.toList(),
        )
        // 字段顺序与桌面版一致
        val text = obj.toString()
        assertTrue(text.indexOf("\"date\"") < text.indexOf("\"total\""))
        assertTrue(text.indexOf("\"verdict\"") < text.indexOf("\"scores\""))
        assertTrue(text.indexOf("\"scores\"") < text.indexOf("\"kind\""))
        assertTrue(text.indexOf("\"kind\"") < text.indexOf("\"ts\""))
    }

    @Test
    fun decodeRecomputesDerivedFieldsAndNormalizesKind() {
        val text = """
            [
              {"date":"2026-12-11","total":0,"verdict":"观望","scores":{"mood":2,"trend":2,"volume":2,"direction":2,"profit":2},"kind":"未知方式","ts":""},
              {"date":"2026-12-10","total":99,"verdict":"乱写","scores":{"mood":0,"trend":0,"volume":0,"direction":0,"profit":0},"kind":"判断性（模拟买入）","ts":"2026-12-10 21:00:00","extra":"ignored"}
            ]
        """.trimIndent()
        val result = ScoreBackup.decode(text, calendar, "2026-12-14 09:00:00")
        assertNull(result.error)
        assertEquals(2, result.records.size)
        assertEquals("2026-12-10", result.records[0].date)
        assertEquals("2026-12-11", result.records[1].date)
        val updated = result.records[1]
        assertEquals(10, updated.total)
        assertEquals("投入(10-20%)", updated.verdict)
        assertEquals(ScoreRules.KIND_PARTICIPATION, updated.kind)
        assertEquals("2026-12-14 09:00:00", updated.ts)
        val zero = result.records[0]
        assertEquals(0, zero.total)
        assertEquals("观望", zero.verdict)
        assertEquals(ScoreRules.KIND_JUDGEMENT, zero.kind)
    }

    @Test
    fun decodeRejectsInvalidScoresDatesAndNonTradingDays() {
        val text = """
            [
              {"date":"2026-12-11","scores":{"mood":3,"trend":2,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-12-10","scores":{"mood":2,"trend":2,"volume":1,"direction":1},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-13-99","scores":{"mood":2,"trend":2,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-12-15","scores":{"mood":2,"trend":2,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-12-13","scores":{"mood":2,"trend":2,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-12-09","scores":{"mood":2,"trend":2,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"t","x":1}
            ]
        """.trimIndent()
        val result = ScoreBackup.decode(text, calendar, "now")
        assertEquals(3, result.rejected) // 分值越界、缺项、非法日期
        assertEquals(2, result.nonTrading) // 12-15 节假日、12-13 周末
        assertEquals(listOf("2026-12-09"), result.records.map { it.date })
    }

    @Test
    fun decodeDeduplicatesSameDateKeepingLast() {
        val text = """
            [
              {"date":"2026-12-11","scores":{"mood":0,"trend":0,"volume":0,"direction":0,"profit":0},"kind":"参与性（实际买入）","ts":"first"},
              {"date":"2026-12-11","scores":{"mood":2,"trend":2,"volume":2,"direction":2,"profit":2},"kind":"参与性（实际买入）","ts":"second"}
            ]
        """.trimIndent()
        val result = ScoreBackup.decode(text, calendar)
        assertEquals(1, result.records.size)
        assertEquals(10, result.records[0].total)
        assertEquals("second", result.records[0].ts)
    }

    @Test
    fun decodeInvalidJsonReturnsErrorInsteadOfThrowing() {
        val result = ScoreBackup.decode("{not json", calendar)
        assertNotNull(result.error)
        assertTrue(result.records.isEmpty())
        val wrongShape = ScoreBackup.decode("{\"date\":\"2026-12-11\"}", calendar)
        assertNotNull(wrongShape.error)
    }

    @Test
    fun roundTripEncodeDecodeKeepsRecords() {
        val original = listOf(record("2026-12-09", 2), record("2026-12-11", 7))
        val decoded = ScoreBackup.decode(ScoreBackup.encode(original), calendar)
        assertNull(decoded.error)
        assertEquals(original.size, decoded.records.size)
        original.zip(decoded.records).forEach { (a, b) ->
            assertEquals(a.date, b.date)
            assertEquals(a.total, b.total)
            assertEquals(a.verdict, b.verdict)
            assertEquals(a.scores, b.scores)
            assertEquals(a.kind, b.kind)
            assertEquals(a.ts, b.ts)
        }
    }
}
