# A10 — handoff MiMo на независимый аудит Codex (Rev 3)

Дата: 17.11.2026. Реализатор: MiMo. Ревизия: **Rev 3 — точечное исправление
R2-M2 по повторному аудиту Codex** (`A10_CODEX_AUDIT_REV2_RU.md`,
verdict NOT READY: M1/M3/L1 закрыты и сохранены, M2 частично закрыт,
осталась гонка R2-M2 при reconnect).
Статус: исправление R2-M2, регрессии и автопроверки завершены; изменения
после этого файла приостановлены до повторного аудита Codex.

Аудиты `A10_CODEX_AUDIT_RU.md`, `A10_CODEX_AUDIT_REV2_RU.md` и старый
`.ai-workflow` **не изменялись**. Самопроверка/само-аппрув не выполнялись
(по явному указанию пользователя); следующий шаг — независимый аудит Codex
по новому diff. Объём Rev 3 — **только R2-M2**: без рефакторинга и расширения
объёма; M1/M3/L1 и прочие места кода не изменялись.

## 1. База, ветка, HEAD

| Поле | Значение |
|---|---|
| Проект | `D:\Projects\Ai-character` (linked worktree Offline-Companions-Reborn) |
| База | `08de97d0bd8f4f97af65f298f3c7f8fc06455ca6` (принятая A9 + RU noise) |
| Ветка | `codex/a10-game-context` |
| HEAD | `08de97d0bd8f4f97af65f298f3c7f8fc06455ca6` (коммитов нет — по заданию §8) |
| Diff | рабочее дерево поверх базы; `git diff --check` exit 0 |

Коммит/push/merge/deploy **не выполнялись**. Игра/GUI/модель/микрофон/звук
не запускались. Зависимости не устанавливались.

## 2. Ответ на каждый пункт аудита

Разделы M1/M2/M3/L1 ниже — ответ на первый аудит (`A10_CODEX_AUDIT_RU.md`);
они остаются в силе и в Rev 3 **не изменялись**. Новый пункт Rev 3 — R2-M2.

### R2-M2 — событие останавливаемого процесса восстанавливает сводку при reconnect

Исправлено точечно в `MartinAI/martin_ai/dialogue_gui.py` (две связанные
правки; другие файлы реализации в Rev 3 не менялись):

1. **Ветка `kind == "game_context"` в `handle`** (ранее безусловный вызов
   `apply_game_context`) теперь игнорирует диагностику останавливаемого
   процесса: `apply_game_context` вызывается только при
   `isinstance(value, dict)` **и** `not self.closing` **и**
   `not self.restarting` **и** `self.mode not in {"stopping", "stopped"}`.
   Это повторяет уже существующий фильтр prompt/choice (они учитывают
   `restarting`) и рекомендацию аудита «игнорировать game_context … при
   restarting/closing/остановке».
2. **`start_memory()`** первой строкой снимает `self.restarting = False`:
   только новый разрешённый запуск возвращает приём сводки, после чего
   свежий снимок нового поколения заменяет маркер недоступности
   (`test_gui_reconnect_and_start_memory_invalidate_then_fresh_wins`
   сохранён и проходит).

Свойства гонки закреплены явно:

- **Поколение не меняется при остановке.** `reconnect()` по-прежнему не
  увеличивает `memory_generation` (воспроизведение аудита: поколение 4
  остаётся 4 до `start_memory()`), поэтому `stopped` старого процесса,
  фильтр владения процессами (`source[1] != memory_generation`) и
  освобождение микрофона не затронуты.
- **`stopped` обрабатывается и во время остановки** (`mode="stopped"`,
  `invalidate_game_context()`, `off()` — как раньше).
- **Маркер «Состояние Bridge: недоступно / устарело (UNKNOWN)» держится
  весь интервал** между `reconnect()` и `start_memory()` (включая состояние
  после `stopped`); запоздалое событие ещё текущего поколения его не
  заменяет.
- **После нового старта свежая диагностика принимается** (снимок нового
  поколения отрисовывается); события прежнего поколения по-прежнему
  отбрасываются фильтром владения.
- Ошибки уровня ввода сводку не инвалидруют; overflow-путь, epoch-ошибки,
  чистая остановка и граница M2 — без изменений.

Регрессии (добавлены в `MartinAI/tests/test_game_context.py`, +5 прогонов;
прежние тесты не изменялись):

- `test_gui_late_current_generation_game_context_during_reconnect_stays_unknown`
  — воспроизведение аудита: поколение 4, свежий снимок, `reconnect()` →
  UNKNOWN и `memory_generation == 4`; запоздалое `("memory", 4)`
  game_context не трогает сводку; `stopped` по-прежнему обрабатывается
  (mode stopped, `voice.stop`, маркер UNKNOWN); повторное запоздалое
  событие до `start_memory()` также игнорируется.
- `test_gui_late_current_generation_game_context_during_closing_stopping_stays_unknown`
  — параметризовано `closing` / `stopping` / `stopped`: запоздалое событие
  текущего поколения в каждом из этих состояний не обновляет сводку
  (closing через `close()`, stopping/stopped — соответствующий `mode`).
- `test_gui_new_generation_game_context_after_restart_is_accepted` —
  reconnect → stopped → `start_memory()` (поколение 4→5): свежий снимок
  поколения 5 принимается («эпоха: 7»), поколение 4 игнорируется.

Имеющийся `test_gui_ignores_late_game_context_from_old_process` (только
прежнее поколение после его смены) сохранён; новая регрессия ловит именно
интервал **между `reconnect()` и `start_memory()`** при ещё текущем
поколении — тот пробел, который указал аудит Rev 2.

### M1 — UNKNOWN контроллеров не превращается в «работа: нет»

Исправлено. `game_context.py:112–158` (`diagnostic_view`): полнота controllers
отделена от наличия корневой telemetry. Новое поле `controllers_partial`
(True — хотя бы один из 8 отслеживаемых контроллеров не подтверждён
True/False). `dialogue_gui.py:519–533` (`apply_game_context`):

- `работа: нет` — только при достоверных False по всему набору из 8;
- частично известный набор без True → `работа: н/д (частично)`
  (признак неполноты сохранён, вывода «нет» нет);
- есть True → только подтверждённые активные + маркер `+н/д`
  (например `harvest+н/д`), вывода об остальных нет;
- нет telemetry → `работа: н/д` (как раньше).

Регрессии (через конечный GUI, `Panel.handle` → `game_context_status`):
`test_game_context.py::test_gui_controllers_unknown_never_becomes_no_work`
(rest-only, combat-only, all-null, часть False, полный all-False, True+UNKNOWN),
`test_gui_epoch_and_full_actives_rendered_without_partial_marker`.
Наборы полей обновлены: whitelist `apply_game_context`, `GAME_CONTEXT_KEYS`
(`voice_dialogue.py`), `unavailable_view` (`controllers_active: None`).

### M2 — сводка Bridge явно инвалидируется при потере контекста

Исправлено. В `game_context.py:97` введён `CONTEXT_LOSS_CODES` (9 кодов потери
сессии/состояния/источника): прежние 7 + `new_epoch_choose_continue_or_new_conversation`
+ `previous_outcome_unknown_choose_new_conversation` (тот же класс — реестр
диалога не готов).

- `chasm_memory_a4.py:270` — per-turn обработчик вызывает
  `emit_game_context_unavailable` для `CONTEXT_LOSS_CODES` (новая эпоха включена);
  фатальные except-ветки публикуют unavailable безусловно.
- `dialogue_gui.py` — `invalidate_game_context()` (строка 462) выставляет
  «Состояние Bridge: недоступно / устарело (UNKNOWN)» явно; вызывается из:
  `handle` `kind == "error"` при коде из `CONTEXT_LOSS_CODES` (строки 634–636),
  `handle` `kind == "stopped"` (строки 638–639, чистая остановка — безусловно),
  `start_memory` (строка 305), `reconnect` (строка 321), queue-overflow путь
  в `poll()` (строка 915, остановка памяти). Граница осознанная: ошибки уровня ввода
  (`unknown_local_command`, `speech_unavailable` и т.п.) сводку не инвалидируют —
  наблюдаемое состояние при них не терялось; это закреплено тестом
  `test_gui_non_context_errors_keep_summary`.
- Фильтрация `memory_generation` сохранена; запоздалый event прежнего процесса
  отбрасывается (`test_gui_ignores_late_game_context_from_old_process`).
- После успешного reconnect/start новый процесс публиковал свежий проверенный
  снимок (startup-read → `emit_game_context`); тест
  `test_gui_reconnect_and_start_memory_invalidate_then_fresh_wins` проверяет
  сценарий «свежий снимок заменяет маркер недоступности».

Регрессии: `test_gui_epoch_error_and_clean_stop_invalidate_summary` (ошибка
новой эпохи и clean stop после успешного снимка — прямые пробы аудита,
обращённые к пост-исправному ожиданию),
`test_process_publishes_details_without_extra_reads_and_epoch_error_invalidates`
(процессная сторона: epoch-ошибка → game_context unavailable; ошибка ввода — нет).

Оставшийся пробел M2, найденный повторным аудитом (фильтр не покрывал весь
интервал остановки — гонка R2-M2), закрыт в Rev 3: см. раздел R2-M2 выше.

### M3 — огромный optional-int не блокирует диалог

Исправлено. `game_context.py:35` (`_number`): целые проверяются диапазоном
**до** любого float-преобразования (`type is int` → `0 <= value <= maximum`
точным сравнением Python; `math.isfinite` только для float). `10**400` больше
не вызывает OverflowError и не отвергает снимок. Обязательная валидация
snapshot (`chasm_text.number`) не ослаблялась.

Регрессии: `test_huge_int_optional_numbers_only_reject_their_own_field`
(положительные/отрицательные огромные int для comfort, remaining_s,
reason_age_s, description_age_s — UNKNOWN становится только поле),
`test_huge_int_does_not_block_snapshot_or_other_fields` (проба аудита через
`snapshot_facts`: снимок проходит, `comfort: null`, остальное на месте).

### L1 — диагностика не задерживает готовый ответ (решение + измерения)

Решение (основная рекомендация аудита): диагностика переиспользует данные
**существующего чтения**, без собственных GET.

- `chasm_dialogue.py:41–48` — `PersistentDialogue.current()` читает через
  `bridge.current_details()` и сохраняет `verified_details = (identity, facts,
  has_telemetry)` того же чтения (привязка к identity/epoch проверена там же;
  `observed_at_utc` и `epoch` попадают в сводку — строка GUI показывает
  «Bridge · время · эпоха: N · …»).
- `chasm_memory_a4.py:254–263` — порядок после `dialogue.ask()`:
  `events("answer")` → печать → `speaker.speak(answer)` →
  `emit_game_context(events, dialogue.verified_details)`. Публикация
  диагностики чистая (без I/O) и идёт **после** готового ответа и начала речи.
- `chasm_memory_a4.py:69–81` — `emit_game_context(events, details)` больше не
  делает HTTP; startup-чтение объединено в один `current_details()`
  (строка 137), т.е. 2 GET вместо прежних 4 при старте.

Измерения (17.11.2026, инструменты того же venv, без игры):

| Проверка | Результат |
|---|---|
| GET Bridge на ход диагностики после ask | **0** (регрессия: `bridge.current_details.call_count == 1` только на старте, `bridge.request.call_count == 0`) |
| Публикация готового ответа при медленной диагностике (шаг намеренно замедлён до 400 мс) | ответ опубликован на **+0.00 мс** после возврата `ask()`; game_context-event на +400.08 мс; задержки ответа/начала речи нет |
| CPU сборки контекста (максимальный optional-набор, 2000 итераций) | `optional_facts` ≈ 98 µs, `snapshot_facts` ≈ 113 µs, `diagnostic_view` ≈ 2 µs на вызов |
| Прежний бюджет задержки (удалён) | 2 синхронных GET × timeout=2 с = до 4 с номинального бюджета между ask и answer — устранён полностью |

Точное сетевое время реального Bridge в игре не измерялось (игра не
запускалась по ограничениям); номинальный бюджет — не игровой лаг, это честно
зафиксировано. Регрессии: `test_slow_diagnostics_do_not_hold_ready_answer`
(медленная диагностика не держит ответ: `answer → speak → game_context`),
`test_process_publishes_details_without_extra_reads_and_epoch_error_invalidates`
(0 дополнительных чтений).

## 3. Изменённые и новые файлы (относительно базы)

В Rev 3 менялись **только два файла**: `dialogue_gui.py` (исправление
R2-M2) и `tests/test_game_context.py` (новые регрессии R2-M2). Остальные
файлы списка остаются с подтверждёнными аудитом Rev 2 содержимым и хешами.

Изменённые реализации (добавились в Rev 2: `chasm_dialogue.py`; в Rev 3:
`dialogue_gui.py`):

- `MartinAI/martin_ai/chasm_text.py`
- `MartinAI/martin_ai/chasm_dialogue_transport.py`
- `MartinAI/martin_ai/chasm_dialogue.py`
- `MartinAI/martin_ai/chasm_memory_a4.py`
- `MartinAI/martin_ai/dialogue_gui.py`
- `MartinAI/martin_ai/voice_dialogue.py`

Новые реализации:

- `MartinAI/martin_ai/game_context.py`

Изменённые тесты (добавились в Rev 2: `test_chasm_dialogue/facts/reflection/a5`,
`test_dialogue_speech` — мостовые fakes `bridge.current_details` для нового
маршрута чтения `PersistentDialogue.current`; поведение тестов не менялось;
в Rev 3 не изменялись):

- `MartinAI/tests/test_chasm_text.py`
- `MartinAI/tests/test_voice_dialogue.py`
- `MartinAI/tests/test_chasm_dialogue.py`
- `MartinAI/tests/test_chasm_facts.py`
- `MartinAI/tests/test_chasm_reflection.py`
- `MartinAI/tests/test_chasm_a5.py`
- `MartinAI/tests/test_dialogue_speech.py`

Новые тесты:

- `MartinAI/tests/test_game_context.py` (в Rev 3 добавлены три регрессии
  R2-M2: +5 прогонов; прежние тесты файла не изменялись)

Документация:

- `docs/compose/spec/a10-game-context.md` (feature-документ compose, в Rev 2
  и Rev 3 не менялся)

Временный диагностический файл — **оставлен в дереве намеренно**, в список
сдачи по §8 (16 путей) не входит, реализацией/тестом не является:

- `MartinAI/_repro_r2m2.py` — одноразовая репродукция пробы аудита R2-M2 на
  реальных методах Panel (fake Tk/процесс). Команда его запуска с
  последующим удалением была отклонена системой разрешений; файл **не
  выполнялся и не удалялся** (по указанию пользователя остаётся для
  отдельной инспекции Codex). Эквивалентный сценарий уже покрыт регрессией
  `test_gui_late_current_generation_game_context_during_reconnect_stays_unknown`
  (целевой прогон: 7 passed). SHA-256 файла приведён в разделе 8 отдельно.

Не изменялись: `src/`, `tools/`, DLL, профили, `.ai-workflow`, COMBAT-VOICE-01,
MartinVoice, MartinBridge, OCRS, другие worktree, `USER_CONFIRMED_FACTS`,
`MartinAI/chasm/A10_CODEX_AUDIT_RU.md`, `MartinAI/chasm/A10_CODEX_AUDIT_REV2_RU.md`,
`MartinAI/chasm/A10_MIMO_TASK_RU.md`.

## 4. Поведение (сводка)

1. **`game_context.optional_facts(raw)`** — whitelist только
   `companion.telemetry`: combat / equipment / activity / rest (A10 §4.1).
   Булевы — только `type is bool`; числа: int — точная проверка диапазона без
   float-преобразования, float — `isfinite` + диапазон; строки ≤256→160, без
   control/`<>{} `; `target_name` только при `has_target is True`; `reported.*`
   только при возрасте ≤ порога (reason 180 с, description 90 с). Пустой/неверный
   контейнер → полный UNKNOWN. Кэша между снимками нет.
2. **`snapshot` / `snapshot_facts`** — обязательные проверки не ослаблены;
   `len(context) > 6000` → `state_unavailable`. Сигнатура `snapshot()`
   сохранена.
3. **Диагностика** — `diagnostic_view(facts, telemetry, epoch)` из уже
   проверенного чтения; сводка несёт `observed_at_utc` и `epoch`; UNKNOWN → «н/д».
4. **GUI** — строка `Bridge · время · эпоха · телеметрия · бой · цель · режим ·
   работа · отдых`; «работа: нет» только для подтверждённого полного all-False;
   недоступное/устаревшее состояние помечается явно
   («недоступно / устарело (UNKNOWN)»); токен/raw/конфиг не отображаются.
5. **Транспорт** — Bridge только GET health/state; Chasm только существующие
   POST live-chats; `actionBookScopes=[]`; ответ модели не парсится в команды.

## 5. Автопроверки (команды, exit code, счётчики)

Из `D:\Projects\Ai-character\MartinAI`, инструменты
`D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts`,
`PYTHONPATH=D:\Projects\Ai-character\MartinAI`, `PYTHONDONTWRITEBYTECODE=1`:

| Команда | Exit | Результат |
|---|---|---|
| `python.exe -m pytest -q` | 0 | **708 passed** in 37.85s (Rev 2: 703; Rev 1: 688; база A9: 626) |
| `python.exe -m pytest -q tests/test_game_context.py -k "reconnect or closing or new_generation or late"` | 0 | **7 passed**, 75 deselected in 0.17s (новые R2-M2 + прежние смежные) |
| `ruff.exe check martin_ai tests` | 0 | pass, «All checks passed!» |
| `ruff.exe format --check martin_ai tests` | 0 | pass, 53 files formatted |
| `bandit.exe -q -r martin_ai` | 0 | pass |
| `git diff --check` | 0 | clean |

708 = 703 (Rev 2) + 5 новых прогонов R2-M2 (1 + 3 параметризации + 1).
Зависимости не устанавливались. Покрытие §5 задания: пункты 1–9 — в
`tests/test_game_context.py` (+ обновлённые `test_chasm_*`, `test_ui_state.py`,
`test_voice_dialogue.py`, `test_dialogue_speech.py`); пункт 10 — полная
регрессия 708. Mock LLM не доказывает отсутствие галлюцинаций; payload и
границы транспорта проверены отдельно (существующие тесты сохранены).

## 6. Ручные проверки

**Выполнено отдельно:** не выполнялось в рамках этой сдачи.

**Отложено до аудита Codex / ручной приёмки (§7 задания):**

- Старый/пустой optional-контракт: диалог работает, UNKNOWN не выдуманы.
- Свежая телеметрия: бой/цель/оружие/работу/отдых; сверка ответа и payload.
- «Вижу тролля, пойдём его бить?» без цели — обсуждение, ноль игровых POST.
- Выход в меню, epoch, reconnect, ON/OFF/quit, нет лишних процессов;
  полное освобождение микрофона и сессионная отмена A10.
- Время сборки контекста и размер payload в реальной сессии (CPU-часть измерена
  в §2; сетевое время — только с реальным Bridge).
- Наличие телеметрии в профиле New не подтверждено; DLL не менялась.

## 7. Ограничения

- Контекст ≤6000 символов (`MAX_CONTEXT_CHARS` в `chasm_text.py`).
- Сводка GUI обновляется по событиям памяти, не непрерывно.
- Телеметрия продьюсера: `retreating`/`retreat_reason`/`shield_name`/
  `tool_name` часто null; `combat.target_name` — имя цели, не LOS.
- Инвалидация сводки на ошибке — по списку `CONTEXT_LOSS_CODES`
  (см. M2); ошибки уровня ввода сводку не помечают — граница зафиксирована
  тестом.
- `PersistentDialogue.current()` теперь требует `bridge.current_details()`;
  тестовые fakes обновлены (раздел 3), реальный `LocalJSON` метод имеет.

## 8. SHA-256 изменённых/новых файлов реализации и тестов (финальные, Rev 3)

```
9ed403f7ce79ef0e2cc5f9aa26d633c73b7c9e00e124771e46d856a9cfc6745e  MartinAI/martin_ai/game_context.py
e1ea81192fe2c360da9190eb10ea6c628591d92fade5d7422648f6a802c07793  MartinAI/martin_ai/chasm_text.py
b574fb40c3635ad8cdd720de0c3676ca0097b47d427fb4e2a1cb4db7408c1028  MartinAI/martin_ai/chasm_dialogue_transport.py
12015e273e5cce7cf78bd3cb9061e10d4301e98897d208b81850265638b28692  MartinAI/martin_ai/chasm_dialogue.py
1088eb7c0fa57a23c56ecb596084709c2bad18293e0299e96665ca22ca1d1f24  MartinAI/martin_ai/chasm_memory_a4.py
ad0e0cc5139e06a19b2f1056b6c62e6663e9e603bad9abe8dce6f97754d25f5d  MartinAI/martin_ai/dialogue_gui.py
78a6aad2e498a320a06c6882b5310b5916be4f953c2f021afab82fa3ff5c63b1  MartinAI/martin_ai/voice_dialogue.py
08906de2a0a5669e8e795ee061625060ef7f13a696066a1caedd446e88f21d06  MartinAI/tests/test_game_context.py
a7730fd6f2f1957f20fa5874fff3baedd315bf3d98ad7c8cc3d6d304548c8e61  MartinAI/tests/test_chasm_text.py
3f93f955d68dd54e2740597587a4bfb4c5b3a2dfa40ffacec7adab0384924556  MartinAI/tests/test_chasm_dialogue.py
dd813b21ae14b8f3a625bc2f0c16ca26cad5d16e38fffbd386a2390912eb45af  MartinAI/tests/test_chasm_facts.py
d3ccebff6141095e8e7668dec66de0fb853a3b805113edbf8d539c625fdf0d71  MartinAI/tests/test_chasm_reflection.py
088d7f0009100c08de9fd769d451d056745f67daa38cf152d05134f6232b607d  MartinAI/tests/test_chasm_a5.py
306a54493e40d1397e6e107e65c5647d40d267a2eef366ab1579cf5c084588ff  MartinAI/tests/test_dialogue_speech.py
9813cb61d526140ac890ce62e7c4e8daebee6b128513304235ef10a99aa61d11  MartinAI/tests/test_voice_dialogue.py
2666422b84ee75ae98c404679d770aaa289dd85651417ae6f41aa882713266bd  docs/compose/spec/a10-game-context.md
```

Список путей (относительно корня Ai-character):

```
MartinAI/martin_ai/game_context.py
MartinAI/martin_ai/chasm_text.py
MartinAI/martin_ai/chasm_dialogue_transport.py
MartinAI/martin_ai/chasm_dialogue.py
MartinAI/martin_ai/chasm_memory_a4.py
MartinAI/martin_ai/dialogue_gui.py
MartinAI/martin_ai/voice_dialogue.py
MartinAI/tests/test_game_context.py
MartinAI/tests/test_chasm_text.py
MartinAI/tests/test_chasm_dialogue.py
MartinAI/tests/test_chasm_facts.py
MartinAI/tests/test_chasm_reflection.py
MartinAI/tests/test_chasm_a5.py
MartinAI/tests/test_dialogue_speech.py
MartinAI/tests/test_voice_dialogue.py
docs/compose/spec/a10-game-context.md
```

Хеши Rev 2 подтверждены аудитом Rev 2; в Rev 3 изменились ровно два файла
(`dialogue_gui.py`, `test_game_context.py`), их хеши выше — новые. Остальные
14 совпадают с подтверждёнными. Хеши Rev 1 приведены в первой версии handoff.

Временный диагностический файл (вне списка 16 путей, оставлен в дереве):

```
36a8526a5867bab9e370b13e7b5f31154c0aa380a9c0d7899422fa1858f38cac  MartinAI/_repro_r2m2.py
```

## 9. Внешние проекты без изменений

- `D:\Projects\Offline-Companions-Reborn` (кроме чтения venv-инструментов и
  образца `COMBAT-VOICE-01` как reference)
- COMBAT-VOICE-01, MartinVoice, MartinBridge, OCRS, Bridge DLL/exe
- Профиль New, `.ai-workflow`, глобальные настройки

Токенов, сырых private-state логов и содержимого памяти пользователя в handoff нет.

## 10. Просьба аудитору

Проверить реальный diff и этот handoff (Rev 3) относительно
`A10_CODEX_AUDIT_REV2_RU.md`, сфокусировавшись на R2-M2 (закрытие гонки
между `reconnect()` и `start_memory()`), повторить необходимые проверки
и написать новый аудит-отчёт с вердиктом
READY / NOT READY / INCOMPLETE / STALE. Отдельно доступна инспекция
`MartinAI/_repro_r2m2.py` (временный диагностический файл, оставлен
намеренно; его запуск в этой сдаче не выполнялся — см. раздел 3).
Изменение файлов после этого handoff делает аудит STALE.
Commit/merge/deploy этим handoff не разрешаются.
