# HANDOFF R2 — GUI KTO и локальный LoRA-движок

**Worktree:** `D:\Projects\MARTIN-BRIDGE-CONTEXT-02`, ветка `mimo/martin-bridge-context-02`,
HEAD `82bb6f7` (не изменялся). Коммитов, пушей, установки DLL, изменений игровых
профилей, исходных весов и `learning_kto06/` не было.
**Статус:** завершено; реальный офлайн-инференс на адаптере — **не проверялся** здесь
(см. §5). Самоодобрения нет: приёмка за независимым ревьюером.

## 0. Границы прогона

- Читались только файлы этого worktree: `.ai-workflow/KTO_GUI_INPUTS/*`,
  `MartinAI/`, `learning_kto06/`, git-состояние.
- Внешние каталоги (`D:\Projects\Martin-Model-Training\...`) в этом прогоне **не**
  запрашивались, не сканировались и не перечислялись. Их пути остались
  read-only настройками времени выполнения (`lora_engine.DEFAULT_*`,
  переопределяются `MARTIN_LORA_BASE_DIR` / `MARTIN_LORA_ADAPTER_DIR`).
- `Remove-Item` не вызывался. `--basetemp` — изолированный каталог внутри worktree
  (`.ai-workflow/KTO_GUI_INPUTS/_r2_tmp`, родитель каталога создаётся заранее).
- Незакоммиченные правки сохранены; артефакты прошлых раундов не тронуты.

## 1. Что сделано

- [x] Прочитаны `TASK_R2.md`, `TASK_R1.md`, `LOCAL_REFERENCE.md`, `HANDOFF.md`.
- [x] Воспроизведены 8 падений `MartinAI/tests/test_kto_gui_stage.py`
      (18 passed / 8 failed; вывод сохранён в `_r2_tmp/fail_before.txt`).
- [x] Единый договор ошибок GUI (T1) — 4 падения закрыты.
- [x] Исправлены тестовые двойники и ожидание конкретного события (T2) — 4 падения закрыты.
- [x] Ручной путь проверен интеграционным тестом на **настоящих** Tk-виджетах (T3),
      новый файл `tests/test_kto_window_flow.py`.
- [x] Автотесты движка с mock loader (T4), новый файл `tests/test_lora_engine.py`;
      при этом найден и исправлен реальный дефект relay (см. §4).
- [x] Регрессии, Ruff, Bandit, финальный отчёт (T5).

## 2. Восемь сбоев GUI KTO: причина → правка → проверка

| # | Тест | Причина | Правка | Проверка |
|---|------|---------|--------|----------|
| 1 | `test_explicit_choice_is_persisted_and_a_broken_file_is_reported` | `KtoError` был `RuntimeError`, тесты ждут `HomeError` | `KtoError(HomeError)`, `super().__init__(code)`, `.code`/`.detail`; `__init__`/`toggle_enabled`/`status()` ловят `(HomeError, OSError)`; `_describe()` читает `error.args`, `code_message` знает `invalid_json`/`invalid_engine_settings` | `test_kto_gui_stage.py` (30 passed) |
| 2 | `test_derived_config_rejects_unknown_mock_scenarios` | то же | то же | то же |
| 3 | `test_incomplete_manual_feedback_is_refused_with_a_code` | то же | то же | то же |
| 4 | `test_cycle_is_refused_while_kto_is_switched_off` | то же | то же | то же |
| 5 | `test_cancelled_cycle_is_summarised_and_logged` | у двойника `GateBackend` не было `name`, `orchestrator.py:355` давал `ERROR:AttributeError` | `GateBackend.name = "gate"` | итог `TRAINING_CANCELLED:CANCELLED` в журнале и истории |
| 6 | `test_window_renders_status_and_history` | асинхронный первичный `refresh()` в конструкторе | хелпер `take(window, "_show_state")`: ждёт **именованное** событие и падает на любом `"error"` | тест |
| 7 | `test_submit_feedback_sends_the_form_values` | очередь отдавала событие первичного refresh | тот же `take(window, "_show_feedback")` после отправки формы | тест |
| 8 | `test_panel_opens_one_kto_window_and_clears_it_on_close` | у `FakeWindow` не было `destroy()` (`dialogue_gui.py:226`) | `FakeWindow.destroy()` ставит `alive = False` | тест |

Ни одна проверка не удалена и не ослаблена: `take()` намеренно падает при любом
`("error", …)` в очереди, а четыре ассерта на тип ошибки оставлены как есть.

Дополнительно (TASK_R2 §1, «кнопка KTO доступна, появление окна не запускает цикл»):
`test_kto_button_is_available_and_disabled_only_while_closing` (headless `render()`
через `test_voice_dialogue.panel_without_tk()` + `panel.kto_button = Mock()`) и
`test_opening_the_window_never_starts_a_cycle` (`run_cycle`/`plan` отсутствуют в
вызовах после конструирования). Файл вырос с 26 до 30 тестов.

T3 (`tests/test_kto_window_flow.py`, 4 теста, настоящие Tk-виджеты, реальный
pipeline, синтетические записи): ручной mock-цикл с «Диагностикой» и ссылкой на
отчёт, ошибочный итог с причиной pipeline, отказ второго параллельного запуска и
отмена с записью в журнал, отмена из **переоткрытого** окна, которое наследует
активный цикл. Пользовательские промпты в лог не попадают (проверяется в тестах
stage-файла).

## 3. Изменённые файлы

Правки этого раунда (все — в worktree, без коммита):

- `MartinAI/martin_ai/kto_bridge.py` — `KtoError(HomeError)`; `KtoService.status()`
  ловит `(HomeError, OSError)`.
- `MartinAI/martin_ai/kto_gui.py` — импорт `HomeError`; `KtoWindow.__init__` и
  `toggle_enabled` ловят `(HomeError, OSError)`; `_describe()`/`code_message`
  рендерят любой `HomeError` по коду.
- `MartinAI/martin_ai/dialogue_gui.py` — выбор движка `lora` (явное подтверждение,
  preflight до остановки рабочего backend), `lora_preflight_result`,
  `maybe_rollback_lora`, `lora_smoke_result`, `test_lora_engine`, откат при
  `lora_*`-коде ошибки; форматирование Ruff.
- `MartinAI/martin_ai/engine_settings.py` — `MODES["lora"]` и тексты всех
  `lora_*`/`kto_*` кодов в `ERRORS`.
- `MartinAI/martin_ai/chasm_dialogue_runtime.py` — ветка `elif lora:` монтирует
  loopback-relay вместо `llama-server`.
- `MartinAI/martin_ai/lora_engine.py` — preflight/loader/evidence/smoke;
  в этом прогоне: `# nosec B615` с обоснованием (локальный каталог,
  `local_files_only=True`) и форматирование.
- `MartinAI/martin_ai/lora_relay.py` — **исправлен дефект**: обработчик вызывал
  `self.generate(body)` вместо `relay.generate(body)` (см. §4).
- `MartinAI/tests/test_kto_gui_stage.py` — правки двойников и ожидания событий,
  4 новых теста.
- `MartinAI/tests/test_kto_window_flow.py` — новый файл, реальный Tk.
- `MartinAI/tests/test_lora_engine.py` — новый файл, 48 тестов движка.

## 4. Найденный дефект: relay не отвечал ни на один запрос

В `lora_relay.py` внутри `do_POST` стояло `text = self.generate(body)`. `self` —
экземпляр `BaseHTTPRequestHandler`, у которого метода `generate` нет, поэтому
`AttributeError` не попадал в список перехваченных исключений, соединение
закрывалось без ответа, и Chasm получил бы обрыв вместо ответа модели. То есть
ветка `lora` была нерабочей целиком, независимо от весов. Исправлено на
`relay.generate(body)`; покрыто тестами
`test_relay_answers_a_chat_completion_from_the_loaded_adapter` и соседними.

## 5. Точный статус настоящего LoRA

- **Проверено тестами (double/mock loader):** preflight всех блокеров
  (`lora_base_missing`, `lora_base_incomplete`, `lora_adapter_missing`,
  `lora_adapter_incomplete`, `lora_adapter_config_invalid`,
  `lora_adapter_base_mismatch`, `lora_runtime_missing`), подтверждение
  метаданных адаптера (LORA / CAUSAL_LM / r=8 / alpha=16 / `Qwen/Qwen3.5-4B`),
  шов загрузки `load_engine(..., loader=…)`, доказательство подключения адаптера
  (`lora_modules` > 0, иначе `lora_adapter_not_applied` — ответ базовой модели
  работой LoRA не считается), жадная генерация и пустой ответ как ошибка,
  короткий ответ через локальный HTTP-transport (включая `stream`, 503 на
  параллельный запрос, отказ на недопустимый payload), откат движка при отказе.
- **Не проверено:** реальная загрузка `Qwen3.5-4B-BF16` + `adapter_model.safetensors`
  (24 804 160 байт) и реальный инференс. В `py -3.12` (3.12.10) нет `torch`,
  `transformers`, `peft`; внешние веса в этом прогоне не читались. Это отдельный
  пункт проверки ревьюера; результаты mock-прогонов с реальными не суммируются.

Команда для завершающего smoke в совместимом окружении (из `MartinAI/`):

```powershell
# 1) какой интерпретатор подходит: тот, где есть весь стек
py -3.12 -c "import torch, transformers, peft; print(torch.__version__, transformers.__version__, peft.__version__)"

# 2) preflight без загрузки весов (печатает JSON, ничего не скачивает)
py -3.12 -m martin_ai.lora_engine --inspect

# 3) реальная загрузка базы и адаптера + одна короткая синтетическая генерация
py -3.12 -m martin_ai.lora_engine --smoke
```

Если подходящий интерпретатор — отдельный venv, замените `py -3.12` на его
`python.exe` (например `& "<venv>\Scripts\python.exe" -m martin_ai.lora_engine --smoke`
из каталога `MartinAI`). Пути базы/адаптера можно переопределить без правки кода:

```powershell
$env:MARTIN_LORA_BASE_DIR = "<каталог базы>"
$env:MARTIN_LORA_ADAPTER_DIR = "<каталог адаптера>"
```

Ожидаемый успешный вывод: `{"ok": true, "reply_chars": N, "adapter_loaded": true,
"lora_modules": >0, "rank": 8, "alpha": 16, ...}`. Загрузка идёт с
`local_files_only=True`: скачивания и облачной подмены нет.

## 6. Прогоны и результаты

Все прогоны — `py -3.12`, `--basetemp` внутри worktree, `-p no:cacheprovider`.

| Прогон | Команда (рабочий каталог) | Результат |
|--------|---------------------------|-----------|
| KTO GUI (stage) | `py -3.12 -m pytest tests/test_kto_gui_stage.py -q` (`MartinAI`) | **30 passed** |
| KTO GUI (real Tk) | `py -3.12 -m pytest tests/test_kto_window_flow.py -q` (`MartinAI`) | **4 passed** |
| Движок LoRA | `py -3.12 -m pytest tests/test_lora_engine.py -q` (`MartinAI`) | **48 passed** |
| Весь MartinAI | `py -3.12 -m pytest tests -q` (`MartinAI`) | **2348 passed, 0 failed** |
| KTO pipeline | `py -3.12 -m pytest tests -o addopts="" -q` (`learning_kto06`) | **76 passed** |
| Ruff | `py -3.12 -m ruff check martin_ai tests` (`MartinAI`) | All checks passed |
| Ruff format | `py -3.12 -m ruff format --check martin_ai tests` | 131 files already formatted |
| Bandit | `py -3.12 -m bandit -r martin_ai -x .tmp` (`MartinAI`) | 0 issues (High 0 / Medium 0 / Low 0) |
| Ruff (pipeline) | `py -3.12 -m ruff check martin_learning tests` (`learning_kto06`) | All checks passed |

Замечания по прогонам:

- Рабочий каталог важен: из `MartinAI` — 2348 passed; из корня репозитория три
  теста (`test_chasm_text.py::test_windows_redirected_console_is_utf8`,
  `test_panel_a132.py::test_default_checkbox_and_help_build_without_opening_runtime`,
  `test_persona_a14_integration.py::test_hidden_gui_builds_profile_controls_without_starting_workers`)
  падают из-за путей относительно cwd — поведение было до этого раунда, от правок
  раунда не зависит (проверено повторным прогоном из `MartinAI`).
- Ruff считается по `martin_ai tests`: неотслеживаемые остатки прошлых раундов
  `MartinAI/.tmp_probe.py` и `MartinAI/.tmp_probe2.py` дают замечания, но удалять
  их раунд запрещает; в код раунда они не входят.
- Baseline полного набора, зафиксированный ранее для этого worktree, — 2219 passed;
  сейчас 2348 passed. Прирост дают три файла раунда (48 + 30 + 4) и тесты,
  добавленные в ходе раунда ранее; пофайловое сравнение с baseline в этом прогоне
  не проводилось.

## 7. Ограничения и что осталось за рамками

- Реальный инференс на указанном адаптере — **не проверен** (§5).
- Ветка выбора движка в `chasm_dialogue_runtime.run()` (`elif lora:` → монтирование
  relay, установка `CHASM_LLM_ENDPOINT`) покрыта чтением и линтом, но не
  автотестом: `run()` поднимает `tasklist`, `WindowsJob`, порты и дочерний
  `chasm-desktop.exe`. Так же не покрыты ветки `openai`/`magnitude` — это
  существующий уровень покрытия, а не ослабление.
- Живой GUI-прогон в игровом профиле не выполнялся: игровые профили и активные
  настройки пользователя вне рамок раунда.
- `learning_kto06/` не изменялся; его собственный Ruff-конфиг (line-length 100,
  `E,F,W,I,UP,B,SIM`) не затрагивался.
