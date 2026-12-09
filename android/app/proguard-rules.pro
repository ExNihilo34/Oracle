# Oracle reads JSON with kotlinx.serialization's JsonElement API only (no generated serializers),
# so nothing needs keeping for reflection. OkHttp and the AndroidX libraries ship their own rules.
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
-keepattributes SourceFile,LineNumberTable
