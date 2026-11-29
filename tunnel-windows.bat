@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.9+ or use py -3.
  pause
  exit /b 1
)
python tunnel.py %*
echo.
pause
