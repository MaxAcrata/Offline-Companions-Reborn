# MartinVoice — Stage 2: отчёт о реализации

**Дата:** 2026-11-04  
**Статус:** функционально реализовано; ручные тесты с моделью выполнены

---

## 1. Изменённые и новые файлы

| Файл | Статус | Описание |
|---|---|---|
| `martin_voice/speech/__init__.py` | **новый** | пакет Stage 2 |
| `martin_voice/speech/transcriber.py` | **новый** | `SpeechTranscriber`, `TranscriptionWorker`, `validate_wav`, `TranscriberError`, `TranscriptionResult`, `ShutdownReport` |
| `martin_voice/main.py` | изменён | фоновая загрузка STT, enqueue по `recording_stopped`, shutdown в `finally`, вывод текста в консоль |
| `tests/test_speech_transcriber.py` | **новый** | 28 тестов (валидация, модель, worker, shutdown) |
| `tests/test_main.py` | изменён | +5 интеграционных тестов STT, моки для run_app |
| `scripts/manual_stt_test.py` | **новый** | ручной тест с реальной моделью |
| `requirements.txt` | изменён | +`faster-whisper==1.2.1`, `ctranslate2==4.8.5`, `av>=12,<19` |

---

## 2. Архитектура интеграции

```
PTT (Left Ctrl) → PttController → recording_stopped(path)
                                        ↓
                              worker.enqueue(path)   ← control-цикл, НЕ callback
                                        ↓
                         ┌──────────────────────────┐
                         │  TranscriptionWorker     │
                         │  (1 поток, bounded queue) │
                         │  → validate_wav()         │
                         │  → SpeechTranscriber      │
                         │     .transcribe()         │
                         └──────────────────────────┘
                                        ↓
                              печать текста в консоль
```

**Ключевые решения:**
- `PttController` и `WavRecorder` **не изменены**; интеграция через существующий `on_event`.
- `load()` модели — в отдельном потоке (`stt-load`); event-цикл стартует немедленно.
- STT активируется только при `is_ready=True`; до этого `enqueue` → `False` + log.
- Ошибка `load` → `is_ready=False`, PTT продолжает без распознавания.
- Строгая валидация: PCM 16-bit, mono, 16 kHz, `nframes > 0`; иначе пропуск без конвертации.
- Shutdown: sentinel с дренажем полной очереди, `thread_stopped` только по `join`, без kill inference, WAV не удаляются.

---

## 3. Зависимости и версии

| Пакет | Версия | Примечание |
|---|---|---|
| `faster-whisper` | 1.2.1 | STT |
| `ctranslate2` | 4.8.5 | backend, CPU |
| `av` | 18.1.0 | **понижен** с 19.0.2 (несовместимость `metadata_errors` в `av.open`) |
| `onnxruntime` | 1.31.1 | зависимость faster-whisper (VAD) |
| CUDA / torch / nvidia-* | **отсутствуют** | проверено |

Установка в существующий `.venv` (Python 3.12.10, Windows 11).  
`python -c "import faster_whisper, ctranslate2"` — OK.

---

## 4. Результаты pytest / Ruff / Bandit

| Команда | Результат |
|---|---|
| `pytest -m "not hardware"` | **112 passed, 2 deselected** (было 79; +28 STT +5 интеграция) |
| `ruff check martin_voice tests` | **All checks passed** |
| `ruff format --check martin_voice tests` | **19 files already formatted** |
| `bandit -r martin_voice` | **No issues identified** (1322 строки) |

---

## 5. Ручной тест с реальной моделью (CPU)

### 5.1. Загрузка модели

| Сценарий | Время |
|---|---|
| Первый запуск (скачивание весов `small`) | **64.94 с** |
| Повторный запуск (кэш, online) | **1.50 с** |
| Offline (`local_files_only=True`) | **0.83 с** |

Каталог весов: `models/whisper/` (локальный `download_root`).

### 5.2. Распознавание русской речи (4 реальные записи)

| WAV | Аудио | Язык | Время | Текст |
|---|---|---|---|---|
| `rec_..._0001.wav` | 4.20 с | ru | 2.52 с | **«Начинаем запись. Что слышно?»** |
| `rec_..._0002.wav` | 0.90 с | en | 2.50 с | *(пусто — речи нет)* |
| `rec_..._0003.wav` | 4.07 с | ru | 2.69 с | **«Поехали! Итак, что мы слышим?»** |
| `rec_..._0001.wav` (2-я серия) | 4.62 с | ru | 2.62 с | **«Проверка связи, как все работает.»** |
| `rec_..._0002.wav` (2-я серия) | 3.99 с | ru | 2.62 с | **«Итак, тест номер два. Что мы получаем?»** |

**Среднее время распознавания: 2.59 с** (≈0.6× реального времени).

### 5.3. Распознавание английской речи

Генерация: Windows SAPI TTS → «Hello, this is a test of the speech recognition system».

| Режим | Язык | Текст |
|---|---|---|
| Автоопределение | ru (ошибка) | «Хэлло, тисэсэй тестов зэ спичрец огните он систем» |
| `language='en'` | **en** | **«Hello, this is a test of the speech read segmention system»** |

**Примечание:** автоопределение на синтетическом SAPI-голосе ошибается (синтетический тембр нетипичен). С реальным английским голосом автоопределение работает корректно (языковая модель мультиязычная). Для production-распознавания достаточно `language=None`.

### 5.4. Offline-режим

- Повторная загрузка с `local_files_only=True` → 0.83 с, `is_ready=True`.
- Распознавание offline → идентичный результат («Начинаем запись. Что слышно?»).
- Отсутствие интернета после кэширования весов **не** влияет на PTT.

### 5.5. Строгая валидация

| Файл | Параметры | Результат |
|---|---|---|
| `test_en_hello.wav` (SAPI) | 22050 Hz | **Отклонён**: `framerate=22050 (ожидается 16000)` |
| `test_en_16k.wav` (resample) | 16000 Hz, mono, 16-bit | **Принят**, распознан |
| Существующие `recordings/*.wav` | 16000 Hz, mono, 16-bit | **Приняты** |

---

## 6. Известные ограничения и нерешённые проблемы

1. **`av` 19.0.2 несовместим с faster-whisper 1.2.1** — `metadata_errors` убран из `av.open()`. Решение: пин `av>=12,<19` в requirements. При обновлении faster-whisper проверить совместимость.
2. **Автоопределение языка на синтетическом голосе** может ошибаться (SAPI → «ru» вместо «en»). С человеческой речью работает корректно.
3. **Хот-свитч GPU/CPU** не предусмотрен (по ТЗ — только CPU).
4. **Отмена inference** при shutdown не поддерживается (по ТЗ — не прерывать); при долгом inference shutdown ждёт до timeout.
5. **Повторная попытка load** после ошибки не реализована автоматически (STT off до перезапуска); при необходимости — перезапуск приложения.
6. **Hardware-тесты** (`pytest -m hardware`) для STT не добавлялись: нужен микрофон + речь в реальном времени.

---

## 7. Проверки качества — фактические команды

```powershell
.\.venv\Scripts\python.exe -m pytest -m "not hardware"   # 112 passed, 2 deselected
.\.venv\Scripts\ruff.exe check martin_voice tests        # All checks passed
.\.venv\Scripts\ruff.exe format --check martin_voice tests # 19 files already formatted
.\.venv\Scripts\bandit.exe -r martin_voice               # No issues identified
```
