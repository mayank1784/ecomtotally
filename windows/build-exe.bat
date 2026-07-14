@echo off
title Build JaincoTally.exe
rem Builds a standalone JaincoTally.exe (a folder in dist\). Run on Windows AFTER
rem you've launched JaincoTally.bat once (so the environment exists).
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
  echo Please run windows\JaincoTally.bat once first to set up the environment.
  pause
  exit /b 1
)

echo Installing PyInstaller...
".venv\Scripts\python.exe" -m pip install pyinstaller
echo.
echo Building (this can take several minutes)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm windows\jainco.spec
if errorlevel 1 (
  echo.
  echo Build failed. See the messages above.
  pause
  exit /b 1
)
echo.
echo ============================================================
echo   Done. Your app is here:
echo     dist\JaincoTally\JaincoTally.exe
echo   Copy the whole "dist\JaincoTally" folder anywhere and run
echo   JaincoTally.exe. Right-click it -^> Send to -^> Desktop
echo   to make a shortcut.
echo ============================================================
pause
