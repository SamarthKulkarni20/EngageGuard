@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The Studio Python environment is missing. Restore the project environments first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m EngageGuard_Host.launch
if errorlevel 1 pause
