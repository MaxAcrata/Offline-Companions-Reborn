# План: MartinVoice — Stage 2 (Speech-to-Text)

**Статус:** план, ожидает согласования  
**Проект:** `D:\Projects\Offline-Companions-Reborn\MartinVoice`  
**Основание:** ТЗ «MartinVoice — Stage 2 (Speech-to-Text)» + дополнительные требования к реализации

> **Примечание по пути.** В ТЗ указан `D:\Projects\Valheim bot\ValheimCompanion` — это C#-мод Valheim. Python-проект MartinVoice находится в `D:\Projects\Offline-Companions-Reborn\MartinVoice`. Все изменения ниже относятся к MartinVoice. Исходники Offline-Companions-Reborn (OCRS) за пределами `MartinVoice/` не изменяются.

---

## 1. Цель

После отпускания Left Ctrl (завершение PTT-записи и полного закрытия WAV) — локально распознать речь через faster-whisper и вывести текст в консоль. PTT, запись и существующая архитектура Stage 1 не меняются по поведению.

**Дополнительные жёсткие требования:**
1. Инициализация STT **не блокирует** PTT (во время загрузки модели и при ошибке load).
2. STT активируется **только после успешной** загрузки модели.
3. Offline-режим после первоначальной загрузки весов: отсутствие интернета/модели не ломает PTT.
4. Строгая валидация WAV без неоговорённых преобразований аудио.
5. Корректный shutdown worker (см. §3.2).
6. Только Windows 11 + Python 3.12, CPU / int8, без CUDA.

---

## 2. Текущее состояние (Stage 1)

| Модуль | Роль | Изменять? |
|---|---|---|
| `martin_voice/main.py` | event-цикл (`down`/`up`/`cmd`), cleanup в `finally` | да — интеграция STT |
| `martin_voice/push_to_talk.py` | `PttController`, уже есть `on_event` | **нет** |
| `martin_voice/audio_storage.py` | `WavRecorder.stop()` → путь после полного закрытия WAV | **нет** |
| `martin_voice/audio_input.py` | захват PCM 16-bit 16 kHz mono | **нет** |
| `martin_voice/config.py` | `Config`, `recordings/`, 16 kHz | **нет** |
| `martin_voice/applog.py` | логирование | **нет** |
| `controller.py` | **нет** — в ТЗ назван так; фактически `PttController` | — |

**Точка интеграции:** `recording_stopped` с `path ≠ None` → WAV полностью записан и закрыт. Событие уже приходит в control-цикл `run_app` (не в callback клавиатуры/аудио). Параллельную систему записи не создавать.

---

## 3. Архитектура

```text
martin_voice/
├── main.py                 # +: async load STT, enqueue, shutdown в finally
├── push_to_talk.py         # без изменений
├── audio_storage.py        # без изменений
├── audio_input.py          # без изменений
├── config.py               # без изменений
├── applog.py               # без изменений
└── speech/                 # НОВЫЙ пакет
    ├── __init__.py
    └── transcriber.py
```

### 3.1. `speech/transcriber.py`

**Ответственность:**
- однократная загрузка модели faster-whisper (вне PTT-потока);
- управление экземпляром модели и флагом готовности STT;
- строгая валидация WAV;
- распознавание и возврат текста + метаданных;
- обработка ошибок с указанием этапа.

**Основные типы / API (предварительно):**

```python
class TranscriberError(Exception):
    """Ошибка STT с указанием этапа: load | validate | transcribe | worker | shutdown."""

@dataclass(frozen=True)
class TranscriptionResult:
    path: Path
    text: str
    language: str | None
    duration_s: float          # длительность аудио из WAV
    processing_s: float        # время распознавания
    empty: bool                # True — нет речи / пустой результат

class SpeechTranscriber:
    def __init__(self, model_size: str = "small",
                 device: str = "cpu",
                 compute_type: str = "int8",
                 download_root: Path | None = None) -> None: ...
    @property
    def is_ready(self) -> bool:
        """True только после успешной load()."""
    def load(self) -> None:
        """Однократная загрузка. Успех → is_ready=True. Ошибка → TranscriberError(stage='load'), is_ready=False."""
    def transcribe(self, wav_path: Path) -> TranscriptionResult:
        """Только если is_ready. Иначе TranscriberError(stage='transcribe' | 'validate')."""

class TranscriptionWorker:
    """Один фоновый поток + bounded queue. Последовательная обработка."""
    def start(self) -> None: ...
    def enqueue(self, wav_path: Path) -> bool: ...
    def shutdown(self, timeout: float = 5.0) -> ShutdownReport: ...
```

**Параметры модели (по ТЗ):**
- `model_size="small"` (мультиязычная);
- `device="cpu"`;
- `compute_type="int8"`;
- `language=None` в `transcribe` (автоопределение; RU/EN и другие языки модели);
- `download_root` — локальное хранилище весов (по умолчанию кэш faster-whisper/HF; можно зафиксировать каталог проекта, например `models/whisper`, для предсказуемости offline).

**Флаги / потоки инициализации (требование 1):**
- `load()` выполняется **не** в control-потоке PTT: отдельный `threading.Thread(name="stt-load")` или ленивая загрузка в worker-потоке до первого inference — выбор при реализации так, чтобы event-цикл `run_app` стартовал сразу.
- До `is_ready == True`: `enqueue` → лог «STT ещё не готов» / `False`, PTT и запись работают.
- Ошибка `load`: `is_ready == False`, log error с этапом `load`, приложение **не** завершается, PTT работает дальше. Повторных блокирующих попыток в цикле клавиатуры не делать.

**Строгая валидация WAV (требование 3):**

Проверки **до** вызова faster-whisper, строго:

1. файл существует и читается;
2. `wave.open` без ошибок;
3. `getsampwidth() == 2` → PCM 16-bit;
4. `getnchannels() == 1` → mono;
5. `getframerate() == 16000` → 16 kHz;
6. `getnframes() > 0`.

Нарушение любого пункта → **пропуск** с диагностическим сообщением (этап `validate`, код проверки, фактические параметры файла).  
**Не выполнять** ресемплинг, downmix, перекодирование и иные неоговорённые преобразования аудио.

### 3.2. Фоновый обработчик и shutdown (требование 2)

| Требование | Решение |
|---|---|
| Не блокировать клавиатуру / аудио | inference только в worker-потоке |
| Не поток на каждую запись | **один** worker, `queue.Queue` |
| Последовательная обработка | FIFO, один consumer |
| Без неконтролируемого роста очереди | bounded `maxsize` (напр. 8); при Full → warning + `enqueue` → `False` |
| Одна модель на все записи | один `SpeechTranscriber` на `run_app` |
| load не блокирует PTT | load вне control-цикла; `is_ready` гейтит STT |

**Shutdown worker — правила:**

1. **Sentinel при заполненной очереди:**  
   - сначала `stop_event.set()` / флаг `stopping`;  
   - отправка sentinel через `put` с разумным timeout **или** дренаж: пока очередь не освободится место для sentinel, worker продолжает есть задания;  
   - `put_nowait(sentinel)` при Full **не** считать успешной постановкой sentinel — повторять/ждать по timeout, логировать, если не встал.

2. **Join подтверждает остановку:**  
   - `shutdown()` возвращает `ShutdownReport` / bool: `thread_stopped: bool` (по `join(timeout)` + `is_alive()`);  
   - если поток жив по timeout → **не** логировать «worker остановлен»; лог warning «не завершился за N с, ещё жив», `thread_stopped=False`;  
   - не выдавать ложный успех.

3. **Не прерывать inference принудительно:**  
   - не использовать `Thread._stop`, `asyncio` kill и т.п.;  
   - дожидаться текущего `transcribe` до timeout; по истечении — зафиксировать «inference не завершена», поток можно оставить daemon **только** с честным логом и без claim об остановке;  
   - `ctypes`/`PyThreadState_SetAsyncExc` не применять.

4. **Логировать остаток:**  
   - сколько заданий осталось в очереди;  
   - выполняется ли сейчас inference (путь WAV, этап);  
   - итог: `stopped` / `timeout_with_pending` / `timeout_during_inference`.

5. **WAV не удалять** при shutdown, ошибке STT и любом выходе приложения.

**Политика переполнения очереди:** отклонять новый `enqueue` при Full, warning в лог. Не копить бесконечно.

### 3.3. Интеграция в `main.run_app`

```text
старт
  → SpeechTranscriber() + worker.start()
  → load() в фоне (stt-load thread)  # НЕ блокирует event-цикл
  → … обычный event-цикл Stage 1 …   # PTT работает и до ready, и при ошибке load
recording_stopped (path is not None)
  → if worker и STT ready: worker.enqueue(path)   # иначе лог «STT not ready», пропуск
worker (если ready)
  → validate WAV → transcribe → текст в лог/консоль
load завершился
  → is_ready=True → log «STT готов»
  → ошибка → log error (stage=load), STT off, PTT продолжает
выход (finally)
  → worker.shutdown(timeout)  # по правилам §3.2
  → recorder.close / listener.stop / controller.shutdown  # существующий порядок cleanup
```

**Не делать:**
- `load()` синхронно перед event-циклом (блокирует PTT на загрузку);
- распознавание в `on_press`/`on_release` / аудио-callback;
- изменение `PttController` / `WavRecorder` без необходимости;
- повторную загрузку модели на каждый WAV;
- удаление WAV;
- расширение функциональности за пределы Stage 2 (LLM/TTS/память/команды/Valheim/GPU).

---

## 4. Обработка ошибок

| Этап | Ситуация | Поведение |
|---|---|---|
| `load` | ошибка загрузки модели | log error; `is_ready=False`; **PTT работает**; STT не активен |
| `load` | нет сети / нет локальных весов | как выше; после успешного кэша offline OK |
| `validate` | WAV отсутствует | log warning + этап, пропуск, PTT не стопается |
| `validate` | не 16-bit / не mono / не 16 kHz / 0 кадров / битый | log warning + диагностика, пропуск, **без** конвертации |
| `validate` | пустая запись (0 кадров) | пропуск (валидация), не «успешное» распознавание |
| `transcribe` | ошибка API faster-whisper | log error + этап, worker продолжает |
| `transcribe` | нет речи | `text=""`, `empty=True`, без исключения |
| `transcribe` | STT не ready | TranscriberError / пропуск, PTT не стопается |
| `worker` | исключение | catch, log, поток жив |
| `shutdown` | очередь полна при sentinel | дренаж / retry, лог |
| `shutdown` | join timeout | **не** «остановлен»; лог остатка и живом потоке |
| `shutdown` | активный inference | не убивать; лог «inference не завершена» |
| exit | любой случай | WAV **не** удалять |

Логи с этапом: `load` / `validate` / `transcribe` / `worker` / `shutdown`. Не прятать исключения, не писать ложный успех.

---

## 5. Зависимости и окружение (требование 5)

| Пакет | Назначение |
|---|---|
| `faster-whisper` | STT (CPU, int8) |
| `ctranslate2` | backend faster-whisper (тянется как зависимость) |

**Требования к версиям / установке:**
- совместимо с **Windows 11** и **Python 3.12**;
- установка **только** в существующий `.venv` проекта;
- **без** пакетов CUDA / GPU (`nvidia-*`, `cudf` и т.п. не добавлять);
- после установки проверить: `pip show faster-whisper ctranslate2`, `python -c "import faster_whisper, ctranslate2"`;
- зафиксировать версии в `requirements.txt` (после успешной установки — фактические проверенные).

**Хранение модели и offline (требование 4):**
- веса `small` скачиваются при первом успешном `load()` в локальный каталог (`download_root` или стандартный кэш);
- повторный запуск **без интернета** — `load()` с локальных файлов, `is_ready=True`;
- отсутствие весов и сети → ошибка `load`, PTT не нарушен;
- в ручном/отчётном чеке: (а) первый load с сетью, (б) повторный load offline (например, без сети или с отключённым доступом), (в) PTT до/после.

---

## 6. Тесты

Каталог: `tests/`. Моки `faster_whisper` / `WhisperModel`. Для `pytest -m "not hardware"` — без реальной модели и микрофона.

### 6.1. Новый файл: `tests/test_speech_transcriber.py`

| # | Тест |
|---|---|
| 1 | Инициализация и **однократная** загрузка модели (повторный `transcribe` не создаёт `WhisperModel` второй раз) |
| 2 | Передача готового WAV в распознаватель (валидный путь → `transcribe` с этим путём) |
| 3 | Распознавание текста (мок сегментов → `text`, метаданные) |
| 4 | Пустой результат (нет сегментов → `text=""`, `empty=True`, без исключения) |
| 5 | Отсутствующий WAV; **битый** WAV; **не mono**; **не 16 kHz**; **не 16-bit**; **0 кадров** — пропуск + diagnostic, без вызова inference |
| 6 | Ошибка загрузки модели → `is_ready=False`, `TranscriberError(stage='load')`, worker/PTT не падают |
| 7 | Ошибка во время распознавания → ошибка с этапом, worker продолжает |
| 8 | Несколько последовательных записей → FIFO, одна модель |
| 9 | Неблокирующая PTT: `load` не в control-потоке; `on_key_up` не ждёт inference; enqueue до ready → отказ без блокировки |
| 10 | Shutdown worker: (а) очередь пуста → stopped; (б) очередь полна → sentinel доставлен/дренаж; (в) join timeout → **не** «остановлен» + лог остатка; (г) активный inference → не прерывается принудительно + лог; (д) WAV не удаляются |

Дополнительно: bounded queue (Full → warning, `enqueue` False); STT off при ошибке load → последующие записи PTT без STT не ломаются.

### 6.2. Точечные дополнения `tests/test_main.py`

- `recording_stopped` + ready → `enqueue` вызван;
- `path is None` → enqueue не вызван;
- не ready → enqueue не вызван / лог;
- `finally` → `worker.shutdown` вызван (успех и ошибка cleanup).

### 6.3. Ручной тест (не в обычном pytest; маркер hardware / отдельный скрипт)

1. Установка в `.venv`, импорт, **без** CUDA.
2. Первый `load()` с сетью → веса в локальном хранилище; время загрузки.
3. Повторный запуск **offline** → `is_ready=True`, PTT работает.
4. PTT во время load (первый запуск): запись и отпускание работают до готовности STT.
5. Записи RU и EN → текст в консоли; среднее время распознавания.
6. Несколько последовательных записей без перезагрузки модели.
7. Подмена ошибки load (или битые веса) → PTT жив, STT off, лог с этапом.
8. Прогон валидации на WAV с другим форматом → пропуск, без конвертации.

---

## 7. Проверки качества

Из каталога проекта, существующее `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pytest -m "not hardware"
.\.venv\Scripts\ruff.exe check martin_voice tests
.\.venv\Scripts\ruff.exe format --check martin_voice tests
.\.venv\Scripts\bandit.exe -r martin_voice
```

Не исправлять автоматически посторонние замечания в существующем коде.

После изменений — **фактические** результаты в отчёте (не «ожидается»).

---

## 8. Порядок работ

1. Согласовать данный план.
2. Подобрать/зафиксировать версии `faster-whisper` + `ctranslate2` (Win11, Py3.12, без CUDA); установить в `.venv`; обновить `requirements.txt`.
3. Реализовать `martin_voice/speech/__init__.py`, `transcriber.py` (load async + `is_ready`, строгая валидация, `TranscriptionWorker` + корректный `shutdown`).
4. Интегрировать в `main.py` (фоновый load, enqueue только при ready, shutdown в finally).
5. Тесты: `test_speech_transcriber.py`, дополнения `test_main.py`.
6. pytest / Ruff / Bandit — фактические результаты.
7. Ручной чек §6.3 (offline load, RU/EN, замеры, PTT при load/error).
8. Отчёт по ТЗ §11 + доп. требования (offline, shutdown, валидация, версии).

**Commit / push не выполнять.**  
**Функциональность не расширять за пределы Stage 2.**

---

## 9. Ограничения (Stage 2)

- Без LLM, TTS, памяти, диалогов, голосовых команд.
- Без управления персонажем Valheim.
- Без облачных API и GPU/CUDA.
- Без ресемплинга/конвертации «на лету» — только строгий валидный WAV.
- WAV не удалять (распознавание, ошибки, shutdown).
- Публичные интерфейсы существенных модулей не менять без обоснованной необходимости.
- Логику PTT без необходимости не менять.
- Исходники OCRS вне `MartinVoice/` не изменять.

---

## 10. Критерии готовности

- [ ] Модель загружается на CPU (`small`, `int8`), версии совместимы с Win11 / Py3.12, без CUDA.
- [ ] `load()` не блокирует PTT; STT активен только после успешного load.
- [ ] Ошибка load / отсутствие сети или весов → PTT работает, STT off, лог с этапом.
- [ ] Offline-повторный запуск после кэша весов → STT готов.
- [ ] Строгая валидация WAV (16-bit, mono, 16 kHz, nframes>0); некорректные — пропуск без конвертации.
- [ ] После отпускания Left Ctrl — распознавание готового WAV, текст в консоли.
- [ ] RU и EN распознаются (ручной тест).
- [ ] Последовательные записи: одна модель, FIFO.
- [ ] Ошибки STT не нарушают PTT.
- [ ] Обработка не блокирует клавиатурные и аудиособытия.
- [ ] Shutdown: честный `thread_stopped` по join; лог очереди/inference; без принудительного kill inference; WAV сохранены.
- [ ] Автопроверки pytest / Ruff / Bandit — фактически пройдены.
- [ ] Ручные тесты с реальной моделью выполнены (без READY без них).

---

## 11. Ожидаемый отчёт (после реализации, фактические данные)

- список изменённых и новых файлов;
- описание архитектуры интеграции;
- новые зависимости и **фактические версии** faster-whisper / ctranslate2, результат импорта в `.venv`;
- результаты pytest, Ruff, Bandit (цифры);
- результаты offline-проверки хранения модели;
- результаты ручной проверки RU/EN на CPU;
- время загрузки модели и среднее время распознавания;
- поведение shutdown (примеры логов при timeout / pending);
- известные ограничения и нерешённые проблемы.

**READY не указывать, если реальные тесты с моделью не выполнялись.**
