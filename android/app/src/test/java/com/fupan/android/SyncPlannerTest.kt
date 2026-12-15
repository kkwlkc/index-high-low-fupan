package com.fupan.android

import com.fupan.android.domain.logic.SyncPlanner
import com.fupan.android.domain.model.ManifestFile
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncPlannerTest {
    @Test
    fun sha256MatchesKnownVector() {
        assertEquals(
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            SyncPlanner.sha256Hex("abc".toByteArray(Charsets.UTF_8)),
        )
    }

    @Test
    fun verifyChecksBothLengthAndHash() {
        val bytes = "{\"days\":[]}".toByteArray(Charsets.UTF_8)
        val info = ManifestFile(bytes.size.toLong(), SyncPlanner.sha256Hex(bytes))
        assertTrue(SyncPlanner.verify(bytes, info))
        assertFalse(SyncPlanner.verify("{\"days\":[ ]}".toByteArray(), info))
        assertFalse(SyncPlanner.verify(bytes, info.copy(bytes = info.bytes + 1)))
        assertFalse(SyncPlanner.verify(bytes, info.copy(sha256 = "0".repeat(64))))
    }

    @Test
    fun incrementalPlanDownloadsOnlyChangedCoreFiles() {
        val files = mapOf(
            "market.json" to ManifestFile(100, "m1"),
            "index_000016.json" to ManifestFile(200, "i16"),
            "index_000300.json" to ManifestFile(200, "i300"),
            "block.json" to ManifestFile(300, "b1"),
            "margin.json" to ManifestFile(400, "g1"),
            "market_detail/2026-12-11.json" to ManifestFile(10, "d1"),
            "notes.json" to ManifestFile(5, "n1"),
        )
        val local = mapOf(
            "market.json" to "m1",       // 未变化 → 跳过
            "index_000300.json" to "i300", // 未变化 → 跳过
            "block.json" to "b-old",     // 变化 → 下载
            // index_000016 / margin 本地缺失 → 下载
        )
        assertEquals(
            listOf("block.json", "index_000016.json", "margin.json"),
            SyncPlanner.planCoreDownloads(files, local, force = false),
        )
        // 明细文件与未知文件不参与后台核心同步
        assertFalse(SyncPlanner.isCoreFile("market_detail/2026-12-11.json"))
        assertFalse(SyncPlanner.isCoreFile("notes.json"))
        assertTrue(SyncPlanner.isCoreFile("index_932000.json"))
        assertEquals("market_detail/2026-12-11.json", SyncPlanner.detailPath("2026-12-11"))
    }

    @Test
    fun forceRedownloadsAllCoreFilesButStillSkipsDetails() {
        val files = mapOf(
            "market.json" to ManifestFile(100, "m1"),
            "block.json" to ManifestFile(300, "b1"),
            "margin.json" to ManifestFile(400, "g1"),
            "index_932000.json" to ManifestFile(200, "i2000"),
            "market_detail/2026-12-11.json" to ManifestFile(10, "d1"),
        )
        val local = files.mapValues { it.value.sha256 }
        assertEquals(
            listOf("block.json", "index_932000.json", "margin.json", "market.json"),
            SyncPlanner.planCoreDownloads(files, local, force = true),
        )
    }

    @Test
    fun needsDownloadHonoursForceAndHash() {
        val info = ManifestFile(10, "abc")
        assertTrue(SyncPlanner.needsDownload(info, null))
        assertTrue(SyncPlanner.needsDownload(info, "def"))
        assertFalse(SyncPlanner.needsDownload(info, "abc"))
        assertTrue(SyncPlanner.needsDownload(info, "abc", force = true))
    }
}
