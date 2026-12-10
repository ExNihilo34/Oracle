// The Android app: Jetpack Compose screens over the shared core module.
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// The version lives in android/VERSION (e.g. 1.0.0). versionCode must grow with every release.
val versionText = rootProject.file("VERSION").readText().trim()
val versionParts = versionText.split(".").map { it.toInt() }
require(versionParts.size == 3) { "android/VERSION must look like 1.2.3" }

android {
    namespace = "com.exnihilo34.oracle"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.exnihilo34.oracle"
        minSdk = 29
        targetSdk = 36
        versionCode = versionParts[0] * 10000 + versionParts[1] * 100 + versionParts[2]
        versionName = versionText
    }

    signingConfigs {
        // The release key. CI uses the secrets ORACLE_KEYSTORE_BASE64 / ORACLE_KEYSTORE_PASSWORD when
        // they are set; otherwise the key in android/signing (see android/signing/README.md).
        create("release") {
            storeFile = file(System.getenv("ORACLE_KEYSTORE") ?: "../signing/oracle-release.jks")
            storePassword = System.getenv("ORACLE_KEYSTORE_PASSWORD") ?: "oracle-android-public"
            keyAlias = System.getenv("ORACLE_KEY_ALIAS") ?: "oracle"
            keyPassword = System.getenv("ORACLE_KEYSTORE_PASSWORD") ?: "oracle-android-public"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.getByName("release")
        }
        debug {
            // Same key, so a debug build can be swapped for a release one while testing.
            signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources.excludes += setOf("/META-INF/{AL2.0,LGPL2.1}", "/META-INF/versions/9/OSGI-INF/MANIFEST.MF")
    }

    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}

kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}

dependencies {
    implementation(project(":core"))
    val composeBom = platform("androidx.compose:compose-bom:2025.06.00")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.1")
    implementation("androidx.lifecycle:lifecycle-process:2.9.1")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
}
