@echo off
rem Compatibility bridge: the launcher was renamed to Noah.bat.
if not exist "%~dp0Noah.bat" echo Launcher Noah.bat not found - run: git pull
if not exist "%~dp0Noah.bat" pause
call "%~dp0Noah.bat" %*
