# Kotlinx Serialization / OkHttp / Room 反射保留规则（当前 release 未开启混淆，保留以便后续启用）
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.**
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.fupan.android.**$$serializer { *; }
-keepclassmembers class com.fupan.android.** {
    *** Companion;
}
-keepclasseswithmembers class com.fupan.android.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-dontwarn okhttp3.**
-dontwarn okio.**
