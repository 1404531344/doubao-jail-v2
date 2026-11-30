@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [!] Python not found in PATH.
  echo     Install Python 3.9+ from https://www.python.org/downloads/ and tick "Add to PATH".
  pause
  exit /b 1
)

echo Starting Doubao jail v2 ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0jail2_on.ps1" %*

echo.
echo Done. Logs: jail2.log / launch2.log in this folder.
pause
