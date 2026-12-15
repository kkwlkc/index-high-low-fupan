package com.fupan.android.ui.block

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.domain.model.BlockDayNames
import com.fupan.android.domain.model.BlockDaySummary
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
fun BlockScreen(viewModel: FupanViewModel) {
    val days by viewModel.blockDays.collectAsStateWithLifecycle()
    val blockDetail by viewModel.blockDetail.collectAsStateWithLifecycle()
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    var selectedDate by remember { mutableStateOf<String?>(null) }
    val selected = days.firstOrNull { it.date == selectedDate } ?: days.lastOrNull()
    LaunchedEffect(selected?.date) {
        viewModel.selectBlockDate(selected?.date)
    }
    val names = blockDetail.takeIf { it.date == selected?.date }
    val chartDays = remember(days, prefs.chartPeriod) {
        val limit = prefs.chartPeriod.days
        if (limit == null) days else days.takeLast(limit)
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 720.dp
        val left: @Composable () -> Unit = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                SectionCard(title = "每日统计（点击日期联动板块名单）") {
                    BlockTable(days = days, selectedDate = selected?.date, onSelect = { selectedDate = it })
                }
                BlockNames(selected = selected, names = names)
            }
        }
        val right: @Composable () -> Unit = {
            BlockCharts(chartDays)
        }
        if (wide) {
            Row(
                modifier = Modifier.fillMaxSize().padding(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                LazyColumn(modifier = Modifier.weight(1.05f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item { left() }
                }
                LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item { right() }
                }
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item { left() }
                item { right() }
            }
        }
    }
}

@Composable
private fun BlockTable(days: List<BlockDaySummary>, selectedDate: String?, onSelect: (String) -> Unit) {
    val rowsDesc = remember(days) { days.asReversed() }
    val scroll = rememberScrollState()
    Column(modifier = Modifier.fillMaxWidth().horizontalScroll(scroll)) {
        Column(modifier = Modifier.width(348.dp).clip(RoundedCornerShape(8.dp))) {
            Row(Modifier.fillMaxWidth()) {
                TableHeaderCell("日期", 100.dp)
                TableHeaderCell("OBV强势(剔除60日线上方)", 132.dp)
                TableHeaderCell("被剔除(站上60日线)", 116.dp)
            }
            if (rowsDesc.isEmpty()) {
                EmptyPlaceholder("暂无板块数据，请点击右上角立即同步")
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
                            modifier = Modifier.fillMaxWidth().background(bg).clickable { onSelect(d.date) },
                        ) {
                            CellBox(d.date, 100.dp, background = bg, fontSize = 11.sp, bold = isSelected)
                            CellBox(d.obvStrong.toString(), 132.dp, background = bg, color = FupanColors.Blue, bold = true, fontSize = 13.sp)
                            CellBox(d.obvStrongAbove60.toString(), 116.dp, background = bg, color = FupanColors.Amber, bold = true, fontSize = 13.sp)
                        }
                        HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun BlockNames(selected: BlockDaySummary?, names: BlockDayNames?) {
    SectionCard(
        title = if (selected == null) "板块名单" else "${selected.date} 板块名单",
    ) {
        if (selected == null) {
            EmptyPlaceholder("点击上方交易日查看当日强势板块与被剔除板块")
            return@SectionCard
        }
        val strongNames = names?.strongNames.orEmpty()
        val above60Names = names?.above60Names.orEmpty()
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NameColumn(
                title = "OBV强势板块(剔除60日线)",
                count = selected.obvStrong,
                names = strongNames,
                accent = FupanColors.Blue,
                modifier = Modifier.weight(1f),
            )
            NameColumn(
                title = "被剔除板块(站上60日线)",
                count = selected.obvStrongAbove60,
                names = above60Names,
                accent = FupanColors.Amber,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NameColumn(
    title: String,
    count: Int,
    names: List<String>,
    accent: Color,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(Color.White)
            .padding(8.dp),
    ) {
        Text(title, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = accent, lineHeight = 16.sp)
        Spacer(Modifier.height(6.dp))
        if (names.isEmpty()) {
            Text("暂无", fontSize = 12.sp, color = FupanColors.EmptyText)
        } else {
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(5.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                names.forEach { name ->
                    Text(
                        text = name,
                        fontSize = 11.sp,
                        color = FupanColors.Text,
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .background(FupanColors.ChipBg)
                            .padding(horizontal = 6.dp, vertical = 3.dp),
                    )
                }
            }
        }
        Spacer(Modifier.height(4.dp))
        Text("共 $count 个板块", fontSize = 10.sp, color = FupanColors.TextSecondary)
    }
}

@Composable
private fun BlockCharts(days: List<BlockDaySummary>) {
    val labels = remember(days) { days.map { it.date } }
    val strongValues = remember(days) { days.map { it.obvStrong.toFloat() } }
    val aboveValues = remember(days) { days.map { it.obvStrongAbove60.toFloat() } }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        ChartCard(
            title = "OBV强势板块数（剔除60日线上方）",
            legend = listOf("OBV强势(剔除60日线上方)" to FupanColors.ChartBlue),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(140.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(ChartSeries("OBV强势", FupanColors.ChartBlue, strongValues, area = true)),
                    floorZero = true,
                    height = 168.dp,
                )
            }
        }
        ChartCard(
            title = "被剔除板块数（站上60日线）",
            legend = listOf("被剔除(站上60日线)" to FupanColors.ChartAmber),
        ) {
            if (days.isEmpty()) {
                EmptyPlaceholder("暂无数据，请点击右上角立即同步", modifier = Modifier.height(140.dp))
            } else {
                ReviewLineChart(
                    labels = labels,
                    series = listOf(ChartSeries("被剔除", FupanColors.ChartAmber, aboveValues, area = true)),
                    floorZero = true,
                    height = 168.dp,
                )
            }
        }
    }
}
