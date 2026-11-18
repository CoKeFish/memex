<#
.SYNOPSIS
Compila la app Android de memex (el panel dentro de Capacitor) y deja el APK listo para instalar.

.DESCRIPTION
Pasos: build de producción del frontend → copia al proyecto Android (`npx cap sync`) → Gradle.
El release se firma con frontend/android/keystore.properties (fuera de git; ver docs/movil.md).
-Debug compila la variante de depuración (permite HTTP, para el emulador o la red local).
-Install instala el APK en el dispositivo/emulador conectado por adb.
La versión del APK es el sello git (el mismo MEMEX_CODE_VERSION del servidor) y el versionCode la
cantidad de commits, así cada build nuevo se instala encima del anterior.

.EXAMPLE
.\scripts\build_android.ps1                 # release firmado
.\scripts\build_android.ps1 -Debug -Install # debug al emulador
#>
param(
    [switch]$Debug,
    [switch]$Install
)

# No usar "Stop": en PowerShell 5.1 cualquier línea que npm/vite/gradle escriban por stderr (avisos
# normales) se volvería un error terminante. El control de fallas es por $LASTEXITCODE.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$front = Join-Path $root "frontend"

# Toolchain: el JDK de Android Studio y el SDK por default, salvo que ya estén en el entorno.
if (-not $env:JAVA_HOME) {
    $jbr = "C:\Program Files\Android\Android Studio\jbr"
    if (Test-Path $jbr) { $env:JAVA_HOME = $jbr }
}
if (-not $env:ANDROID_HOME) {
    $env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA "Android\Sdk"
}
$adb = Join-Path $env:ANDROID_HOME "platform-tools\adb.exe"

$sello = (git -C $root rev-parse --short=9 HEAD).Trim()
$count = (git -C $root rev-list --count HEAD).Trim()
$variant = if ($Debug) { "debug" } else { "release" }

Push-Location $front
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "falló el build del frontend" }
    npx cap sync android
    if ($LASTEXITCODE -ne 0) { throw "falló cap sync android" }

    Push-Location (Join-Path $front "android")
    try {
        $task = if ($Debug) { "assembleDebug" } else { "assembleRelease" }
        .\gradlew.bat $task "-PmemexVersionName=$sello" "-PmemexVersionCode=$count" --quiet
        if ($LASTEXITCODE -ne 0) { throw "falló gradle $task" }
    }
    finally { Pop-Location }
}
finally { Pop-Location }

$outDir = Join-Path $front "android\app\build\outputs\apk\$variant"
$apk = Get-ChildItem $outDir -Filter "*.apk" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $apk) { throw "no apareció el APK en $outDir" }
Write-Host "APK: $($apk.FullName)  (versión $sello, build $count)"
if ($apk.Name -like "*unsigned*") {
    Write-Warning "APK sin firmar: falta frontend/android/keystore.properties (ver docs/movil.md)."
}

if ($Install) {
    & $adb install -r $apk.FullName
    if ($LASTEXITCODE -ne 0) { throw "adb install falló" }
}
