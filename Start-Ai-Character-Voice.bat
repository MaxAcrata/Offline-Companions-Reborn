@echo off
setlocal
set "MARTIN_PYTHON=D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe"
if not exist "%MARTIN_PYTHON%" (
  echo Verified Python environment not found.
  pause
  exit /b 1
)
cd /d "%~dp0MartinAI"
if errorlevel 1 exit /b 1
set "PYTHONPATH=%CD%"
set "PYTHONIOENCODING=utf-8"
"%MARTIN_PYTHON%" -m martin_ai.dialogue_gui
if errorlevel 1 pause