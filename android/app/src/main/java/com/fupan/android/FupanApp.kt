package com.fupan.android

import android.app.Application
import com.fupan.android.data.sync.SyncScheduler
import com.fupan.android.di.AppContainer

class FupanApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
        SyncScheduler.schedule(this)
    }
}
