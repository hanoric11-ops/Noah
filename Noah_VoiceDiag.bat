@echo off
title Noah - voice diagnostics
rem ASCII-only launcher (the old bat had Russian text saved as UTF-8 and
rem cmd.exe in OEM codepage broke its lines apart).
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
echo Noah folder: %~dp0
if not exist "noah\__init__.py" goto nopackage
set "PYEXE="
call :pick_tk
if defined PYEXE goto run
rem No tkinter - any working python; check_voice.py falls back to console.
call :pick_basic
if defined PYEXE goto run
call :fail_report
goto openreport

:run
echo Python: %PYEXE%
echo Opening Noah voice diagnostics window...
"%PYEXE%" check_voice.py --gui
if errorlevel 1 (
    echo.
    echo GUI window not available - starting console mode...
    "%PYEXE%" check_voice.py
    echo.
    pause
)

:openreport
if exist "voice_report.txt" (
    start "" notepad "voice_report.txt"
) else (
    echo Report was not created - copy the error text from this window
    echo and send it to Noah in the chat.
    pause
)
goto :eof

:nopackage
echo ERROR: noah\ package not found next to this bat - project copy incomplete.
echo Fix: git pull in this folder, or unpack a fresh GitHub ZIP over it.
pause
goto :eof

:fail_report
> "voice_report.txt" echo VOICE DIAGNOSTICS DID NOT RUN - Noah Python environment is broken.
>> "voice_report.txt" echo Checked runtime\python.exe, system python, py - none loads
>> "voice_report.txt" echo the standard library (ModuleNotFoundError: encodings).
>> "voice_report.txt" echo Auto-repair (Noah_FixPython.bat) did not help either.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo How to fix manually:
>> "voice_report.txt" echo   1) double-click Noah_FixPython.bat - full instructions inside;
>> "voice_report.txt" echo   2) or download https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
>> "voice_report.txt" echo      take python312.zip out of it and put it into runtime\ next to python.exe;
>> "voice_report.txt" echo   3) check runtime\python312._pth - it must contain:
>> "voice_report.txt" echo      python312.zip / . / .. / Lib / Lib\site-packages / import site
>> "voice_report.txt" echo   4) or install normal Python 3.10+ from python.org - Noah finds it himself.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Send this file to Noah in the chat.
exit /b 0

:pick_tk
set "PYEXE="
if not exist "runtime\python.exe" goto tk_sys
"runtime\python.exe" -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_sys_alt
set "PYEXE=runtime\python.exe"
exit /b 0
:tk_sys_alt
"runtime\python.exe" -c "import tkinter" >nul 2>&1
if errorlevel 1 goto tk_sys
set "PYEXE=runtime\python.exe"
exit /b 0
:tk_sys
python -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_sys2
set "PYEXE=python"
exit /b 0
:tk_sys2
python -c "import tkinter" >nul 2>&1
if errorlevel 1 goto tk_py
set "PYEXE=python"
exit /b 0
:tk_py
py -c "import PySide6" >nul 2>&1
if errorlevel 1 goto tk_py2
set "PYEXE=py"
exit /b 0
:tk_py2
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
