package com.fupan.android.di

import android.content.Context
import com.fupan.android.data.local.FupanDatabase
import com.fupan.android.data.prefs.UserPreferences
import com.fupan.android.data.remote.FupanApi
import com.fupan.android.data.repository.FupanRepository

/** 手工依赖注入容器：Room / DataStore / OkHttp / Repository 单例。 */
class AppContainer(context: Context) {
    val database: FupanDatabase = FupanDatabase.build(context)
    val preferences: UserPreferences = UserPreferences(context)
    val api: FupanApi = FupanApi()
    val repository: FupanRepository = FupanRepository(database, api, preferences)
}
