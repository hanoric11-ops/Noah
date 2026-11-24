@echo off
cd /d "%~dp0..\..\models\Noah"
if not exist "C:\models\Noah\" (
  cd "C:\models" & cd Noah 2>nul
)
python run_noah.py --console
pause
