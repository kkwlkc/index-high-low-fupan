package com.fupan.android.data.export

import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.ExportFile
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.OperationRecord
import java.io.ByteArrayOutputStream
import java.math.BigDecimal
import java.math.RoundingMode
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

enum class ExportFormat(val extension: String, val mimeType: String) {
    CSV("csv", "text/csv"),
    XLSX("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}

enum class ExportModule(val label: String, val baseName: String) {
    MARKET("大盘", "复盘_大盘"),
    INDEX("指数", "复盘_指数"),
    BLOCK("板块", "复盘_板块"),
    MARGIN("两融", "复盘_两融"),
    OPERATION("操作评分", "复盘_操作评分"),
}

sealed interface ExcelCell {
    data class Text(val value: String) : ExcelCell
    data class Number(val value: Double) : ExcelCell
    data class IntNumber(val value: Long) : ExcelCell
}

data class Sheet(val name: String, val rows: List<List<ExcelCell>>)

/**
 * 各模块表格导出为 .csv / .xlsx。
 * CSV 为 UTF-8 BOM（Excel 直接打开中文不乱码）；XLSX 为不依赖第三方库的轻量 OOXML 生成器。
 */
object TableExporter {
    private val INDEX_LABELS = linkedMapOf(
        "000016" to "上证50",
        "000300" to "沪深300",
        "932000" to "中证2000",
    )

    fun build(
        module: ExportModule,
        format: ExportFormat,
        marketDays: List<MarketDay>,
        indexDays: Map<String, List<IndexDay>>,
        blockDays: List<BlockDay>,
        marginDays: List<MarginDay>,
        records: List<OperationRecord>,
    ): ExportFile {
        val sheets = when (module) {
            ExportModule.MARKET -> listOf(marketSheet(marketDays))
            ExportModule.INDEX -> indexSheets(indexDays)
            ExportModule.BLOCK -> listOf(blockSheet(blockDays))
            ExportModule.MARGIN -> listOf(marginSheet(marginDays))
            ExportModule.OPERATION -> listOf(operationSheet(records))
        }
        val bytes = when (format) {
            ExportFormat.CSV -> {
                // CSV 无多 sheet 概念：指数模块合并为带「指数」列的宽表
                val table = if (module == ExportModule.INDEX) combinedIndexSheet(indexDays) else sheets.first()
                csvBytes(table.rows)
            }
            ExportFormat.XLSX -> xlsxBytes(sheets)
        }
        return ExportFile(
            fileName = "${module.baseName}.${format.extension}",
            mimeType = format.mimeType,
            bytes = bytes,
        )
    }

    // ------------------------------------------------------------------ 各表构造
    private fun marketSheet(days: List<MarketDay>): Sheet {
        val rows = mutableListOf<List<ExcelCell>>()
        rows += listOf(
            "日期", "成交总额(万亿)", "红盘", "绿盘", "实际涨停", "非一字涨停", "跌停",
            "炸板", "连板", "二连板", "三连板", "三连板以上", "最高板(非ST)",
        ).map { ExcelCell.Text(it) }
        days.sortedByDescending { it.date }.forEach { d ->
            rows += listOf(
                ExcelCell.Text(d.date),
                numberOrDash(d.amount?.let { round2(it) }),
                ExcelCell.IntNumber(d.red.toLong()),
                ExcelCell.IntNumber(d.green.toLong()),
                ExcelCell.IntNumber(d.zt.toLong()),
                ExcelCell.IntNumber(d.fzt.toLong()),
                ExcelCell.IntNumber(d.dt.toLong()),
                ExcelCell.IntNumber(d.zhaban.toLong()),
                ExcelCell.IntNumber(d.lb.toLong()),
                ExcelCell.IntNumber(d.lb2.toLong()),
                ExcelCell.IntNumber(d.lb3.toLong()),
                ExcelCell.IntNumber(d.lb3p.toLong()),
                ExcelCell.IntNumber(d.highLb.toLong()),
            )
        }
        return Sheet("大盘情绪", rows)
    }

    private fun indexSheets(indexDays: Map<String, List<IndexDay>>): List<Sheet> {
        val out = mutableListOf<Sheet>()
        for ((code, label) in INDEX_LABELS) {
            val rows = mutableListOf<List<ExcelCell>>()
            rows += listOf("日期", "创新高数", "创新低数", "基差").map { ExcelCell.Text(it) }
            indexDays[code].orEmpty().sortedByDescending { it.date }.forEach { d ->
                rows += listOf(
                    ExcelCell.Text(d.date),
                    ExcelCell.IntNumber(d.highCount.toLong()),
                    ExcelCell.IntNumber(d.lowCount.toLong()),
                    numberOrDash(d.basis?.let { round2(it) }),
                )
            }
            out += Sheet(label, rows)
        }
        return out
    }

    private fun combinedIndexSheet(indexDays: Map<String, List<IndexDay>>): Sheet {
        val rows = mutableListOf<List<ExcelCell>>()
        rows += listOf("指数", "日期", "创新高数", "创新低数", "基差").map { ExcelCell.Text(it) }
        for ((code, label) in INDEX_LABELS) {
            indexDays[code].orEmpty().sortedByDescending { it.date }.forEach { d ->
                rows += listOf(
                    ExcelCell.Text(label),
                    ExcelCell.Text(d.date),
                    ExcelCell.IntNumber(d.highCount.toLong()),
                    ExcelCell.IntNumber(d.lowCount.toLong()),
                    numberOrDash(d.basis?.let { round2(it) }),
                )
            }
        }
        return Sheet("指数", rows)
    }

    private fun blockSheet(days: List<BlockDay>): Sheet {
        val rows = mutableListOf<List<ExcelCell>>()
        rows += listOf(
            "日期", "OBV强势(剔除60日线上方)", "被剔除(站上60日线)", "OBV强势板块名单", "被剔除板块名单",
        ).map { ExcelCell.Text(it) }
        days.sortedByDescending { it.date }.forEach { d ->
            rows += listOf(
                ExcelCell.Text(d.date),
                ExcelCell.IntNumber(d.obvStrong.toLong()),
                ExcelCell.IntNumber(d.obvStrongAbove60.toLong()),
                ExcelCell.Text(d.strongNames.joinToString("、")),
                ExcelCell.Text(d.above60Names.joinToString("、")),
            )
        }
        return Sheet("板块OBV", rows)
    }

    private fun marginSheet(days: List<MarginDay>): Sheet {
        val rows = mutableListOf<List<ExcelCell>>()
        rows += listOf("日期", "沪市(亿元)", "深市(亿元)", "京市(亿元)", "合计(亿元)", "较前一日(亿元)")
            .map { ExcelCell.Text(it) }
        days.sortedByDescending { it.date }.forEach { d ->
            rows += listOf(
                ExcelCell.Text(d.date),
                numberOrDash(d.sh?.let { round2(it) }),
                numberOrDash(d.sz?.let { round2(it) }),
                numberOrDash(d.bj?.let { round2(it) }),
                numberOrDash(d.total?.let { round2(it) }),
                numberOrDash(d.chg?.let { round2(it) }),
            )
        }
        return Sheet("两融", rows)
    }

    private fun operationSheet(records: List<OperationRecord>): Sheet {
        val rows = mutableListOf<List<ExcelCell>>()
        rows += listOf("日期", "总分", "结论", "市场情绪", "市场趋势", "市场量能", "市场方向", "市场收益", "试错方式", "记录时间")
            .map { ExcelCell.Text(it) }
        records.sortedByDescending { it.date }.forEach { r ->
            rows += listOf(
                ExcelCell.Text(r.date),
                ExcelCell.IntNumber(r.total.toLong()),
                ExcelCell.Text(r.verdict),
                ExcelCell.IntNumber((r.scores["mood"] ?: 0).toLong()),
                ExcelCell.IntNumber((r.scores["trend"] ?: 0).toLong()),
                ExcelCell.IntNumber((r.scores["volume"] ?: 0).toLong()),
                ExcelCell.IntNumber((r.scores["direction"] ?: 0).toLong()),
                ExcelCell.IntNumber((r.scores["profit"] ?: 0).toLong()),
                ExcelCell.Text(r.kind),
                ExcelCell.Text(r.ts),
            )
        }
        return Sheet("操作评分", rows)
    }

    private fun numberOrDash(value: Double?): ExcelCell =
        if (value == null || value.isNaN() || value.isInfinite()) ExcelCell.Text("-") else ExcelCell.Number(value)

    private fun round2(value: Double): Double =
        if (value.isNaN() || value.isInfinite()) value
        else BigDecimal.valueOf(value).setScale(2, RoundingMode.HALF_UP).toDouble()

    // ------------------------------------------------------------------ CSV
    fun csvBytes(rows: List<List<ExcelCell>>): ByteArray {
        val sb = StringBuilder()
        for (row in rows) {
            sb.append(row.joinToString(",") { csvCell(it) }).append("\r\n")
        }
        val body = sb.toString().toByteArray(Charsets.UTF_8)
        // UTF-8 BOM：Windows Excel 直接打开中文 CSV 不乱码
        return byteArrayOf(0xEF.toByte(), 0xBB.toByte(), 0xBF.toByte()) + body
    }

    private fun csvCell(cell: ExcelCell): String {
        val raw = when (cell) {
            is ExcelCell.Text -> cell.value
            is ExcelCell.IntNumber -> cell.value.toString()
            is ExcelCell.Number -> decimalText(cell.value)
        }
        val needsQuote = raw.any { it == ',' || it == '"' || it == '\n' || it == '\r' }
        return if (needsQuote) "\"" + raw.replace("\"", "\"\"") + "\"" else raw
    }

    private fun decimalText(value: Double): String {
        if (value.isNaN() || value.isInfinite()) return "-"
        val bd = BigDecimal.valueOf(value).stripTrailingZeros()
        return if (bd.scale() <= 0) bd.toLong().toString() else bd.toPlainString()
    }

    // ------------------------------------------------------------------ XLSX（轻量 OOXML）
    fun xlsxBytes(sheets: List<Sheet>): ByteArray {
        require(sheets.isNotEmpty()) { "at least one sheet required" }
        val safeSheets = sheets.mapIndexed { index, sheet ->
            sheet.copy(name = sanitizeSheetName(sheet.name, index))
        }
        val out = ByteArrayOutputStream()
        ZipOutputStream(out).use { zip ->
            fun put(name: String, text: String) {
                val entry = ZipEntry(name)
                entry.time = 315532800000L // 1980-01-01，保证同内容产物时间戳稳定
                zip.putNextEntry(entry)
                zip.write(text.toByteArray(Charsets.UTF_8))
                zip.closeEntry()
            }
            put("[Content_Types].xml", contentTypesXml(safeSheets.size))
            put("_rels/.rels", rootRelsXml())
            put("xl/workbook.xml", workbookXml(safeSheets))
            put("xl/_rels/workbook.xml.rels", workbookRelsXml(safeSheets.size))
            put("xl/styles.xml", STYLES_XML)
            safeSheets.forEachIndexed { index, sheet ->
                put("xl/worksheets/sheet${index + 1}.xml", worksheetXml(sheet.rows))
            }
        }
        return out.toByteArray()
    }

    private fun sanitizeSheetName(raw: String, index: Int): String {
        val cleaned = raw.replace(Regex("[\\\\/?*\\[\\]:]"), "").trim().ifEmpty { "Sheet${index + 1}" }
        return cleaned.take(31)
    }

    private fun contentTypesXml(count: Int): String {
        val sheets = (1..count).joinToString("") {
            "<Override PartName=\"/xl/worksheets/sheet$it.xml\" " +
                "ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>"
        }
        return XML_HEAD +
            "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">" +
            "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>" +
            "<Default Extension=\"xml\" ContentType=\"application/xml\"/>" +
            "<Override PartName=\"/xl/workbook.xml\" " +
            "ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>" +
            "<Override PartName=\"/xl/styles.xml\" " +
            "ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml\"/>" +
            sheets + "</Types>"
    }

    private fun rootRelsXml(): String = XML_HEAD +
        "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">" +
        "<Relationship Id=\"rId1\" " +
        "Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" " +
        "Target=\"xl/workbook.xml\"/></Relationships>"

    private fun workbookXml(sheets: List<Sheet>): String {
        val sheetTags = sheets.mapIndexed { i, sheet ->
            "<sheet name=\"${escapeXml(sheet.name)}\" sheetId=\"${i + 1}\" r:id=\"rId${i + 1}\"/>"
        }.joinToString("")
        return XML_HEAD +
            "<workbook xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\" " +
            "xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">" +
            "<sheets>$sheetTags</sheets></workbook>"
    }

    private fun workbookRelsXml(count: Int): String {
        val sheetRels = (1..count).joinToString("") {
            "<Relationship Id=\"rId$it\" " +
                "Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet\" " +
                "Target=\"worksheets/sheet$it.xml\"/>"
        }
        return XML_HEAD +
            "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">" +
            sheetRels +
            "<Relationship Id=\"rId${count + 1}\" " +
            "Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles\" " +
            "Target=\"styles.xml\"/></Relationships>"
    }

    private fun worksheetXml(rows: List<List<ExcelCell>>): String {
        val sb = StringBuilder(XML_HEAD)
        sb.append("<worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">")
        sb.append("<sheetViews><sheetView workbookViewId=\"0\">")
        sb.append("<pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/>")
        sb.append("</sheetView></sheetViews>")
        sb.append("<sheetData>")
        rows.forEachIndexed { r, row ->
            val rowNo = r + 1
            sb.append("<row r=\"$rowNo\">")
            row.forEachIndexed { c, cell ->
                val ref = columnName(c + 1) + rowNo
                when (cell) {
                    is ExcelCell.Text -> sb.append("<c r=\"$ref\" t=\"inlineStr\"><is><t xml:space=\"preserve\">")
                        .append(escapeXml(cell.value)).append("</t></is></c>")
                    is ExcelCell.IntNumber -> sb.append("<c r=\"$ref\"><v>${cell.value}</v></c>")
                    is ExcelCell.Number -> {
                        if (cell.value.isNaN() || cell.value.isInfinite()) {
                            sb.append("<c r=\"$ref\" t=\"inlineStr\"><is><t>-</t></is></c>")
                        } else {
                            sb.append("<c r=\"$ref\"><v>${decimalText(cell.value)}</v></c>")
                        }
                    }
                }
            }
            sb.append("</row>")
        }
        sb.append("</sheetData></worksheet>")
        return sb.toString()
    }

    private fun columnName(index: Int): String {
        var n = index
        val sb = StringBuilder()
        while (n > 0) {
            val rem = (n - 1) % 26
            sb.append(('A'.code + rem).toChar())
            n = (n - 1) / 26
        }
        return sb.reverse().toString()
    }

    private fun escapeXml(value: String): String {
        val sb = StringBuilder(value.length + 16)
        for (ch in value) {
            when (ch) {
                '&' -> sb.append("&amp;")
                '<' -> sb.append("&lt;")
                '>' -> sb.append("&gt;")
                '"' -> sb.append("&quot;")
                '\'' -> sb.append("&apos;")
                else -> {
                    // OOXML 1.0 不允许的控制字符直接移除
                    if (ch == '\t' || ch == '\n' || ch == '\r' || ch.code >= 0x20) sb.append(ch)
                }
            }
        }
        return sb.toString()
    }

    private const val XML_HEAD = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>"
    private const val STYLES_XML = XML_HEAD +
        "<styleSheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\">" +
        "<fonts count=\"1\"><font><sz val=\"11\"/><name val=\"Calibri\"/></font></fonts>" +
        "<fills count=\"2\"><fill><patternFill patternType=\"none\"/></fill>" +
        "<fill><patternFill patternType=\"gray125\"/></fill></fills>" +
        "<borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders>" +
        "<cellStyleXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\"/></cellStyleXfs>" +
        "<cellXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\"/></cellXfs>" +
        "<cellStyles count=\"1\"><cellStyle name=\"Normal\" xfId=\"0\" builtinId=\"0\"/></cellStyles>" +
        "</styleSheet>"
}
