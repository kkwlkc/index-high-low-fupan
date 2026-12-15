package com.fupan.android.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

@Database(
    entities = [
        MarketDayEntity::class,
        MarketDetailEntity::class,
        IndexDayEntity::class,
        BlockDayEntity::class,
        MarginDayEntity::class,
        OperationRecordEntity::class,
        TradeCalendarEntity::class,
        AppMetaEntity::class,
    ],
    version = 1,
    exportSchema = false,
)
abstract class FupanDatabase : RoomDatabase() {
    abstract fun dao(): FupanDao

    companion object {
        private const val DB_NAME = "fupan.db"

        fun build(context: Context): FupanDatabase =
            Room.databaseBuilder(context.applicationContext, FupanDatabase::class.java, DB_NAME)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING)
                .fallbackToDestructiveMigration()
                .build()
    }
}
