package com.fupan.android.ui.market

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.domain.logic.Formatters
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.MarketDetailUiState
import com.fupan.android.domain.model.StockRef
import com.fupan.android.domain.model.ZtStock
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.CellBox
import com.fupan.android.ui.components.ChartCard
import com.fupan.android.ui.components.EmptyPlaceholder
import com.fupan.android.ui.components.Pill
import com.fupan.android.ui.components.ReviewLineChart
import com.fupan.android.ui.components.ChartSeries
import com.fupan.android.ui.components.SectionCard
import com.fupan.android.ui.components.TableHeaderCell
import com.fupan.android.ui.theme.FupanColors

private val W_VOL = 80.dp
private val W_RED = 62.dp
private val W_GREEN = 62.dp
private val W_ZT = 68.dp
private val W_FZT = 78.dp
private val W_DT = 58.dp
private val W_ZB = 58.dp
private val W_LB = 62.dp
private val W_LB2 = 68.dp
private val W_LB3 = 68.dp
private val W_LB3P = 84.dp
private val W_HIGH = 92.dp

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun MarketScreen(viewModel: FupanViewModel) {
    val days by viewModel.marketDays.collectAsStateWithLifecycle()
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val detailState by viewModel.marketDetail.collectAsStateWithLifecycle()
    var selectedDate by remember { mutableStateOf<String?>(null) }
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val period = prefs.chartPeriod
    val chartDays = remember(days, period) {
        val limit = period.days
        if (limit == null) days else days.takeLast(limit)
    }

    selectedDate?.let { date ->
        ModalBottomSheet(
            onDismissRequest = {
                selectedDate = null
                viewModel.clearMarketDetail()
            },
            sheetState = sheetState,
            containerColor = FupanColors.Card,
        ) {
            MarketDetailSheet(
                date = date,
                state = detailState,
                onRetry = { viewModel.retryMarketDetail() },
                onDismiss = {
                    selectedDate = null
                    viewModel.clearMarketDetail()
                },
            )
        }
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 720.dp
        if (wide) {
            Row(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                LazyColumn(modifier = Modifier.weight(1.2f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item {
                        SectionCard(title = "情绪统计（点击任意交易日查看个股明细）") {
                            MarketTable(days = days, onRowClick = { date ->
                                selectedDate = date
                                viewModel.loadMarketDetail(date)
                            })
                        }
                    }
                }
                LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item { MarketCharts(chartDays) }
                    item { MarketLegendHelp() }
                }
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item {
                    SectionCard(title = "情绪统计（点击任意交易日查看个股明细）") {
                        MarketTable(days = days, onRowClick = { date ->
                            selectedDate = date
                            viewModel.loadMarketDetail(date)
                        })
                    }
                }
                item { MarketCharts(chartDays) }
                item { MarketLegendHelp() }
            }
        }
    }
}

@Composable
private fun MarketCharts(days: List<MarketDay>) {
    val labels = remember(days) { days.map { it.date } }
    val highLbValues = remember(days) { days.map { it.highLb.toFloat() } }
    val lbValues = remember(days) { days.map { it.lb.toFloat() } }
    val highLbSeries = remember(days) {
        listOf(
            ChartSeries(
                name = "最高板",
                color = FupanColors.ChartRed,
                values = highLbValues,
            ),
        )
    }
    val lbSeries = remember(days) {
        listOf(
            ChartSeries(
                name = "连板",
                color = FupanColors.ChartBlue,
                values = lbValues,
            ),
        )
    }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        ChartCard(
            title = "最高板（非ST）",
            legend = listOf("最高板(非ST)" to FupanColors.ChartRed),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = highLbSeries,
                    floorZero = true,
                    height = 168.dp,
                )
            }
        }
        ChartCard(
            title = "连板家数",
            legend = listOf("连板" to FupanColors.ChartBlue),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = lbSeries,
                    floorZero = true,
                    height = 168.dp,
                )
            }
        }
    }
}

@Composable
private fun MarketLegendHelp() {
    SectionCard(title = "表格着色说明") {
        Text(
            text = "红盘 > 3000 浅红底，绿盘 > 3000 浅绿底，连板列浅黄底；非一字涨停红字、跌停绿字；成交总额较前一日放量红字、缩量绿字。",
            fontSize = 12.sp,
            color = FupanColors.TextSecondary,
            lineHeight = 18.sp,
        )
    }
}

@Composable
private fun MarketTable(days: List<MarketDay>, onRowClick: (String) -> Unit) {
    val scroll = rememberScrollState()
    val rowsDesc = remember(days) { days.asReversed() }
    Column(modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(topStart = 8.dp, topEnd = 8.dp)),
        ) {
            TableHeaderCell("日期", 92.dp)
            Row(modifier = Modifier.weight(1f).horizontalScroll(scroll)) {
                TableHeaderCell("成交总额", W_VOL)
                TableHeaderCell("红盘", W_RED)
                TableHeaderCell("绿盘", W_GREEN)
                TableHeaderCell("实际涨停", W_ZT)
                TableHeaderCell("非一字涨停", W_FZT)
                TableHeaderCell("跌停", W_DT)
                TableHeaderCell("炸板", W_ZB)
                TableHeaderCell("连板", W_LB)
                TableHeaderCell("二连板", W_LB2)
                TableHeaderCell("三连板", W_LB3)
                TableHeaderCell("三连板以上", W_LB3P)
                TableHeaderCell("最高板(非ST)", W_HIGH)
            }
        }
        if (rowsDesc.isEmpty()) {
            EmptyPlaceholder("暂无大盘数据，请点击右上角立即同步")
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxWidth().height(340.dp),
            ) {
                itemsIndexed(rowsDesc, key = { _, d -> d.date }) { index, day ->
                    val prevVol = rowsDesc.getOrNull(index + 1)?.amount
                    val baseBg = if (index % 2 == 0) Color.White else FupanColors.RowOdd
                    val volColor = when {
                        day.amount == null || prevVol == null -> FupanColors.Text
                        day.amount > prevVol -> FupanColors.Red
                        day.amount < prevVol -> FupanColors.Green
                        else -> FupanColors.Text
                    }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(baseBg)
                            .clickable { onRowClick(day.date) },
                    ) {
                        CellBox(day.date, 92.dp, background = baseBg, fontSize = 11.sp, bold = true)
                        Row(modifier = Modifier.weight(1f).horizontalScroll(scroll)) {
                            CellBox(Formatters.two(day.amount), W_VOL, background = baseBg, color = volColor)
                            CellBox(
                                day.red.toString(), W_RED,
                                background = if (day.red > 3000) FupanColors.RedBg else baseBg,
                            )
                            CellBox(
                                day.green.toString(), W_GREEN,
                                background = if (day.green > 3000) FupanColors.GreenBg else baseBg,
                            )
                            CellBox(day.zt.toString(), W_ZT, background = baseBg)
                            CellBox(day.fzt.toString(), W_FZT, background = baseBg, color = FupanColors.Red, bold = true)
                            CellBox(day.dt.toString(), W_DT, background = baseBg, color = FupanColors.Green, bold = true)
                            CellBox(day.zhaban.toString(), W_ZB, background = baseBg, color = FupanColors.Amber)
                            CellBox(day.lb.toString(), W_LB, background = FupanColors.YellowBg, bold = true)
                            CellBox(day.lb2.toString(), W_LB2, background = baseBg)
                            CellBox(day.lb3.toString(), W_LB3, background = baseBg)
                            CellBox(day.lb3p.toString(), W_LB3P, background = baseBg)
                            CellBox(
                                day.highLb.toString(), W_HIGH,
                                background = baseBg, color = FupanColors.RedDark, bold = true,
                            )
                        }
                    }
                    HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                }
            }
        }
    }
}

@Composable
private fun MarketDetailSheet(
    date: String,
    state: MarketDetailUiState,
    onRetry: () -> Unit,
    onDismiss: () -> Unit,
) {
    var selectedTab by remember(date) { mutableIntStateOf(0) }
    val tabs = listOf("涨停", "连板", "跌停", "炸板")
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp)
            .padding(bottom = 22.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Text(
                text = "大盘明细 · $date",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.weight(1f),
            )
            if (state is MarketDetailUiState.Ready) {
                Pill(
                    text = if (state.fromCache) "本地缓存" else "已按需下载",
                    background = if (state.fromCache) FupanColors.ChipBg else FupanColors.LowBg,
                    color = if (state.fromCache) FupanColors.TextSecondary else FupanColors.Green,
                )
                Spacer(Modifier.width(6.dp))
            }
            TextButton(onClick = onDismiss) { Text("关闭") }
        }
        Spacer(Modifier.height(4.dp))
        TabRow(selectedTabIndex = selectedTab, containerColor = FupanColors.Card) {
            tabs.forEachIndexed { index, title ->
                Tab(
                    selected = selectedTab == index,
                    onClick = { selectedTab = index },
                    text = { Text(title, fontSize = 13.sp) },
                )
            }
        }
        Spacer(Modifier.height(8.dp))
        when (state) {
            MarketDetailUiState.Idle, is MarketDetailUiState.Loading -> {
                Box(
                    modifier = Modifier.fillMaxWidth().height(220.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(28.dp),
                            color = FupanColors.Primary,
                            strokeWidth = 2.dp,
                        )
                        Spacer(Modifier.height(10.dp))
                        Text("正在获取当日个股明细…", color = FupanColors.TextSecondary, fontSize = 13.sp)
                    }
                }
            }

            is MarketDetailUiState.Error -> {
                Column(
                    modifier = Modifier.fillMaxWidth().heightIn(min = 180.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Text(
                        text = state.message,
                        color = FupanColors.RedDeep,
                        fontSize = 13.sp,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.padding(horizontal = 16.dp),
                    )
                    Spacer(Modifier.height(12.dp))
                    Button(onClick = onRetry) { Text("重试") }
                }
            }

            is MarketDetailUiState.Ready -> {
                val detail = state.detail
                when (selectedTab) {
                    0 -> DetailTable(
                        withLb = true,
                        withXtype = true,
                        rows = detail.zt.map { DetailRowData(it.code, it.name, it.lbDays, it.xtype) },
                    )

                    1 -> DetailTable(
                        withLb = true,
                        withXtype = false,
                        rows = detail.zt
                            .filter { it.lbDays >= 2 }
                            .sortedWith(compareByDescending<ZtStock> { it.lbDays }.thenBy { it.code })
                            .map { DetailRowData(it.code, it.name, it.lbDays, it.xtype) },
                    )

                    2 -> DetailTable(
                        withLb = false,
                        withXtype = false,
                        rows = detail.dt.map { DetailRowData(it.code, it.name, 0, "") },
                    )

                    else -> DetailTable(
                        withLb = false,
                        withXtype = false,
                        rows = detail.zb.map { DetailRowData(it.code, it.name, 0, "") },
                    )
                }
            }
        }
    }
}

private data class DetailRowData(val code: String, val name: String, val lbDays: Int, val xtype: String)

@Composable
private fun DetailTable(withLb: Boolean, withXtype: Boolean, rows: List<DetailRowData>) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp)),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().height(34.dp).background(FupanColors.Primary),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            DetailHeadCell("代码", 78.dp)
            DetailHeadCell("名称", null, Modifier.weight(1f), TextAlign.Start)
            if (withLb) DetailHeadCell("连板天数", 62.dp)
            if (withXtype) DetailHeadCell("涨停类型", 102.dp)
        }
        if (rows.isEmpty()) {
            EmptyPlaceholder("暂无数据")
        } else {
            LazyColumn(modifier = Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
                itemsIndexed(rows) { index, row ->
                    val bg = if (index % 2 == 0) Color.White else FupanColors.RowOdd
                    Row(
                        modifier = Modifier.fillMaxWidth().height(36.dp).background(bg),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        DetailBodyCell(row.code, 78.dp, bg, FontWeight.Medium)
                        DetailBodyCell(
                            row.name, null, Modifier.weight(1f), TextAlign.Start, bg,
                        )
                        if (withLb) DetailBodyCell("${row.lbDays}天", 62.dp, bg, FontWeight.SemiBold)
                        if (withXtype) DetailBodyCell(row.xtype.ifBlank { "-" }, 102.dp, bg)
                    }
                    HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                }
            }
        }
    }
}

@Composable
private fun DetailHeadCell(text: String, width: Dp?, modifier: Modifier = Modifier, align: TextAlign = TextAlign.Center) {
    val base = if (width != null) modifier.width(width) else modifier
    Text(
        text = text,
        color = Color.White,
        fontSize = 12.sp,
        fontWeight = FontWeight.SemiBold,
        textAlign = align,
        maxLines = 1,
        modifier = base.padding(horizontal = 4.dp),
    )
}

@Composable
private fun DetailBodyCell(
    text: String,
    width: Dp?,
    modifier: Modifier,
    align: TextAlign,
    bg: Color,
    weight: FontWeight = FontWeight.Normal,
) {
    val base = if (width != null) modifier.width(width) else modifier
    Text(
        text = text,
        color = FupanColors.Text,
        fontSize = 12.sp,
        fontWeight = weight,
        textAlign = align,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = base.background(bg).padding(horizontal = 5.dp),
    )
}

@Composable
private fun DetailBodyCell(
    text: String,
    width: Dp,
    bg: Color,
    weight: FontWeight = FontWeight.Normal,
) {
    Text(
        text = text,
        color = FupanColors.Text,
        fontSize = 12.sp,
        fontWeight = weight,
        textAlign = TextAlign.Center,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier.width(width).background(bg).padding(horizontal = 3.dp),
    )
}
