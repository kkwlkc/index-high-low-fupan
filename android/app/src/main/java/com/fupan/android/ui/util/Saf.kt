package com.fupan.android.ui.util

import android.content.Context
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** SAF（Storage Access Framework）读写工具：无需存储权限，用户自选文件位置。 */
suspend fun writeTextToUri(context: Context, uri: Uri, text: String) = withContext(Dispatchers.IO) {
    val stream = context.contentResolver.openOutputStream(uri, "wt")
        ?: error("无法打开输出文件")
    stream.bufferedWriter(Charsets.UTF_8).use { it.write(text) }
}

suspend fun writeBytesToUri(context: Context, uri: Uri, bytes: ByteArray) = withContext(Dispatchers.IO) {
    val stream = context.contentResolver.openOutputStream(uri, "wt")
        ?: error("无法打开输出文件")
    stream.use { it.write(bytes) }
}

suspend fun readTextFromUri(context: Context, uri: Uri): String = withContext(Dispatchers.IO) {
    val stream = context.contentResolver.openInputStream(uri)
        ?: error("无法读取所选文件")
    stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
}
