package com.fupan.android.ui.operation

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.fupan.android.domain.logic.MarketSnapshotBuilder
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.logic.ScoreTier
import com.fupan.android.domain.logic.TradeCalendarLogic
import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.OperationRecord
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.Pill
import com.fupan.android.ui.theme.FupanColors
import kotlinx.coroutines.launch
import java.time.LocalDate

/**
 * 评分弹窗（全宽 ModalBottomSheet）：
 * 上一日/下一日连续补录（已评完且有改动时自动保存再翻页）、本地盘面快照条、
 * 5 项大色块三段式按钮（2 暖红 / 1 蓝灰 / 0 冷绿）、试错方式、实时合计与仓位建议、
 * 清除该日记录（仅已有记录可用）、5 项全选才可保存。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ScoreDialog(
    viewModel: FupanViewModel,
    initialDate: String,
    tableDays: List<LocalDate>,
    records: List<OperationRecord>,
    defaultKind: String,
    marketDays: List<MarketDay>,
    indexDays: Map<String, List<IndexDay>>,
    blockDays: List<BlockDay>,
    marginDays: List<MarginDay>,
    onDismiss: () -> Unit,
) {
    val days = remember(tableDays, initialDate) {
        (tableDays.map { it.toString() } + initialDate).distinct().sorted()
    }
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()

    var currentDate by remember { mutableStateOf(initialDate) }
    var scores by remember { mutableStateOf<Map<String, Int>>(emptyMap()) }
    var kind by remember { mutableStateOf(ScoreRules.normalizeKind(defaultKind)) }
    var origScores by remember { mutableStateOf<Map<String, Int>>(emptyMap()) }
    var origKind by remember { mutableStateOf(ScoreRules.normalizeKind(defaultKind)) }
    var hasRecord by remember { mutableStateOf(false) }
    var note by remember { mutableStateOf("") }
    var noteIsError by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }

    fun loadDay(day: String, noteText: String = "", error: Boolean = false) {
        currentDate = day
        val rec = records.firstOrNull { it.date == day }
        hasRecord = rec != null
        val loaded = LinkedHashMap<String, Int>()
        if (rec != null) {
            for (key in ScoreRules.KEYS) {
                rec.scores[key]?.takeIf { ScoreRules.isValidScore(it) }?.let { loaded[key] = it }
            }
        }
        val k = ScoreRules.normalizeKind(rec?.kind ?: defaultKind)
        scores = loaded
        origScores = loaded.toMap()
        kind = k
        origKind = k
        note = noteText
        noteIsError = error
    }

    LaunchedEffect(Unit) {
        loadDay(initialDate)
    }

    val currentDay = TradeCalendarLogic.parseDate(currentDate) ?: LocalDate.now()
    val weekday = TradeCalendarLogic.weekdayCn(currentDay)
    val index = days.indexOf(currentDate)
    val complete = ScoreRules.isComplete(scores)
    val doneCount = ScoreRules.KEYS.count { ScoreRules.isValidScore(scores[it]) }
    val partialTotal = ScoreRules.partialTotal(scores)
    val dirty = scores != origScores || kind != origKind

    val snapshot = remember(currentDate, marketDays, indexDays, blockDays, marginDays) {
        MarketSnapshotBuilder.build(
            date = currentDate,
            market = marketDays.firstOrNull { it.date == currentDate },
            hs300 = indexDays["000300"]?.firstOrNull { it.date == currentDate },
            zz2000 = indexDays["932000"]?.firstOrNull { it.date == currentDate },
            block = blockDays.firstOrNull { it.date == currentDate },
            margin = marginDays.firstOrNull { it.date == currentDate },
        )
    }

    fun saveThen(onSaved: () -> Unit) {
        if (!complete || saving) return
        saving = true
        scope.launch {
            val ok = viewModel.saveScoreAwait(currentDate, scores, kind)
            saving = false
            if (ok) {
                onSaved()
            } else {
                note = "保存失败，请重试"
                noteIsError = true
            }
        }
    }

    fun step(delta: Int) {
        if (saving) return
        val i = index
        val j = i + delta
        if (i < 0 || j !in days.indices) return
        val from = currentDate
        val target = days[j]
        if (complete && dirty) {
            saving = true
            scope.launch {
                val ok = viewModel.saveScoreAwait(from, scores, kind)
                saving = false
                if (ok) {
                    loadDay(target, noteText = "已自动保存 $from", error = false)
                } else {
                    note = "自动保存失败，未翻页"
                    noteIsError = true
                }
            }
        } else {
            loadDay(target)
        }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = FupanColors.Bg,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 14.dp)
                .padding(bottom = 20.dp),
        ) {
            // ---------------- 标题行 + 上一日/下一日 ----------------
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(
                    onClick = { step(-1) },
                    enabled = index > 0 && !saving,
                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 4.dp),
                ) { Text("◀ 上一日", fontSize = 12.sp) }
                Column(
                    modifier = Modifier.weight(1f),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text(
                        "市场环境评分",
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Bold,
                        color = FupanColors.Text,
                    )
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            "$currentDate（$weekday）",
                            fontSize = 11.5.sp,
                            color = FupanColors.TextSecondary,
                        )
                        Spacer(Modifier.width(6.dp))
                        Pill(
                            text = if (hasRecord) "已保存" else "未评",
                            background = if (hasRecord) FupanColors.LowBg else FupanColors.MidBg,
                            color = if (hasRecord) FupanColors.Green else FupanColors.Amber,
                        )
                    }
                }
                TextButton(
                    onClick = { step(1) },
                    enabled = index in 0 until days.lastIndex && !saving,
                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 4.dp),
                ) { Text("下一日 ▶", fontSize = 12.sp) }
            }

            Spacer(Modifier.height(6.dp))
            // ---------------- 当日客观盘面快照条（纯本地 Room 匹配） ----------------
            Surface(color = FupanColors.SnapshotBg, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp)) {
                    Text(
                        "当日盘面快照（本地缓存，不联网）",
                        fontSize = 10.sp,
                        color = FupanColors.TextSecondary,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = snapshot,
                        fontSize = 11.5.sp,
                        lineHeight = 17.sp,
                        color = Color(0xFF3D4A57),
                    )
                }
            }

            Spacer(Modifier.height(8.dp))
            // ---------------- 5 项评分：大色块三段式 ----------------
            Surface(color = FupanColors.Card, shape = RoundedCornerShape(10.dp), modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp)) {
                    ScoreRules.DIMENSIONS.forEach { dim ->
                        Column(modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                            Text(
                                text = dim.title,
                                fontSize = 13.sp,
                                fontWeight = FontWeight.Bold,
                                color = FupanColors.Text,
                            )
                            Text(
                                text = dim.description,
                                fontSize = 10.5.sp,
                                lineHeight = 14.5.sp,
                                color = FupanColors.TextSecondary,
                            )
                            Spacer(Modifier.height(5.dp))
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                dim.options.forEach { option ->
                                    val selected = scores[dim.key] == option.score
                                    val selectedColor = when (option.score) {
                                        2 -> FupanColors.Select2
                                        1 -> FupanColors.Select1
                                        else -> FupanColors.Select0
                                    }
                                    val bg = if (selected) selectedColor else Color(0xFFF2F5F8)
                                    val fg = if (selected) Color.White else FupanColors.Text
                                    Box(
                                        modifier = Modifier
                                            .weight(1f)
                                            .height(42.dp)
                                            .clip(RoundedCornerShape(8.dp))
                                            .background(bg)
                                            .clickable {
                                                scores = scores + (dim.key to option.score)
                                                note = ""
                                                noteIsError = false
                                            },
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Text(
                                            text = "${option.label} (${option.score})",
                                            color = fg,
                                            fontSize = 13.sp,
                                            fontWeight = FontWeight.SemiBold,
                                            maxLines = 1,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(8.dp))
            // ---------------- 试错方式 ----------------
            Text(
                "本次试错方式",
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
                color = FupanColors.Text,
            )
            Spacer(Modifier.height(5.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                ScoreRules.KINDS.forEach { k ->
                    val selected = kind == k
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(8.dp))
                            .background(if (selected) FupanColors.PrimaryDark else Color(0xFFF2F5F8))
                            .clickable {
                                kind = k
                                note = ""
                                noteIsError = false
                            }
                            .padding(horizontal = 4.dp, vertical = 10.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = k,
                            color = if (selected) Color.White else FupanColors.Text,
                            fontSize = 11.5.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                            maxLines = 1,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            // ---------------- 实时合计 / 仓位建议 / 提示 ----------------
            if (complete) {
                val tierColor = when (ScoreRules.tier(partialTotal)) {
                    ScoreTier.HIGH -> FupanColors.RedDark
                    ScoreTier.MID -> FupanColors.Amber
                    ScoreTier.LOW -> FupanColors.Green
                }
                Text(
                    "合计 $partialTotal / ${ScoreRules.MAX_SCORE} 分（${ScoreRules.verdict(partialTotal)}）",
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Bold,
                    color = tierColor,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    ScoreRules.advice(partialTotal, kind),
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = tierColor,
                    lineHeight = 17.sp,
                )
            } else {
                Text(
                    "已评 $doneCount/5 项 · 当前合计 $partialTotal 分",
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold,
                    color = FupanColors.Text,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    "还差 ${ScoreRules.DIMENSIONS.size - doneCount} 项未选，5 项全选才允许保存",
                    fontSize = 12.sp,
                    color = FupanColors.TextSecondary,
                )
            }
            if (note.isNotEmpty()) {
                Spacer(Modifier.height(4.dp))
                Text(
                    text = note,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Medium,
                    color = if (noteIsError) FupanColors.RedDeep else FupanColors.Green,
                )
            }

            Spacer(Modifier.height(10.dp))
            // ---------------- 底部按钮 ----------------
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TextButton(
                    onClick = {
                        if (hasRecord && !saving) {
                            saving = true
                            scope.launch {
                                val ok = viewModel.deleteScoreAwait(currentDate)
                                saving = false
                                if (ok) onDismiss() else {
                                    note = "清除失败，请重试"
                                    noteIsError = true
                                }
                            }
                        }
                    },
                    enabled = hasRecord && !saving,
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 4.dp),
                ) {
                    Text(
                        "清除该日记录",
                        fontSize = 12.sp,
                        color = if (hasRecord) FupanColors.TextSecondary else FupanColors.EmptyText,
                    )
                }
                Spacer(Modifier.weight(1f))
                OutlinedButton(onClick = onDismiss) { Text("取消") }
                Spacer(Modifier.width(8.dp))
                Button(
                    onClick = {
                        if (!complete) {
                            note = "还差 ${ScoreRules.DIMENSIONS.size - doneCount} 项未选，选完再保存"
                            noteIsError = true
                        } else {
                            saveThen { onDismiss() }
                        }
                    },
                    enabled = complete && !saving,
                ) {
                    Text(if (saving) "保存中…" else "保存")
                }
            }
        }
    }
}
