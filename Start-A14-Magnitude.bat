@echo off
setlocal
set "MARTIN_PYTHONW=D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\pythonw.exe"
if not exist "%MARTIN_PYTHONW%" (
  echo Verified Python GUI environment not found.
  pause
  exit /b 1
)
cd /d "%~dp0MartinAI"
if errorlevel 1 exit /b 1
set "PYTHONPATH=%CD%"
set "PYTHONIOENCODING=utf-8"
where magnitude >nul 2>&1
if errorlevel 1 (
  echo Magnitude CLI not found. Install it in PowerShell: irm https://magnitude.dev/install.ps1 ^| iex
  pause
  exit /b 1
)
curl -s -m 2 -o nul http://127.0.0.1:10100/health
if errorlevel 1 start "Magnitude serve" /min magnitude serve
start "" "%MARTIN_PYTHONW%" -m martin_ai.unified_gui
if errorlevel 1 (
  pause
  exit /b 1
)
endlocal
