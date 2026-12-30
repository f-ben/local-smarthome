@echo off
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Bitte zuerst einrichten: powershell -ExecutionPolicy Bypass -File "%~dp0einrichten.ps1"
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0start.pyw"
