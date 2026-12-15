package com.fupan.android.ui.settings

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.fupan.android.data.export.ExportFormat
import com.fupan.android.data.export.ExportModule
import com.fupan.android.data.remote.FupanApi
import com.fupan.android.ui.FupanViewModel
import com.fupan.android.ui.components.SectionCard
import com.fupan.android.ui.theme.FupanColors
import com.fupan.android.ui.util.readTextFromUri
import com.fupan.android.ui.util.writeBytesToUri
import com.fupan.android.ui.util.writeTextToUri
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val SYNC_MODULES = listOf(
    "market" to "大盘情绪 + 成交额",
    "index:000016" to "上证50 新高/新低 + 基差",
    "index:000300" to "沪深300 新高/新低 + 基差",
    "index:932000" to "中证2000 新高/新低 + 基差",
    "block" to "板块 OBV 强势",
    "margin" to "沪深京两融",
)

@Composable
fun SettingsScreen(viewModel: FupanViewModel) {
    val prefs by viewModel.prefs.collectAsStateWithLifecycle()
    val manifest by viewModel.manifest.collectAsStateWithLifecycle()
    val syncState by viewModel.syncState.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var jsdelivr by remember(prefs.jsdelivrBase) { mutableStateOf(prefs.jsdelivrBase) }
    var githubPages by remember(prefs.githubPagesBase) { mutableStateOf(prefs.githubPagesBase) }
    var customMirror by remember(prefs.customMirror) { mutableStateOf(prefs.customMirror) }
    var formError by remember { mutableStateOf("") }

    var pendingCsvModule by remember { mutableStateOf<ExportModule?>(null) }
    var pendingXlsxModule by remember { mutableStateOf<ExportModule?>(null) }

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
    val createCsvLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/csv")) { uri ->
        val module = pendingCsvModule
        pendingCsvModule = null
        if (uri != null && module != null) {
            scope.launch {
                runCatching {
                    val file = viewModel.buildTableExport(module, ExportFormat.CSV)
                    writeBytesToUri(context, uri, file.bytes)
                    file.fileName
                }.onSuccess { viewModel.notify("已导出 $it") }
                    .onFailure { viewModel.notify("导出失败：${it.message ?: "未知错误"}") }
            }
        }
    }
    val createXlsxLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ) { uri ->
        val module = pendingXlsxModule
        pendingXlsxModule = null
        if (uri != null && module != null) {
            scope.launch {
                runCatching {
                    val file = viewModel.buildTableExport(module, ExportFormat.XLSX)
                    writeBytesToUri(context, uri, file.bytes)
                    file.fileName
                }.onSuccess { viewModel.notify("已导出 $it") }
                    .onFailure { viewModel.notify("导出失败：${it.message ?: "未知错误"}") }
            }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // ---------------- 数据源 ----------------
        SectionCard(title = "数据源配置（主/备多线路自动切换）") {
            Text(
                "同步时按「自定义镜像 → jsDelivr → GitHub Pages」顺序尝试；单个文件下载后校验 manifest 中的字节数与 sha256，失败自动回退下一线路。",
                fontSize = 12.sp,
                color = FupanColors.TextSecondary,
                lineHeight = 17.sp,
            )
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(
                value = jsdelivr,
                onValueChange = { jsdelivr = it; formError = "" },
                label = { Text("jsDelivr CDN 地址（主线路）") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(
                value = githubPages,
                onValueChange = { githubPages = it; formError = "" },
                label = { Text("GitHub Pages 地址（备用线路）") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(
                value = customMirror,
                onValueChange = { customMirror = it; formError = "" },
                label = { Text("自定义镜像地址（可选，优先使用）") },
                placeholder = { Text("https://your-mirror.example.com/fupan/") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            if (formError.isNotEmpty()) {
                Spacer(Modifier.height(4.dp))
                Text(formError, color = FupanColors.RedDeep, fontSize = 12.sp)
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = {
                    val active = listOf(jsdelivr, githubPages, customMirror).filter { it.isNotBlank() }
                    if (customMirror.isNotBlank() && FupanApi.normalizeBase(customMirror) == null) {
                        formError = "自定义镜像必须是 http:// 或 https:// 开头的地址"
                    } else if (active.none { FupanApi.normalizeBase(it) != null }) {
                        formError = "请至少填写一个有效的 http(s) 数据源地址"
                    } else {
                        formError = ""
                        viewModel.saveDataSources(jsdelivr, githubPages, customMirror)
                    }
                }) { Text("保存数据源") }
                OutlinedButton(onClick = {
                    jsdelivr = com.fupan.android.domain.model.DEFAULT_JSDELIVR
                    githubPages = com.fupan.android.domain.model.DEFAULT_GITHUB_PAGES
                    customMirror = ""
                    formError = ""
                }) { Text("恢复默认") }
            }
        }

        // ---------------- 同步状态 ----------------
        SectionCard(title = "数据版本与同步状态") {
            val info = manifest
            if (info == null) {
                Text("尚未同步云端数据。请检查网络后点击「立即同步」或下方「全量重同步」。", fontSize = 12.sp, color = FupanColors.TextSecondary)
            } else {
                InfoLine("数据版本", info.version.ifBlank { "—" })
                InfoLine("最近交易日", info.latestTradingDate.ifBlank { "—" })
                InfoLine("云端生成时间（北京时间）", info.updatedAt.ifBlank { "—" })
                InfoLine("已发布文件", "${info.files.size} 个（个股明细 ${info.detailDates.size} 个交易日）")
                InfoLine("最近检查时间", formatEpochMillis(prefs.lastSyncAt))
                if (info.warnings.isNotEmpty()) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = "云端导出警告（${info.warnings.size} 条）：\n" + info.warnings.take(5).joinToString("\n") { "· $it" },
                        fontSize = 11.sp,
                        color = FupanColors.Amber,
                        lineHeight = 16.sp,
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            SYNC_MODULES.forEach { (key, label) ->
                InfoLine(label, prefs.lastSyncByModule[key] ?: "尚未同步")
            }
            syncState.lastOutcome?.let { outcome ->
                Spacer(Modifier.height(4.dp))
                Text(
                    text = (if (outcome.success) "上次结果：" else "上次结果（异常）：") + outcome.message,
                    fontSize = 11.5.sp,
                    color = if (outcome.success) FupanColors.Green else FupanColors.RedDeep,
                    lineHeight = 16.sp,
                )
            }
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(
                    onClick = { viewModel.sync(force = true) },
                    enabled = !syncState.syncing,
                ) {
                    if (syncState.syncing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(16.dp),
                            color = FupanColors.Primary,
                            strokeWidth = 2.dp,
                        )
                        Spacer(Modifier.width(8.dp))
                        Text("同步中…")
                    } else {
                        Text("立即全量重同步")
                    }
                }
                Text(
                    "全量重同步会忽略本地 sha256，重新下载并校验全部核心 JSON（评分记录与个股明细缓存不丢失）。",
                    fontSize = 11.sp,
                    color = FupanColors.TextSecondary,
                    lineHeight = 15.sp,
                    modifier = Modifier.weight(1f),
                )
            }
        }

        // ---------------- 评分记录备份 ----------------
        SectionCard(title = "评分记录备份（与桌面版 JSON 100% 互通）") {
            Text(
                "格式：{\"date\",\"total\",\"verdict\",\"scores\":{\"mood\",\"trend\",\"volume\",\"direction\",\"profit\"},\"kind\",\"ts\"} 组成的数组。导入按日期覆盖合并，自动校验分值、重算总分并剔除非法/非交易日脏数据。",
                fontSize = 12.sp,
                color = FupanColors.TextSecondary,
                lineHeight = 17.sp,
            )
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { createJsonLauncher.launch("复盘_评分记录.json") }) { Text("导出 复盘_评分记录.json") }
                OutlinedButton(onClick = {
                    openJsonLauncher.launch(arrayOf("application/json", "text/plain", "*/*"))
                }) { Text("导入评分记录") }
            }
        }

        // ---------------- 各模块表格导出 ----------------
        SectionCard(title = "导出各模块表格（CSV / XLSX）") {
            Text(
                "导出内容为当前 Room 本地缓存中的全部历史数据（最新日期在上）。CSV 带 UTF-8 BOM，Excel 直接打开不乱码；XLSX 指数模块含三个工作表。",
                fontSize = 12.sp,
                color = FupanColors.TextSecondary,
                lineHeight = 17.sp,
            )
            Spacer(Modifier.height(6.dp))
            ExportModule.entries.forEach { module ->
                Row(
                    modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        module.label,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Medium,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = {
                        pendingCsvModule = module
                        createCsvLauncher.launch("${module.baseName}.csv")
                    }) { Text("CSV") }
                    TextButton(onClick = {
                        pendingXlsxModule = module
                        createXlsxLauncher.launch("${module.baseName}.xlsx")
                    }) { Text("XLSX") }
                }
            }
        }

        SectionCard(title = "关于") {
            Text(
                "复盘 Android v1.6.4 · 包名 com.fupan.android\n" +
                    "云端数据由 GitHub Actions 每日 15:20 / 17:00 / 21:30（北京时间）自动更新；" +
                    "APP 启动与后台 WorkManager（工作日 15:30 / 17:15 / 21:45 后）增量同步，所有页面优先读取 Room 本地缓存，离线可用。",
                fontSize = 12.sp,
                color = FupanColors.TextSecondary,
                lineHeight = 18.sp,
            )
        }
        Spacer(Modifier.height(10.dp))
    }
}

@Composable
private fun InfoLine(label: String, value: String) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Text(
            text = label,
            fontSize = 12.sp,
            color = FupanColors.TextSecondary,
            modifier = Modifier.width(150.dp),
        )
        Text(
            text = value,
            fontSize = 12.sp,
            color = FupanColors.Text,
            fontWeight = FontWeight.Medium,
            modifier = Modifier.weight(1f),
        )
    }
}

private fun formatEpochMillis(ms: Long): String {
    if (ms <= 0L) return "—"
    return Instant.ofEpochMilli(ms)
        .atZone(ZoneId.of("Asia/Shanghai"))
        .format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"))
}
