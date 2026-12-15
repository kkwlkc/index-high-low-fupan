package com.fupan.android.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.fupan.android.data.export.ExportFormat
import com.fupan.android.data.export.ExportModule
import com.fupan.android.data.repository.FupanRepository
import com.fupan.android.domain.logic.TradeCalendarLogic
import com.fupan.android.domain.model.BlockDayNames
import com.fupan.android.domain.model.BlockDaySummary
import com.fupan.android.domain.model.ChartPeriod
import com.fupan.android.domain.model.ExportFile
import com.fupan.android.domain.model.IndexDayDetail
import com.fupan.android.domain.model.IndexDaySummary
import com.fupan.android.domain.model.ManifestInfo
import com.fupan.android.domain.model.MarginDay
import com.fupan.android.domain.model.MarketDay
import com.fupan.android.domain.model.MarketDetailUiState
import com.fupan.android.domain.model.OperationRecord
import com.fupan.android.domain.model.SyncOutcome
import com.fupan.android.domain.model.UserPrefs
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.time.Duration
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

data class SyncUiState(
    val syncing: Boolean = false,
    val lastOutcome: SyncOutcome? = null,
)

/** 全局 ViewModel：所有页面共享 Room 缓存、同步状态、偏好设置与操作评分。 */
@OptIn(ExperimentalCoroutinesApi::class)
class FupanViewModel(private val repo: FupanRepository) : ViewModel() {
    private val shanghai: ZoneId = ZoneId.of("Asia/Shanghai")
    private val initialToday: LocalDate = LocalDate.now(shanghai)

    val prefs: StateFlow<UserPrefs> = repo.prefsFlow.stateIn(viewModelScope, SharingStarted.Eagerly, UserPrefs())
    val prefsLoaded = MutableStateFlow(false)

    val marketDays: StateFlow<List<MarketDay>> =
        repo.marketDays.stateIn(viewModelScope, SharingStarted.Eagerly, emptyList())

    val indexDays: StateFlow<Map<String, List<IndexDaySummary>>> = combine(
        repo.indexDaySummaries("000016"),
        repo.indexDaySummaries("000300"),
        repo.indexDaySummaries("932000"),
    ) { a, b, c ->
        mapOf("000016" to a, "000300" to b, "932000" to c)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyMap())

    val blockDays: StateFlow<List<BlockDaySummary>> =
        repo.blockDaySummaries.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val marginDays: StateFlow<List<MarginDay>> =
        repo.marginDays.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val records: StateFlow<List<OperationRecord>> =
        repo.operationRecords.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val calendarRaw: StateFlow<List<String>> =
        repo.calendarDates.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val manifest: StateFlow<ManifestInfo?> =
        repo.manifest.stateIn(viewModelScope, SharingStarted.Eagerly, null)

    private val _today = MutableStateFlow(initialToday)
    val today: StateFlow<LocalDate> = _today.asStateFlow()

    /** 操作评分记录表的交易日（至少最近 20 个交易日，存在更早记录时延伸至最早记录）。 */
    val tableDays: StateFlow<List<LocalDate>> = combine(records, calendarRaw, _today) { recs, cal, day ->
        TradeCalendarLogic.tableDays(recs.map { it.date }, cal, day, 20)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    val todayIsTrading: StateFlow<Boolean> = combine(_today, calendarRaw) { day, cal ->
        TradeCalendarLogic.isTradingDay(day, cal)
    }.stateIn(
        viewModelScope,
        SharingStarted.WhileSubscribed(5_000),
        TradeCalendarLogic.isTradingDay(initialToday, emptySet<LocalDate>()),
    )

    val latestTradingDay: StateFlow<LocalDate> = combine(_today, calendarRaw) { day, cal ->
        TradeCalendarLogic.latestTradingDay(day, cal)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), initialToday)

    // ------------------------------------------------------------------ 选中单日详情（按需 IO 查询）
    private val indexDetailRequest = MutableStateFlow<Pair<String, String>?>(null)
    val indexDetail: StateFlow<IndexDayDetail> = indexDetailRequest.flatMapLatest { req ->
        flow {
            if (req == null) {
                emit(IndexDayDetail("", "", emptyList(), emptyList()))
            } else {
                val (high, low) = repo.getIndexDayDetail(req.first, req.second)
                emit(IndexDayDetail(req.first, req.second, high, low))
            }
        }
    }.stateIn(
        viewModelScope,
        SharingStarted.WhileSubscribed(5_000),
        IndexDayDetail("", "", emptyList(), emptyList()),
    )

    fun selectIndexDate(code: String, date: String?) {
        indexDetailRequest.value = if (date == null) null else code to date
    }

    private val blockDetailRequest = MutableStateFlow<String?>(null)
    val blockDetail: StateFlow<BlockDayNames> = blockDetailRequest.flatMapLatest { date ->
        flow {
            if (date == null) {
                emit(BlockDayNames("", emptyList(), emptyList()))
            } else {
                val (strong, above60) = repo.getBlockDayNames(date)
                emit(BlockDayNames(date, strong, above60))
            }
        }
    }.stateIn(
        viewModelScope,
        SharingStarted.WhileSubscribed(5_000),
        BlockDayNames("", emptyList(), emptyList()),
    )

    fun selectBlockDate(date: String?) {
        blockDetailRequest.value = date
    }

    private val _syncState = MutableStateFlow(SyncUiState())
    val syncState: StateFlow<SyncUiState> = _syncState.asStateFlow()

    private val _marketDetail = MutableStateFlow<MarketDetailUiState>(MarketDetailUiState.Idle)
    val marketDetail: StateFlow<MarketDetailUiState> = _marketDetail.asStateFlow()
    private var detailJob: Job? = null

    private val messageChannel = Channel<String>(Channel.BUFFERED)
    val messages: Flow<String> = messageChannel.receiveAsFlow()

    init {
        viewModelScope.launch {
            repo.prefsFlow.first()
            prefsLoaded.value = true
        }
        // 跨 0 点自动切换到新交易日：今日待评状态由「今天日期 + 本地记录」即时推导，自动重置
        viewModelScope.launch {
            while (isActive) {
                val now = ZonedDateTime.now(shanghai)
                val next = now.toLocalDate().plusDays(1).atStartOfDay(shanghai).plusSeconds(1)
                val waitMs = Duration.between(now, next).toMillis().coerceAtLeast(1_000L)
                delay(waitMs)
                _today.value = LocalDate.now(shanghai)
            }
        }
    }

    // ------------------------------------------------------------------ 偏好设置
    fun setLastTab(tab: String) {
        viewModelScope.launch { repo.setLastTab(tab) }
    }

    fun setIndexSubTab(code: String) {
        viewModelScope.launch { repo.setIndexSubTab(code) }
    }

    fun setChartPeriod(period: ChartPeriod) {
        viewModelScope.launch { repo.setChartPeriod(period) }
    }

    fun saveDataSources(jsdelivr: String, githubPages: String, customMirror: String) {
        viewModelScope.launch {
            repo.setDataSources(jsdelivr, githubPages, customMirror)
            notify("数据源设置已保存")
        }
    }

    fun setTrialKind(kind: String) {
        viewModelScope.launch { repo.setTrialKind(kind) }
    }

    fun notify(message: String) {
        messageChannel.trySend(message)
    }

    // ------------------------------------------------------------------ 同步
    fun sync(force: Boolean = false, silent: Boolean = false) {
        if (_syncState.value.syncing) return
        viewModelScope.launch {
            _syncState.value = SyncUiState(syncing = true, lastOutcome = _syncState.value.lastOutcome)
            val outcome = try {
                repo.syncCore(force = force)
            } catch (e: Exception) {
                SyncOutcome(false, "同步异常：${e.message ?: e.javaClass.simpleName}")
            }
            _syncState.value = SyncUiState(syncing = false, lastOutcome = outcome)
            val shouldNotify = !silent ||
                (outcome.success && outcome.hasChanges) ||
                (!outcome.success && marketDays.value.isEmpty())
            if (shouldNotify) messageChannel.trySend(outcome.message)
        }
    }

    /** 打开 App 时若距上次同步超过 15 分钟则静默检查一次（不阻塞 Room 首屏渲染）。 */
    fun syncIfStale() {
        if (_syncState.value.syncing) return
        viewModelScope.launch {
            val now = System.currentTimeMillis()
            val loaded = repo.prefsFlow.first()
            val stale = loaded.lastSyncAt == 0L || now - loaded.lastSyncAt > 15 * 60 * 1000L
            if (stale) sync(force = false, silent = loaded.lastSyncAt != 0L)
        }
    }

    // ------------------------------------------------------------------ 大盘明细（点击行按需加载）
    fun loadMarketDetail(date: String) {
        detailJob?.cancel()
        _marketDetail.value = MarketDetailUiState.Loading(date)
        detailJob = viewModelScope.launch {
            _marketDetail.value = repo.loadMarketDetail(date)
        }
    }

    fun clearMarketDetail() {
        detailJob?.cancel()
        detailJob = null
        _marketDetail.value = MarketDetailUiState.Idle
    }

    fun retryMarketDetail() {
        val date = when (val state = _marketDetail.value) {
            is MarketDetailUiState.Error -> state.date
            is MarketDetailUiState.Loading -> state.date
            is MarketDetailUiState.Ready -> state.detail.date
            MarketDetailUiState.Idle -> return
        }
        loadMarketDetail(date)
    }

    // ------------------------------------------------------------------ 操作评分
    suspend fun saveScoreAwait(date: String, scores: Map<String, Int>, kind: String): Boolean =
        try {
            val rec = repo.saveOperation(date, scores, kind)
            messageChannel.trySend("${rec.date} 评分已保存：合计 ${rec.total} 分（${rec.verdict}）")
            true
        } catch (e: Exception) {
            messageChannel.trySend(e.message ?: "保存失败")
            false
        }

    suspend fun deleteScoreAwait(date: String): Boolean =
        try {
            val removed = repo.deleteOperation(date)
            if (removed) messageChannel.trySend("$date 评分记录已清除")
            removed
        } catch (e: Exception) {
            messageChannel.trySend(e.message ?: "清除失败")
            false
        }

    suspend fun buildScoreBackupText(): String = repo.exportScoresJson()

    fun importScoresJson(text: String) {
        viewModelScope.launch {
            val outcome = try {
                repo.importScoresJson(text)
            } catch (e: Exception) {
                com.fupan.android.domain.model.ImportOutcome(false, "导入失败：${e.message ?: "未知错误"}")
            }
            messageChannel.trySend(outcome.message)
        }
    }

    suspend fun buildTableExport(module: ExportModule, format: ExportFormat): ExportFile =
        repo.buildExport(module, format)

    /** 评分弹窗按日加载盘面快照（Room 主键点查，不加载全量行情）。 */
    suspend fun loadSnapshot(date: String): String = repo.buildSnapshot(date)

    companion object {
        fun factory(repo: FupanRepository): ViewModelProvider.Factory = viewModelFactory {
            initializer { FupanViewModel(repo) }
        }
    }
}
