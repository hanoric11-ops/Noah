@echo off
rem Compatibility bridge: the launcher was renamed to Noah_Selftest.bat.
if not exist "%~dp0Noah_Selftest.bat" echo Launcher Noah_Selftest.bat not found - run: git pull
if not exist "%~dp0Noah_Selftest.bat" pause
call "%~dp0Noah_Selftest.bat" %*
