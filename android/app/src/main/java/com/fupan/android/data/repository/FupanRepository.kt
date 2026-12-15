package com.fupan.android.data.repository

import androidx.room.withTransaction
import com.fupan.android.data.export.ExportFormat
import com.fupan.android.data.export.ExportModule
import com.fupan.android.data.export.TableExporter
import com.fupan.android.data.local.AppMetaEntity
import com.fupan.android.data.local.BlockDayEntity
import com.fupan.android.data.local.FupanDao
import com.fupan.android.data.local.FupanDatabase
import com.fupan.android.data.local.IndexDayEntity
import com.fupan.android.data.local.MarginDayEntity
import com.fupan.android.data.local.MarketDayEntity
import com.fupan.android.data.local.MarketDetailEntity
import com.fupan.android.data.local.OperationRecordEntity
import com.fupan.android.data.local.TradeCalendarEntity
import com.fupan.android.data.prefs.UserPreferences
import com.fupan.android.data.remote.BlockDayDto
import com.fupan.android.data.remote.BlockFileDto
import com.fupan.android.data.remote.FupanApi
import com.fupan.android.data.remote.IndexDayDto
import com.fupan.android.data.remote.IndexFileDto
import com.fupan.android.data.remote.ManifestDto
import com.fupan.android.data.remote.MarginDayDto
import com.fupan.android.data.remote.MarginFileDto
import com.fupan.android.data.remote.MarketDayDto
import com.fupan.android.data.remote.MarketDetailFileDto
import com.fupan.android.data.remote.MarketFileDto
import com.fupan.android.data.remote.StockRefDto
import com.fupan.android.domain.logic.MarketSnapshotBuilder
import com.fupan.android.domain.logic.ScoreBackup
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.logic.SyncPlanner
import com.fupan.android.domain.logic.TradeCalendarLogic
import com.fupan.android.domain.model.BlockDay
import com.fupan.android.domain.model.BlockDaySummary
import com.fupan.android.domain.model.ExportFile
import com.fupan.android.domain.model.ImportOutcome
import com.fupan.android.domain.model.IndexDay
import com.fupan.android.domain.model.IndexDaySummary
import com.fupan.android.domain.model.ManifestInfo
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.MarketDetail
import com.fupan.android.domain.model.MarketDetailUiState
import com.fupan.android.domain.model.OperationRecord
import com.fupan.android.domain.model.StockRef
import com.fupan.android.domain.model.SyncOutcome
import com.fupan.android.domain.model.UserPrefs
import com.fupan.android.domain.model.ZtStock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.IOException
import java.net.URI
import java.time.Clock
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val codec = Json {
    ignoreUnknownKeys = true
    coerceInputValues = true
}

private val TS_FORMAT: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")

/**
 * 唯一数据仓库：
 * - 页面状态全部来自 Room 本地缓存（秒开、离线可看）；
 * - 同步时按 manifest 的 sha256 增量下载并校验，解析后事务写入 Room；
 * - 操作评分完全保存在手机本地 Room，仅通过 SAF 备份/恢复 JSON。
 */
class FupanRepository(
    private val db: FupanDatabase,
    private val api: FupanApi,
    private val prefs: UserPreferences,
    private val clock: Clock = Clock.system(ZoneId.of("Asia/Shanghai")),
    private val dao: FupanDao = db.dao(),
) {
    private val zone: ZoneId = ZoneId.of("Asia/Shanghai")
    private val syncMutex = Mutex()

    // ------------------------------------------------------------------ 只读数据流
    val prefsFlow: Flow<UserPrefs> = prefs.flow

    val marketDays: Flow<List<MarketDay>> =
        dao.observeMarketDays()
            .map { list -> list.map { it.toDomain() } }
            .flowOn(Dispatchers.Default)

    /** 指数列表流：仅轻量投影（计数 + 基差），不读取也不反序列化 high_json / low_json。 */
    fun indexDaySummaries(code: String): Flow<List<IndexDaySummary>> =
        dao.observeIndexDaySummaries(code)
            .map { list -> list }
            .flowOn(Dispatchers.Default)

    /** 板块列表流：仅轻量投影（计数），不读取也不反序列化板块名单 JSON。 */
    val blockDaySummaries: Flow<List<BlockDaySummary>> =
        dao.observeBlockDaySummaries()
            .map { list -> list }
            .flowOn(Dispatchers.Default)

    val marginDays: Flow<List<MarginDay>> =
        dao.observeMarginDays()
            .map { list -> list.map { it.toDomain() } }
            .flowOn(Dispatchers.Default)

    val operationRecords: Flow<List<OperationRecord>> =
        dao.observeOperationRecords()
            .map { list -> list.map { it.toDomain() } }
            .flowOn(Dispatchers.Default)

    val calendarDates: Flow<List<String>> =
        dao.observeCalendar()
            .map { list -> list.map { it.date } }
            .flowOn(Dispatchers.Default)

    val manifest: Flow<ManifestInfo?> =
        dao.observeMeta(KEY_MANIFEST)
            .map { raw -> raw?.let { parseManifest(it) } }
            .flowOn(Dispatchers.Default)

    // ------------------------------------------------------------------ 单日按需明细（IO 查询 + 反序列化）
    suspend fun getIndexDayDetail(code: String, date: String): Pair<List<StockRef>, List<StockRef>> =
        withContext(Dispatchers.IO) {
            val entity = dao.getIndexDay(code, date)
                ?: return@withContext emptyList<StockRef>() to emptyList()
            decodeRefs(entity.highJson) to decodeRefs(entity.lowJson)
        }

    suspend fun getBlockDayNames(date: String): Pair<List<String>, List<String>> =
        withContext(Dispatchers.IO) {
            val entity = dao.getBlockDay(date)
                ?: return@withContext emptyList<String>() to emptyList()
            decodeStrings(entity.strongNamesJson) to decodeStrings(entity.above60NamesJson)
        }

    /** 评分弹窗盘面快照：按主键点查当日单条摘要，耗时 < 1ms，不加载全量行情。 */
    suspend fun buildSnapshot(date: String): String = withContext(Dispatchers.IO) {
        val market = dao.getMarketDay(date)?.toDomain()
        val hs300 = dao.getIndexDaySummary("000300", date)?.toDomain()
        val zz2000 = dao.getIndexDaySummary("932000", date)?.toDomain()
        val block = dao.getBlockDaySummary(date)?.let {
            BlockDay(
                date = it.date,
                obvStrong = it.obvStrong,
                obvStrongAbove60 = it.obvStrongAbove60,
                strongNames = emptyList(),
                above60Names = emptyList(),
            )
        }
        val margin = dao.getMarginDay(date)?.toDomain()
        MarketSnapshotBuilder.build(
            date = date,
            market = market,
            hs300 = hs300,
            zz2000 = zz2000,
            block = block,
            margin = margin,
        )
    }

    // ------------------------------------------------------------------ 偏好设置
    suspend fun setLastTab(value: String) = prefs.setLastTab(value)

    suspend fun setIndexSubTab(value: String) = prefs.setIndexSubTab(value)

    suspend fun setChartPeriod(value: com.fupan.android.domain.model.ChartPeriod) = prefs.setChartPeriod(value)

    suspend fun setDataSources(jsdelivr: String, githubPages: String, customMirror: String) =
        prefs.setDataSources(jsdelivr, githubPages, customMirror)

    suspend fun setTrialKind(value: String) = prefs.setTrialKind(value)

    // ------------------------------------------------------------------ 镜像构造/同步
    private fun buildMirrors(pref: UserPrefs): List<String> = buildList {
        FupanApi.normalizeBase(pref.customMirror)?.let { add(it) }
        FupanApi.normalizeBase(pref.jsdelivrBase)?.let { add(it) }
        FupanApi.normalizeBase(pref.githubPagesBase)?.let { add(it) }
    }.distinct()

    suspend fun syncCore(force: Boolean = false): SyncOutcome = syncMutex.withLock {
        withContext(Dispatchers.IO) { doSyncCore(force) }
    }

    private suspend fun doSyncCore(force: Boolean): SyncOutcome {
        val current = prefs.flow.first()
        val mirrors = buildMirrors(current)
        if (mirrors.isEmpty()) {
            return SyncOutcome(false, "未配置有效的数据源地址，请到设置中填写 http(s) 地址")
        }
        var manifest: ManifestDto? = null
        var manifestText = ""
        var baseUsed: String? = null
        val errors = mutableListOf<String>()
        val manifestErrors = mutableListOf<String>()
        for (base in mirrors) {
            try {
                val bytes = api.fetchBytes(base, "manifest.json")
                val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
                manifest = codec.decodeFromString<ManifestDto>(text)
                manifestText = text
                baseUsed = base
                break
            } catch (e: Exception) {
                manifestErrors += "${shortHost(base)}（${briefError(e)}）"
            }
        }
        val dto = manifest
        val base = baseUsed
        if (dto == null || base == null) {
            return SyncOutcome(
                success = false,
                message = "同步失败：${manifestErrors.joinToString("；").ifBlank { "无法连接数据源" }}",
            )
        }
        // 先落 manifest 原文/交易日历：即使随后部分文件下载失败，日期判断与明细按需下载仍可用
        dao.putMeta(AppMetaEntity(KEY_MANIFEST, manifestText))
        val cal = dto.tradeCalendar.mapNotNull { TradeCalendarLogic.parseDate(it)?.toString() }
            .distinct()
            .sorted()
        if (cal.isNotEmpty()) {
            db.withTransaction {
                dao.clearCalendar()
                dao.insertCalendar(cal.map { TradeCalendarEntity(it) })
            }
        }
        val files = dto.files.mapValues { it.value.toDomain() }
        val plan = SyncPlanner.planCoreDownloads(files, current.syncedHashes, force)
        val nowTs = nowText()
        var updated = 0
        for (path in plan) {
            val info = files[path] ?: continue
            try {
                val bytes = downloadVerified(path, info, base, mirrors)
                applyFile(path, bytes)
                prefs.mergeSyncedHashes(mapOf(path to info.sha256))
                prefs.setModuleSyncTime(moduleKeyFor(path), nowTs)
                updated++
            } catch (e: Exception) {
                errors += "$path（${briefError(e)}）"
            }
        }
        prefs.setLastSyncAt(clock.millis())
        return if (errors.isNotEmpty()) {
            SyncOutcome(
                success = false,
                message = "部分数据同步失败：${errors.joinToString("；")}",
                updatedFiles = updated,
                warnings = dto.warnings,
                baseUrl = base,
                hasChanges = updated > 0,
            )
        } else {
            val message = if (updated > 0) {
                "同步完成：更新 $updated 个核心文件（${dto.latestTradingDate.ifBlank { "—" }}）"
            } else {
                "已是最新数据（${dto.latestTradingDate.ifBlank { "—" }}）"
            }
            SyncOutcome(
                success = true,
                message = message,
                updatedFiles = updated,
                warnings = dto.warnings,
                baseUrl = base,
                hasChanges = updated > 0,
            )
        }
    }

    /** 按主/备线路顺序下载并校验；首选线路失败或哈希不符时自动切换到下一线路。 */
    private fun downloadVerified(
        path: String,
        info: com.fupan.android.domain.model.ManifestFile,
        preferredBase: String,
        mirrors: List<String>,
    ): ByteArray {
        val ordered = listOf(preferredBase) + mirrors.filter { it != preferredBase }
        val failures = mutableListOf<String>()
        for (base in ordered) {
            try {
                val bytes = api.fetchBytes(base, path)
                if (SyncPlanner.verify(bytes, info)) return bytes
                failures += "${shortHost(base)}（sha256/字节数校验失败）"
            } catch (e: Exception) {
                failures += "${shortHost(base)}（${briefError(e)}）"
            }
        }
        throw IOException("所有线路均失败：${failures.joinToString("；")}")
    }

    private suspend fun applyFile(path: String, bytes: ByteArray) {
        val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
        when {
            path == "market.json" -> {
                val dto = codec.decodeFromString<MarketFileDto>(text)
                val items = dto.days.map { it.toDomain() }
                    .filter { TradeCalendarLogic.parseDate(it.date) != null }
                    .map { it.toEntity() }
                db.withTransaction {
                    dao.clearMarketDays()
                    dao.insertMarketDays(items)
                }
            }

            path == "block.json" -> {
                val dto = codec.decodeFromString<BlockFileDto>(text)
                val items = dto.days.map { it.toDomain() }
                    .filter { TradeCalendarLogic.parseDate(it.date) != null }
                    .map { it.toEntity() }
                db.withTransaction {
                    dao.clearBlockDays()
                    dao.insertBlockDays(items)
                }
            }

            path == "margin.json" -> {
                val dto = codec.decodeFromString<MarginFileDto>(text)
                val items = dto.days.map { it.toDomain() }
                    .filter { TradeCalendarLogic.parseDate(it.date) != null }
                    .map { it.toEntity() }
                db.withTransaction {
                    dao.clearMarginDays()
                    dao.insertMarginDays(items)
                }
            }

            path.startsWith("index_") && path.endsWith(".json") -> {
                val code = path.removePrefix("index_").removeSuffix(".json")
                val dto = codec.decodeFromString<IndexFileDto>(text)
                val items = dto.days.map { it.toDomain(code) }
                    .filter { TradeCalendarLogic.parseDate(it.date) != null }
                    .map { it.toEntity() }
                db.withTransaction {
                    dao.clearIndexDays(code)
                    dao.insertIndexDays(items)
                }
            }

            else -> throw IOException("未知数据文件：$path")
        }
    }

    // ------------------------------------------------------------------ 大盘明细（按需下载）
    suspend fun loadMarketDetail(date: String): MarketDetailUiState = withContext(Dispatchers.IO) {
        // 1) 优先读本地 Room 缓存（离线可用）
        val cachedRows = dao.getMarketDetail(date)
        if (cachedRows.isNotEmpty()) {
            return@withContext MarketDetailUiState.Ready(rowsToDetail(date, cachedRows), true)
        }
        // 2) 未缓存：依据 manifest 按需下载对应日期的明细小文件并落库
        val current = prefs.flow.first()
        val mirrors = buildMirrors(current)
        if (mirrors.isEmpty()) {
            return@withContext MarketDetailUiState.Error(date, "未配置有效的数据源地址")
        }
        val path = SyncPlanner.detailPath(date)
        var manifest = dao.getMeta(KEY_MANIFEST)?.let { parseManifestOrNull(it) }
        var preferredBase: String? = null
        var lastError: Exception? = null
        if (manifest == null || path !in manifest.files) {
            for (base in mirrors) {
                try {
                    val bytes = api.fetchBytes(base, "manifest.json")
                    val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
                    val refreshed = codec.decodeFromString<ManifestDto>(text)
                    manifest = refreshed.toDomain()
                    preferredBase = base
                    dao.putMeta(AppMetaEntity(KEY_MANIFEST, text))
                    break
                } catch (e: Exception) {
                    lastError = e
                }
            }
        }
        val m = manifest
        val info = m?.files?.get(path)
        if (m == null || info == null) {
            val suffix = lastError?.let { "（${briefError(it)}）" } ?: ""
            return@withContext MarketDetailUiState.Error(date, "该交易日明细尚未发布$suffix")
        }
        try {
            val bytes = downloadVerified(path, info, preferredBase ?: mirrors.first(), mirrors)
            val text = bytes.toString(Charsets.UTF_8).removePrefix("\uFEFF")
            val dto = codec.decodeFromString<MarketDetailFileDto>(text)
            val domain = dto.toDomain().let { if (it.date.isBlank()) it.copy(date = date) else it }
            if (domain.zt.isEmpty() && domain.dt.isEmpty() && domain.zb.isEmpty()) {
                return@withContext MarketDetailUiState.Error(date, "该交易日无个股明细")
            }
            persistDetail(date, domain)
            prefs.mergeSyncedHashes(mapOf(path to info.sha256))
            MarketDetailUiState.Ready(domain, false)
        } catch (e: Exception) {
            MarketDetailUiState.Error(date, "明细下载失败：${briefError(e)}")
        }
    }

    private suspend fun persistDetail(date: String, detail: MarketDetail) {
        val items = ArrayList<MarketDetailEntity>()
        detail.zt.forEachIndexed { index, s ->
            items += MarketDetailEntity(date, "zt", s.code, s.name, s.lbDays, s.xtype, index)
        }
        detail.dt.forEachIndexed { index, s ->
            items += MarketDetailEntity(date, "dt", s.code, s.name, 0, "", index)
        }
        detail.zb.forEachIndexed { index, s ->
            items += MarketDetailEntity(date, "zb", s.code, s.name, 0, "", index)
        }
        db.withTransaction {
            dao.clearMarketDetail(date)
            dao.insertMarketDetail(items)
        }
    }

    private fun rowsToDetail(date: String, rows: List<MarketDetailEntity>): MarketDetail = MarketDetail(
        date = date,
        zt = rows.filter { it.kind == "zt" }.map { ZtStock(it.code, it.name, it.lbDays, it.xtype) },
        dt = rows.filter { it.kind == "dt" }.map { StockRef(it.code, it.name) },
        zb = rows.filter { it.kind == "zb" }.map { StockRef(it.code, it.name) },
    )

    // ------------------------------------------------------------------ 操作评分（手机本地）
    suspend fun saveOperation(date: String, scores: Map<String, Int>, kind: String): OperationRecord {
        if (!ScoreRules.isComplete(scores)) {
            throw IllegalArgumentException("请先完成全部 5 项评分")
        }
        val day = TradeCalendarLogic.parseDate(date)
            ?: throw IllegalArgumentException("日期格式无效：$date")
        val calendar = TradeCalendarLogic.parseCalendar(withContext(Dispatchers.IO) { dao.getCalendarDates() })
        if (!TradeCalendarLogic.isTradingDay(day, calendar)) {
            throw IllegalArgumentException("$date 是休市日，不能评分/写入记录")
        }
        val today = clock.instant().atZone(zone).toLocalDate()
        if (day.isAfter(today)) {
            throw IllegalArgumentException("不能给未来日期评分")
        }
        val normalizedScores = LinkedHashMap<String, Int>()
        for (key in ScoreRules.KEYS) normalizedScores[key] = scores.getValue(key)
        val total = ScoreRules.total(normalizedScores)
        val normalizedKind = ScoreRules.normalizeKind(kind)
        val record = OperationRecord(
            date = day.toString(),
            total = total,
            verdict = ScoreRules.verdict(total),
            scores = normalizedScores,
            kind = normalizedKind,
            ts = nowText(),
        )
        withContext(Dispatchers.IO) {
            dao.upsertOperationRecord(record.toEntity())
            prefs.setTrialKind(normalizedKind)
        }
        return record
    }

    suspend fun deleteOperation(date: String): Boolean = withContext(Dispatchers.IO) {
        dao.deleteOperationRecord(date) > 0
    }

    suspend fun exportScoresJson(): String = withContext(Dispatchers.IO) {
        ScoreBackup.encode(validOperationRecords())
    }

    /** 与记录表/走势图一致：剔除周末、节假日等非交易日脏记录与未来日期。 */
    private suspend fun validOperationRecords(): List<OperationRecord> {
        val calendar = TradeCalendarLogic.parseCalendar(dao.getCalendarDates())
        val today = clock.instant().atZone(zone).toLocalDate()
        return dao.getOperationRecords().map { it.toDomain() }.filter { rec ->
            val day = TradeCalendarLogic.parseDate(rec.date) ?: return@filter false
            !day.isAfter(today) && TradeCalendarLogic.isTradingDay(day, calendar)
        }
    }

    suspend fun importScoresJson(text: String): ImportOutcome = withContext(Dispatchers.IO) {
        val calendar = dao.getCalendarDates()
        val result = ScoreBackup.decode(text, calendar, nowText())
        if (result.error != null) {
            return@withContext ImportOutcome(false, "导入失败：${result.error}", rejected = result.rejected)
        }
        db.withTransaction {
            result.records.forEach { dao.upsertOperationRecord(it.toEntity()) }
        }
        val parts = mutableListOf("导入完成：写入 ${result.records.size} 条评分记录")
        if (result.nonTrading > 0) parts += "剔除非交易日 ${result.nonTrading} 条"
        if (result.rejected > 0) parts += "跳过无效记录 ${result.rejected} 条"
        ImportOutcome(
            success = true,
            message = parts.joinToString("，"),
            imported = result.records.size,
            rejected = result.rejected,
            nonTrading = result.nonTrading,
        )
    }

    // ------------------------------------------------------------------ 表格导出
    suspend fun buildExport(module: ExportModule, format: ExportFormat): ExportFile =
        withContext(Dispatchers.IO) {
            val market = dao.getMarketDays().map { it.toDomain() }
            val indexes = dao.getAllIndexDays().map { it.toDomain() }.groupBy { it.indexCode }
            val blocks = dao.getBlockDays().map { it.toDomain() }
            val margins = dao.getMarginDays().map { it.toDomain() }
            val records = validOperationRecords()
            TableExporter.build(module, format, market, indexes, blocks, margins, records)
        }

    // ------------------------------------------------------------------ 工具
    private fun nowText(): String = LocalDateTime.ofInstant(clock.instant(), zone).format(TS_FORMAT)

    private fun briefError(e: Throwable): String {
        val raw = e.message?.takeIf { it.isNotBlank() }
        val text = if (raw != null) raw else e.javaClass.simpleName
        return if (text.length > 80) text.take(80) + "…" else text
    }

    private fun shortHost(base: String): String =
        try {
            URI(base).host ?: base
        } catch (_: Exception) {
            base
        }

    private fun moduleKeyFor(path: String): String = when {
        path == "market.json" -> "market"
        path == "block.json" -> "block"
        path == "margin.json" -> "margin"
        path.startsWith("index_") -> "index:" + path.removePrefix("index_").removeSuffix(".json")
        else -> path
    }

    private fun parseManifest(raw: String): ManifestInfo? = parseManifestOrNull(raw)

    private fun parseManifestOrNull(raw: String): ManifestInfo? =
        try {
            codec.decodeFromString<ManifestDto>(raw.removePrefix("\uFEFF")).toDomain()
        } catch (_: Exception) {
            null
        }

    companion object {
        const val KEY_MANIFEST = "manifest_json"
    }
}

// ---------------------------------------------------------------------- Entity <-> Domain
private fun MarketDayEntity.toDomain(): MarketDay = MarketDay(
    date, amount, red, green, zt, yizi, fzt, dt, zhaban, lb, lb2, lb3, lb3p, highLb,
)

private fun MarketDay.toEntity(): MarketDayEntity = MarketDayEntity(
    date, amount, red, green, zt, yizi, fzt, dt, zhaban, lb, lb2, lb3, lb3p, highLb,
)

private fun MarketDayDto.toEntity(): MarketDayEntity = toDomain().toEntity()

private fun IndexDaySummary.toDomain(): IndexDay = IndexDay(
    indexCode = indexCode,
    date = date,
    highCount = highCount,
    lowCount = lowCount,
    basis = basis,
    high = emptyList(),
    low = emptyList(),
)

private fun IndexDayEntity.toDomain(): IndexDay = IndexDay(
    indexCode = indexCode,
    date = date,
    highCount = highCount,
    lowCount = lowCount,
    basis = basis,
    high = decodeRefs(highJson),
    low = decodeRefs(lowJson),
)

private fun IndexDay.toEntity(): IndexDayEntity = IndexDayEntity(
    indexCode = indexCode,
    date = date,
    highCount = highCount,
    lowCount = lowCount,
    basis = basis,
    highJson = codec.encodeToString(high.map { StockRefDto(it.code, it.name) }),
    lowJson = codec.encodeToString(low.map { StockRefDto(it.code, it.name) }),
)

private fun decodeRefs(raw: String): List<StockRef> =
    try {
        codec.decodeFromString<List<StockRefDto>>(raw).map { it.toDomain() }
    } catch (_: Exception) {
        emptyList()
    }

private fun BlockDayEntity.toDomain(): BlockDay = BlockDay(
    date = date,
    obvStrong = obvStrong,
    obvStrongAbove60 = obvStrongAbove60,
    strongNames = decodeStrings(strongNamesJson),
    above60Names = decodeStrings(above60NamesJson),
)

private fun BlockDay.toEntity(): BlockDayEntity = BlockDayEntity(
    date = date,
    obvStrong = obvStrong,
    obvStrongAbove60 = obvStrongAbove60,
    strongNamesJson = codec.encodeToString(strongNames),
    above60NamesJson = codec.encodeToString(above60Names),
)

private fun decodeStrings(raw: String): List<String> =
    try {
        codec.decodeFromString<List<String>>(raw)
    } catch (_: Exception) {
        emptyList()
    }

private fun MarginDayEntity.toDomain(): MarginDay = MarginDay(date, sh, sz, bj, total, chg)

private fun MarginDay.toEntity(): MarginDayEntity = MarginDayEntity(date, sh, sz, bj, total, chg)

private fun OperationRecordEntity.toDomain(): OperationRecord = OperationRecord(
    date = date,
    total = total,
    verdict = verdict,
    scores = linkedMapOf(
        "mood" to mood,
        "trend" to trend,
        "volume" to volume,
        "direction" to direction,
        "profit" to profit,
    ),
    kind = kind,
    ts = ts,
)

private fun OperationRecord.toEntity(): OperationRecordEntity = OperationRecordEntity(
    date = date,
    total = total,
    verdict = verdict,
    mood = scores["mood"] ?: 0,
    trend = scores["trend"] ?: 0,
    volume = scores["volume"] ?: 0,
    direction = scores["direction"] ?: 0,
    profit = scores["profit"] ?: 0,
    kind = kind,
    ts = ts,
)
