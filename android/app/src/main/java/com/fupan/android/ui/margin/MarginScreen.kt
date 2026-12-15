package com.fupan.android.ui.margin

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.domain.logic.Formatters
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.CellBox
import com.fupan.android.ui.components.ChartCard
import com.fupan.android.ui.components.ChartSeries
import com.fupan.android.ui.components.EmptyPlaceholder
import com.fupan.android.ui.components.ReviewLineChart
import com.fupan.android.ui.components.SectionCard
import com.fupan.android.ui.components.TableHeaderCell
import com.fupan.android.ui.theme.FupanColors

@Composable
fun MarginScreen(viewModel: FupanViewModel) {
    val days by viewModel.marginDays.collectAsStateWithLifecycle()
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val chartDays = remember(days, prefs.chartPeriod) {
        val limit = prefs.chartPeriod.days
        if (limit == null) days else days.takeLast(limit)
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 720.dp
        val table: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                SectionCard(title = "沪深京融资余额逐日统计（亿元）") {
                    MarginTable(days)
                }
                Text(
                    text = "合计仅在沪市、深市、京市三市数据齐全时有值，缺任一市显示 \"-\"；较前一日为合计较上一个齐全交易日的增减，增红减绿。",
                    fontSize = 11.sp,
                    color = FupanColors.TextSecondary,
                    lineHeight = 16.sp,
                    modifier = Modifier.padding(horizontal = 4.dp),
                )
            }
        }
        val charts: @Composable () -> Unit = {
            MarginCharts(chartDays)
        }
        if (wide) {
            Row(
                modifier = Modifier.fillMaxSize().padding(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                LazyColumn(modifier = Modifier.weight(1.1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item { table() }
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
                item { table() }
                item { charts() }
            }
        }
    }
}

@Composable
private fun MarginTable(days: List<MarginDay>) {
    val scroll = rememberScrollState()
    val rowsDesc = remember(days) { days.asReversed() }
    Column(modifier = Modifier.fillMaxWidth().horizontalScroll(scroll)) {
        Column(modifier = Modifier.width(544.dp).clip(RoundedCornerShape(8.dp))) {
            Row(Modifier.fillMaxWidth()) {
                TableHeaderCell("日期", 96.dp)
                TableHeaderCell("沪市", 88.dp)
                TableHeaderCell("深市", 88.dp)
                TableHeaderCell("京市", 84.dp)
                TableHeaderCell("合计", 92.dp)
                TableHeaderCell("较前一日", 96.dp)
            }
            if (rowsDesc.isEmpty()) {
                EmptyPlaceholder("暂无两融数据，请点击右上角立即同步")
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxWidth().height(340.dp),
                ) {
                    itemsIndexed(rowsDesc, key = { _, d -> d.date }) { index, d ->
                        val bg = if (index % 2 == 0) Color.White else FupanColors.RowOdd
                        val chgColor = when {
                            d.chg == null || d.chg == 0.0 -> FupanColors.Text
                            d.chg > 0 -> FupanColors.Red
                            else -> FupanColors.Green
                        }
                        Row(Modifier.fillMaxWidth().background(bg)) {
                            CellBox(d.date, 96.dp, background = bg, fontSize = 11.sp, bold = true)
                            CellBox(Formatters.amount(d.sh), 88.dp, background = bg)
                            CellBox(Formatters.amount(d.sz), 88.dp, background = bg)
                            CellBox(Formatters.amount(d.bj), 84.dp, background = bg)
                            CellBox(
                                Formatters.amount(d.total), 92.dp, background = bg,
                                color = FupanColors.Blue, bold = true,
                            )
                            CellBox(
                                Formatters.signedAmount(d.chg), 96.dp, background = bg,
                                color = chgColor, bold = d.chg != null,
                            )
                        }
                        HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                    }
                }
            }
        }
    }
}

@Composable
private fun MarginCharts(days: List<MarginDay>) {
    val labels = remember(days) { days.map { it.date } }
    val totalValues = remember(days) { days.map { it.total?.toFloat() } }
    val chgValues = remember(days) { days.map { it.chg?.toFloat() } }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        ChartCard(
            title = "沪深京融资余额合计（亿元）",
            legend = listOf("合计" to FupanColors.ChartBlue),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(ChartSeries("合计", FupanColors.ChartBlue, totalValues)),
                    floorZero = false,
                    height = 175.dp,
                )
            }
        }
        ChartCard(
            title = "融资余额日增减（亿元）",
            legend = listOf("较前一日" to FupanColors.ChartRed),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(150.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(ChartSeries("日增减", FupanColors.ChartRed, chgValues)),
                    boldZero = true,
                    height = 175.dp,
                )
            }
        }
    }
}
