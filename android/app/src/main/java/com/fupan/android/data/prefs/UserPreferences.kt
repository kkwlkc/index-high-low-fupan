package com.fupan.android.data.prefs

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import androidx.datastore.preferences.core.longPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.fupan.android.domain.logic.ScoreRules
import com.fupan.android.domain.model.ChartPeriod
import com.fupan.android.domain.model.DEFAULT_GITHUB_PAGES
import com.fupan.android.domain.model.DEFAULT_JSDELIVR
import com.fupan.android.domain.model.UserPrefs
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.IOException

private val Context.fupanDataStore: DataStore<Preferences> by preferencesDataStore(name = "fupan_prefs")

/** DataStore Preferences：页签/子页签/图表周期/数据源镜像/试错方式/已同步 sha256。 */
class UserPreferences(private val context: Context) {
    private val json = Json { ignoreUnknownKeys = true }

    private object Keys {
        val LAST_TAB = stringPreferencesKey("last_tab")
        val INDEX_SUB_TAB = stringPreferencesKey("index_sub_tab")
        val CHART_PERIOD = stringPreferencesKey("chart_period")
        val JSDELIVR_BASE = stringPreferencesKey("jsdelivr_base")
        val GITHUB_PAGES_BASE = stringPreferencesKey("github_pages_base")
        val CUSTOM_MIRROR = stringPreferencesKey("custom_mirror")
        val TRIAL_KIND = stringPreferencesKey("trial_kind")
        val SYNCED_HASHES = stringPreferencesKey("synced_hashes")
        val LAST_SYNC_MODULES = stringPreferencesKey("last_sync_modules")
        val LAST_SYNC_AT = longPreferencesKey("last_sync_at")
    }

    val flow: Flow<UserPrefs> = context.fupanDataStore.data
        .catch { error ->
            if (error is IOException) emit(emptyPreferences()) else throw error
        }
        .map { pref ->
            UserPrefs(
                lastTab = pref[Keys.LAST_TAB] ?: "market",
                indexSubTab = pref[Keys.INDEX_SUB_TAB] ?: "000016",
                chartPeriod = ChartPeriod.fromName(pref[Keys.CHART_PERIOD]),
                jsdelivrBase = pref[Keys.JSDELIVR_BASE] ?: DEFAULT_JSDELIVR,
                githubPagesBase = pref[Keys.GITHUB_PAGES_BASE] ?: DEFAULT_GITHUB_PAGES,
                customMirror = pref[Keys.CUSTOM_MIRROR] ?: "",
                trialKind = ScoreRules.normalizeKind(pref[Keys.TRIAL_KIND]),
                syncedHashes = decodeMap(pref[Keys.SYNCED_HASHES]),
                lastSyncByModule = decodeMap(pref[Keys.LAST_SYNC_MODULES]),
                lastSyncAt = pref[Keys.LAST_SYNC_AT] ?: 0L,
            )
        }

    suspend fun setLastTab(value: String) = edit { it[Keys.LAST_TAB] = value }

    suspend fun setIndexSubTab(value: String) = edit { it[Keys.INDEX_SUB_TAB] = value }

    suspend fun setChartPeriod(value: ChartPeriod) = edit { it[Keys.CHART_PERIOD] = value.name }

    suspend fun setDataSources(jsdelivr: String, githubPages: String, customMirror: String) = edit {
        it[Keys.JSDELIVR_BASE] = jsdelivr.trim()
        it[Keys.GITHUB_PAGES_BASE] = githubPages.trim()
        it[Keys.CUSTOM_MIRROR] = customMirror.trim()
    }

    suspend fun setTrialKind(value: String) = edit {
        it[Keys.TRIAL_KIND] = ScoreRules.normalizeKind(value)
    }

    suspend fun mergeSyncedHashes(updates: Map<String, String>) {
        if (updates.isEmpty()) return
        edit { pref ->
            val merged = LinkedHashMap(decodeMap(pref[Keys.SYNCED_HASHES]))
            merged.putAll(updates)
            pref[Keys.SYNCED_HASHES] = json.encodeToString(merged)
        }
    }

    suspend fun setModuleSyncTime(module: String, timeText: String) = edit { pref ->
        val times = LinkedHashMap(decodeMap(pref[Keys.LAST_SYNC_MODULES]))
        times[module] = timeText
        pref[Keys.LAST_SYNC_MODULES] = json.encodeToString(times)
    }

    suspend fun setLastSyncAt(value: Long) = edit { it[Keys.LAST_SYNC_AT] = value }

    /** 清空所有本地偏好（恢复出厂设置/测试隔离用）。 */
    suspend fun clearAll() = edit { it.clear() }

    private suspend fun edit(block: (androidx.datastore.preferences.core.MutablePreferences) -> Unit) {
        context.fupanDataStore.edit { block(it) }
    }

    private fun decodeMap(raw: String?): Map<String, String> {
        if (raw.isNullOrBlank()) return emptyMap()
        return try {
            json.decodeFromString<Map<String, String>>(raw)
        } catch (_: Exception) {
            emptyMap()
        }
    }
}
