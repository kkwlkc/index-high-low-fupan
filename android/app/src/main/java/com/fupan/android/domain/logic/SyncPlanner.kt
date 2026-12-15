package com.fupan.android.domain.logic

import com.fupan.android.domain.model.ManifestFile
import java.security.MessageDigest

/** 增量同步纯逻辑：按 manifest 的 sha256/字节数决定哪些核心文件需要下载并校验。 */
object SyncPlanner {
    const val DETAIL_PREFIX = "market_detail/"
    private val INDEX_FILE = Regex("^index_\\d{6}\\.json$")
    private val CORE_FIXED = setOf("market.json", "block.json", "margin.json")

    fun sha256Hex(bytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
        return digest.joinToString("") { "%02x".format(it) }
    }

    fun isCoreFile(path: String): Boolean =
        path in CORE_FIXED || INDEX_FILE.matches(path)

    fun coreFiles(files: Map<String, ManifestFile>): List<String> =
        files.keys.filter { isCoreFile(it) }.sorted()

    /** 仅核心文件参与后台自动同步；market_detail 由用户点击某日时按需下载。 */
    fun planCoreDownloads(
        files: Map<String, ManifestFile>,
        localHashes: Map<String, String>,
        force: Boolean = false,
    ): List<String> = coreFiles(files).filter { path ->
        force || localHashes[path] != files.getValue(path).sha256
    }

    fun needsDownload(
        info: ManifestFile,
        localSha: String?,
        force: Boolean = false,
    ): Boolean = force || localSha != info.sha256

    /** 同时校验字节数与 sha256，两者任一不符都视为下载损坏/被篡改，换线路重试。 */
    fun verify(bytes: ByteArray, info: ManifestFile): Boolean =
        bytes.size.toLong() == info.bytes && sha256Hex(bytes) == info.sha256

    fun detailPath(date: String): String = "$DETAIL_PREFIX$date.json"
}
