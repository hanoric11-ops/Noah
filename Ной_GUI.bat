@echo off
rem Compatibility bridge: the launcher was renamed to Noah_GUI.bat.
if not exist "%~dp0Noah_GUI.bat" echo Launcher Noah_GUI.bat not found - run: git pull
if not exist "%~dp0Noah_GUI.bat" pause
call "%~dp0Noah_GUI.bat" %*
