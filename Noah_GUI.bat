@echo off
title Noah - GUI
rem ASCII-only launcher. Reason: the old bat had Russian text saved as UTF-8,
rem cmd.exe read it in OEM codepage and lines fell apart into garbage
rem commands ("ho", quote fragments, broken file names). Pure ASCII works
rem in every codepage. Project folder = this bat's folder only - no hardcoded
rem old paths (they made data and reports land in the old copy).
rem Candidate Pythons are probed for PySide6 + QtWebEngineWidgets first (full
rem panel + 3D WebGL avatar), then PySide6 (2D sphere fallback), then legacy
rem tkinter, and finally any working Python (falls back to console mode).
rem v0.29.4: when run_noah.py exits with an error, the window points to
rem data\crash\ - the newest crash_*.log explains the reason.
rem v0.29.5: every step is appended to data\boot_log.txt (folder, version,
rem chosen python, exit code) - a trace for failures that happen BEFORE
rem Python prints anything. The window also shows the version number, so
rem it is visible which copy is actually running.
rem v0.29.7: the exit-code line is written with the redirection FIRST
rem (">>log echo ..."): a digit standing right before ">>" was eaten by
rem cmd.exe as a file-handle number, so the log showed "exit code: " with
rem no number at all.
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
if not exist "data" mkdir "data" >nul 2>&1
set "BOOTLOG=%~dp0data\boot_log.txt"
for %%A in ("%BOOTLOG%") do if exist "%%~A" if %%~zA GTR 200000 del "%%~A" >nul 2>&1
echo.>>"%BOOTLOG%"
echo [%date% %time%] === Noah_GUI.bat start ===>>"%BOOTLOG%"
echo [%date% %time%] folder: %~dp0>>"%BOOTLOG%"
set "NOAH_VER=unknown"
rem v0.36.1: VERSION.txt now holds ONLY the number (one line). The old
rem file started with "# -*- coding: utf-8 -*-", and "set /p" read THAT
rem line - the window printed "Noah version: # -*- coding: utf-8 -*-".
rem Read the first line that starts with a digit.
if exist "VERSION.txt" for /f "usebackq delims=" %%V in (`findstr /r /c:"^[0-9]" "VERSION.txt"`) do if "%NOAH_VER%"=="unknown" set "NOAH_VER=%%V"
rem Fallback: no usable line in VERSION.txt - take it from the code.
if "%NOAH_VER%"=="unknown" for /f "tokens=3" %%V in ('findstr /c:"__version__ =" noah\__init__.py') do set "NOAH_VER=%%~V"
if "%NOAH_VER%"=="unknown" set "NOAH_VER=?"
echo Noah folder: %~dp0
echo Noah version: %NOAH_VER%
echo [%date% %time%] version: %NOAH_VER%>>"%BOOTLOG%"
rem Prefer the packaged GUI executable when this checkout has been built.
rem The source-Python path below remains a developer fallback only.
set "NOAH_EXE="
if exist "%~dp0dist\Noah\Noah.exe" set "NOAH_EXE=%~dp0dist\Noah\Noah.exe"
if not defined NOAH_EXE if exist "%~dp0Noah.exe" set "NOAH_EXE=%~dp0Noah.exe"
if defined NOAH_EXE goto run_exe
if not exist "noah\__init__.py" goto nopackage
set "PYEXE="
call :pick_tk
if defined PYEXE goto run
rem No GUI Python found - take any working one.
call :pick_basic
if defined PYEXE goto run
echo [%date% %time%] result: working Python not found>>"%BOOTLOG%"
echo.
echo Working Python not found. Double-click Noah_FixPython.bat first,
echo then send the text of this window to Noah in the chat.
pause
exit /b 1

:run_exe
echo Noah GUI executable: %NOAH_EXE%
echo [%date% %time%] exe: %NOAH_EXE%>>"%BOOTLOG%"
"%NOAH_EXE%"
set "RC=%ERRORLEVEL%"
>>"%BOOTLOG%" echo [%date% %time%] Noah.exe exit code: %RC%
if not "%RC%"=="0" goto failed
goto :eof

:run
echo Python: %PYEXE%
echo [%date% %time%] python: %PYEXE%>>"%BOOTLOG%"
"%PYEXE%" run_noah.py
set "RC=%ERRORLEVEL%"
>>"%BOOTLOG%" echo [%date% %time%] run_noah.py exit code: %RC%
if not "%RC%"=="0" goto failed
goto :eof

:failed
echo.
echo Noah exited with an error. Look into the data\crash\ folder next to
echo this bat - the newest crash_*.log file explains the reason.
echo Send that file to Noah in the chat.
pause
goto :eof

:nopackage
echo [%date% %time%] result: noah package missing>>"%BOOTLOG%"
echo ERROR: noah\ package not found next to this bat.
echo This project copy is incomplete or outdated, so Noah cannot start here.
echo Fix 1: open this folder, right-click in empty space - "Git Bash Here" - run: git pull
echo Fix 2: or download fresh ZIP on GitHub (Code - Download ZIP) and unpack it over this folder.
pause
exit /b 1

:pick_tk
set "PYEXE="
if not exist "runtime\python.exe" goto tk_we_sys
"runtime\python.exe" -c "import PySide6, PySide6.QtWebEngineWidgets" >nul 2>&1
if errorlevel 1 goto tk_we_sys
set "PYEXE=runtime\python.exe"
exit /b 0
:tk_we_sys
python -c "import PySide6, PySide6.QtWebEngineWidgets" >nul 2>&1
if errorlevel 1 goto tk_we_py
set "PYEXE=python"
exit /b 0
:tk_we_py
py -c "import PySide6, PySide6.QtWebEngineWidgets" >nul 2>&1
if errorlevel 1 goto tk_ps_rt
set "PYEXE=py"
exit /b 0
:tk_ps_rt
if not exist "runtime\python.exe" goto tk_ps_sys
"runtime\python.exe" -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_ps_sys
set "PYEXE=runtime\python.exe"
exit /b 0
:tk_ps_sys
python -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_ps_py
set "PYEXE=python"
exit /b 0
:tk_ps_py
py -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_rt
set "PYEXE=py"
exit /b 0
:tk_rt
if not exist "runtime\python.exe" goto tk_sys
"runtime\python.exe" -c "import tkinter" >nul 2>&1
if errorlevel 1 goto tk_sys
set "PYEXE=runtime\python.exe"
exit /b 0
:tk_sys
python -c "import tkinter" >nul 2>&1
if errorlevel 1 goto tk_py
set "PYEXE=python"
exit /b 0
:tk_py
py -c "import tkinter" >nul 2>&1
if errorlevel 1 exit /b 0
set "PYEXE=py"
exit /b 0

:pick_basic
set "PYEXE="
if not exist "runtime\python.exe" goto pb_sys
"runtime\python.exe" -c "import encodings" >nul 2>&1
if errorlevel 1 goto pb_sys
set "PYEXE=runtime\python.exe"
exit /b 0
:pb_sys
python -c "import encodings" >nul 2>&1
if errorlevel 1 goto pb_py
set "PYEXE=python"
exit /b 0
:pb_py
py -c "import encodings" >nul 2>&1
if errorlevel 1 exit /b 0
set "PYEXE=py"
exit /b 0
