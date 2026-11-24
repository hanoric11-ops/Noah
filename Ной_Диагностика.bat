@echo off
chcp 65001 >nul
title Ной - диагностика голоса
cd /d "%~dp0"
if exist "runtime\python.exe" (set PY=runtime\python.exe) else (set PY=python)
echo Открываю окно диагностики голоса Ной...
"%PY%" check_voice.py --gui
if errorlevel 1 (
  echo.
  echo Окно недоступно - запускаю консольный режим...
  "%PY%" check_voice.py
  pause
)
