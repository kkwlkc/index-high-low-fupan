import java.io.FileInputStream
import java.util.Properties

plugins {
    id("com.android.application") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.serialization") version "2.0.21" apply false
    id("com.google.devtools.ksp") version "2.0.21-1.0.28" apply false
}

// 可选发布签名：在 android/keystore.properties 中提供 storeFile/storePassword/keyAlias/keyPassword
// 若文件不存在，release 构建自动回退到 debug 签名，保证可以直接打包安装分享。
val keystorePropsFile = rootProject.file("keystore.properties")
val keystoreProps = Properties().apply {
    if (keystorePropsFile.exists()) {
        FileInputStream(keystorePropsFile).use { load(it) }
    }
}

extra["hasReleaseKeystore"] = keystorePropsFile.exists()
extra["releaseStoreFile"] = keystoreProps.getProperty("storeFile") ?: ""
extra["releaseStorePassword"] = keystoreProps.getProperty("storePassword") ?: ""
extra["releaseKeyAlias"] = keystoreProps.getProperty("keyAlias") ?: ""
extra["releaseKeyPassword"] = keystoreProps.getProperty("keyPassword") ?: ""
