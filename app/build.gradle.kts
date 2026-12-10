plugins {
    id("com.android.application")
}

android {
    namespace = "com.alisport.irochand"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.alisport.irochand"
        minSdk = 26 // Android 8.0 به بالا
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"
    }

    // دو نسخه معماری جداگانه: ARM 32 بیت و ARM 64 بیت
    flavorDimensions += "abi"
    productFlavors {
        create("arm32") {
            dimension = "abi"
            applicationId = "com.alisport.irochand.v7a"
            resValue("string", "app_name", "آهن‌چند ۳۲ بیت")
            resValue("string", "variant_desc", "armeabi-v7a — نسخه ۳۲ بیتی")
            ndk {
                abiFilters += "armeabi-v7a"
            }
        }
        create("arm64") {
            dimension = "abi"
            applicationId = "com.alisport.irochand.v8a"
            resValue("string", "app_name", "آهن‌چند ۶۴ بیت")
            resValue("string", "variant_desc", "arm64-v8a — نسخه ۶۴ بیتی")
            ndk {
                abiFilters += "arm64-v8a"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            // امضای debug برای نصب مستقیم (sideload) — بدون نیاز به کلید جداگانه
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        checkReleaseBuilds = false
        abortOnError = false
    }
}
