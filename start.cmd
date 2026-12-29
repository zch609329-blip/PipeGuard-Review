@echo off
setlocal
cd /d "%~dp0"
py -3.13 -V >nul 2>&1
if errorlevel 1 (
  python -B install.py %*
) else (
  py -3.13 -B install.py %*
)
if errorlevel 1 (
  echo PipeGuard setup or startup failed. See messages above.
  pause
  exit /b 1
)
