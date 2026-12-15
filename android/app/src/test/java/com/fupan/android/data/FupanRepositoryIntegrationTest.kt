package com.fupan.android.data

import android.app.Application
import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.fupan.android.data.local.FupanDatabase
import com.fupan.android.data.local.TradeCalendarEntity
import com.fupan.android.data.prefs.UserPreferences
import com.fupan.android.data.remote.FupanApi
import com.fupan.android.data.repository.FupanRepository
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.logic.SyncPlanner
import com.fupan.android.domain.model.MarketDetailUiState
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.util.concurrent.CopyOnWriteArrayList

/**
 * 仓库层端到端集成测试（Robolectric + MockWebServer）：
 * 真实 OkHttp 下载 → sha256/字节数校验 → 解析 → Room 事务 → DataStore 增量哈希；
 * 以及明细按需下载/离线读缓存、操作评分校验/落库/JSON 备份恢复。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class)
class FupanRepositoryIntegrationTest {
    private lateinit var context: Context
    private lateinit var db: FupanDatabase
    private lateinit var prefs: UserPreferences
    private lateinit var primary: MockWebServer
    private lateinit var fallback: MockWebServer
    private lateinit var repo: FupanRepository

    private val zone: ZoneId = ZoneId.of("Asia/Shanghai")
    private val fixedClock: Clock = Clock.fixed(Instant.parse("2026-12-11T12:00:00Z"), zone) // 北京 20:00
    private val primaryFiles = LinkedHashMap<String, ByteArray>()
    private val fallbackFiles = LinkedHashMap<String, ByteArray>()
    private val primaryRequests = CopyOnWriteArrayList<String>()
    private val fallbackRequests = CopyOnWriteArrayList<String>()
    private var serversShutDown = false

    companion object {
        private val CALENDAR = listOf(
            "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11",
            "2026-12-14", "2026-12-16", // 2026-12-15 为测试用休市日（不在日历中）
        )
    }

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
        primaryFiles.clear()
        fallbackFiles.clear()
        primaryRequests.clear()
        fallbackRequests.clear()
        primary = startServer(primaryFiles, primaryRequests)
        fallback = startServer(fallbackFiles, fallbackRequests)
        serversShutDown = false
        db = Room.inMemoryDatabaseBuilder(context, FupanDatabase::class.java)
            .allowMainThreadQueries()
            .build()
        prefs = UserPreferences(context)
        runBlocking { prefs.clearAll() }
        repo = FupanRepository(db, FupanApi(), prefs, fixedClock)
    }

    @After
    fun tearDown() {
        db.close()
        if (!serversShutDown) {
            primary.shutdown()
            fallback.shutdown()
        }
        runBlocking { prefs.clearAll() }
    }

    private fun bytes(text: String): ByteArray = text.toByteArray(Charsets.UTF_8)

    private fun baseFiles(marketAmount: Double = 1.23): LinkedHashMap<String, ByteArray> {
        val files = LinkedHashMap<String, ByteArray>()
        files["market.json"] = bytes(
            """{"version":"v1.6.4-test","days":[""" +
                """{"date":"2026-12-10","amount":1.10,"red":2800,"green":2100,"zt":40,"yizi":4,"fzt":36,"dt":5,"zhaban":9,"lb":15,"lb2":5,"lb3":2,"lb3p":1,"high_lb":6},""" +
                """{"date":"2026-12-11","amount":$marketAmount,"red":3500,"green":1500,"zt":50,"yizi":5,"fzt":45,"dt":3,"zhaban":10,"lb":20,"lb2":6,"lb3":3,"lb3p":2,"high_lb":5}""" +
                """]}""",
        )
        files["index_000016.json"] = bytes(
            """{"code":"000016","name":"上证50","future":"IH","days":[{"date":"2026-12-11","high_count":2,"low_count":1,"basis":12.34,"high":[{"code":"600000","name":"浦发银行"},{"code":"000001","name":"平安银行"}],"low":[{"code":"000002","name":"万科A"}]}]}""",
        )
        files["index_000300.json"] = bytes(
            """{"code":"000300","name":"沪深300","future":"IF","days":[{"date":"2026-12-11","high_count":2,"low_count":1,"basis":null,"high":[{"code":"600000","name":"浦发银行"},{"code":"000001","name":"平安银行"}],"low":[{"code":"000002","name":"万科A"}]}]}""",
        )
        files["index_932000.json"] = bytes(
            """{"code":"932000","name":"中证2000","future":"IM","days":[{"date":"2026-12-11","high_count":1,"low_count":2,"basis":-3.5,"high":[{"code":"600000","name":"浦发银行"}],"low":[{"code":"000001","name":"平安银行"},{"code":"000002","name":"万科A"}]}]}""",
        )
        files["block.json"] = bytes(
            """{"days":[{"date":"2026-12-11","obv_strong":12,"obv_strong_above60":4,"obv_strong_names":["半导体","软件服务"],"obv_above60_names":["煤炭"]}]}""",
        )
        files["margin.json"] = bytes(
            """{"days":[{"date":"2026-12-10","sh":10000.0,"sz":9000.0,"bj":500.0,"total":19500.0,"chg":null},""" +
                """{"date":"2026-12-11","sh":10010.5,"sz":9010.5,"bj":null,"total":99999.0,"chg":99.0}]}""",
        )
        files["market_detail/2026-12-11.json"] = bytes(
            """{"date":"2026-12-11","zt":[{"code":"000001","name":"平安银行","lb_days":2,"xtype":"放量"}],"dt":[{"code":"000002","name":"万科A"}],"zb":[{"code":"000003","name":"国华网安"}]}""",
        )
        files["manifest.json"] = buildManifest(files)
        return files
    }

    private fun buildManifest(files: Map<String, ByteArray>): ByteArray = buildJsonObject {
        put("version", "v1.6.4-test")
        put("updated_at", "2026-12-11 15:35:00")
        put("latest_trading_date", "2026-12-11")
        putJsonArray("trade_calendar") { CALENDAR.forEach { add(it) } }
        putJsonObject("files") {
            files.filterKeys { it != "manifest.json" }.forEach { (path, data) ->
                putJsonObject(path) {
                    put("bytes", data.size)
                    put("sha256", SyncPlanner.sha256Hex(data))
                }
            }
        }
        putJsonArray("detail_dates") { add("2026-12-11") }
        putJsonArray("warnings") { }
    }.toString().toByteArray(Charsets.UTF_8)

    private fun startServer(files: Map<String, ByteArray>, requests: MutableList<String>): MockWebServer {
        val server = MockWebServer()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path?.substringBefore('?')?.trimStart('/') ?: ""
                requests += path
                val body = files[path] ?: return MockResponse().setResponseCode(404)
                return MockResponse().setResponseCode(200).setBody(Buffer().write(body))
            }
        }
        server.start()
        return server
    }

    private fun configureMirrors() {
        runBlocking {
            repo.setDataSources(
                jsdelivr = primary.url("/").toString(),
                githubPages = fallback.url("/").toString(),
                customMirror = "",
            )
        }
    }

    private fun publishBoth(marketAmount: Double = 1.23) {
        primaryFiles.clear()
        fallbackFiles.clear()
        primaryFiles.putAll(baseFiles(marketAmount))
        fallbackFiles.putAll(baseFiles(marketAmount))
    }

    @Test
    fun syncDownloadsCoreFilesWritesRoomAndOnlyRedownloadsChangedFiles() = runBlocking {
        publishBoth()
        configureMirrors()

        val first = repo.syncCore()
        assertTrue(first.message, first.success)
        assertEquals(6, first.updatedFiles)
        assertEquals(7, primaryRequests.size) // manifest + 6 个核心文件
        assertFalse(primaryRequests.contains("market_detail/2026-12-11.json"))
        assertTrue(fallbackRequests.isEmpty())

        val market = repo.marketDays.first()
        assertEquals(listOf("2026-12-10", "2026-12-11"), market.map { it.date })
        assertEquals(1.23, market.last().amount ?: 0.0, 0.0001)
        assertEquals(3500, market.last().red)
        assertEquals(5, market.last().highLb)

        val hs300 = repo.indexDaySummaries("000300").first()
        assertEquals(1, hs300.size)
        assertEquals(2, hs300[0].highCount)
        assertEquals(1, hs300[0].lowCount)
        assertNull(hs300[0].basis)
        val (hs300High, hs300Low) = repo.getIndexDayDetail("000300", "2026-12-11")
        assertEquals("浦发银行", hs300High[0].name)
        assertEquals("000002", hs300Low.single().code)
        val zz = repo.indexDaySummaries("932000").first()
        assertEquals(-3.5, zz[0].basis ?: 0.0, 0.0001)
        assertEquals(1, zz[0].highCount)
        assertEquals(2, zz[0].lowCount)
        val (zzHigh, zzLow) = repo.getIndexDayDetail("932000", "2026-12-11")
        assertEquals("600000", zzHigh.single().code)
        assertEquals(listOf("000001", "000002"), zzLow.map { it.code })

        val block = repo.blockDaySummaries.first()
        assertEquals(12, block[0].obvStrong)
        assertEquals(4, block[0].obvStrongAbove60)
        val (strongNames, above60Names) = repo.getBlockDayNames("2026-12-11")
        assertEquals(listOf("半导体", "软件服务"), strongNames)
        assertEquals(listOf("煤炭"), above60Names)

        val snapshot = repo.buildSnapshot("2026-12-11")
        assertTrue(snapshot.contains("成交 1.23万亿"))
        assertTrue(snapshot.contains("沪深300新高 2/新低 1"))
        assertTrue(snapshot.contains("中证2000新高 1/新低 2"))
        assertTrue(snapshot.contains("OBV强势板块 12个"))
        assertEquals(
            "成交 - ｜ 涨停 - / 跌停 - / 炸板 - / 最高 -板 ｜ 沪深300新高 -/新低 - · 中证2000新高 -/新低 - ｜ OBV强势板块 - ｜ 两融 -",
            repo.buildSnapshot("2099-01-01"),
        )

        // 缺京市：即使服务端误给 total=99999 也必须归一为 null，chg 为 null
        val margin = repo.marginDays.first()
        assertEquals(19500.0, margin[0].total ?: 0.0, 0.0001)
        assertNull(margin[0].chg)
        assertNull(margin[1].total)
        assertNull(margin[1].chg)

        assertEquals(CALENDAR, repo.calendarDates.first())
        assertEquals("2026-12-11", repo.manifest.first()?.latestTradingDate)
        assertEquals("v1.6.4-test", repo.manifest.first()?.version)

        // 第二次同步：文件均未变化，仅请求 manifest
        primaryRequests.clear()
        fallbackRequests.clear()
        val second = repo.syncCore()
        assertTrue(second.success)
        assertEquals(0, second.updatedFiles)
        assertEquals(listOf("manifest.json"), primaryRequests.toList())
        assertTrue(primaryRequests.isNotEmpty() && fallbackRequests.isEmpty())

        // 仅 market.json 变化：只重下 market.json
        publishBoth(marketAmount = 1.56)
        primaryRequests.clear()
        fallbackRequests.clear()
        val third = repo.syncCore()
        assertTrue(third.message, third.success)
        assertEquals(1, third.updatedFiles)
        assertEquals(listOf("manifest.json", "market.json"), primaryRequests.toList())
        assertEquals(1.56, repo.marketDays.first().last().amount ?: 0.0, 0.0001)
        // 核心 6 个文件 + 1 个明细文件 + manifest 本身的哈希记录不包含 manifest
        assertFalse(prefs.flow.first().syncedHashes.containsKey("manifest.json"))
        assertEquals(6, prefs.flow.first().syncedHashes.count { it.key != "market_detail/2026-12-11.json" })
    }

    @Test
    fun syncFallsBackToBackupMirrorPerFileWhenPrimaryReturns404() = runBlocking {
        primaryFiles.putAll(baseFiles())
        primaryFiles.remove("block.json") // 主线路缺板块文件
        fallbackFiles.putAll(baseFiles())
        configureMirrors()

        val outcome = repo.syncCore()
        assertTrue(outcome.message, outcome.success)
        assertEquals(6, outcome.updatedFiles)
        assertEquals("block.json", fallbackRequests.toList().single())
        assertEquals(1, primaryRequests.count { it == "block.json" })
        assertEquals(12, repo.blockDaySummaries.first()[0].obvStrong)
        assertEquals(2, repo.marketDays.first().size)
    }

    @Test
    fun syncRejectsCorruptedFileByHashAndRetriesOnlyThatFileNextTime() = runBlocking {
        primaryFiles.putAll(baseFiles())
        primaryFiles.remove("market.json") // 强制走备用线路
        fallbackFiles.putAll(baseFiles())
        fallbackFiles["market.json"] = bytes("{\"days\":[]}") // 与 manifest 哈希/字节数不符
        configureMirrors()

        val failed = repo.syncCore()
        assertFalse(failed.success)
        assertTrue(failed.message.contains("market.json"))
        assertEquals(5, failed.updatedFiles)
        assertTrue(repo.marketDays.first().isEmpty())
        assertEquals(1, repo.blockDaySummaries.first().size)
        // 成功文件的哈希已记录，失败文件未记录
        val hashes = prefs.flow.first().syncedHashes
        assertTrue(hashes.containsKey("block.json"))
        assertFalse(hashes.containsKey("market.json"))

        // 修复备用线路后重试：仅补下 market.json，其余不重复下载
        fallbackFiles.putAll(baseFiles())
        primaryRequests.clear()
        fallbackRequests.clear()
        val fixed = repo.syncCore()
        assertTrue(fixed.message, fixed.success)
        assertEquals(1, fixed.updatedFiles)
        assertEquals(2, repo.marketDays.first().size)
        assertEquals(listOf("manifest.json", "market.json"), primaryRequests.toList())
        assertTrue(fallbackRequests.contains("market.json"))
        assertFalse(fallbackRequests.contains("block.json"))
    }

    @Test
    fun marketDetailDownloadsOnDemandThenServesRoomCacheOffline() = runBlocking {
        publishBoth()
        configureMirrors()
        assertTrue(repo.syncCore().success)
        primaryRequests.clear()
        fallbackRequests.clear()

        val first = repo.loadMarketDetail("2026-12-11")
        assertTrue(first is MarketDetailUiState.Ready)
        first as MarketDetailUiState.Ready
        assertFalse(first.fromCache)
        assertEquals(1, first.detail.zt.size)
        assertEquals("放量", first.detail.zt[0].xtype)
        assertEquals(2, first.detail.zt[0].lbDays)
        assertEquals("000002", first.detail.dt.single().code)
        assertEquals("000003", first.detail.zb.single().code)
        assertEquals(listOf("market_detail/2026-12-11.json"), primaryRequests.toList())

        // 断网（两个线路全部关闭）后再次点击同一日期：直接命中 Room 缓存
        primary.shutdown()
        fallback.shutdown()
        serversShutDown = true
        primaryRequests.clear()
        fallbackRequests.clear()
        val second = repo.loadMarketDetail("2026-12-11")
        assertTrue(second is MarketDetailUiState.Ready)
        second as MarketDetailUiState.Ready
        assertTrue(second.fromCache)
        assertEquals(first.detail, second.detail)
        assertTrue(primaryRequests.isEmpty())
        assertTrue(fallbackRequests.isEmpty())

        // 未在 manifest detail_dates 中的日期：给出明确错误而非崩溃
        val missing = repo.loadMarketDetail("2026-12-10")
        assertTrue(missing is MarketDetailUiState.Error)
        assertTrue((missing as MarketDetailUiState.Error).message.contains("尚未发布"))
    }

    @Test
    fun operationScoringValidationPersistenceBackupAndRestore() = runBlocking {
        db.dao().insertCalendar(CALENDAR.map { TradeCalendarEntity(it) })
        // 加入 12-09 以便后续导入验证
        val six = mapOf("mood" to 2, "trend" to 2, "volume" to 1, "direction" to 1, "profit" to 0)
        val saved = repo.saveOperation("2026-12-11", six, ScoreRules.KIND_JUDGEMENT)
        assertEquals(6, saved.total)
        assertEquals("投入(10-20%)", saved.verdict)
        assertEquals("2026-12-11 20:00:00", saved.ts)
        assertEquals(ScoreRules.KIND_JUDGEMENT, prefs.flow.first().trialKind)
        assertEquals(listOf("2026-12-11"), repo.operationRecords.first().map { it.date })

        // 非交易日（周末/节假日）、未来日期、缺项/多项/越界均拒绝写入
        val badDates = listOf("2026-12-13", "2026-12-15", "2026-12-16")
        for (date in badDates) {
            var rejected = false
            try {
                repo.saveOperation(date, six, ScoreRules.KIND_PARTICIPATION)
            } catch (e: IllegalArgumentException) {
                rejected = true
            }
            assertTrue("date $date should be rejected", rejected)
        }
        val invalidScoreSets = listOf(
            six - "profit",
            six + ("extra" to 1),
            six + ("mood" to 3),
        )
        for (scores in invalidScoreSets) {
            var rejected = false
            try {
                repo.saveOperation("2026-12-11", scores, ScoreRules.KIND_PARTICIPATION)
            } catch (e: IllegalArgumentException) {
                rejected = true
            }
            assertTrue("scores $scores should be rejected", rejected)
        }
        assertEquals(1, repo.operationRecords.first().size)

        // 再存一条，导出 JSON：按日期升序、字段与桌面版一致、total/verdict 由分值重算
        val low = mapOf("mood" to 0, "trend" to 0, "volume" to 0, "direction" to 0, "profit" to 0)
        repo.saveOperation("2026-12-10", low, ScoreRules.KIND_PARTICIPATION)
        val exported = repo.exportScoresJson()
        val arr = Json.parseToJsonElement(exported).jsonArray
        assertEquals(listOf("2026-12-10", "2026-12-11"), arr.map { it.jsonObject.getValue("date").jsonPrimitive.content })
        val firstObj = arr[0].jsonObject
        assertEquals(setOf("date", "total", "verdict", "scores", "kind", "ts"), firstObj.keys)
        assertEquals("0", firstObj.getValue("total").jsonPrimitive.content)
        assertEquals("观望", firstObj.getValue("verdict").jsonPrimitive.content)
        val secondObj: JsonObject = arr[1].jsonObject
        assertEquals("6", secondObj.getValue("total").jsonPrimitive.content)
        assertEquals("投入(10-20%)", secondObj.getValue("verdict").jsonPrimitive.content)

        // 导入：覆盖同日期、合并新日期、剔除非交易日与非法记录，保留未涉及的本地记录
        val importText = """
            [
              {"date":"2026-12-11","total":0,"verdict":"错误值","scores":{"mood":2,"trend":2,"volume":2,"direction":2,"profit":2},"kind":"参与性（实际买入）","ts":"2026-12-12 10:00:00"},
              {"date":"2026-12-09","total":99,"verdict":"乱写","scores":{"mood":1,"trend":1,"volume":1,"direction":1,"profit":0},"kind":"参与性（实际买入）","ts":"2026-12-09 20:00:00"},
              {"date":"2026-12-15","total":9,"verdict":"x","scores":{"mood":2,"trend":2,"volume":2,"direction":2,"profit":1},"kind":"参与性（实际买入）","ts":"t"},
              {"date":"2026-12-14","total":9,"verdict":"x","scores":{"mood":3,"trend":2,"volume":2,"direction":2,"profit":1},"kind":"参与性（实际买入）","ts":"t"}
            ]
        """.trimIndent()
        val outcome = repo.importScoresJson(importText)
        assertTrue(outcome.message, outcome.success)
        assertEquals(2, outcome.imported)
        assertEquals(1, outcome.nonTrading)
        assertEquals(1, outcome.rejected)
        val all = repo.operationRecords.first().associateBy { it.date }
        assertEquals(setOf("2026-12-09", "2026-12-10", "2026-12-11"), all.keys)
        assertEquals(10, all.getValue("2026-12-11").total)
        assertEquals("投入(10-20%)", all.getValue("2026-12-11").verdict)
        assertEquals("2026-12-12 10:00:00", all.getValue("2026-12-11").ts)
        assertEquals(4, all.getValue("2026-12-09").total)
        assertEquals("试错(5%)", all.getValue("2026-12-09").verdict)
        assertEquals(0, all.getValue("2026-12-10").total) // 未被导入覆盖的本地记录保留（0 分观望）
        assertEquals("观望", all.getValue("2026-12-10").verdict)

        // 非法 JSON：整体拒绝，不清空现有记录
        val invalid = repo.importScoresJson("{not valid")
        assertFalse(invalid.success)
        assertEquals(3, repo.operationRecords.first().size)

        // 清除记录
        assertTrue(repo.deleteOperation("2026-12-09"))
        assertFalse(repo.deleteOperation("2026-12-09"))
        assertEquals(2, repo.operationRecords.first().size)
    }
}
