@echo off
chcp 65001 >nul
title Ной — проверка Разума
cd /d "%~dp0"

set "PYEXE=runtime\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

echo Проверяю Разум Ной (память, саморазвитие, модули)...
echo Без сети, без микрофона, без изменений кода.
echo.

"%PYEXE%" -m noah.mind.selftest --report "Разум_отчёт.txt"

if exist "Разум_отчёт.txt" (
    start "" notepad "Разум_отчёт.txt"
) else (
    echo Отчёт не создался — запишите текст ошибки и пришлите Ною в чат.
    pause
)
