package com.fupan.android

import com.fupan.android.data.export.ExportFormat
import com.fupan.android.data.export.ExportModule
import com.fupan.android.data.export.TableExporter
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.OperationRecord
import com.fupan.android.domain.model.StockRef
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.File
import java.util.zip.ZipInputStream

class TableExporterTest {
    private val market = listOf(
        MarketDay("2026-12-10", null, 2800, 2100, 40, 4, 36, 5, 9, 15, 5, 2, 1, 6),
        MarketDay("2026-12-11", 1.234, 3500, 1500, 50, 5, 45, 3, 10, 20, 6, 3, 2, 5),
    )
    private val refs = listOf(StockRef("600000", "浦发银行"))
    private val indexes = mapOf(
        "000016" to listOf(IndexDay("000016", "2026-12-11", 3, 1, 12.34, refs, refs)),
        "000300" to listOf(IndexDay("000300", "2026-12-11", 10, 2, null, refs, refs)),
        "932000" to listOf(IndexDay("932000", "2026-12-11", 20, 5, -3.5, refs, refs)),
    )
    private val blocks = listOf(
        BlockDay("2026-12-11", 12, 4, listOf("半导体", "软件服务"), listOf("煤炭")),
    )
    private val margins = listOf(
        MarginDay("2026-12-10", 10000.0, 9000.0, 500.0, 19500.0, null),
        MarginDay("2026-12-11", 10010.5, 9010.5, null, null, null),
    )
    private val records = listOf(
        OperationRecord(
            "2026-12-11", 6, "投入(10-20%)",
            linkedMapOf("mood" to 2, "trend" to 2, "volume" to 1, "direction" to 1, "profit" to 0),
            ScoreRules.KIND_PARTICIPATION, "2026-12-11 20:00:00",
        ),
    )

    private fun build(module: ExportModule, format: ExportFormat): ByteArray =
        TableExporter.build(module, format, market, indexes, blocks, margins, records).bytes

    private fun unzip(bytes: ByteArray): Map<String, String> {
        val out = LinkedHashMap<String, String>()
        ZipInputStream(ByteArrayInputStream(bytes)).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                out[entry.name] = zip.readBytes().toString(Charsets.UTF_8)
            }
        }
        return out
    }

    @Test
    fun marketCsvIsUtf8BomWithLatestFirstAndAllThirteenColumns() {
        val bytes = build(ExportModule.MARKET, ExportFormat.CSV)
        assertEquals(0xEF.toByte(), bytes[0])
        assertEquals(0xBB.toByte(), bytes[1])
        assertEquals(0xBF.toByte(), bytes[2])
        val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
        val lines = text.trim().split("\r\n")
        assertEquals(
            "日期,成交总额(万亿),红盘,绿盘,实际涨停,非一字涨停,跌停,炸板,连板,二连板,三连板,三连板以上,最高板(非ST)",
            lines[0],
        )
        assertTrue(lines[1].startsWith("2026-12-11,1.23,3500,1500,50,45,3,10,20,6,3,2,5"))
        // 缺失成交额显示 "-"
        assertTrue(lines[2].startsWith("2026-12-10,-,"))
    }

    @Test
    fun indexXlsxContainsThreeSheetsAndCanBeParsedByZip() {
        val file = TableExporter.build(ExportModule.INDEX, ExportFormat.XLSX, market, indexes, blocks, margins, records)
        assertEquals("复盘_指数.xlsx", file.fileName)
        val entries = unzip(file.bytes)
        assertTrue(entries.containsKey("[Content_Types].xml"))
        assertTrue(entries.containsKey("xl/workbook.xml"))
        assertTrue(entries.containsKey("xl/styles.xml"))
        assertTrue(entries.containsKey("xl/worksheets/sheet1.xml"))
        assertTrue(entries.containsKey("xl/worksheets/sheet2.xml"))
        assertTrue(entries.containsKey("xl/worksheets/sheet3.xml"))
        val workbook = entries.getValue("xl/workbook.xml")
        assertTrue(workbook.contains("上证50"))
        assertTrue(workbook.contains("沪深300"))
        assertTrue(workbook.contains("中证2000"))
        assertTrue(entries.getValue("xl/worksheets/sheet3.xml").contains("创新高数"))
        assertTrue(entries.getValue("xl/worksheets/sheet3.xml").contains("-3.5"))
        assertTrue(entries.getValue("xl/worksheets/sheet2.xml").contains(">-</t>"))
        // 写出到 build 目录，便于外部用 openpyxl 复核 OOXML 合法性
        val dir = File("build/tmp/export-test").apply { mkdirs() }
        File(dir, "index.xlsx").writeBytes(file.bytes)
    }

    @Test
    fun indexCsvCombinesThreeIndicesWithLabelColumn() {
        val text = build(ExportModule.INDEX, ExportFormat.CSV).toString(Charsets.UTF_8).removePrefix("\uFEFF")
        val lines = text.trim().split("\r\n")
        assertEquals("指数,日期,创新高数,创新低数,基差", lines[0])
        assertTrue(lines.any { it.startsWith("上证50,2026-12-11,3,1,12.34") })
        assertTrue(lines.any { it.startsWith("沪深300,2026-12-11,10,2,-") })
    }

    @Test
    fun blockMarginAndOperationCsvContent() {
        val blockCsv = build(ExportModule.BLOCK, ExportFormat.CSV).toString(Charsets.UTF_8).removePrefix("\uFEFF")
        assertTrue(blockCsv.contains("OBV强势(剔除60日线上方)"))
        assertTrue(blockCsv.contains("半导体、软件服务"))

        val marginCsv = build(ExportModule.MARGIN, ExportFormat.CSV).toString(Charsets.UTF_8).removePrefix("\uFEFF")
        val marginLines = marginCsv.trim().split("\r\n")
        assertEquals("日期,沪市(亿元),深市(亿元),京市(亿元),合计(亿元),较前一日(亿元)", marginLines[0])
        // 缺京市 → 合计与较前一日为 "-"
        assertTrue(marginLines[1].startsWith("2026-12-11,10010.5,9010.5,-,-,-"))
        assertTrue(marginLines[2].startsWith("2026-12-10,10000,9000,500,19500,-"))

        val opCsv = build(ExportModule.OPERATION, ExportFormat.CSV).toString(Charsets.UTF_8).removePrefix("\uFEFF")
        assertTrue(opCsv.trim().split("\r\n")[1].startsWith("2026-12-11,6,投入(10-20%),2,2,1,1,0"))
    }

    @Test
    fun everyModuleAndFormatProducesNonEmptyStructuredFile() {
        for (module in ExportModule.entries) {
            for (format in ExportFormat.entries) {
                val file = TableExporter.build(module, format, market, indexes, blocks, margins, records)
                assertTrue("${module.name}/${format.name}", file.bytes.isNotEmpty())
                assertEquals("${module.baseName}.${format.extension}", file.fileName)
                if (format == ExportFormat.XLSX) {
                    val entries = unzip(file.bytes)
                    assertTrue(entries.containsKey("xl/workbook.xml"))
                    assertFalse(entries.getValue("xl/workbook.xml").isBlank())
                }
            }
        }
    }

    @Test
    fun csvEscapesCommasQuotesAndNewlines() {
        val bytes = TableExporter.csvBytes(
            listOf(
                listOf(com.fupan.android.data.export.ExcelCell.Text("a,b")),
                listOf(com.fupan.android.data.export.ExcelCell.Text("say \"hi\"")),
                listOf(com.fupan.android.data.export.ExcelCell.Number(1.5)),
            ),
        )
        val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
        assertEquals("\"a,b\"\r\n\"say \"\"hi\"\"\"\r\n1.5\r\n", text)
    }
}
