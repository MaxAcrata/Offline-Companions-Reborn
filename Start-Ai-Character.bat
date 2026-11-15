@echo off
setlocal
set "MARTIN_PYTHON=D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe"
set "MARTIN_AI=%~dp0MartinAI"
if not exist "%MARTIN_PYTHON%" (
  echo Verified Python environment not found.
  pause
  exit /b 1
)
if not exist "%MARTIN_AI%\martin_ai\character_launcher.py" (
  echo A7 files not found next to this launcher.
  pause
  exit /b 1
)
cd /d "%MARTIN_AI%"
if errorlevel 1 exit /b 1
set "PYTHONPATH=%MARTIN_AI%"
set "PYTHONIOENCODING=utf-8"
"%MARTIN_PYTHON%" -m martin_ai.character_launcher
if errorlevel 1 (
  echo A7 could not start. See the message above; no data was reset.
  pause
  exit /b 1
)
exit /b 0
