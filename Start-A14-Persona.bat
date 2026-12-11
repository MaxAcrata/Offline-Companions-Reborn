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
start "" "%MARTIN_PYTHONW%" -m martin_ai.unified_gui
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
