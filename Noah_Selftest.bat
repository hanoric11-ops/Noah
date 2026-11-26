@echo off
title Noah - Mind self-test
rem ASCII-only launcher. The old bat had Russian text saved as UTF-8 and
rem cmd.exe in OEM codepage broke its lines apart. Report name is now ASCII
rem (noah_report.txt) so it opens correctly in any Windows codepage.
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
call :fail_report
goto openreport

:run
echo Python: %PYEXE%
echo Checking Noah Mind (memory, self-development, modules)...
echo No network, no microphone, no code changes.
echo.
"%PYEXE%" "noah\mind\selftest.py" --report "noah_report.txt"
if not exist "noah_report.txt" call :fail_report_run

:openreport
if exist "noah_report.txt" (
    start "" notepad "noah_report.txt"
) else (
    echo Report was not created - copy the error text from this window
    echo and send it to Noah in the chat.
    pause
)
goto :eof

:nopackage
echo ERROR: noah\ package not found next to this bat - the project copy
echo is incomplete or outdated.
echo Fix 1: right-click in this folder - "Git Bash Here" - run: git pull
echo Fix 2: or unpack a fresh GitHub ZIP over this folder with replacement.
> "noah_report.txt" echo MIND SELF-TEST DID NOT RUN - no noah\ package next to this bat.
>> "noah_report.txt" echo Python is fine, but noah\__init__.py is missing nearby -
>> "noah_report.txt" echo the local project copy is outdated or unpacked incompletely.
>> "noah_report.txt" echo Fix: git pull in this folder, or unpack a fresh GitHub ZIP
>> "noah_report.txt" echo over this folder with replacement.
>> "noah_report.txt" echo Send this file to Noah in the chat.
goto openreport

:fail_report
> "noah_report.txt" echo MIND SELF-TEST DID NOT RUN - Noah Python environment is broken.
>> "noah_report.txt" echo Checked runtime\python.exe, system python, py - none loads
>> "noah_report.txt" echo the standard library (ModuleNotFoundError: encodings).
>> "noah_report.txt" echo Auto-repair (Noah_FixPython.bat) did not help either.
>> "noah_report.txt" echo.
>> "noah_report.txt" echo How to fix manually:
>> "noah_report.txt" echo   1) double-click Noah_FixPython.bat - full instructions inside;
>> "noah_report.txt" echo   2) or download https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
>> "noah_report.txt" echo      take python312.zip out of it and put it into runtime\ next to python.exe;
>> "noah_report.txt" echo   3) check runtime\python312._pth - it must contain these lines:
>> "noah_report.txt" echo      python312.zip / . / .. / Lib / Lib\site-packages / import site
>> "noah_report.txt" echo   4) or install normal Python 3.10+ from python.org - Noah finds it himself.
>> "noah_report.txt" echo.
>> "noah_report.txt" echo Send this file to Noah in the chat.
exit /b 0

:fail_report_run
> "noah_report.txt" echo MIND SELF-TEST DID NOT RUN - Python crashed before writing the report.
>> "noah_report.txt" echo Tried to run noah\mind\selftest.py with %PYEXE%.
>> "noah_report.txt" echo Likely: antivirus stopped Python, runtime\ is damaged,
>> "noah_report.txt" echo or the project copy misses files.
>> "noah_report.txt" echo Fix: 1 run Noah_FixPython.bat and retry; 2 unpack a fresh project copy over the old one.
>> "noah_report.txt" echo.
>> "noah_report.txt" echo Send the error text from this window to Noah in the chat.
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
