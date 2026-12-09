// Oracle for Android. Two modules:
// * core: plain Kotlin (no Android): the server's JSON, the HTTP client, the chat logic and every
//   rule without a screen. Its tests run on any computer (`gradle -p core test`, see core/settings).
// * app: the Android app (Jetpack Compose), built into the APK.
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "OracleAndroid"
include(":core", ":app")
