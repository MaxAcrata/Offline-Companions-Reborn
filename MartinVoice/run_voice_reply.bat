@echo off
rem Голосовой ответ: STT + LLM + озвучка Piper (полный режим Stage 3)
rem Требуется llm_base_url в config.json и env MARTIN_VOICE_API_KEY.
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice --mode voice %*
endlocal
