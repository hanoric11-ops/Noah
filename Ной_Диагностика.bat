@echo off
rem Compatibility bridge: the launcher was renamed to Noah_VoiceDiag.bat.
if not exist "%~dp0Noah_VoiceDiag.bat" echo Launcher Noah_VoiceDiag.bat not found - run: git pull
if not exist "%~dp0Noah_VoiceDiag.bat" pause
call "%~dp0Noah_VoiceDiag.bat" %*
