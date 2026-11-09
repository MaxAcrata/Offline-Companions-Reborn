@echo off
setlocal
set "MARTIN_PYTHON=D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe"
set "MARTIN_VOICE=%~dp0MartinVoice"
set "MARTIN_AI=%~dp0MartinAI"
set "MARTINBRIDGE_CFG=%APPDATA%\r2modmanPlus-local\Valheim\profiles\New\BepInEx\config\Martin.Bridge.cfg"
if not exist "%MARTIN_PYTHON%" (
    echo ERROR: Verified Python environment was not found:
    echo "%MARTIN_PYTHON%"
    goto launch_error
)
if not exist "%MARTIN_VOICE%\martin_voice\gui.py" (
    echo ERROR: MartinVoice GUI files are missing. Keep this BAT in the project root.
    goto launch_error
)
if not exist "%MARTIN_VOICE%\martin_voice\gui_bootstrap.py" (
    echo ERROR: MartinVoice GUI startup files are incomplete.
    goto launch_error
)
if not exist "%MARTIN_VOICE%\config.json" (
    echo ERROR: MartinVoice config.json was not found.
    goto launch_error
)
if not exist "%MARTIN_AI%\martin_ai\__init__.py" (
    echo ERROR: MartinAI module was not found next to MartinVoice.
    goto launch_error
)
if not exist "%MARTINBRIDGE_CFG%" (
    echo ERROR: Martin.Bridge.cfg for the New game profile was not found:
    echo "%MARTINBRIDGE_CFG%"
    goto launch_error
)
cd /d "%MARTIN_VOICE%"
if errorlevel 1 (
    echo ERROR: Cannot open the MartinVoice directory.
    goto launch_error
)
set "PYTHONPATH=%MARTIN_VOICE%;%MARTIN_AI%;%PYTHONPATH%"
set "PYTHONIOENCODING=utf-8"
"%MARTIN_PYTHON%" -m martin_voice.gui
if errorlevel 1 goto launch_error
exit /b 0

:launch_error
echo MartinVoice GUI could not start. See MartinVoice\GUI_V1_1.md.
pause
exit /b 1
