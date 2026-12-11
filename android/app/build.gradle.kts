plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// ---------------------------------------------------------------------- //
//  Исходники Python для Chaquopy
//
//  Chaquopy читает код из srcDir; в корне репозиторита лежит мусор, который
//  в APK не нужен (.git, venv, тесты) и данные, которые не должны попадать
//  в сборку (configs/ — с токенами). Поэтому перед любой задачей сборки
//  копируем в сборочный каталог только нужное.
// ---------------------------------------------------------------------- //
val repoRoot = rootDir.parentFile
val pyExcludes = listOf(
    ".git/**",
    "android/**",
    "venv/**",
    "**/__pycache__/**",
    "*.pyc",
    "tests/**",
    ".github/**",
    "logs/**",
    "storage/**",
    "configs/**",
    "delete.json",
    "Dockerfile",
    "docker-compose.yml",
    ".dockerignore",
    ".gitignore",
    "Cardinal.ico",
    "*.service",
    "Setup.bat",
    "Start.bat",
    "install-fpc.sh",
    "install-fpc-termux.sh",
    "TERMUX.md",
    "README.md",
    "requirements-optional.txt",
    "requirements-termux.txt",
    "*.apk",
    "*.zip",
    "*.jar",
)

// На время конфигурации — чтобы Chaquopy уже видел исходники.
copy {
    from(repoRoot) { exclude(pyExcludes) }
    into(file("build/pySrc"))
}

// И задачей — чтобы пересборка после `clean` тоже была полной.
val syncPython by tasks.registering(Sync::class) {
    from(repoRoot) { exclude(pyExcludes) }
    into(file("build/pySrc"))
}
tasks.named("preBuild") { dependsOn(syncPython) }

// Задачи Chaquopy читают build/pySrc — им нужна явная связь с синхронизацией,
// иначе Gradle 8 ругается на implicit dependency.
tasks.matching { it.name.contains("PythonSources") }.configureEach {
    dependsOn(syncPython)
}

android {
    namespace = "ru.cardinal.mobile"
    compileSdk = 34

    defaultConfig {
        applicationId = "ru.cardinal.mobile"
        minSdk = 26
        targetSdk = 34
        // Каждая сборка получает новый код — Android разрешает обновление
        // поверх существующего приложения без удаления данных.
        versionCode = (System.getenv("CARDINAL_VERSION_CODE") ?: "3").toInt()
        versionName = "1.1"

        // Python — нативная часть Chaquopy: собираем под современные телефоны.
        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    signingConfigs {
        // Ключ подставляется окружением из CI: локальная сборка уходит как debug.
        val storePath = System.getenv("CARDINAL_KEYSTORE")
        if (!storePath.isNullOrBlank()) {
            create("release") {
                storeFile = file(storePath)
                storePassword = System.getenv("CARDINAL_KEYSTORE_PASS") ?: ""
                keyAlias = System.getenv("CARDINAL_KEY_ALIAS") ?: "cardinal"
                keyPassword = System.getenv("CARDINAL_KEYSTORE_PASS") ?: ""
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isShrinkResources = false
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
    }

    composeOptions {
        kotlinCompilerExtensionVersion = "1.5.14"
    }
}

// ---------------------------------------------------------------------- //
//  Chaquopy: Python 3.10 + зависимости Кардинала внутри APK
// ---------------------------------------------------------------------- //
chaquopy {
    defaultConfig {
        version = "3.10"
        pip {
            install("beautifulsoup4>=4.11.1")
            install("colorama>=0.4.6")
            install("requests==2.28.1")
            install("pytelegrambotapi==4.15.5")
            install("requests_toolbelt==0.10.1")
            install("pysocks>=1.7.1")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("build/pySrc")
        }
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.06.00"))
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.2")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.animation:animation")
}
