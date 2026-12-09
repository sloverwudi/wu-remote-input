# 构建安卓 APK（需自备：JDK 17、Android SDK 34、Gradle 8.7）
# 用法：编辑下方三个路径后，PowerShell 里执行 .\build-apk.ps1

$JAVA_HOME  = "C:\path\to\jdk-17"        # JDK 17 根目录
$ANDROID_SDK = "C:\path\to\android-sdk"  # Android SDK（平台 34）
$GRADLE     = "C:\path\to\gradle-8.7"    # Gradle 8.7（AGP 8.5.2 要求 8.7+）
$PROJ       = $PSScriptRoot

$env:JAVA_HOME = $JAVA_HOME
$env:ANDROID_HOME = $ANDROID_SDK
$env:ANDROID_SDK_ROOT = $ANDROID_SDK
$env:PATH = "$JAVA_HOME\bin;$env:PATH"
Set-Location $PROJ
& "$GRADLE\bin\gradle.bat" assembleDebug --no-daemon --stacktrace
Write-Host "APK 输出：$PROJ\app\build\outputs\apk\debug\app-debug.apk"
