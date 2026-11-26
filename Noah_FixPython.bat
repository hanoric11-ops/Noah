@echo off
rem Noah - Python runtime repair (runtime/). "silent" mode = no pauses,
rem used when called from other bats. ASCII-only text: the old bat had
rem Russian text saved as UTF-8, cmd.exe read it in OEM codepage and lines
rem fell apart into garbage commands. ASCII works in every codepage.
if /i "%~1"=="silent" goto main
title Noah - fix Python runtime
cd /d "%~dp0"
:main
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
if not exist "runtime\python.exe" (
    echo No runtime\python.exe in the project - Noah will use system Python.
    echo Nothing to repair.
    goto finish
)
call :probe
if "%PROBE%"=="1" (
    call :ensure_pth
    echo Python runtime/ is OK - nothing to repair.
    goto finish
)
echo Python runtime/ is broken: standard library does not load - no python312.zip.
echo Trying to repair: official archive from python.org...
set "URL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
set "TMPZIP=%TEMP%\python312_embed_noah.zip"
if exist "runtime\python312._pth" if not exist "runtime\python312._pth.bak" copy /y "runtime\python312._pth" "runtime\python312._pth.bak" >nul
set "DL=0"
where curl >nul 2>&1 && curl -L --retry 2 -s -o "%TMPZIP%" "%URL%" && set "DL=1"
if not "%DL%"=="1" powershell -NoProfile -Command "try { Invoke-WebRequest -Uri '%URL%' -OutFile '%TMPZIP%' -UseBasicParsing } catch { exit 1 }" >nul 2>&1 && set "DL=1"
if not "%DL%"=="1" goto nodownload
if not exist "%TMPZIP%" goto nodownload
echo Archive downloaded - extracting python312.zip into runtime/...
powershell -NoProfile -Command "try { Add-Type -AssemblyName System.IO.Compression.FileSystem; $z = [System.IO.Compression.ZipFile]::OpenRead('%TMPZIP%'); $e = $z.GetEntry('python312.zip'); if ($e -ne $null) { [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path (Get-Location) 'runtime\python312.zip'), $true) }; $z.Dispose(); if (-not (Test-Path 'runtime\python312.zip')) { exit 1 } } catch { exit 1 }" >nul 2>&1
del "%TMPZIP%" >nul 2>&1
if not exist "runtime\python312.zip" goto noextract
echo Writing runtime\python312._pth - old file saved as .bak.
> "runtime\python312._pth" echo python312.zip
>> "runtime\python312._pth" echo .
>> "runtime\python312._pth" echo ..
>> "runtime\python312._pth" echo Lib
>> "runtime\python312._pth" echo Lib\site-packages
>> "runtime\python312._pth" echo import site
call :probe
if "%PROBE%"=="1" (
    echo DONE: Python runtime repaired. Run Noah_Selftest.bat to check the Mind.
    goto finish
)
echo Repair did not help - send this text and runtime\python312._pth content to Noah.
goto finish

:probe
set "PROBE=0"
"runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PROBE=1"
exit /b 0

:ensure_pth
rem The project root line ".." must stay in the embedded Python paths,
rem otherwise "-m noah..." and scripts cannot find the noah package.
if not exist "runtime\python312._pth" goto pth_done
findstr /x /l /c:".." "runtime\python312._pth" >nul 2>&1 && goto pth_done
>> "runtime\python312._pth" echo ..
:pth_done
exit /b 0

:nodownload
echo DOWNLOAD FAILED - no network, antivirus, or python.org is blocked.
goto manual

:noextract
echo EXTRACT FAILED - could not get python312.zip out of the archive.
goto manual

:manual
echo How to repair manually:
echo   1) download the file https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
echo   2) open the archive and take the file python312.zip out of it
echo   3) put it into the runtime\ folder next to python.exe
echo   4) the file runtime\python312._pth must contain these lines:
echo      python312.zip
echo      .
echo      ..
echo      Lib
echo      Lib\site-packages
echo      import site
echo Or install normal Python 3.10+ from python.org - Noah finds it himself.

:finish
if /i not "%~1"=="silent" pause
exit /b 0
