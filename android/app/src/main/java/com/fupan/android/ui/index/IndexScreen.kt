package com.fupan.android.ui.index

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.domain.logic.Formatters
import com.fupan.android.domain.model.IndexDayDetail
import com.fupan.android.domain.model.IndexDaySummary
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.CellBox
import com.fupan.android.ui.components.ChartCard
import com.fupan.android.ui.components.ChartSeries
import com.fupan.android.ui.components.EmptyPlaceholder
import com.fupan.android.ui.components.ReviewLineChart
import com.fupan.android.ui.components.SectionCard
import com.fupan.android.ui.components.SelectChip
import com.fupan.android.ui.components.TableHeaderCell
import com.fupan.android.ui.theme.FupanColors

private val INDEX_TABS = listOf(
    Triple("000016", "上证50", "IH"),
    Triple("000300", "沪深300", "IF"),
    Triple("932000", "中证2000", "IM"),
)

private enum class IndexFilter(val label: String) { ALL("全部"), HIGH("新高"), LOW("新低") }

private data class IndexStockRow(val code: String, val name: String, val type: String)

@Composable
fun IndexScreen(viewModel: FupanViewModel) {
    val indexMap by viewModel.indexDays.collectAsStateWithLifecycle()
    val indexDetail by viewModel.indexDetail.collectAsStateWithLifecycle()
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val prefsLoaded by viewModel.prefsLoaded.collectAsStateWithLifecycle()
    val clipboard = LocalClipboardManager.current

    var selectedCode by remember { mutableStateOf("000016") }
    LaunchedEffect(prefsLoaded, prefs.indexSubTab) {
        if (prefsLoaded && INDEX_TABS.any { it.first == prefs.indexSubTab }) {
            selectedCode = prefs.indexSubTab
        }
    }
    var selectedDate by remember(selectedCode) { mutableStateOf<String?>(null) }
    var filter by remember(selectedCode) { mutableStateOf(IndexFilter.ALL) }

    val days = indexMap[selectedCode].orEmpty()
    val period = prefs.chartPeriod
    val chartDays = remember(days, period) {
        val limit = period.days
        if (limit == null) days else days.takeLast(limit)
    }
    val selected = days.firstOrNull { it.date == selectedDate } ?: days.lastOrNull()
    LaunchedEffect(selectedCode, selected?.date) {
        viewModel.selectIndexDate(selectedCode, selected?.date)
    }
    val detail = indexDetail.takeIf { it.code == selectedCode && it.date == selected?.date }
    val allRows = remember(detail) {
        if (detail == null) emptyList() else buildList {
            detail.high.forEach { add(IndexStockRow(it.code, it.name, "创新高")) }
            detail.low.forEach { add(IndexStockRow(it.code, it.name, "创新低")) }
        }
    }
    val visibleRows = remember(allRows, filter) {
        when (filter) {
            IndexFilter.ALL -> allRows
            IndexFilter.HIGH -> allRows.filter { it.type == "创新高" }
            IndexFilter.LOW -> allRows.filter { it.type == "创新低" }
        }
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 720.dp
        val tableAndDetail: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                SectionCard(title = "每日统计（点击日期联动个股明细）") {
                    IndexTable(
                        days = days,
                        selectedDate = selected?.date,
                        onSelect = { selectedDate = it },
                    )
                }
                IndexDetailCard(
                    selected = selected,
                    detail = detail,
                    rows = visibleRows,
                    filter = filter,
                    onFilterChange = { filter = it },
                    onCopy = { text ->
                        clipboard.setText(AnnotatedString(text))
                        viewModel.notify("已复制 ${visibleRows.size} 只个股明细")
                    },
                )
            }
        }
        val charts: @Composable () -> Unit = {
            IndexCharts(code = selectedCode, days = chartDays)
        }

        Column(modifier = Modifier.fillMaxSize()) {
            TabRow(selectedTabIndex = INDEX_TABS.indexOfFirst { it.first == selectedCode }.coerceAtLeast(0),
                containerColor = FupanColors.Card, contentColor = FupanColors.Primary) {
                INDEX_TABS.forEach { (code, label, _) ->
                    Tab(
                        selected = selectedCode == code,
                        onClick = {
                            selectedCode = code
                            viewModel.setIndexSubTab(code)
                        },
                        text = { Text(label, fontSize = 14.sp, fontWeight = if (selectedCode == code) FontWeight.Bold else FontWeight.Normal) },
                    )
                }
            }
            if (wide) {
                Row(
                    modifier = Modifier.fillMaxSize().padding(12.dp),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        item { tableAndDetail() }
                    }
                    LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        item { charts() }
                    }
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(10.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    item { tableAndDetail() }
                    item { charts() }
                }
            }
        }
    }
}

@Composable
private fun IndexTable(days: List<IndexDaySummary>, selectedDate: String?, onSelect: (String) -> Unit) {
    val rowsDesc = remember(days) { days.asReversed() }
    val scroll = rememberScrollState()
    Column(modifier = Modifier.fillMaxWidth().horizontalScroll(scroll)) {
        Column(modifier = Modifier.width(340.dp).clip(RoundedCornerShape(8.dp))) {
            Row(Modifier.fillMaxWidth()) {
                TableHeaderCell("日期", 104.dp)
                TableHeaderCell("创新高数", 76.dp)
                TableHeaderCell("创新低数", 76.dp)
                TableHeaderCell("基差", 84.dp)
            }
            if (rowsDesc.isEmpty()) {
                EmptyPlaceholder("暂无该指数数据，请点击右上角立即同步")
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxWidth().height(340.dp),
                ) {
                    itemsIndexed(rowsDesc, key = { _, d -> d.date }) { index, d ->
                        val isSelected = d.date == selectedDate
                        val bg = when {
                            isSelected -> Color(0xFFDCE8F6)
                            index % 2 == 0 -> Color.White
                            else -> FupanColors.RowOdd
                        }
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(bg)
                                .clickable { onSelect(d.date) },
                        ) {
                            CellBox(d.date, 104.dp, background = bg, fontSize = 11.sp, bold = isSelected)
                            CellBox(d.highCount.toString(), 76.dp, background = bg, color = FupanColors.RedDark)
                            CellBox(d.lowCount.toString(), 76.dp, background = bg, color = FupanColors.Green)
                            CellBox(Formatters.two(d.basis), 84.dp, background = bg, color = FupanColors.Blue, bold = true)
                        }
                        HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                    }
                }
            }
        }
    }
}

@Composable
private fun IndexDetailCard(
    selected: IndexDaySummary?,
    detail: IndexDayDetail?,
    rows: List<IndexStockRow>,
    filter: IndexFilter,
    onFilterChange: (IndexFilter) -> Unit,
    onCopy: (String) -> Unit,
) {
    SectionCard(
        title = if (selected == null) "个股明细" else
            "${selected.date}：创新高 ${selected.highCount} 只 · 创新低 ${selected.lowCount} 只",
        trailing = {
            TextButton(onClick = {
                if (rows.isNotEmpty()) {
                    val text = buildString {
                        appendLine("${selected?.date.orEmpty()} 创新高/新低个股明细")
                        appendLine("代码\t名称\t类型")
                        rows.forEach { appendLine("${it.code}\t${it.name}\t${it.type}") }
                    }.trimEnd()
                    onCopy(text)
                }
            }) { Text("复制", fontSize = 13.sp) }
        },
    ) {
        val highCount = selected?.highCount ?: 0
        val lowCount = selected?.lowCount ?: 0
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SelectChip("全部", filter == IndexFilter.ALL, { onFilterChange(IndexFilter.ALL) })
            SelectChip("新高 $highCount", filter == IndexFilter.HIGH, { onFilterChange(IndexFilter.HIGH) }, selectedBackground = FupanColors.RedDark)
            SelectChip("新低 $lowCount", filter == IndexFilter.LOW, { onFilterChange(IndexFilter.LOW) }, selectedBackground = FupanColors.Green)
        }
        Spacer(Modifier.height(8.dp))
        if (selected == null) {
            EmptyPlaceholder("点击上方交易日查看当日创新高/新低个股")
            return@SectionCard
        }
        Row(
            modifier = Modifier.fillMaxWidth().height(34.dp).background(FupanColors.Primary),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("代码", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(86.dp), textAlign = TextAlign.Center)
            Text("名称", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f).padding(horizontal = 6.dp))
            Text("类型", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(76.dp), textAlign = TextAlign.Center)
        }
        if (detail == null) {
            EmptyPlaceholder("正在加载当日个股明细…")
        } else if (rows.isEmpty()) {
            EmptyPlaceholder("该筛选下暂无个股")
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxWidth().heightIn(max = 300.dp),
            ) {
                itemsIndexed(rows, key = { _, row -> "${row.code}_${row.type}" }) { index, row ->
                    val bg = if (index % 2 == 0) Color.White else FupanColors.RowOdd
                    val typeColor = if (row.type == "创新高") FupanColors.RedDark else FupanColors.Green
                    Row(
                        modifier = Modifier.fillMaxWidth().height(36.dp).background(bg),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(row.code, fontSize = 12.sp, color = FupanColors.Text, textAlign = TextAlign.Center, modifier = Modifier.width(86.dp))
                        Text(
                            row.name,
                            fontSize = 12.sp,
                            color = FupanColors.Text,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f).padding(horizontal = 6.dp),
                        )
                        Text(row.type, fontSize = 12.sp, color = typeColor, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center, modifier = Modifier.width(76.dp))
                    }
                    HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                }
            }
        }
    }
}

@Composable
private fun IndexCharts(code: String, days: List<IndexDaySummary>) {
    val tab = INDEX_TABS.firstOrNull { it.first == code } ?: INDEX_TABS.first()
    val future = tab.third
    val labels = remember(days) { days.map { it.date } }
    val highValues = remember(days) { days.map { it.highCount.toFloat() } }
    val lowValues = remember(days) { days.map { it.lowCount.toFloat() } }
    val basisValues = remember(days) { days.map { it.basis?.toFloat() } }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        ChartCard(
            title = "创新高 / 创新低数量",
            legend = listOf("创新高" to FupanColors.ChartRed, "创新低" to FupanColors.ChartGreen),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(
                        ChartSeries("创新高", FupanColors.ChartRed, highValues),
                        ChartSeries("创新低", FupanColors.ChartGreen, lowValues),
                    ),
                    floorZero = true,
                    height = 178.dp,
                )
            }
        }
        ChartCard(
            title = "期货基差（${tab.second} → $future）",
            legend = listOf("基差" to FupanColors.ChartBlue),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(
                        ChartSeries("基差", FupanColors.ChartBlue, basisValues),
                    ),
                    floorZero = false,
                    height = 178.dp,
                )
            }
        }
        Text(
            text = "基差 = 现货收盘 − 期货全合约持仓量加权价；合约未齐备（n < ref）的交易日不落库，图中显示为空缺。",
            fontSize = 11.sp,
            color = FupanColors.TextSecondary,
            lineHeight = 16.sp,
            modifier = Modifier.padding(horizontal = 4.dp),
        )
    }
}
