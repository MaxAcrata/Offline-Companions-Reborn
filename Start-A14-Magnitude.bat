@echo off
setlocal
if not defined MARTIN_PYTHONW set "MARTIN_PYTHONW=D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\pythonw.exe"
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
  echo Magnitude CLI not found. See https://magnitude.dev/download
  pause
  exit /b 1
)
curl -fsS -m 2 -o nul http://127.0.0.1:10100/inference/v1/models 2>nul
if errorlevel 1 (
  magnitude serve --help >nul 2>&1
  if errorlevel 1 (
    echo Magnitude backend is unavailable. See https://magnitude.dev/download
    pause
    exit /b 1
  )
  start "Magnitude serve" /min magnitude serve
)
set "MARTIN_START_ENGINE=magnitude"
start "" "%MARTIN_PYTHONW%" -m martin_ai.unified_gui
if errorlevel 1 (
  pause
  exit /b 1
)
endlocal
