plugins {
    id("com.android.application") version "8.7.3"
}

android {
    namespace = "com.foxsinp.sherpatts"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.foxsinp.sherpatts"
        minSdk = 23
        targetSdk = 29
        versionCode = 1
        versionName = "1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
