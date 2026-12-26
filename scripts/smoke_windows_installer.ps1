# Run on a disposable Windows account/VM without an existing Noah installation.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installer,
    [string]$ReportDir = 'build',
    [string]$ExpectedExe,
    [switch]$Upgrade,
    [string]$PreviousInstaller,
    [string]$PreviousSha256
)

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Installer smoke requires Windows.' }
# Inno Setup escapes a literal opening brace with '{{'; a second
# closing brace in the shipped template remains part of the legacy AppId.
# Do not change the generated AppId: that would fork installed identity.
$appIds = @('{8A9D5F24-6E41-4A1E-9C35-48E72A93D038}}_is1', '{8A9D5F24-6E41-4A1E-9C35-48E72A93D038}_is1')
$uninstallKeys = foreach ($root in @('HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node')) {
    foreach ($appId in $appIds) { "$root\Microsoft\Windows\CurrentVersion\Uninstall\$appId" }
}
function Get-NoahRegistration {
    $uninstallKeys | Where-Object { Test-Path -LiteralPath $_ }
}
if (@(Get-NoahRegistration).Count -ne 0) {
    throw 'An existing Noah installation was found. Use a clean Windows account or VM.'
}
$commonPrefs = Join-Path $env:ProgramData 'Noah\installer_prefs.json'
if (Test-Path -LiteralPath $commonPrefs) { throw 'Existing machine-wide Noah installer preferences; use a clean VM.' }
$setup = Get-Item -LiteralPath $Installer
if ($setup.PSIsContainer -or $setup.Extension -ne '.exe') { throw 'Installer must be an EXE file.' }
$sourceRoot = Split-Path -Parent $PSScriptRoot
function Read-Version($Value) {
    $parsed = [version]($Value.Trim())
    return [version]::new($parsed.Major, $parsed.Minor, [Math]::Max(0, $parsed.Build), [Math]::Max(0, $parsed.Revision))
}
$newVersion = Read-Version (Get-Content -LiteralPath (Join-Path $sourceRoot 'VERSION.txt') -Raw)
$expectedExeHash = $null
if ($ExpectedExe) {
    $expectedExeHash = (Get-FileHash -LiteralPath $ExpectedExe -Algorithm SHA256).Hash
}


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
$userFixtureHashes = @{}

function Write-SmokeEvent($Phase, $Status) {
    # Calls below pass fixed phase names and status labels only. Keep paths and
    # exception details in the opt-in diagnostic artifact, not CI annotations.
    Write-Host "Installer smoke: $Phase ($Status)"
    if ($env:GITHUB_ACTIONS -eq 'true') {
        Write-Host "::notice title=Windows installer smoke::$Phase ($Status)"
    }
}

function Start-SmokeProcess($File, $Arguments) {
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $File
    $info.Arguments = $Arguments
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    return [System.Diagnostics.Process]::Start($info)
}

function Stop-SmokeProcessTree($Process) {
    if ($Process.HasExited) { return }
    $killer = $null
    try {
        $killer = Start-SmokeProcess "$env:SystemRoot\System32\taskkill.exe" "/PID $($Process.Id) /T /F"
        if (-not $killer.WaitForExit(5000)) { $killer.Kill() }
    } catch {
        Write-Warning 'Could not complete installer subprocess tree cleanup.'
    } finally {
        if ($killer) { $killer.Dispose() }
    }
    if (-not $Process.HasExited) {
        $Process.Kill()
        [void]$Process.WaitForExit(2000)
    }
}

function Invoke-Checked($File, $Arguments, $Phase, [int]$TimeoutSeconds = 180) {
    Write-SmokeEvent $Phase 'started'
    $proc = $null
    try {
        $proc = Start-SmokeProcess $File $Arguments
        if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
            Write-SmokeEvent $Phase 'timed out'
            Stop-SmokeProcessTree $proc
            throw "$Phase timed out after $TimeoutSeconds seconds."
        }
        if ($proc.ExitCode -ne 0) {
            Write-SmokeEvent $Phase "exit $($proc.ExitCode)"
            throw "$Phase returned exit code $($proc.ExitCode)."
        }
        Write-SmokeEvent $Phase 'passed'
    } finally {
        if ($proc) { $proc.Dispose() }
    }
}

function Initialize-UserFixture {
    New-Item -ItemType Directory -Force -Path $env:NOAH_DATA_DIR | Out-Null
    $marker = Join-Path $env:NOAH_DATA_DIR 'installer-smoke-user-data.txt'
    if ((Test-Path -LiteralPath $env:NOAH_CONFIG_PATH) -or (Test-Path -LiteralPath $marker)) {
        throw 'Refusing to overwrite existing smoke user data.'
    }
    Set-Content -LiteralPath $env:NOAH_CONFIG_PATH -Encoding ASCII -Value '{"ui":{"show_avatar":false}}'
    Set-Content -LiteralPath $marker -Encoding ASCII -Value 'preserve-me'
    foreach ($path in @($env:NOAH_CONFIG_PATH, $marker)) {
        $userFixtureHashes[$path] = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    }
}

function Confirm-UserFixture($Phase) {
    foreach ($path in $userFixtureHashes.Keys) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or
            (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $userFixtureHashes[$path]) {
            throw "$Phase modified or removed smoke user data."
        }
    }
}

function Confirm-NoahRegistration($Phase, [version]$Version) {
    $keys = @(Get-NoahRegistration)
    if ($keys.Count -ne 1) {
        Write-SmokeEvent "$Phase registration count" $keys.Count
        throw "$Phase did not leave exactly one Noah uninstall registration."
    }
    $entry = Get-ItemProperty -LiteralPath $keys[0]
    if ((Read-Version $entry.DisplayVersion) -ne $Version) {
        Write-SmokeEvent "$Phase registration" 'version mismatch'
        throw "$Phase registered a different version from the installed binary."
    }
    if ($entry.UninstallString.Trim('"') -ine $uninstaller) {
        Write-SmokeEvent "$Phase registration" 'uninstaller mismatch'
        throw "$Phase registered an uninstaller outside the expected installation."
    }
    return $keys[0]
}

$registration = $null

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
        $oldVersion = Read-Version (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
        if ($oldVersion -ge $newVersion) { throw 'The previous installer must contain an older version.' }
        $registration = Confirm-NoahRegistration 'Previous install' $oldVersion
        Initialize-UserFixture
    }
    foreach ($phase in @('install', 'reinstall')) {
        Invoke-Checked $setup.FullName "$flags /DIR=`"$target`" /LOG=`"$log.$phase`"" $phase
        foreach ($file in @('Noah.exe', 'unins000.exe', 'installer_prefs.json', 'THIRD_PARTY_NOTICES.md', 'LICENSES')) {
            if (-not (Test-Path -LiteralPath (Join-Path $target $file))) { throw "Missing installed resource: $file" }
        }
        $installedVersion = Read-Version (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
        if ($installedVersion -ne $newVersion) { throw 'Installed Noah version does not match VERSION.txt.' }
        $currentRegistration = Confirm-NoahRegistration $phase $installedVersion
        if ($registration -and $currentRegistration -ne $registration) {
            throw "$phase changed the original uninstall registry location."
        }
        $registration = $currentRegistration
        if ($expectedExeHash -and (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $expectedExeHash) {
            throw 'Installed Noah.exe does not match the portable build.'
        }
        foreach ($name in @('LICENSE', 'THIRD_PARTY_NOTICES.md', 'LICENSES/CC0-1.0.txt', 'LICENSES/LGPL-3.0.txt', 'LICENSES/VRM-Public-License-1.0-Notice.txt')) {
            $installedFile = Join-Path $target $name
            $sourceFile = Join-Path $sourceRoot $name
            if (-not (Test-Path -LiteralPath $installedFile -PathType Leaf) -or
                (Get-FileHash -LiteralPath $installedFile -Algorithm SHA256).Hash -ne (Get-FileHash -LiteralPath $sourceFile -Algorithm SHA256).Hash) {
                throw "Installed license document does not match checkout: $name"
            }
        }
        if ($phase -eq 'install' -and -not $Upgrade) { Initialize-UserFixture }
        Confirm-UserFixture $phase
        $runtimeReport = Join-Path $report "noah_setup_smoke.log.$phase.runtime"
        if (Test-Path -LiteralPath $runtimeReport) { Remove-Item -LiteralPath $runtimeReport -Force }
        Invoke-Checked $exe "--smoke-check --smoke-report `"$runtimeReport`"" "$phase runtime smoke" 60
        if (-not (Test-Path -LiteralPath $runtimeReport -PathType Leaf) -or
            -not ((Get-Content -LiteralPath $runtimeReport -TotalCount 1) -like 'SMOKE OK:*')) {
            throw 'Installed runtime did not write a successful smoke report.'
        }
        Confirm-UserFixture "$phase runtime"
    }
} catch {
    if ($diagnostic) { Set-Content -LiteralPath $diagnostic -Encoding UTF8 -Value $_.Exception.Message }
    throw
} finally {
    try {
        if (Test-Path -LiteralPath $uninstaller) {
            Invoke-Checked $uninstaller "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=`"$log.uninstall`"" 'Uninstall' 120
            Confirm-UserFixture 'Uninstall'
            if (@(Get-NoahRegistration).Count -ne 0) { throw 'Noah uninstall registration remained after uninstall.' }
            if ((Test-Path -LiteralPath $exe) -or (Test-Path -LiteralPath (Join-Path $target 'installer_prefs.json')) -or
                (Test-Path -LiteralPath $commonPrefs)) { throw 'Installed binary or preferences remained after uninstall.' }
        }
        if (Test-Path -LiteralPath $exe) { throw 'A partial installation remains; use the disposable VM to inspect it.' }
        if (Test-Path -LiteralPath $runDir) { Remove-Item -LiteralPath $runDir -Recurse -Force }
    } catch {
        if ($diagnostic) { Add-Content -LiteralPath $diagnostic -Encoding UTF8 -Value $_.Exception.Message }
        throw
    } finally {
        $env:NOAH_DATA_DIR = $oldDataDir
        $env:NOAH_CONFIG_PATH = $oldConfigPath
    }
}
Write-Output 'Installer smoke passed: install, reinstall, runtime, uninstall and user data preservation.'
