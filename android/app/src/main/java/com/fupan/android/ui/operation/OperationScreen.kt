package com.fupan.android.ui.operation

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.domain.logic.OperationChartLogic
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.logic.ScoreTier
import com.fupan.android.domain.logic.TradeCalendarLogic
import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.OperationRecord
import com.fupan.android.domain.model.UserPrefs
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.ChartCard
import com.fupan.android.ui.components.ChartHLine
import com.fupan.android.ui.components.ChartSeries
import com.fupan.android.ui.components.EmptyPlaceholder
import com.fupan.android.ui.components.Pill
import com.fupan.android.ui.components.ReviewLineChart
import com.fupan.android.ui.components.SectionCard
import com.fupan.android.ui.theme.FupanColors
import com.fupan.android.ui.util.readTextFromUri
import com.fupan.android.ui.util.writeTextToUri
import kotlinx.coroutines.launch
import java.time.LocalDate

@Composable
fun OperationScreen(viewModel: FupanViewModel) {
    val records by viewModel.records.collectAsStateWithLifecycle()
    val tableDays by viewModel.tableDays.collectAsStateWithLifecycle()
    val today by viewModel.today.collectAsStateWithLifecycle()
    val todayIsTrading by viewModel.todayIsTrading.collectAsStateWithLifecycle()
    val latestTradingDay by viewModel.latestTradingDay.collectAsStateWithLifecycle()
    val calendar by viewModel.calendarRaw.collectAsStateWithLifecycle()
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val marketDays by viewModel.marketDays.collectAsStateWithLifecycle()
    val indexDays by viewModel.indexDays.collectAsStateWithLifecycle()
    val blockDays by viewModel.blockDays.collectAsStateWithLifecycle()
    val marginDays by viewModel.marginDays.collectAsStateWithLifecycle()

    val recordByDate = remember(records) { records.associateBy { it.date } }
    val scoredCount = remember(tableDays, recordByDate) {
        tableDays.count { recordByDate.containsKey(it.toString()) }
    }
    var dialogDate by remember { mutableStateOf<String?>(null) }
    var showRules by remember { mutableStateOf(false) }
    var expandedDate by remember { mutableStateOf<String?>(null) }

    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val openJsonLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            scope.launch {
                runCatching { readTextFromUri(context, uri) }
                    .onSuccess { viewModel.importScoresJson(it) }
                    .onFailure { viewModel.notify("读取备份文件失败：${it.message ?: "未知错误"}") }
            }
        }
    }
    val createJsonLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null) {
            scope.launch {
                runCatching {
                    val text = viewModel.buildScoreBackupText()
                    writeTextToUri(context, uri, text)
                }.onSuccess { viewModel.notify("评分记录已导出：复盘_评分记录.json") }
                    .onFailure { viewModel.notify("导出失败：${it.message ?: "未知错误"}") }
            }
        }
    }

    val chartRecords = remember(records, today, calendar, prefs.chartPeriod) {
        OperationChartLogic.filterForPeriod(records, today, calendar, prefs.chartPeriod.days)
    }
    val rows = remember(tableDays) { tableDays.asReversed() }

    if (showRules) {
        RulesDialog(onDismiss = { showRules = false })
    }

    dialogDate?.let { date ->
        ScoreDialog(
            viewModel = viewModel,
            initialDate = date,
            tableDays = tableDays,
            records = records,
            defaultKind = prefs.trialKind,
            marketDays = marketDays,
            indexDays = indexDays,
            blockDays = blockDays,
            marginDays = marginDays,
            onDismiss = { dialogDate = null },
        )
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val wide = maxWidth >= 720.dp
        if (wide) {
            Row(
                modifier = Modifier.fillMaxSize().padding(12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                LazyColumn(modifier = Modifier.weight(1.05f), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item {
                        OperationTopCard(
                            today = today,
                            todayIsTrading = todayIsTrading,
                            latestTradingDay = latestTradingDay,
                            scored = scoredCount,
                            totalDays = tableDays.size,
                            onTodayScore = { dialogDate = today.toString() },
                            onShowRules = { showRules = true },
                            onImport = { openJsonLauncher.launch(arrayOf("application/json", "text/plain", "*/*")) },
                            onExport = { createJsonLauncher.launch("复盘_评分记录.json") },
                        )
                    }
                    item { OperationScoreChart(chartRecords) }
                    item { OperationDisciplineNote() }
                }
                LazyColumn(modifier = Modifier.weight(1f)) {
                    item { RecordHeader(rows.size, scoredCount) }
                    items(rows, key = { it.toString() }) { day ->
                        val date = day.toString()
                        val rec = recordByDate[date]
                        OperationRow(
                            day = day,
                            rec = rec,
                            isToday = day == today,
                            todayTrading = todayIsTrading,
                            expanded = expandedDate == date,
                            onClickRow = { expandedDate = if (expandedDate == date) null else date },
                            onScore = { dialogDate = date },
                        )
                    }
                    item { Spacer(Modifier.height(12.dp)) }
                }
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item {
                    OperationTopCard(
                        today = today,
                        todayIsTrading = todayIsTrading,
                        latestTradingDay = latestTradingDay,
                        scored = scoredCount,
                        totalDays = tableDays.size,
                        onTodayScore = { dialogDate = today.toString() },
                        onShowRules = { showRules = true },
                        onImport = { openJsonLauncher.launch(arrayOf("application/json", "text/plain", "*/*")) },
                        onExport = { createJsonLauncher.launch("复盘_评分记录.json") },
                    )
                }
                item { OperationScoreChart(chartRecords) }
                item { RecordHeader(rows.size, scoredCount) }
                items(rows, key = { it.toString() }) { day ->
                    val date = day.toString()
                    val rec = recordByDate[date]
                    OperationRow(
                        day = day,
                        rec = rec,
                        isToday = day == today,
                        todayTrading = todayIsTrading,
                        expanded = expandedDate == date,
                        onClickRow = { expandedDate = if (expandedDate == date) null else date },
                        onScore = { dialogDate = date },
                    )
                }
                item { OperationDisciplineNote() }
                item { Spacer(Modifier.height(8.dp)) }
            }
        }
    }
}

@Composable
private fun OperationTopCard(
    today: LocalDate,
    todayIsTrading: Boolean,
    latestTradingDay: LocalDate,
    scored: Int,
    totalDays: Int,
    onTodayScore: () -> Unit,
    onShowRules: () -> Unit,
    onImport: () -> Unit,
    onExport: () -> Unit,
) {
    val weekday = TradeCalendarLogic.weekdayCn(today)
    SectionCard(title = "短线操作纪律 · 市场环境评分") {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = "$today（$weekday）",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.weight(1f),
            )
            Pill(
                text = if (todayIsTrading) "交易日 · 可评分" else "休市 · 不评分",
                background = if (todayIsTrading) FupanColors.LowBg else FupanColors.MidBg,
                color = if (todayIsTrading) FupanColors.Green else FupanColors.Amber,
            )
        }
        Spacer(Modifier.height(4.dp))
        Text(
            text = if (todayIsTrading) {
                "今日为交易日，可按盘面完成 5 项评分；≥5 分投入(10-20%)，2-4 分试错(5%)，<2 分观望。"
            } else {
                "今日休市，不评分；最近交易日 $latestTradingDay。可对历史交易日补录/修改。"
            },
            fontSize = 12.sp,
            color = FupanColors.TextSecondary,
            lineHeight = 17.sp,
        )
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("已评进度", fontSize = 12.sp, color = FupanColors.TextSecondary)
            Spacer(Modifier.width(8.dp))
            Text(
                "$scored / $totalDays 个交易日",
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
                color = FupanColors.Primary,
                modifier = Modifier.weight(1f),
            )
        }
        Spacer(Modifier.height(4.dp))
        val fraction = if (totalDays <= 0) 0f else (scored.toFloat() / totalDays).coerceIn(0f, 1f)
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(RoundedCornerShape(3.dp))
                .background(FupanColors.ChipBg),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(fraction)
                    .height(6.dp)
                    .background(FupanColors.Primary),
            )
        }
        Spacer(Modifier.height(10.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = onTodayScore,
                enabled = todayIsTrading,
                modifier = Modifier.weight(1f),
            ) {
                Text(if (todayIsTrading) "今日评分" else "休市 · 不评分")
            }
            OutlinedButton(onClick = onShowRules) { Text("规则说明") }
        }
        Spacer(Modifier.height(2.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            TextButton(onClick = onImport) { Text("导入备份", fontSize = 12.sp) }
            TextButton(onClick = onExport) { Text("导出备份", fontSize = 12.sp) }
        }
    }
}

@Composable
private fun OperationScoreChart(records: List<OperationRecord>) {
    ChartCard(
        title = "市场环境评分走势（满分 10 分）",
        legend = listOf("评分" to FupanColors.ChartBlue),
    ) {
        if (records.isEmpty()) {
            EmptyPlaceholder("暂无评分记录，点击交易日打分或双击补录", modifier = Modifier.height(170.dp))
        } else {
            ReviewLineChart(
                labels = records.map { it.date },
                series = listOf(
                    ChartSeries(
                        name = "评分",
                        color = FupanColors.ChartBlue,
                        values = records.map { it.total.toFloat() },
                        area = true,
                    ),
                ),
                yRange = 0f..10f,
                hLines = listOf(
                    ChartHLine(5f, "投入线 5", FupanColors.ChartRed),
                    ChartHLine(2f, "试错线 2", Color(0xFF8A94A0)),
                ),
                height = 208.dp,
            )
        }
    }
}

@Composable
private fun OperationDisciplineNote() {
    SectionCard(title = "仓位纪律") {
        Text(
            text = "试错仓位占总体 5%，投入仓位占总体 10-20%。判断性（模拟买入）仅提供参与性（实际买入）一半的市场预期参考。",
            fontSize = 12.sp,
            color = FupanColors.TextSecondary,
            lineHeight = 18.sp,
        )
    }
}

@Composable
private fun RecordHeader(totalDays: Int, scored: Int) {
    Surface(
        color = FupanColors.Primary,
        shape = RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                "评分记录（最新在上）",
                color = Color.White,
                fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f),
            )
            Text("共 $totalDays 个交易日 · 已评 $scored", color = Color(0xFFE6EBF1), fontSize = 11.sp)
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun OperationRow(
    day: LocalDate,
    rec: OperationRecord?,
    isToday: Boolean,
    todayTrading: Boolean,
    expanded: Boolean,
    onClickRow: () -> Unit,
    onScore: () -> Unit,
) {
    val dayText = day.toString()
    val weekday = TradeCalendarLogic.weekdayCn(day)
    val isTodayPending = rec == null && isToday && todayTrading
    val tier = rec?.let { ScoreRules.tier(it.total) }
    val accent = when (tier) {
        ScoreTier.HIGH -> FupanColors.RedDark
        ScoreTier.MID -> FupanColors.Amber
        ScoreTier.LOW -> FupanColors.Green
        null -> if (isTodayPending) FupanColors.RedDark else FupanColors.EmptyText
    }
    val rowBg = when {
        isTodayPending -> FupanColors.HighBg
        tier == ScoreTier.HIGH -> FupanColors.HighBg
        tier == ScoreTier.MID -> FupanColors.MidBg
        tier == ScoreTier.LOW -> FupanColors.LowBg
        else -> FupanColors.Card
    }
    val scoreText = when {
        rec != null -> "${rec.total} 分 · ${ScoreRules.shortVerdict(rec.total)}"
        isTodayPending -> "● 今日待评"
        else -> "— 待评"
    }
    val actionText = when {
        rec != null -> "修改"
        isTodayPending -> "评分"
        else -> "补录"
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .background(rowBg)
            .combinedClickable(
                onClick = onClickRow,
                onDoubleClick = onScore,
            )
            .padding(horizontal = 12.dp, vertical = 9.dp),
    ) {
        Row(modifier = Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = "$dayText $weekday${if (isToday) " · 今日" else ""}",
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                color = if (isTodayPending) FupanColors.RedDark else FupanColors.Text,
                modifier = Modifier.weight(1f),
            )
            Text(
                text = scoreText,
                fontSize = 14.sp,
                fontWeight = if (rec != null || isTodayPending) FontWeight.Bold else FontWeight.Normal,
                color = accent,
            )
            Spacer(Modifier.width(6.dp))
            TextButton(
                onClick = onScore,
                contentPadding = PaddingValues(horizontal = 8.dp, vertical = 0.dp),
            ) {
                Text(actionText, fontSize = 12.sp, color = FupanColors.Primary)
            }
        }
        if (expanded) {
            Spacer(Modifier.height(4.dp))
            if (rec != null) {
                val cells = ScoreRules.DIMENSIONS.joinToString(" · ") { dim ->
                    val shortTitle = dim.title.drop(1)
                    "$shortTitle[${ScoreRules.optionLabel(dim.key, rec.scores[dim.key])}]"
                }
                Text(
                    text = cells,
                    fontSize = 12.sp,
                    color = FupanColors.Text,
                    lineHeight = 18.sp,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = "${rec.kind} ｜ 合计 ${rec.total} 分 · ${rec.verdict} ｜ 记录于 ${rec.ts}",
                    fontSize = 11.sp,
                    color = FupanColors.TextSecondary,
                    lineHeight = 16.sp,
                )
            } else {
                Text(
                    text = "该交易日尚未评分，点击「$actionText」或双击打开评分弹窗。",
                    fontSize = 12.sp,
                    color = FupanColors.TextSecondary,
                )
            }
        }
    }
    HorizontalDivider(color = FupanColors.GridLight, thickness = 0.5.dp)
}

@Composable
private fun RulesDialog(onDismiss: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = FupanColors.Card,
        title = { Text("规则说明 · 短线操作纪律", style = MaterialTheme.typography.titleMedium) },
        text = {
            Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                Text("一、仓位规则", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = FupanColors.Primary)
                Spacer(Modifier.height(4.dp))
                Text(
                    "· 试错：仓位占总体 5%\n" +
                        "· 投入：仓位占总体 10-20%\n" +
                        "· 试错分为判断性（模拟买入）与参与性（实际买入）\n" +
                        "· 判断性试错只能提供参与性试错一半的市场预期参考\n" +
                        "· 结论：≥5 分投入(10-20%)；2-4 分试错(5%)；<2 分观望",
                    fontSize = 12.sp,
                    lineHeight = 19.sp,
                    color = FupanColors.Text,
                )
                Spacer(Modifier.height(10.dp))
                Text("二、市场环境评分（每项 2/1/0 分，满分 10 分）", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = FupanColors.Primary)
                Spacer(Modifier.height(4.dp))
                ScoreRules.DIMENSIONS.forEach { dim ->
                    val options = dim.options.joinToString(" / ") { "${it.label}(${it.score})" }
                    Text(
                        text = "${dim.title}：$options",
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = FupanColors.Text,
                    )
                    Text(
                        text = dim.description,
                        fontSize = 11.sp,
                        lineHeight = 17.sp,
                        color = FupanColors.TextSecondary,
                    )
                    Spacer(Modifier.height(6.dp))
                }
                Text("三、交易日纪律", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = FupanColors.Primary)
                Spacer(Modifier.height(4.dp))
                Text(
                    "仅交易日可评分，休市日禁用「今日评分」并显示「休市 · 不评分」；记录表只列交易日并自动剔除非交易日脏数据；跨 0 点自动重置今日待评状态。评分记录只保存在本机，可通过 JSON 导入/导出与桌面版互通。",
                    fontSize = 12.sp,
                    lineHeight = 19.sp,
                    color = FupanColors.Text,
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("知道了") }
        },
    )
}
