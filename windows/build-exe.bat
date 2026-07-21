@echo off
title Build ecomSetu.exe
rem Builds a standalone ecomSetu.exe (a folder in dist\). Run on Windows AFTER
rem you've launched ecomSetu.bat once (so the environment exists).
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
  echo Please run windows\ecomSetu.bat once first to set up the environment.
  pause
  exit /b 1
)

echo Installing PyInstaller...
".venv\Scripts\python.exe" -m pip install pyinstaller
echo.
echo Building (this can take several minutes)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm windows\ecomsetu.spec
if errorlevel 1 (
  echo.
  echo Build failed. See the messages above.
  pause
  exit /b 1
)
echo.
echo ============================================================
echo   Done. Your app is here:
echo     dist\ecomSetu\ecomSetu.exe
echo   Copy the whole "dist\ecomSetu" folder anywhere and run
echo   ecomSetu.exe. Right-click it -^> Send to -^> Desktop
echo   to make a shortcut.
echo ============================================================
pause
