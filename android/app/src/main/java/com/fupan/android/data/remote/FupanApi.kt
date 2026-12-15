package com.fupan.android.data.remote

import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.util.concurrent.TimeUnit

/** OkHttp 静态文件拉取器；镜像切换、sha256 校验由 FupanRepository 负责。 */
class FupanApi(
    private val client: OkHttpClient = defaultClient(),
) {
    fun fetchBytes(baseUrl: String, path: String): ByteArray {
        val base = normalizeBase(baseUrl)
            ?: throw IOException("数据源地址无效：$baseUrl")
        val url = base + path.trimStart('/')
        val request = Request.Builder()
            .url(url)
            .header("User-Agent", "FupanAndroid/1.6.4")
            .header("Cache-Control", "no-cache")
            .get()
            .build()
        client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("HTTP ${response.code}")
            }
            return response.body?.bytes() ?: throw IOException("响应体为空")
        }
    }

    companion object {
        fun defaultClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(25, TimeUnit.SECONDS)
            .callTimeout(30, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true)
            .followRedirects(true)
            .build()

        /** 规范化镜像根地址：仅接受 http/https，自动补尾部斜杠；空串/非法返回 null。 */
        fun normalizeBase(raw: String?): String? {
            val trimmed = raw?.trim().orEmpty()
            if (trimmed.isEmpty()) return null
            val lower = trimmed.lowercase()
            if (!lower.startsWith("http://") && !lower.startsWith("https://")) return null
            return if (trimmed.endsWith("/")) trimmed else "$trimmed/"
        }
    }
}
