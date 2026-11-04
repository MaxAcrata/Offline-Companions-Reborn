"""Ручной тест Stage 2: реальная модель faster-whisper на CPU.

Запуск:
    .\\.venv\\Scripts\\python.exe scripts\\manual_stt_test.py

Не входит в обычный pytest (m "not hardware").
"""

from __future__ import annotations

import time
from pathlib import Path

from martin_voice.speech.transcriber import SpeechTranscriber, TranscriberError

BASE = Path(__file__).resolve().parent.parent
RECORDINGS = BASE / "recordings"
DOWNLOAD_ROOT = BASE / "models" / "whisper"


def main() -> int:
    print("=== MartinVoice Stage 2 — ручной тест STT ===")
    print(f"Каталог моделей: {DOWNLOAD_ROOT}")
    DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    # 1. Первая загрузка (может скачать веса)
    print("\n--- 1. Загрузка модели (small, cpu, int8) ---")
    tr = SpeechTranscriber(download_root=DOWNLOAD_ROOT)
    t0 = time.monotonic()
    try:
        tr.load()
    except TranscriberError as exc:
        print(f"ОШИБКА загрузки: {exc}")
        return 1
    load_s = time.monotonic() - t0
    print(f"Загрузка: {load_s:.2f} с, is_ready={tr.is_ready}")

    # 2. Распознавание существующих записей
    wavs = sorted(RECORDINGS.glob("*.wav"))
    if not wavs:
        print("Нет WAV в recordings/ — создаю пустой тест невозможен без микрофона")
    times: list[float] = []
    for wav in wavs:
        print(f"\n--- {wav.name} ---")
        t1 = time.monotonic()
        try:
            result = tr.transcribe(wav)
        except TranscriberError as exc:
            print(f"  Ошибка: {exc}")
            continue
        dt = time.monotonic() - t1
        times.append(dt)
        print(f"  Язык: {result.language}")
        print(f"  Длительность аудио: {result.duration_s:.2f} с")
        print(f"  Время обработки: {result.processing_s:.2f} с (wall {dt:.2f} с)")
        print(f"  Пустой: {result.empty}")
        print(f"  Текст: {result.text[:200]}")

    if times:
        print(f"\nСреднее время распознавания: {sum(times) / len(times):.2f} с")

    # 3. Offline-повторная загрузка
    print("\n--- 2. Offline-загрузка (local_files_only=True) ---")
    tr2 = SpeechTranscriber(download_root=DOWNLOAD_ROOT, local_files_only=True)
    t2 = time.monotonic()
    try:
        tr2.load()
        print(f"Offline-загрузка: {time.monotonic() - t2:.2f} с, is_ready={tr2.is_ready}")
    except TranscriberError as exc:
        print(f"ОШИБКА offline-загрузки: {exc}")
        return 1

    # 4. Распознавание offline
    if wavs:
        t3 = time.monotonic()
        r = tr2.transcribe(wavs[0])
        print(f"Offline-распознавание {wavs[0].name}: {time.monotonic() - t3:.2f} с")
        print(f"  Текст: {r.text[:200]}")

    print("\n=== Тест завершён ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
