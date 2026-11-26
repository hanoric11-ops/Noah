@echo off
rem Compatibility bridge: the launcher was renamed to Noah_FixPython.bat.
if not exist "%~dp0Noah_FixPython.bat" echo Launcher Noah_FixPython.bat not found - run: git pull
if not exist "%~dp0Noah_FixPython.bat" pause
call "%~dp0Noah_FixPython.bat" %*
