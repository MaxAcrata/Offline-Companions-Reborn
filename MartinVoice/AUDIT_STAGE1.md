# MartinVoice — независимый аудит Этапа 1

**Статус: NOT READY.** Исправления внесены и покрыты тестами, но независимый повторный аудит не завершён, а аппаратные проверки с микрофоном и Valheim не выполнялись. Переход к Этапу 2 не подтверждён.

## Фактическая реализация

### Сохранение конфигурации

`save_config()` в `martin_voice/config.py` использует атомарную запись через уникальный временный файл (`tempfile.mkstemp` в каталоге `config.json`). При любом исключении, включая `KeyboardInterrupt`, дескриптор `mkstemp()` гарантированно закрывается, а собственный временный файл удаляется. Ошибка очистки не подменяет исходную ошибку. Исходный `config.json` не изменяется при неудачном сохранении.

### Аудиозахват и запись

`WavWriter.feed()` защищён `threading.Lock` + `threading.Condition`. Вся операция проверки лимита, вытеснения и добавления блока атомарна — гонка между producer и writer исключена. `writeframes()` выполняется вне лока. Writer ожидает данные через `Condition.wait()` (без polling). Остановка через `_SENTINEL` (отличается от bytes).

`MicStream.stop()` и `close()` вызывают `sounddevice` с `ignore_errors=False` — ошибки PortAudio пробрасываются в вызывающий код. При `close()` ссылка `self._stream` обнуляется до вызова (предотвращает повторный close на инвалидированном C-указателе).

### Очистка ресурсов

`main.run_app()` в `finally` отслеживает `cleanup_ok`. При ошибке любой cleanup-функции логируется `warning`, а не `info` об успешном освобождении.

## Изменённые файлы

| Файл | Изменения |
|---|---|
| `martin_voice/audio_storage.py` | `_feed_lock`, `_data_cond`, `_SENTINEL`, feed() атомарный, _run() с Condition |
| `martin_voice/audio_input.py` | `ignore_errors=False` в stop/close; `_stream=None` до close() |
| `martin_voice/config.py` | `save_config` — finally-очистка, success-флаг |
| `martin_voice/main.py` | cleanup_ok флаг, разные сообщения |
| `tests/test_audio_storage.py` | Тесты гонки, MicStream, границы лимита |
| `tests/test_config.py` | Тест KeyboardInterrupt |
| `tests/test_main.py` | Тесты cleanup success/failure |
| `AUDIT_STAGE1.md` | Актуализация |

## Исправления (раунд 5 — по результатам повторного аудита)

### 1. Гонка в `WavWriter.feed()` (HIGH)

- **Проблема:** между проверкой `full()` и `put_nowait()` writer мог извлечь блок; новый блок принимался без обрезки, лимит превышался. Конкурентные `feed()` также не были защищены.
- **Устранение:** `threading.Lock` защищает всю операцию `feed()`. При достижении лимита старый блок вытесняется для освобождения бюджета. `writeframes()` выполняется вне лока. `Condition.wait()` вместо polling.
- **Тесты:** `test_feed_race_condition_at_limit` (DequeueAfterFull), `test_feed_concurrent_producers_respect_limit`, `test_feed_at_limit_boundary_full_queue_evicts_old`.

### 2. `MicStream.stop()/close()` не передавали `ignore_errors=False` (HIGH)

- **Проблема:** `sounddevice` по умолчанию `ignore_errors=True` — ошибки PortAudio проглатывались.
- **Устранение:** `ignore_errors=False` в обоих вызовах. `_stream=None` до `close()` — предотвращает повторный close на инвалидированном указателе.
- **Тесты:** `test_mic_stream_stop_error_propagates`, `test_mic_stream_close_error_propagates_and_clears_stream`, `test_mic_stream_close_success_clears_stream`, `test_mic_stream_close_after_stop_error`.

### 3. `save_config()` не очищал при `KeyboardInterrupt` (MEDIUM)

- **Проблема:** очистка была в `except (OSError, UnicodeEncodeError)`, `KeyboardInterrupt` обходил её.
- **Устранение:** `finally` + флаг `success`. Гарантированное закрытие fd и удаление tmp при любом исключении.
- **Тест:** `test_save_config_keyboard_interrupt_cleans_fd_and_tmp`.

### 4. `main.py` сообщал об успехе при неудачной очистке (MEDIUM)

- **Проблема:** после catch-блоков cleanup безусловно писалось «аудиоресурсы освобождены».
- **Устранение:** `cleanup_ok` флаг; при ошибке — `warning` вместо `info`.
- **Тесты:** `test_run_app_cleanup_success_logs_info`, `test_run_app_cleanup_failure_logs_warning`.

## Результаты автоматических проверок

| Команда | Результат |
|---|---|
| `pytest -m "not hardware"` | **79 passed, 2 deselected** (было 70) |
| `ruff check martin_voice tests` | **All checks passed** |
| `ruff format --check martin_voice tests` | **16 files already formatted** |
| `bandit -r martin_voice` | **No issues identified**, 914 строк |

## Аппаратные проверки — НЕ ВЫПОЛНЯЛИСЬ

1. Работа PTT одновременно с Valheim; Left Ctrl не блокируется игрой.
2. Right Ctrl и другие клавиши не запускают запись.
3. Запись длиннее 60 секунд; точная длительность WAV.
4. Сохранение WAV при выходе во время записи.
5. Отключение индикатора микрофона Windows.
6. Стабильность после серии 10–15 записей.
7. Идемпотентность `close()` для реального `sounddevice.RawInputStream`.
8. Bluetooth MAJOR III: переключение Hands-Free.

## Оставшиеся ограничения

- Успешный возврат `controller.shutdown` / `listener.stop` не подтверждает фактическое освобождение ресурсов ОС.
- `fsync` не вызывается — атомарная замена не гарантирует сохранность после сбоя питания.
- `sounddevice.RawInputStream.close()` инвалидирует C-указатель до проверки ошибки — повторный close небезопасен (предотвращено обнулением `_stream` до вызова).
- Предупреждение о потерянных блоках называет «переполнение очереди» для всех дропов, включая блоки на границе лимита.
