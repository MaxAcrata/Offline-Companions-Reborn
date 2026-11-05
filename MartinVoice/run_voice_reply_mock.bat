@echo off
rem Проверка ПОЛНОЙ цепочки голосового ответа БЕЗ внешнего LLM-API:
rem   PTT -> STT -> встроенный мок-LLM (127.0.0.1) -> Piper -> голос в наушниках.
rem Никаких ключей и интернета для LLM не нужно; голоса Piper должны быть скачаны
rem (scripts\download_piper_voice.py).
setlocal
cd /d "%~dp0"
".venv\Scripts\python.exe" -m martin_voice --mode voice --mock-llm %*
endlocal
