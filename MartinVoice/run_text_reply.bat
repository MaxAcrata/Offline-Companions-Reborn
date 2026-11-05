@echo off
rem Текстовый ответ: STT + LLM, БЕЗ озвучки (печатает [LLM] в консоль)
rem Полезно, если TTS не нужен / нет голосов Piper / тестируется только LLM.
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice --mode text %*
endlocal
