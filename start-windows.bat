@echo off
cd /d "%~dp0"
title IPNexus
where python >nul 2>nul
if not errorlevel 1 goto runpy
where py >nul 2>nul
if errorlevel 1 goto nopython
py -3 server.py %*
goto done
:runpy
python server.py %*
goto done
:nopython
echo.
echo Python 3.9 or newer was not found.
echo Install it from https://www.python.org/downloads/
echo During setup, tick "Add python.exe to PATH".
echo.
pause
exit /b 1
:done
echo.
echo IPNexus has stopped.
pause
