@echo off
title Noah - panel quick fix (v0.36.2)
rem ASCII-only launcher. Fixes the two GUI crashes on startup:
rem   1) ValueError: 'PySide6.QtGui.QPixmap.fill' called with wrong argument
rem      values ... noah\ui\icons.py, line 137, in qicon
rem      (Qt 6.7+ dropped QPixmap.fill(QByteArray));
rem   2) TypeError: sequence item 0: expected str instance, tuple found
rem      ... noah\ui\panel.py, line 4409, in _settings_page
rem      (host whitelist tuples were joined as strings).
rem Both killed the panel inside Panel.__init__, so the window never opened
rem and the owner saw only "FATAL: Noah.exe startup". fix_panel.py fixes
rem both places (only the ones still old), backs them up as *.bak_...
rem checks the result by compiling and rolls back on any failure.
rem Run this bat ONCE, then start Noah_GUI.bat as usual.
set "PYTHONHOME="
set "PYTHONPATH="
cd /d "%~dp0"
if not exist "noah\ui\icons.py" goto nofile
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
echo Patching noah\ui\icons.py and noah\ui\panel.py (backup + compile check + rollback)...
"%PYEXE%" fix_panel.py
echo.
if exist "panel_patch_report.txt" start "" notepad "panel_patch_report.txt"
echo Now start Noah with Noah_GUI.bat.
pause
exit /b 0

:nofile
echo ERROR: noah\ui\icons.py not found next to this bat.
echo Copy ALL files from the fix package into the Noah folder
echo (the folder that contains noah\ui\icons.py and Noah_GUI.bat),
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
