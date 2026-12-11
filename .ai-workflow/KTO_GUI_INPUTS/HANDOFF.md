# HANDOFF — GUI KTO + локальный LoRA-движок (R1)

**Worktree:** `D:\Projects\MARTIN-BRIDGE-CONTEXT-02`, ветка `mimo/martin-bridge-context-02`,
HEAD `82bb6f7` (не изменялся). Коммитов, пушей и развёртывания не было.
**Статус на момент этой записи:** IN PROGRESS (файл создан в начале работы, обновляется по ходу).

## 0. Границы этого прогона

* Читались **только** файлы этого worktree (`.ai-workflow/KTO_GUI_INPUTS/*`,
  `MartinAI/`, `learning_kto06/`, `AGENTS.md`, git-состояние).
* Внешние каталоги (`D:\Projects\Martin-Model-Training\...`) в этом прогоне **не**
  запрашивались и не сканировались — согласно `LOCAL_REFERENCE.md`. Их пути остались
  настройками времени выполнения (read-only).
* Реальный end-to-end inference на внешнем адаптере — **отдельный пункт проверки**
  ревьюера (см. §5, «Не проверено в этом прогоне»).
* Незакоммиченный пакет `learning_kto06/` сохранён без изменений: правки только
  в `MartinAI/`, документации и тестах.

## 1. Фактическая точка запуска

| Что | Значение |
|---|---|
| Основной сценарий | `Start-A14-Persona.bat` → `pythonw -m martin_ai.unified_gui` (cwd `MartinAI`, `PYTHONPATH=MartinAI`) |
| Базовый класс окна | `MartinAI/martin_ai/unified_gui.py::Panel` наследует `dialogue_gui.py::Panel` |
| Экран выбора движка | `dialogue_gui.Panel.build()` — combobox `engine_combo` + «Применить движок»/«Настроить OpenAI»/«Проверить API»; режимы в `engine_settings.MODES` |
| Где живёт LLM | дочерний процесс `martin_ai.dialogue_memory` → `character_launcher` → `chasm_memory_a4.main` → `chasm_dialogue_runtime.Backends.run()` выбирает backend по `engine-settings.json` (`openai` | `magnitude` | `local` llama.cpp+GGUF) |
| Окно журналов | вкладка «Диагностика» (`Panel.log`), метод `Panel.write()` |
| Пакет обучения | `learning_kto06/martin_learning` (CLI `python -m martin_learning`), SQLite `outputs/learning/learning.sqlite3` |

Другие запускатели (совместимость): `Start-A12-Unified.bat`, `Start-A13.bat`,
`Start-Ai-Character.bat`, `Start-Ai-Character-Voice.bat`, `Start-MartinVoice-GUI.bat`,
`Start-A14-Magnitude.bat`. Проверка — §5.

## 2. Что сделано (обновляется)

- [x] Прочитаны входные задания и `LOCAL_REFERENCE.md`; проверены git, `AGENTS.md`, точка запуска.
- [x] Инвентаризация `learning_kto06` (config/storage/scheduler/orchestrator/reporting/backends) и GUI-модулей.
- [x] Создан этот HANDOFF.
- [ ] GUI: кнопка «KTO» + отдельное окно (статус, ручной ввод/импорт оценок, mock/dry-run, отмена, история, итог).
- [ ] Итог цикла в существующем окне журналов + восстановление из сохранённой истории.
- [ ] Движок «Qwen3.5-4B + Martin LoRA»: профиль, preflight, офлайн-загрузка base+PEFT, loopback-эндпоинт, откат при ошибке.
- [ ] Тесты (mock loader, синтетические фикстуры), Ruff, Bandit, изолированный GUI smoke.
- [ ] Документация и финальный отчёт.

## 3. Изменённые файлы (обновляется)

Пока нет.

## 4. Команды проверки (обновляется)

Будут приведены фактические команды и результаты.

## 5. Не проверено в этом прогоне (переносится в независимую проверку)

* Реальная загрузка `Qwen3.5-4B-BF16` + PEFT-адаптера и инференс: в проверенном
  интерпретаторе (`py -3.12`) отсутствуют `torch`, `transformers`, `peft`;
  внешние каталоги весов в этом прогоне не сканировались. Загрузчик покрыт
  mock-тестами; фактический запуск — пункт ревьюера.
* Живой GUI-прогон с реальным микрофоном/игрой не выполнялся.
