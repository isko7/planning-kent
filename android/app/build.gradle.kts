import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Numéro de version : celui de la compilation GitHub (voir .github/workflows/android.yml à la racine du dépôt), 1 sur un ordinateur.
val build = System.getenv("VERSION_CODE")?.toIntOrNull() ?: 1
val keystore: String? = System.getenv("KEYSTORE_FILE")

android {
    namespace = "com.kenttransports.planning"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.kenttransports.planning"   // ne change jamais : Android y verrait une autre appli
        minSdk = 26
        targetSdk = 36
        versionCode = build
        versionName = "1.$build"
        buildConfigField("String", "SITE", "\"https://planning.kent-transports.com\"")
    }
    buildToolsVersion = "36.0.0"
    buildFeatures { buildConfig = true }
    signingConfigs {
        if (keystore != null) create("release") {
            storeFile = file(keystore)
            storeType = "PKCS12"
            storePassword = System.getenv("KEYSTORE_PASSWORD")
            keyPassword = System.getenv("KEYSTORE_PASSWORD")
            keyAlias = System.getenv("KEYSTORE_ALIAS")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.findByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all {   // les versions d'Android simulées viennent du même endroit que le reste (settings.gradle.kts)
                it.systemProperty("robolectric.dependency.repo.id", "miroir")
                it.systemProperty("robolectric.dependency.repo.url", "https://maven-central.storage-download.googleapis.com/maven2/")
            }
        }
    }
    lint {
        disable += "SpUsage"   // widgets : tailles fixes, sinon le texte déborde avec une grande police
        abortOnError = true
    }
}

kotlin { compilerOptions { jvmTarget = JvmTarget.JVM_17 } }

dependencies {
    implementation("androidx.core:core-ktx:1.13.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.16.1")
}
