# AGENTS.md — Offline Companions Reborn + MartinVoice

Рабочий каталог: `D:\Projects\Offline-Companions-Reborn`.
Две рабочие области в одном репозитории:

- `src/Companions/`, `tools/`, `docs/`, `package/` — C#/BepInEx-мод Valheim (Offline Companions Reborn).
  Не изменять без отдельного задания и согласования.
- `MartinVoice/` — Python-приложение голосового интерфейса AI-компаньона «Мартин»
  (голосовые команды, память, интеграция с играми — по этапам).

## Текущий статус

- **MartinVoice Этап 1 (Push-to-Talk) завершён.** Ветка `feature/martin-voice-ptt`
  (коммит `6a107ca`). User-facing документация: `MartinVoice/README.md`.
- **MartinVoice Этап 2 (STT, faster-whisper) завершён.** Локальное распознавание
  речи (small / CPU / int8), фоновый `TranscriptionWorker`, строгая валидация WAV.
  Отчёт: `MartinVoice/STAGE2_REPORT.md`, план: `MartinVoice/STAGE2_PLAN.md`.
  Репозиторий MartinVoice: https://github.com/MaxAcrata/Martin-voice
- **MartinVoice Этап 3 (STT → LLM → TTS → голосовой ответ) завершён.**
  LLM (OpenAI-совм., opt-in через конфиг+env-ключ), локальный Piper TTS,
  воспроизведение, отмена устаревшего ответа при новом PTT.
  Отчёт: `MartinVoice/STAGE3_REPORT.md`. Репозиторий: https://github.com/MaxAcrata/Martin-voice
- Следующие этапы (интеграция с Valheim, память) — только после проверки текущего
  и отдельного разрешения пользователя.

## Правила разработки (из общего плана)

1. Работать последовательно, по одному этапу; не реализовывать следующий без проверки текущего.
2. Local First: локальные модели — основа, облако — только опционально.
3. KISS и DRY; типизация, логирование, обработка ошибок.
4. Python-компоненты перед сдачей: `ruff check`, `ruff format --check`, `pytest`, `bandit`.
5. Не менять исходный код мода (`src/`, `tools/`) без обоснования и согласования.
6. Не ставить экспериментальные сборки в основную игровую папку.
7. Отдельная Git-ветка на направление работ; коммит/пуш — только по явной просьбе.
8. Не добавлять зависимости без объяснения необходимости; не выполнять опасные команды;
   не удалять пользовательские данные.
9. Проверять фактическую работоспособность (запуск, реальная запись), а не только сборку.
10. После каждого этапа — отчёт: что сделано, файлы, зависимости, результаты тестов,
    проблемы, ограничения, инструкция по запуску, критерии готовности следующего этапа.

## MartinVoice: команды

```powershell
cd "D:\Projects\Offline-Companions-Reborn\MartinVoice"
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -m "not hardware"   # unit-тесты
.\.venv\Scripts\python.exe -m pytest -m hardware          # с реальным микрофоном
.\.venv\Scripts\ruff check martin_voice tests
.\.venv\Scripts\ruff format --check martin_voice tests
.\.venv\Scripts\bandit -r martin_voice
.\.venv\Scripts\python.exe -m martin_voice                # запуск
```

Голый `python` на этой машине — заглушка WindowsApps. Всегда `py -3.12` или
`.venv\Scripts\python.exe`. Пути с пробелами — в кавычках.

## MartinVoice: архитектура (Этап 1–2)

| Модуль | Ответственность |
|---|---|
| `martin_voice/main.py` | wiring, выбор микрофона, control loop, STT/reply wiring, shutdown |
| `martin_voice/config.py` | `config.json` (JSON — stdlib, читается и пишется) |
| `martin_voice/applog.py` | logging (консоль + ротируемый файл) |
| `martin_voice/audio_input.py` | устройства ввода, `MicStream` (захват PCM int16) |
| `martin_voice/audio_storage.py` | `WavWriter` (writer-thread), `WavRecorder` |
| `martin_voice/push_to_talk.py` | `PttController` (стейт-машина) + pynput-клей |
| `martin_voice/speech/transcriber.py` | `SpeechTranscriber` (faster-whisper small/cpu/int8), `TranscriptionWorker` (1 поток, bounded queue), строгая валидация WAV |

Потоки (не нарушать):

1. **Колбэки pynput — только `event_queue.put`.** Блокировка в колбэке замораживает
   ввод всех процессов (документация pynput, Windows).
2. Control-поток: события → `PttController` → `recorder.start()/stop()`.
3. Аудио-callback → `pcm_queue` (bounded) → writer-thread → `wave.writeframes`.
4. Завершение (Ctrl+C / `quit` / закрытие окна) обязано финализировать WAV
   (`wave.close()` патчит `nframes`) и освободить устройство.

## Проверенные уроки (не переоткрывать)

- **Захват микрофона — только во время удержания PTT** (подтверждено пользователем).
  Постоянно работающий поток: индикатор микрофона горит + пишется шум. При этом
  **устройство** открывается заранее (`prepare()`), иначе конструктор потока на MME
  (~650 мс) срезает начало фразы. Итог: устройство открыто, захват вкл/выкл на удержании.
- **sounddevice не устанавливает numpy** (в 0.5.x он опционален). Использовать
  `sd.RawInputStream(dtype="int16")` + `bytes(indata)` — без numpy.
- **16 кГц моно — формат записи** (Whisper на Этапе 2 ресемплирует именно в 16 кГц).
  Часть устройств (WASAPI/WDM-KS) не принимает 16 кГц — в таблице устройств колонка
  `target` (ok/нет), неподходящий индекс отклоняется. Рабочие варианты — MME/DirectSound.
- **pynput**: `Key.ctrl_l`/`Key.ctrl_r` различаются; слушатель с `suppress=False`
  (события доходят до игры). PTT-клавиша — из `config.json` (`ptt_key`), задел на переназначение.
- **Имена WAV**: `rec_YYYYMMDD_HHMMSS_ffffff_NNNN.wav` — счётчик обязателен,
  часы Windows грубые, иначе коллизии при быстрых записях.
- Одно удержание = один файл, даже очень короткий; автоповтор клавиши не создаёт
  вторую запись (флаг `held` в `PttController`).
- Звуковой хвост после отпускания: `tail_ms` (120 мс по умолчанию) — чтобы не резать конец фразы.

## Тесты

- `MartinVoice/tests/` — unit-тесты без железа (фейки `FakeStream`, `FakeRecorder`, `FakeClock`).
- Маркер `hardware` — реальный микрофон, запуск вручную: `pytest -m hardware`.
- Сквозная проверка PTT — ручной чек-лист из `MartinVoice/README.md`
  (особенно: совместимость с Valheim — Left Ctrl также приседание, клавиша не перехватывается).
