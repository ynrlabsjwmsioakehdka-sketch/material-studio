plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.wanxiang.materialstudio"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.wanxiang.materialstudio"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            // 手机（arm64）优先；x86_64 供模拟器调试
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // 自签名 release：无需 Android Studio 也能装到手机
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    sourceSets.getByName("main").apply {
        java.srcDirs("src/main/java")
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("flask==3.0.3")
            install("requests==2.32.3")
            install("beautifulsoup4==4.12.3")
            install("markdownify==0.13.1")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
}
