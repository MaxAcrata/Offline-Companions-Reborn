@echo off
rem Только распознавание речи (как Этап 2): PTT - запись - [STT] без ответа LLM/TTS.
rem Работает без API-ключа и без голосов Piper.
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice --mode stt %*
endlocal
