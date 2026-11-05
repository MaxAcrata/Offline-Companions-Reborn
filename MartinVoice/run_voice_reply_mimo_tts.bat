@echo off
rem Голосовой ответ: STT + реальный LLM + TTS MiMo-V2.5-TTS (облако, ТЕСТ).
rem Требуется: config.json llm_base_url (корень https://api.mimo.mi.com)
rem и env MARTIN_VOICE_API_KEY. Озвучка идёт через MiMo TTS API (сейчас free).
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice --mode voice --tts mimo %*
endlocal
