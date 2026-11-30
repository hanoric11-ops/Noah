@echo off
rem Noah - Python runtime repair (runtime/). "silent" mode = no pauses,
rem used when called from other bats. ASCII-only text: the old bat had
rem Russian text saved as UTF-8, cmd.exe read it in OEM codepage and lines
rem fell apart into garbage commands. ASCII works in every codepage.
rem v0.29.6: also checks the libraries the Noah core needs (websockets for
rem the message bus, requests for the brain client). Pip is used ONLY in
rem this repair script - the Noah program itself never calls pip.
rem v0.29.7: the libraries are installed into EVERY working Python found
rem (runtime\, system python, py). Reason: the GUI launcher picks the first
rem Python WITH TKINTER, and the embedded runtime\ Python has no tkinter,
rem so on most machines the GUI runs on the SYSTEM Python - while the old
rem fixlibs installed the libraries into runtime\python.exe only. The
rem libraries landed in the wrong Python and Noah kept silence on the bus.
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
    call :fixlibs
    goto finish
)
call :probe
if "%PROBE%"=="1" (
    call :ensure_pth
    echo Python runtime/ is OK - nothing to repair.
    call :fixlibs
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
    call :fixlibs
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

:fixlibs
rem v0.30.7: Noah needs websockets (message bus), requests (brain client) and
rem ruaccent (Russian G2P accents) importable by the SAME Python the
rem launcher runs.
rem Different launchers pick different Pythons: the GUI needs tkinter
rem (embedded runtime\ has none, so system Python wins), console and
rem selftest take the first Python that loads at all. The old fixlibs
rem installed the libraries into ONE Python (runtime\ first) - often not
rem the one the GUI actually used, and the panel stayed silent. Now EVERY
rem working Python found gets the libraries. Pip is allowed ONLY inside
rem this repair bat, run by the owner's click.
set "FIXED_ONE=0"
if exist "runtime\python.exe" (
    "runtime\python.exe" -c "import encodings" >nul 2>&1 && call :fixlibs_one "runtime\python.exe"
)
python -c "import encodings" >nul 2>&1 && call :fixlibs_one "python"
py -c "import encodings" >nul 2>&1 && call :fixlibs_one "py"
if not "%FIXED_ONE%"=="1" (
    echo Libraries: no working Python found - nothing to install into.
)
exit /b 0

:fixlibs_one
rem %1 = Python command. Ensure pip, then install websockets and requests.
set "FIXED_ONE=1"
echo Checking libraries in %~1 ...
rem v0.36.1: OK means the REQUIRED pair is there. ruaccent is OPTIONAL
rem (Russian stress accents for the voice): it pulls numpy, onnxruntime,
rem transformers, huggingface_hub... A failure there used to fail this
rem whole check, so the window shouted "INSTALL FAILED ... Noah needs
rem websockets, requests and ruaccent" while websockets/requests were fine.
"%~1" -c "import websockets, requests" >nul 2>&1
if not errorlevel 1 (
    echo Libraries OK in %~1 - websockets, requests importable.
    exit /b 0
)
echo Libraries missing in %~1 - installing (internet needed once)...
call :fixlibs_pip %~1
if not "%PIPOK%"=="1" (
    echo Could not prepare pip in %~1 - libraries NOT installed there.
    echo Install them manually: "%~1" -m pip install websockets requests
    exit /b 0
)
rem Required packages first, each in its own step: a heavy optional package
rem failing must not drag websockets/requests down with it.
"%~1" -m pip install --disable-pip-version-check websockets requests
"%~1" -m pip install --disable-pip-version-check ruaccent >nul 2>&1
"%~1" -c "import websockets, requests" >nul 2>&1
if errorlevel 1 (
    echo INSTALL FAILED in %~1 - websockets/requests are NOT importable.
    echo Check the internet and run this file again. Noah needs them to
    echo answer questions. Send this window text to Noah.
) else (
    echo Libraries installed OK in %~1 - websockets, requests importable.
)
"%~1" -c "import ruaccent" >nul 2>&1
if errorlevel 1 (
    echo Note: ruaccent (Russian stress accents for voice) is missing in %~1.
    echo Voice still works - stresses fall back to a built-in guess. Not fatal.
)
rem v0.36.4: onnxruntime is REQUIRED for the voice now - GigaAM ears (main)
rem and Blue TTS mouth both run on ONNX Runtime. Kokoro is gone, so there is
rem no fallback engine; without onnxruntime Noah can only use whisper ears.
"%~1" -m pip install --disable-pip-version-check onnxruntime >nul 2>&1
"%~1" -c "import onnxruntime" >nul 2>&1
if errorlevel 1 (
    echo WARNING: onnxruntime is missing in %~1 - GigaAM ears and Blue TTS
    echo voice will NOT work. Check the internet and run this file again.
) else (
    echo ONNX Runtime OK in %~1 - GigaAM ears ready.
)
rem v0.30.8/0.36.4: Blue TTS v3 voice engine (blue-onnx needs Python >=3.12).
rem The ONLY mouth of Noah now; without it Noah has no voice at all.
rem Noah itself never calls pip.
"%~1" -m pip install --disable-pip-version-check blue-onnx >nul 2>&1
if errorlevel 1 (
    echo WARNING: blue-onnx (Blue TTS v3 voice) is missing in %~1.
    echo It needs Python 3.12+; Noah will have no voice until it is installed.
) else (
    echo Blue TTS v3 voice engine installed in %~1.
)
exit /b 0

:fixlibs_pip
rem %1 = Python command. Makes sure pip works in it. Sets PIPOK=1 on success.
set "PIPOK=0"
"%~1" -m pip --version >nul 2>&1
if not errorlevel 1 (
    set "PIPOK=1"
    exit /b 0
)
echo Pip is missing in %~1 - trying ensurepip...
"%~1" -m ensurepip --upgrade >nul 2>&1
"%~1" -m pip --version >nul 2>&1
if not errorlevel 1 (
    set "PIPOK=1"
    exit /b 0
)
echo ensurepip did not help - trying get-pip.py from the internet...
set "GETPIP=%TEMP%\get-pip_noah.py"
where curl >nul 2>&1 && curl -L --retry 2 -s -o "%GETPIP%" https://bootstrap.pypa.io/get-pip.py
if not exist "%GETPIP%" powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'https://bootstrap.pypa.io/get-pip.py' -OutFile '%GETPIP%' -UseBasicParsing } catch { exit 1 }" >nul 2>&1
if exist "%GETPIP%" "%~1" "%GETPIP%" --no-warn-script-location >nul 2>&1
"%~1" -m pip --version >nul 2>&1
if not errorlevel 1 set "PIPOK=1"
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
