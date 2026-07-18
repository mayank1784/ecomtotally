@echo off
title Jainco Tally XML Generator
rem Launcher: double-click to run. First run installs components (one-time),
rem then every run just starts the app and opens your browser.
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" goto :launch

echo ============================================================
echo   First-time setup - runs once, takes a few minutes.
echo ============================================================
echo.

rem Prefer the Python launcher pinned to 3.12, else fall back to "python".
set "PYLAUNCH=py -3.12"
where py >nul 2>nul || set "PYLAUNCH=python"

%PYLAUNCH% -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo ERROR: Could not create the Python environment.
  echo Install Python 3.12 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH", then run this again.
  echo.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo ERROR: Component install failed. Check your internet connection and retry.
  echo.
  pause
  exit /b 1
)
echo.
echo Setup complete.

:launch
echo.
echo Starting the app - a browser tab will open in a few seconds.
echo Keep THIS window open while you use the app. Close it to stop.
echo.
".venv\Scripts\python.exe" run_app.py
echo.
echo The app has stopped.
pause
