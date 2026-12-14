@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Erst setup.ps1 ausfuehren: Rechtsklick - Mit PowerShell ausfuehren
  pause
  exit /b 1
)
call npm start
