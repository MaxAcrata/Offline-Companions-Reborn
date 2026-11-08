@echo off
setlocal
cd /d "%~dp0MartinVoice"
set "MARTIN_PYTHON=%~dp0MartinVoice\.venv\Scripts\python.exe"
if not exist "%MARTIN_PYTHON%" set "MARTIN_PYTHON=%~dp0..\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe"
if not exist "%MARTIN_PYTHON%" (
    echo MartinVoice Python environment was not found.
    echo See MartinVoice\GUI_V1_1.md for setup instructions.
    pause
    exit /b 1
)
set "PYTHONPATH=%~dp0MartinVoice;%~dp0MartinAI;%PYTHONPATH%"
set "PYTHONIOENCODING=utf-8"
"%MARTIN_PYTHON%" -m martin_voice.gui
if errorlevel 1 pause
endlocal
