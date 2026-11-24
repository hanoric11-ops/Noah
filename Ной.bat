@echo off
chcp 65001 >nul
title Ной — консольный режим
rem v0.29.1: выбор рабочего Питона + автопочинка среды. Раньше батник брал
rem системный python и ломался о чужие PYTHONHOME/PYTHONPATH; теперь сразу
rem гасит их, ищет папку проекта и, если среда сломана (ошибка «encodings»),
rem вызывает Ной_Починка_Питона.bat — интернет нужен один раз.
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
    echo.
    echo Рабочий Питон не найден. Запустите двойным кликом Ной_Починка_Питона.bat
    echo и пришлите Ною в чат текст этого окна.
    pause
    exit /b 1
)
echo Питон: %PYEXE%
"%PYEXE%" run_noah.py --console
pause
goto :eof

:pickpython
if exist "runtime\python.exe" (
    "runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PYEXE=runtime\python.exe"
)
if not defined PYEXE python -c "import encodings" >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE py -c "import encodings" >nul 2>&1 && set "PYEXE=py"
exit /b 0
