@echo off
title Noah - console mode
rem ASCII-only launcher. Reason: the old bat had Russian text saved as UTF-8,
rem but cmd.exe reads bat files in the OEM codepage (CP866 on Russian Windows),
rem so lines fell apart into garbage commands ("ho", fragments of words).
rem Pure ASCII works in every codepage. Project folder = this bat's folder.
rem No hardcoded old paths (they made data and reports land in the old copy).
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
echo Noah folder: %~dp0
if not exist "noah\__init__.py" goto nopackage
set "PYEXE="
call :pick_basic
if defined PYEXE goto run
echo Python environment is broken - trying auto-repair (internet needed once)...
call "%~dp0Noah_FixPython.bat" silent
call :pick_basic
if defined PYEXE goto run
echo.
echo Working Python not found. Double-click Noah_FixPython.bat first,
echo then send the text of this window to Noah in the chat.
pause
exit /b 1

:run
echo Python: %PYEXE%
"%PYEXE%" run_noah.py --console
pause
goto :eof

:nopackage
echo ERROR: noah\ package not found next to this bat.
echo This project copy is incomplete or outdated, so Noah cannot start here.
echo Fix 1: open this folder, right-click in empty space - "Git Bash Here" - run: git pull
echo Fix 2: or download fresh ZIP on GitHub (Code - Download ZIP) and unpack it over this folder.
pause
exit /b 1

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
