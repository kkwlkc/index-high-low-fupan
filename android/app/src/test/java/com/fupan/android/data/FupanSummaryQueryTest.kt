package com.fupan.android.data

import android.app.Application
import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.fupan.android.data.local.BlockDayEntity
import com.fupan.android.data.local.FupanDatabase
import com.fupan.android.data.local.IndexDayEntity
import com.fupan.android.data.local.MarginDayEntity
import com.fupan.android.data.local.MarketDayEntity
import com.fupan.android.data.prefs.UserPreferences
import com.fupan.android.data.remote.FupanApi
import com.fupan.android.data.repository.FupanRepository
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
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

/**
 * 轻量投影与单日按需查询测试：
 * - 列表流仅返回 IndexDaySummary / BlockDaySummary 计数与基差字段；
 * - 个股/板块名单明细只在需要时按日期单日读取并反序列化；
 * - 评分弹窗快照按 date 主键点查单条行情，不依赖全量列表。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class)
class FupanSummaryQueryTest {
    private lateinit var context: Context
    private lateinit var db: FupanDatabase
    private lateinit var prefs: UserPreferences
    private lateinit var repo: FupanRepository

    private val zone: ZoneId = ZoneId.of("Asia/Shanghai")
    private val fixedClock: Clock = Clock.fixed(Instant.parse("2026-12-11T12:00:00Z"), zone)

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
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
        runBlocking { prefs.clearAll() }
    }

    @Test
    fun indexSummaryProjectionAndSingleDayDetailQuery() = runBlocking {
        val dao = db.dao()
        dao.insertIndexDays(
            listOf(
                IndexDayEntity(
                    indexCode = "932000",
                    date = "2026-12-10",
                    highCount = 1,
                    lowCount = 1,
                    basis = 1.5,
                    highJson = """[{"code":"600000","name":"浦发银行"}]""",
                    lowJson = """[{"code":"000001","name":"平安银行"}]""",
                ),
                IndexDayEntity(
                    indexCode = "932000",
                    date = "2026-12-11",
                    highCount = 2,
                    lowCount = 1,
                    basis = -3.5,
                    highJson = """[{"code":"600519","name":"贵州茅台"},{"code":"600036","name":"招商银行"}]""",
                    lowJson = """[{"code":"000002","name":"万科A"}]""",
                ),
            ),
        )

        val summaries = repo.indexDaySummaries("932000").first()
        assertEquals(listOf("2026-12-10", "2026-12-11"), summaries.map { it.date })
        assertEquals(listOf("932000", "932000"), summaries.map { it.indexCode })
        assertEquals(listOf(1, 2), summaries.map { it.highCount })
        assertEquals(listOf(1, 1), summaries.map { it.lowCount })
        assertEquals(1.5, summaries[0].basis ?: 0.0, 0.0001)
        assertEquals(-3.5, summaries[1].basis ?: 0.0, 0.0001)

        // 仅选中日 2026-12-11 的单日明细被查询并反序列化
        val (high, low) = repo.getIndexDayDetail("932000", "2026-12-11")
        assertEquals(listOf("600519", "600036"), high.map { it.code })
        assertEquals(listOf("贵州茅台", "招商银行"), high.map { it.name })
        assertEquals(listOf("000002"), low.map { it.code })

        val (missingHigh, missingLow) = repo.getIndexDayDetail("932000", "2026-12-12")
        assertTrue(missingHigh.isEmpty())
        assertTrue(missingLow.isEmpty())
    }

    @Test
    fun blockSummaryProjectionAndSingleDayNamesQuery() = runBlocking {
        val dao = db.dao()
        dao.insertBlockDays(
            listOf(
                BlockDayEntity(
                    date = "2026-12-10",
                    obvStrong = 3,
                    obvStrongAbove60 = 1,
                    strongNamesJson = """["银行"]""",
                    above60NamesJson = """["保险"]""",
                ),
                BlockDayEntity(
                    date = "2026-12-11",
                    obvStrong = 12,
                    obvStrongAbove60 = 4,
                    strongNamesJson = """["半导体","软件服务"]""",
                    above60NamesJson = """["煤炭"]""",
                ),
            ),
        )

        val summaries = repo.blockDaySummaries.first()
        assertEquals(listOf("2026-12-10", "2026-12-11"), summaries.map { it.date })
        assertEquals(listOf(3, 12), summaries.map { it.obvStrong })
        assertEquals(listOf(1, 4), summaries.map { it.obvStrongAbove60 })

        val (strong, above60) = repo.getBlockDayNames("2026-12-11")
        assertEquals(listOf("半导体", "软件服务"), strong)
        assertEquals(listOf("煤炭"), above60)

        val (missingStrong, missingAbove60) = repo.getBlockDayNames("2026-12-12")
        assertTrue(missingStrong.isEmpty())
        assertTrue(missingAbove60.isEmpty())
    }

    @Test
    fun snapshotQueriesOnlySelectedDate() = runBlocking {
        val dao = db.dao()
        dao.insertMarketDays(
            listOf(
                MarketDayEntity("2026-12-11", 1.23, 3500, 1500, 50, 5, 45, 3, 10, 20, 6, 3, 2, 5),
                MarketDayEntity("2026-12-10", 9.99, 100, 100, 1, 0, 1, 0, 0, 1, 0, 0, 0, 1),
            ),
        )
        dao.insertIndexDays(
            listOf(
                IndexDayEntity("000300", "2026-12-11", 2, 1, null, "[]", "[]"),
                IndexDayEntity("932000", "2026-12-11", 1, 2, -3.5, "[]", "[]"),
                IndexDayEntity("000300", "2026-12-10", 99, 99, null, "[]", "[]"),
                IndexDayEntity("932000", "2026-12-10", 99, 99, null, "[]", "[]"),
            ),
        )
        dao.insertBlockDays(
            listOf(
                BlockDayEntity("2026-12-11", 12, 4, "[]", "[]"),
                BlockDayEntity("2026-12-10", 99, 99, "[]", "[]"),
            ),
        )
        dao.insertMarginDays(
            listOf(
                MarginDayEntity("2026-12-11", 100.0, 200.0, 300.0, 600.0, 99.0),
                MarginDayEntity("2026-12-10", 1.0, 2.0, 3.0, 6.0, -1.0),
            ),
        )

        assertEquals(
            "成交 1.23万亿 ｜ 涨停 50 / 跌停 3 / 炸板 10 / 最高 5板 ｜ " +
                "沪深300新高 2/新低 1 · 中证2000新高 1/新低 2 ｜ OBV强势板块 12个 ｜ 两融 +99.00亿",
            repo.buildSnapshot("2026-12-11"),
        )
        assertNull(dao.getMarketDay("2099-01-01"))
        assertEquals(
            "成交 - ｜ 涨停 - / 跌停 - / 炸板 - / 最高 -板 ｜ " +
                "沪深300新高 -/新低 - · 中证2000新高 -/新低 - ｜ OBV强势板块 - ｜ 两融 -",
            repo.buildSnapshot("2099-01-01"),
        )
    }
}
