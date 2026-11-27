@echo off
title Noah - panel quick fix (v0.29.5)
rem ASCII-only launcher. Fixes the GUI crash "UnboundLocalError: local
rem variable 'name' referenced before assignment" in noah\ui\panel.py
rem (function _update_know_chips, near line 2679) which happens when the
rem user name in the profile is empty. fix_panel.py inserts safe default
rem values, makes a backup panel.py.bak_..., checks the result by
rem compiling and rolls back automatically on any failure.
rem Run this bat ONCE, then start Noah_GUI.bat as usual.
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
if not exist "noah\ui\panel.py" goto nofile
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
echo Patching noah\ui\panel.py (backup + compile check + auto-rollback)...
"%PYEXE%" fix_panel.py
echo.
if exist "panel_patch_report.txt" start "" notepad "panel_patch_report.txt"
echo Now start Noah with Noah_GUI.bat.
pause
exit /b 0

:nofile
echo ERROR: noah\ui\panel.py not found next to this bat.
echo Copy ALL files from the fix package into the Noah folder
echo (the folder that contains noah\ui\panel.py and Noah_GUI.bat),
echo then run this bat again.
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
