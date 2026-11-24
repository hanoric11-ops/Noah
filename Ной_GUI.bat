@echo off
chcp 65001 >nul
title Ной
rem v0.29.1: выбор рабочего Питона + автопочинка среды. Раньше батник брал
rem только системный python — без него Ной не запускался вовсе; теперь
rem проверяет runtime\python.exe, системный python и py, а сломанную среду
rem чинит через Ной_Починка_Питона.bat (интернет нужен один раз).
set "PYTHONHOME="
set "PYTHONPATH="
set "PROJ="
if exist "%~dp0noah\" set "PROJ=%~dp0"
if not defined PROJ if exist "C:\models\Noah\Noah\noah\" set "PROJ=C:\models\Noah\Noah\"
if not defined PROJ if exist "C:\models\Noah\noah\" set "PROJ=C:\models\Noah\"
if not defined PROJ set "PROJ=%~dp0"
cd /d "%PROJ%"
set "PYEXE="
call :pickpython
if not defined PYEXE (
    echo Среда Питона сломана — пробую починку ^(интернет нужен один раз^)...
    call "Ной_Починка_Питона.bat" silent
    call :pickpython
)
if not defined PYEXE (
    echo Рабочий Питон не найден — запустите Ной_Починка_Питона.bat двойным кликом.
    pause
    exit /b 1
)
"%PYEXE%" run_noah.py
if errorlevel 1 pause
goto :eof

:pickpython
if exist "runtime\python.exe" (
    "runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PYEXE=runtime\python.exe"
)
if not defined PYEXE python -c "import encodings" >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE py -c "import encodings" >nul 2>&1 && set "PYEXE=py"
exit /b 0
