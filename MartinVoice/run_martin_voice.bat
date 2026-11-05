@echo off
rem Старт по config.json (варианты ответа: см. run_voice_reply / run_text_reply / run_stt_only)
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice %*
endlocal
