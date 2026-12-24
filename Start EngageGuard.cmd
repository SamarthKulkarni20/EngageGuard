@echo off
setlocal
cd /d "%~dp0"
for %%V in (.venv .venv-livekit .venv-geometry) do (
  if not exist "%%V\Scripts\python.exe" (
    echo Required Python environment "%%V" is missing. Restore the project environments first.
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m EngageGuard_Host.launch
if errorlevel 1 pause
