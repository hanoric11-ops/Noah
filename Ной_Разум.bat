@echo off
chcp 65001 >nul
title Ной — проверка Разума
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
echo Проверяю Разум Ной (память, саморазвитие, модули)...
echo Без сети, без микрофона, без изменений кода.
echo.
"%PYEXE%" -m noah.mind.selftest --report "Разум_отчёт.txt"

:openreport
if exist "Разум_отчёт.txt" (
    start "" notepad "Разум_отчёт.txt"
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
> "Разум_отчёт.txt" echo ПРОВЕРКА РАЗУМА НЕ СОСТОЯЛАСЬ — среда Питона Ной сломана.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Что делал: проверил runtime\python.exe, системный python, py —
>> "Разум_отчёт.txt" echo ни один не загружает стандартную библиотеку (ModuleNotFoundError: encodings).
>> "Разум_отчёт.txt" echo Автопочинка (Ной_Починка_Питона.bat) тоже не сработала:
>> "Разум_отчёт.txt" echo нет сети, антивирус блокирует python.org, или архив не распаковался.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Как починить вручную:
>> "Разум_отчёт.txt" echo   1) запустите Ной_Починка_Питона.bat двойным кликом — там полная инструкция;
>> "Разум_отчёт.txt" echo   2) либо скачайте https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip,
>> "Разум_отчёт.txt" echo      достаньте из архива файл python312.zip и положите в папку runtime\ рядом с python.exe;
>> "Разум_отчёт.txt" echo   3) проверьте файл runtime\python312._pth — в нём должны быть строки:
>> "Разум_отчёт.txt" echo      python312.zip / . / Lib / Lib\site-packages / import site
>> "Разум_отчёт.txt" echo   4) либо установите обычный Питон 3.10+ с python.org — Ной сам его найдёт.
>> "Разум_отчёт.txt" echo.
>> "Разум_отчёт.txt" echo Пришлите этот файл Ною в чат — продолжим починку вместе.
exit /b 0
