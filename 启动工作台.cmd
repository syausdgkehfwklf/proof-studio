@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if /I "%~1"=="--no-browser" (
  ".venv\Scripts\python.exe" -X utf8 run.py --no-browser
) else (
  ".venv\Scripts\python.exe" -X utf8 run.py
)
if errorlevel 1 pause
