"""Скачивание голосов Piper в MartinVoice/models/piper (разово, нужен интернет).

Запуск:
    .\\.venv\\Scripts\\python.exe scripts\\download_piper_voice.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
VOICE_DIR = BASE_DIR / "models" / "piper"

VOICES = ("ru_RU-irina-medium", "en_US-lessac-medium")


def main() -> int:
    from piper.download_voices import download_voice

    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    failed = False
    for voice in VOICES:
        model = VOICE_DIR / f"{voice}.onnx"
        if model.exists():
            print(f"уже есть: {model}")
            continue
        print(f"скачиваю {voice} -> {VOICE_DIR} ...")
        try:
            download_voice(voice, VOICE_DIR)
        except Exception as exc:  # noqa: BLE001 — CLI-сообщение
            print(f"ОШИБКА {voice}: {exc}")
            failed = True
            continue
        print(f"готово: {VOICE_DIR / (voice + '.onnx')}")
    print(f"Голоса: {VOICE_DIR}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(BASE_DIR))
    raise SystemExit(main())
