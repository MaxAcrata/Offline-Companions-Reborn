# MartinVoice — Stage 3: голосовой ответ (STT → LLM → TTS) — отчёт

**Дата:** 2026-11-04  
**Статус:** функционально реализовано; ручные тесты с реальным Piper и локальным HTTP-моком LLM выполнены.  
**Облачный endpoint (MiMo) вживую не тестировался** — см. ограничения.

---

## 1. Изменённые и новые файлы

| Файл | Статус | Описание |
|---|---|---|
| `martin_voice/llm/__init__.py` | новый | пакет LLM |
| `martin_voice/llm/client.py` | новый | `OpenAiChatClient` (httpx2), `ChatBackend`, `LlmError`, `_endpoint()` [У3] |
| `martin_voice/llm/persona.md` | новый | system-prompt «Мартин» |
| `martin_voice/tts/__init__.py` | новый | пакет TTS |
| `martin_voice/tts/piper_synth.py` | новый | `PiperSynthesizer`: **только `synthesize_wav()`** [У1], rate из WAV [У2] |
| `martin_voice/audio_output.py` | новый | `WavPlayer`: rate из аргументов [У2], `abort()` [У4] |
| `martin_voice/reply.py` | новый | `ReplyWorker`: submit drop-oldest под lock [У5], `cancel_pending()` [У4] |
| `martin_voice/config.py` | изменён | +10 полей reply/llm/tts + `_validated` (отклонение `/v1/` в base [У3]) |
| `martin_voice/main.py` | изменён | wiring: backend/tts/player/ReplyWorker, cancel на `recording_started` [У4], shutdown в finally [У6] |
| `scripts/download_piper_voice.py` | новый | скачивание голосов ru/en |
| `scripts/manual_stage3_test.py` | новый | ручной e2e: локальный LLM-мок + Piper + play + cancel |
| `tests/test_llm_client.py` | новый | 12 тестов (endpoint, запрос, ошибки, ключ) |
| `tests/test_tts_piper.py` | новый | 11 тестов (У1, У2, EN/fallback, ошибки) |
| `tests/test_audio_output.py` | новый | 9 тестов (rate, chunking, abort [У4], ошибки) |
| `tests/test_reply_worker.py` | новый | 17 тестов (цепочка, drop-oldest [У5], cancel [У4], PTT не блок [У6], shutdown) |
| `tests/test_config.py` | изменён | +15 тестов полей Stage 3 (границы, `/v1/` reject) |
| `tests/test_main.py` | изменён | +6 интеграционных (submit, cancel, shutdown, без backend) |
| `tests/test_hardware.py` | изменён | +1 реальный синтез Piper |
| `requirements.txt` | изменён | +`piper-tts==1.8.0`, `+httpx2==2.16.0` |
| `README.md`, `AGENTS.md` | изменён | статус Stage 2/3 (Этап A) |
| `STAGE3_REPORT.md` | новый | этот отчёт |

**Не трогались:** PTT/recorder/transcriber (Stage 2), `src/` (OCRS), `config.json`.

---

## 2. Архитектура интеграции

```
PTT release → stt-worker (Stage 2, без изменений)
                │ on_result: печать [STT]
                ▼ непустой текст → reply_worker.submit (неблокирующе)
recording_started → reply_worker.cancel_pending()   [У4: дренаж + epoch + abort]
reply-worker (1 поток, queue max=4, drop-oldest под lock [У5])
    1) OpenAiChatClient.complete()  httpx2 POST {base}/v1/chat/completions [У3]
    2) Piper.synthesize_wav()       in-memory WAV, rate из заголовка [У1, У2]
    3) WavPlayer.play_blocking()    RawOutputStream(samplerate=<факт.>)
stt-load / tts-load (daemon) — загрузка моделей вне control-цикла [У6]
finally: stt.shutdown(5) → reply.shutdown(10) → controller → recorder → listener
```

**Cloud opt-in:** LLM активен только при `reply_enabled` ∧ `llm_base_url` (корень, без `/v1/`) ∧ env-ключ `llm_api_key_env`. Ключ не в config.json, не в логах.

---

## 3. Зависимости (У7 — Win11 / Python 3.12 / существующий .venv)

| Пакет | Версия | Проверка |
|---|---|---|
| `piper-tts` | **1.8.0** | wheel `cp39-abi3-win_amd64`, `import piper` OK, `synthesize_wav` в сигнатуре |
| `httpx2` | **2.16.0** | `import httpx2` OK (уже стоял транзитивно; объявлен явно) |
| `pathvalidate` | 3.3.1 | зависимость piper |
| `onnxruntime` | 1.31.1 | уже был (STT) |
| CUDA / torch / nvidia-* | **отсутствуют** | `pip list` — пусто |

Установка: `.\.venv\Scripts\python.exe -m pip install piper-tts==1.8.0 httpx2==2.16.0`.

---

## 4. Результаты quality gates (фактические)

| Команда | Результат |
|---|---|
| `pytest -m "not hardware"` | **179 passed, 3 deselected** (было 112) |
| `ruff check martin_voice tests` | **All checks passed** |
| `ruff format --check martin_voice tests` | **30 files already formatted** |
| `bandit -r martin_voice` | **No issues identified** |

Hardware (вручную): `pytest -m hardware tests/test_hardware.py::test_real_piper_synthesize_russian` → **1 passed** (4.10 с).

---

## 5. Ручные тесты (фактические результаты)

### 5.1. Скачивание голосов

```
scripts/download_piper_voice.py →
  models/piper/ru_RU-irina-medium.onnx
  models/piper/en_US-lessac-medium.onnx
```

### 5.2. `scripts/manual_stage3_test.py` — ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ

| Этап | Результат |
|---|---|
| TTS load (реальный Piper) | **4.01 с**, ready=True |
| Синтез RU | rate=**22050** (из голоса, не хардкод), 1 моно, 16-bit, 1.85 с |
| Синтез EN | rate=22050, 1.51 с (EN-голос подхвачен) |
| Воспроизведение RU | слышно в наушниках |
| Endpoint LLM [У3] | `http://127.0.0.1:51757/v1/chat/completions` (корень → `/v1/...`) |
| Полная цепочка (STT→LLM→TTS→play) | **total=4.06 с** (llm=0.08 [локальный мок], tts=0.08, play=3.86) |
| Текст ответа | «Привет! Я Мартин, тебя отлично слышно.» |
| `cancel_pending` [У4] | **0.0 мс** (не блокирует control) |
| Отмена устаревшего ответа | results=0 — второй ответ **не** озвучен |
| Shutdown | `stopped=True, remaining=0` — честный |

### 5.3. STT (Stage 2, регресс)

179 тестов включают все 112 Stage 2 — поведение PTT/STT не изменилось при `llm_base_url=""`.

---

## 6. Обязательные условия ТЗ — статус

| # | Условие | Статус |
|---|---|---|
| У1 | Piper: `synthesize_wav()` (или корректный streaming) | ✅ только `synthesize_wav` (тест `test_synthesize_uses_synthesize_wav_only`) |
| У2 | Не фиксировать частоту — фактические параметры голоса | ✅ rate из WAV-заголовка; player открывается с `samplerate=` аргумента (тесты 16000/22050/44100) |
| У3 | Однозначный MiMo endpoint | ✅ `_endpoint()` — единственная точка; `/v1/` в base → ValueError; лог `llm-endpoint:` |
| У4 | Полная отмена устаревшего ответа при новом PTT | ✅ drain + epoch + `player.abort()`; cancel 0.0 мс; тесты + ручной |
| У5 | Безопасный drop-oldest | ✅ под `threading.Lock`; конкурентные submit — тест |
| У6 | PTT не блокируется (Piper load, LLM, synth, play) | ✅ всё в worker/daemon-потоках; тесты `< 0.1 с` при спящем LLM |
| У7 | Совместимость зависимостей Win11/Py3.12 в .venv | ✅ piper-tts 1.8.0 + httpx2 2.16.0 установлены и импортированы, без CUDA |

---

## 7. Настройка для реального облака

1. В `config.json` задать **корень** сервера: `"llm_base_url": "https://<provider-host>"` (без `/v1/...`).
2. Выставить ключ в окружение: `setx MARTIN_VOICE_API_KEY <ключ>` (имя можно поменять в `llm_api_key_env`).
3. `run_martin_voice.bat` → PTT → `[STT]` → `[LLM]` → голосовой ответ.

Без base_url/ключа — приложение работает как Stage 2 (только `[STT]`).

---

## 8. Известные ограничения и нерешённые проблемы

1. **Реальный облачный endpoint не тестировался** — контракт проверен на локальном OpenAI-совместимом моке. Первый прогон с MiMo/провайдером — обязательный ручной шаг; при расхождении формы ответа править только `llm/client.py`.
2. **Echo-петля:** микрофон может слышать TTS → STT транскрайбит ответ Мартина. AEC нет; смягчение — отмена при новом PTT [У4], гарнитура, этикетка «говорите после ответа». VAD/AEC — будущие этапы.
3. **Отмена не отзывает уже напечатанный `[LLM]`-текст** — прерывается только аудио (допустимо, логируется).
4. Длительность play (3.86 с на ~2 с речи) включает латентность выходного устройства (BT) — микшер ОС; `output_device` позволяет сменить вывод.
5. История диалога не ведётся (single-turn) — память/контекст отложены.
6. `persona.md` — черновик, формулировки могут уточняться.
7. Автоскачивание голоса при первом запуске не реализовано — явный `scripts/download_piper_voice.py`.

---

## 9. Как запустить

```powershell
cd "D:\Projects\Offline-Companions-Reborn\MartinVoice"
.\.venv\Scripts\python.exe scripts\download_piper_voice.py   # разово
.\run_martin_voice.bat
# PTT (Left Ctrl) → сказать → отпустить → [STT] → [LLM] → голос
```

Качество:

```powershell
.\.venv\Scripts\python.exe -m pytest -m "not hardware"
.\.venv\Scripts\ruff.exe check martin_voice tests
.\.venv\Scripts\ruff.exe format --check martin_voice tests
.\.venv\Scripts\bandit.exe -r martin_voice
.\.venv\Scripts\python.exe scripts\manual_stage3_test.py     # e2e без облака
```

---

## 10. Критерии готовности — чек-лист

- [x] У1–У7 выполнены (таблица §6)
- [x] Реплика → `[STT]` → `[LLM]` → слышен ответ (RU; локальный мок LLM, реальный Piper)
- [x] Без ключа/base_url = поведение Stage 2 (тест `test_llm_config_off_logs_and_runs`)
- [x] Ошибки LLM/TTS не роняют PTT (тесты worker жив)
- [x] PTT доступен во время LLM/TTS/play (тесты + ручной cancel 0.0 мс)
- [x] WAV не удаляются; shutdown честный
- [x] pytest 179 / ruff / bandit зелёные (фактические цифры §4)
- [x] Ручной чек §5 выполнен
- [ ] **Реальный облачный endpoint** — не выполнен (нет ключа в окружении) — отмечено как ограничение
