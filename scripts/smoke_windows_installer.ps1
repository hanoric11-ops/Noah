# Run on a disposable Windows account/VM without an existing Noah installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installer,
    [string]$ReportDir = 'build',
    [switch]$Upgrade,
    [string]$PreviousInstaller,
    [string]$PreviousSha256
)

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Installer smoke requires Windows.' }
$appId = '{8A9D5F24-6E41-4A1E-9C35-48E72A93D038}_is1'
foreach ($root in @('HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node')) {
    if (Test-Path -LiteralPath "$root\Microsoft\Windows\CurrentVersion\Uninstall\$appId") {
        throw 'An existing Noah installation was found. Use a clean Windows account or VM.'
    }
}
$commonPrefs = Join-Path $env:ProgramData 'Noah\installer_prefs.json'
if (Test-Path -LiteralPath $commonPrefs) { throw 'Existing machine-wide Noah installer preferences; use a clean VM.' }
$setup = Get-Item -LiteralPath $Installer
if ($setup.PSIsContainer -or $setup.Extension -ne '.exe') { throw 'Installer must be an EXE file.' }

$runDir = Join-Path ([System.IO.Path]::GetTempPath()) ('noah-smoke-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $runDir) { throw 'Smoke directory already exists.' }
$target = Join-Path $runDir 'app'
$exe = Join-Path $target 'Noah.exe'
$uninstaller = Join-Path $target 'unins000.exe'
$oldDataDir = $env:NOAH_DATA_DIR
$oldConfigPath = $env:NOAH_CONFIG_PATH
$env:NOAH_DATA_DIR = Join-Path $runDir 'data'
$env:NOAH_CONFIG_PATH = Join-Path $env:NOAH_DATA_DIR 'config.json'
$flags = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /NOICONS /TASKS=""'
$previous = $null

function Invoke-Checked($File, $Arguments, $Phase) {
    $proc = Start-Process -FilePath $File -ArgumentList $Arguments -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw "$Phase returned exit code $($proc.ExitCode)." }
}

try {
    New-Item -ItemType Directory -Path $runDir | Out-Null
    $report = (New-Item -ItemType Directory -Force -Path $ReportDir).FullName
    $log = Join-Path $report 'noah_setup_smoke.log'
    $diagnostic = Join-Path $report 'noah_setup_smoke_error.txt'
    if (Test-Path -LiteralPath $diagnostic) { Remove-Item -LiteralPath $diagnostic -Force }
    if ($Upgrade) {
        if (-not $PreviousInstaller -or $PreviousSha256 -notmatch '^[a-fA-F0-9]{64}$') {
            throw 'A genuine older installer and its trusted SHA-256 are required for the upgrade smoke.'
        }
        $previous = Join-Path $runDir 'previous.exe'
        Copy-Item -LiteralPath $PreviousInstaller -Destination $previous
        if ((Get-FileHash -LiteralPath $previous -Algorithm SHA256).Hash -ne $PreviousSha256) {
            throw 'Previous installer hash mismatch.'
        }
        Invoke-Checked $previous "$flags /DIR=`"$target`" /LOG=`"$log.previous`"" 'Previous install'
        if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Previous Noah.exe is missing.' }
        $oldVersion = [version](Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
        $versionPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'VERSION.txt'
        $newVersion = [version](Get-Content -LiteralPath $versionPath -Raw).Trim()
        if ($oldVersion -ge $newVersion) { throw 'The previous installer must contain an older version.' }
        New-Item -ItemType Directory -Force -Path $env:NOAH_DATA_DIR | Out-Null
        Set-Content -LiteralPath $env:NOAH_CONFIG_PATH -Encoding ASCII -Value '{"ui":{"show_avatar":false}}'
        $marker = Join-Path $env:NOAH_DATA_DIR 'upgrade-marker.txt'
        Set-Content -LiteralPath $marker -Encoding ASCII -Value 'preserve-me'
        $configHash = (Get-FileHash -LiteralPath $env:NOAH_CONFIG_PATH).Hash
        $markerHash = (Get-FileHash -LiteralPath $marker).Hash
    }
    foreach ($phase in @('install', 'reinstall')) {
        Invoke-Checked $setup.FullName "$flags /DIR=`"$target`" /LOG=`"$log.$phase`"" $phase
        foreach ($file in @('Noah.exe', 'unins000.exe', 'installer_prefs.json', 'THIRD_PARTY_NOTICES.md', 'LICENSES')) {
            if (-not (Test-Path -LiteralPath (Join-Path $target $file))) { throw "Missing installed resource: $file" }
        }
        Invoke-Checked $exe '--smoke-check' 'Installed Noah smoke'
        if ($Upgrade) {
            if ([version](Get-Item -LiteralPath $exe).VersionInfo.ProductVersion -ne $newVersion) {
                throw 'Installed Noah did not upgrade to VERSION.txt.'
            }
            if ((Get-FileHash -LiteralPath $env:NOAH_CONFIG_PATH).Hash -ne $configHash -or
                (Get-FileHash -LiteralPath $marker).Hash -ne $markerHash) {
                throw 'The upgrade modified user data.'
            }
        }
    }
} catch {
    if ($diagnostic) { Set-Content -LiteralPath $diagnostic -Encoding UTF8 -Value $_.Exception.Message }
    throw
} finally {
    try {
        if (Test-Path -LiteralPath $uninstaller) {
            Invoke-Checked $uninstaller '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' 'Uninstall'
            if ((Test-Path -LiteralPath $exe) -or (Test-Path -LiteralPath (Join-Path $target 'installer_prefs.json')) -or
                (Test-Path -LiteralPath $commonPrefs)) { throw 'Installed binary or preferences remained after uninstall.' }
        }
        if (Test-Path -LiteralPath $exe) { throw 'A partial installation remains; use the disposable VM to inspect it.' }
        if (Test-Path -LiteralPath $runDir) { Remove-Item -LiteralPath $runDir -Recurse -Force }
    } finally {
        $env:NOAH_DATA_DIR = $oldDataDir
        $env:NOAH_CONFIG_PATH = $oldConfigPath
    }
}
Write-Output 'Installer smoke passed: install, reinstall, runtime, uninstall.'
