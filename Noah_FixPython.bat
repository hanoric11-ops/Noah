@echo off
rem Noah - Python runtime repair (runtime/). "silent" mode = no pauses,
rem used when called from other bats. ASCII-only text: the old bat had
rem Russian text saved as UTF-8, cmd.exe read it in OEM codepage and lines
rem fell apart into garbage commands. ASCII works in every codepage.
rem v0.29.6: also checks the libraries the Noah core needs (websockets for
rem the message bus, requests for the brain client). Pip is used ONLY in
rem this repair script - the Noah program itself never calls pip.
rem v0.29.7: the libraries are installed into EVERY working Python found
rem (runtime\, system python, py).
rem v1.0+: also ensures PySide6 + PySide6-Addons (QtWebEngineWidgets for
rem live 3D avatars), desktop/office requirements and ONNX voice stack.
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
rem Every working Python found (runtime\, system python, py) gets the
rem required Noah libraries so GUI, console and selftest all use matching deps.
rem Pip is allowed ONLY inside this repair bat, run by the owner's click.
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
rem %1 = Python command. Ensure pip, then verify/install all required Noah libs.
set "FIXED_ONE=1"
echo Checking libraries in %~1 ...
"%~1" -c "import sys, websockets, requests, PySide6, PySide6.QtWebEngineWidgets, psutil, mss, PIL, send2trash, sounddevice, numpy, docx, openpyxl, pptx, pypdf, fpdf, onnxruntime; assert sys.version_info < (3, 12) or __import__('blue_onnx')" >nul 2>&1
if not errorlevel 1 (
    echo Libraries OK in %~1 - PySide6 + QtWebEngineWidgets + core stack ready.
    exit /b 0
)
echo Libraries missing or incomplete in %~1 - installing (internet needed once)...
call :fixlibs_pip %~1
if not "%PIPOK%"=="1" (
    echo Could not prepare pip in %~1 - libraries NOT installed there.
    echo Install them manually: "%~1" -m pip install -r requirements.txt
    exit /b 0
)

rem 1) Core message bus + HTTP client first
"%~1" -c "import websockets, requests" >nul 2>&1
if errorlevel 1 (
    "%~1" -m pip install --disable-pip-version-check websockets requests
)
"%~1" -c "import websockets, requests" >nul 2>&1
if errorlevel 1 (
    echo INSTALL FAILED in %~1 - websockets/requests are NOT importable.
    echo Check the internet and run this file again. Noah needs them to
    echo answer questions. Send this window text to Noah.
) else (
    echo Libraries OK in %~1 - websockets, requests importable.
)

rem 2) PySide6 GUI + PySide6-Addons (QtWebEngineWidgets for 3D WebGL avatar)
"%~1" -c "import PySide6, PySide6.QtWebEngineWidgets" >nul 2>&1
if errorlevel 1 (
    echo Installing PySide6 and PySide6-Addons ^(QtWebEngine^) in %~1 ...
    "%~1" -m pip install --disable-pip-version-check "PySide6>=6.6" "PySide6-Addons>=6.6"
    "%~1" -c "import PySide6, PySide6.QtWebEngineWidgets" >nul 2>&1
    if errorlevel 1 (
        "%~1" -m pip install --disable-pip-version-check --upgrade "PySide6>=6.6" "PySide6-Addons>=6.6" >nul 2>&1
    )
)
"%~1" -c "import PySide6" >nul 2>&1
if errorlevel 1 (
    echo WARNING: PySide6 GUI library is missing in %~1.
) else (
    "%~1" -c "import PySide6.QtWebEngineWidgets" >nul 2>&1
    if errorlevel 1 (
        echo WARNING: PySide6-Addons / QtWebEngineWidgets is missing in %~1 - 3D avatar will use 2D sphere fallback.
    ) else (
        echo PySide6 + PySide6-Addons ^(QtWebEngineWidgets^) OK in %~1 - 3D WebGL avatar ready.
    )
)

rem 3) Remaining requirements (system tools, audio I/O, office documents)
"%~1" -c "import psutil, mss, PIL, send2trash, sounddevice, numpy, docx, openpyxl, pptx, pypdf, fpdf" >nul 2>&1
if errorlevel 1 (
    if exist "requirements.txt" (
        "%~1" -m pip install --disable-pip-version-check -r requirements.txt >nul 2>&1
    )
    "%~1" -c "import psutil, mss, PIL, send2trash, sounddevice, numpy, docx, openpyxl, pptx, pypdf, fpdf" >nul 2>&1
    if errorlevel 1 (
        "%~1" -m pip install --disable-pip-version-check psutil mss Pillow send2trash sounddevice numpy python-docx openpyxl python-pptx pypdf fpdf2 >nul 2>&1
    )
)

rem 4) Russian stress accents (optional) + ONNX voice runtime + Blue TTS v3
"%~1" -c "import ruaccent" >nul 2>&1
if errorlevel 1 (
    "%~1" -m pip install --disable-pip-version-check ruaccent >nul 2>&1
)
"%~1" -c "import ruaccent" >nul 2>&1
if errorlevel 1 (
    echo Note: ruaccent ^(Russian stress accents for voice^) is missing in %~1.
    echo Voice still works - stresses fall back to a built-in guess. Not fatal.
)

"%~1" -c "import onnxruntime" >nul 2>&1
if errorlevel 1 (
    "%~1" -m pip install --disable-pip-version-check onnxruntime >nul 2>&1
)
"%~1" -c "import onnxruntime" >nul 2>&1
if errorlevel 1 (
    echo WARNING: onnxruntime is missing in %~1 - GigaAM ears and Blue TTS
    echo voice will NOT work. Check the internet and run this file again.
) else (
    echo ONNX Runtime OK in %~1 - GigaAM ears ready.
)

"%~1" -c "import sys; raise SystemExit(0 if sys.version_info < (3, 12) else 1)" >nul 2>&1
if not errorlevel 1 (
    echo Blue TTS v3 shim active in %~1 ^(Python ^< 3.12^).
    exit /b 0
)
"%~1" -c "import blue_onnx" >nul 2>&1
if errorlevel 1 (
    "%~1" -m pip install --disable-pip-version-check blue-onnx >nul 2>&1
)
"%~1" -c "import blue_onnx" >nul 2>&1
if errorlevel 1 (
    echo WARNING: blue-onnx ^(Blue TTS v3 voice^) is missing in %~1.
    echo It needs Python 3.12+; Noah will have no voice until it is installed.
) else (
    echo Blue TTS v3 voice engine OK in %~1.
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
