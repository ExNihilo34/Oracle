// Lets the core module be built and tested on its own (no Android SDK needed):
//   gradle -p android/core test
// Inside the whole project (android/settings.gradle.kts) this file is not used.
pluginManagement {
    repositories {
        mavenCentral()
        gradlePluginPortal()
    }
    plugins {
        id("org.jetbrains.kotlin.jvm") version "2.2.20"
    }
}
dependencyResolutionManagement {
    repositories {
        mavenCentral()
    }
}
rootProject.name = "oracle-core"
