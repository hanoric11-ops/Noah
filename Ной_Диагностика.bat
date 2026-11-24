@echo off
chcp 65001 >nul
title Ной — диагностика голоса
cd /d "%~dp0"
set "PYTHONHOME="
set "PYTHONPATH="

set "PYEXE="
call :pickpython
if not defined PYEXE (
    echo Среда Питона Ной сломана — пробую починку ^(интернет нужен один раз^)...
    call "Ной_Починка_Питона.bat" silent
    call :pickpython
)
if not defined PYEXE (
    call :fail_report
    goto openreport
)

echo Питон: %PYEXE%
echo Открываю окно диагностики голоса Ной...
"%PYEXE%" check_voice.py --gui
if errorlevel 1 (
    echo.
    echo Окно недоступно — запускаю консольный режим...
    "%PYEXE%" check_voice.py
    echo.
    pause
)

:openreport
if exist "voice_report.txt" (
    start "" notepad "voice_report.txt"
) else (
    echo Отчёт не создался — запишите текст ошибки и пришлите Ною в чат.
    pause
)
goto :eof

:pickpython
if exist "runtime\python.exe" (
    "runtime\python.exe" -c "import encodings" >nul 2>&1 && set "PYEXE=runtime\python.exe"
)
if not defined PYEXE python -c "import encodings" >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE py -c "import encodings" >nul 2>&1 && set "PYEXE=py"
exit /b 0

:fail_report
> "voice_report.txt" echo ДИАГНОСТИКА ГОЛОСА НЕ СОСТОЯЛАСЬ — среда Питона Ной сломана.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Что делал: проверил runtime\python.exe, системный python, py —
>> "voice_report.txt" echo ни один не загружает стандартную библиотеку (ModuleNotFoundError: encodings).
>> "voice_report.txt" echo Автопочинка (Ной_Починка_Питона.bat) тоже не сработала.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Как починить вручную:
>> "voice_report.txt" echo   1) запустите Ной_Починка_Питона.bat двойным кликом — там полная инструкция;
>> "voice_report.txt" echo   2) либо скачайте https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip,
>> "voice_report.txt" echo      достаньте из архива файл python312.zip и положите в папку runtime\ рядом с python.exe;
>> "voice_report.txt" echo   3) проверьте файл runtime\python312._pth — в нём должны быть строки:
>> "voice_report.txt" echo      python312.zip / . / Lib / Lib\site-packages / import site
>> "voice_report.txt" echo   4) либо установите обычный Питон 3.10+ с python.org — Ной сам его найдёт.
>> "voice_report.txt" echo.
>> "voice_report.txt" echo Пришлите этот файл Ною в чат — продолжим починку вместе.
exit /b 0
