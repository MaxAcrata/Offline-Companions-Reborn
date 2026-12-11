# HANDOFF MiMo — MARTIN-BRIDGE-CONTEXT-02 без Chasm

Задание: `.ai-workflow/TASK_MIMO_BRIDGE_CONTEXT_NO_CHASM.md`.
Ветка: `mimo/martin-bridge-context-02`. Коммит, пуш и развёртывание не выполнялись.

## Идентификатор diff

- `HEAD` при сдаче: `82bb6f71e43a406fe515ebfcdda5055d03d2bd4f` (не менялся, коммитов нет).
- **DIFF-ID: `efe5e43d000303c0`**
  (полный SHA-256: `efe5e43d000303c01921de1ec1e830ce9960daffaad5a741dc8d003d19a52d0d`).

Как воспроизвести (из корня репозитория, Python 3.12):

1. `sha256` от конкатенации: `HEAD` (hex-строка без перевода строки), затем вывод
   `git diff --binary`, затем для каждого нового файла из списка §2 — относительный путь
   (прямые слэши) и его байты, в отсортированном порядке.

Список новых файлов в хеше: 14 модулей `MartinAI/martin_ai/{bridge,bridge_snapshot,chat_engine,dialogue,dialogue_state,dialogue_store,launcher,persona_card,prompt,runtime,secrets,session,state_policy,state_store}.py`,
5 тестовых файлов `MartinAI/tests/{dialogue_support,test_audit_chat_only_01,test_contextual_dialogue,test_direct_runtime_no_chasm,test_engine_rollback}.py`,
`MartinAI/persona/**` (5 файлов) и `MartinAI/runtime-assets.json`.

Изменённые (отслеживаемые) файлы входят через `git diff`. Файлы `.ai-workflow/**`,
`.venv-lora/`, `learning_kto06/`, `results/`, `.tmp_probe*.py`, `probe_contour.py` в
хеш не входят — они существовали до задачи или к ней не относятся.

## 1. Фактический baseline и что из прежних правок вошло в результат

При постановке задачи `HEAD` — `82bb6f7`, в рабочей копии были незакоммиченные правки
(интеграция KTO и LoRA). Они сохранены; вошли в проверяемый результат в таком виде:

| Прежняя правка | Статус |
| --- | --- |
| `Start-A14-Persona.bat`: `if not defined MARTIN_PYTHONW ...` | включена (выбор интерпретатора сохранён) |
| `engine_settings.py`: режим `lora` + тексты ошибок `lora_*`, `kto_*` | включена (путь настроек переведён на `.martin-state`) |
| `panel_status.py`: подпись `Qwen3.5-4B + Martin LoRA` | включена |
| `dialogue_gui.py`: кнопка/окно KTO, preflight LoRA, откат движка | включена, дополнена (порядок создания state root) |
| `voice_dialogue.py`: env-ключи `MARTIN_LORA_*` для дочернего процесса | включена, дополнена (`USERNAME`/`USERDOMAIN`, см. §6) |
| `chasm_dialogue_runtime.py`: ветка `lora` через relay | осталась на диске как архив, в рабочем пути не используется |
| новые `kto_bridge.py`, `kto_gui.py`, `lora_engine.py`, `lora_relay.py`, тесты KTO/LoRA | сохранены; KTO и LoRA переведены на `state_root()` → `.martin-state` |

Архив прежней архитектуры (`martin_ai/chasm_*.py`, `character_launcher.py`,
`prepare_chasm.py`, `chasm/profiles/**`, `chasm/Start-Chasm*.ps1`, `chasm/*.md`) не удалён
и не изменён по существу. `chasm_dialogue_runtime.py` сохранён с прежним поведением.

## 2. Что сделано

### Прямой рантайм вместо Chasm (п. 1–2 задания)

Рабочий путь теперь: `martin_ai.unified_gui` → (`LocalProcess`) →
`python -m martin_ai.dialogue_memory` → `launcher.main(["--memory-only"])` →
`session.main` → `Dialogue` → `Engine` + `chat_engine`.

Новые модули (перенесены по точкам входа и контрактам):

| Модуль | Строк | Источник в референсе |
| --- | --- | --- |
| `chat_engine.py` | 212 | `HEAD f386ed2` + параметры `host`/`route` (Magnitude) |
| `runtime.py` | 393 | `HEAD f386ed2`, переписан под 4 режима целевой ветки |
| `prompt.py`, `persona_card.py`, `secrets.py` | 98 / 54 / 21 | `HEAD f386ed2` |
| `state_policy.py`, `state_store.py`, `dialogue_store.py` | 75 / 241 / 91 | `HEAD f386ed2` (+ `kto-settings.json` в список импорта) |
| `bridge.py`, `bridge_snapshot.py` | 38 / 249 | `HEAD f386ed2`; снимок собран по контракту целевой ветки |
| `dialogue.py`, `dialogue_state.py` | 646 / 275 | рабочее дерево референса (есть правки аудита: visibility follow-up) |
| `session.py` | 381 | `HEAD f386ed2` + деградация при отказе движка |
| `launcher.py` | 350 | `HEAD f386ed2`, манифест совместимости — целевой `chasm/A7_COMBAT_COMPAT.json` |

Проверено по референсу: `runtime.py`, `chat_engine.py`, `session.py`, `dialogue.py`,
`bridge_snapshot.py`, `dialogue_store.py`, `state_store.py`, `launcher.py`,
`dialogue_gui.py`, `unified_gui.py`. Механизмы `runtime`/`chat_engine`/`prompt`/
`persona_card`/`bridge`/`state_policy`/`dialogue_store` сверены с **HEAD `f386ed2`**;
`dialogue.py`, `dialogue_state.py`, `factual_queries.creature_visibility`, `ui_state`
взяты из **рабочего дерева** референса (там лежат незакоммиченные правки аудита).
`unified_gui.py`/`dialogue_gui.py` референса только читались как образец: в целевом
проекте они содержат KTO/A12-логику, которой в референсе нет.

Режимы движка сохранены: `local` (штатный, по умолчанию), `openai` (явное согласие),
`magnitude`, `lora`. Один `POST /v1/chat/completions`, без ретраев; для локального
llama-server — `--jinja`, `--reasoning off`, контекст 4096, точный подсчёт токенов
через `/apply-template` + `/tokenize`.

### Состояние и история (п. 3)

- Корень состояния — `.martin-state/` (`state_store.STATE_NAME`). Настройки в корне,
  история — `.martin-state/<world+companion>/history/<карточка>/dialogue.jsonl` с
  атомарной записью и блокировкой на файл.
- Настройки движка, озвучивания, STT-профиля, юмора, карточки, микрофона, выхода звука,
  KTO, launcher переведены на `.martin-state` (единый `STATE_NAME`, не литералы).
- `records` голоса: `martin_live/voice_worker.py` и `unified_process.py` пишут в
  `.martin-state`.
- Импорт старых настроек: `state_store.migrate_legacy` — один раз, только чтение из
  `.chasm-memory-a7`, атомарная публикация копии, маркер `migration-a7-v1.json`,
  повторяемый после обрыва, никогда не перезаписывает новый файл. Старые каталоги не
  изменяются и не удаляются.
- `launcher-settings.json` схемы 1 (с `chasm_port`, `journaling_for_new_profiles`)
  читается и переводится в схему 2 без потери значений.
- Общие функции ошибок и JSON-записи больше не берутся из `chasm_*`: 23 активных модуля
  переведены на `state_policy` / `state_store` / `secrets`. Единственный класс ошибки —
  `state_policy.HomeError`; архивный `chasm_memory_policy` реэкспортирует его.

### Игровой контекст (п. 4)

Снимок Bridge перенесён из `chasm_text.snapshot_facts` в `bridge_snapshot.snapshot_facts`
и дополнен явным контрактом полей:

- из Bridge: `player.{health,max_health,biome}`, `martin.{health,max_health,biome}`,
  `perception.{status,enemies}` (nearby_enemies), `telemetry.activity` (current_activity),
  `telemetry.equipment`, `telemetry.rest`, `selected_mode`;
- не экспортируются Bridge и всегда `null` («неизвестно», не «нет»):
  `world.{time_of_day,weather,status_effects}` — закреплено константой
  `UNEXPORTED_WORLD_FIELDS` и текстом префикса промпта;
- устаревшие/чужие данные: `observed_at_utc` старше ±2 с, `stale`, несовпадение
  world/epoch/companion → `state_unavailable`, ответ не запрашивается.

Событийные дайджесты перед попаданием в промпт проходят `sanitize_digest` +
`select_relevant_events` (allowlist полей на тип события, TTL по времени наблюдения),
`EventHistory` получил блокировку и `digest_with_identity()` — снимок истории
согласован между потоками. Заголовок блока усилен: события — прошлые наблюдения, а не
текущее состояние.

Смена сессии: проверка до и после генерации; при смене эпохи ответ отбрасывается
(`session_changed_reply_discarded`), ответ не пишется в историю. Проверки личности,
`persona_speech.process_reply`, голос и реакции не менялись по существу.

### KTO и LoRA (п. 5, п. 2)

- Кнопка и отдельное окно KTO не менялись; `kto_bridge.state_dir()` теперь
  `launcher.state_root()` → `.martin-state/kto-settings.json`. Включённое состояние по
  умолчанию для нового профиля и сохранённый выбор после перезапуска — прежние правила.
  Итог цикла пишется в лог панели, в том числе после закрытия окна KTO.
- LoRA: локальная загрузка базы `Qwen3.5-4B-BF16` и PEFT-адаптера через полный класс
  `AutoModelForImageTextToText` + `PeftModel` (пути слоёв `language_model.layers`) с
  проверкой числа реально адаптированных слоёв — сохранена без изменений. Добавлен
  точный подсчёт токенов тем же токенизатором профиля (иначе оценка 1.6 симв./токен
  отказывала в бюджете на реальном промпте).

### Точки входа

`Start-A14-Persona.bat` (основная), `Start-A13.bat`, `Start-A12-Unified.bat`,
`Start-A14-Magnitude.bat` — все запускают GUI, Chasm не упоминают и не запускают.
`martin_ai/README.md` дополнен разделом «Запуск диалога и архитектура» (таблица модулей,
`.martin-state`, пометка про архив `chasm_*`).

## 3. Файлы

Изменены (36): `.gitignore`, `MartinAI/.gitignore`, `MartinAI/README.md`,
`Start-A14-Persona.bat`, `MartinAI/martin_ai/{a13_preflight,a14_benchmark,audio_devices,
character_humor,chasm_dialogue_runtime,chasm_memory_policy,dialogue_gui,dialogue_memory,
dialogue_speech,dialogue_stt,engine_dialog,engine_settings,factual_queries,game_context,
openai_relay,panel_status,persona_profile,persona_speech,remote_speech,speech_engine,
stt_benchmark,stt_quality,ui_state,unified_gui,unified_process,voice_dialogue}.py`,
`MartinAI/martin_live/{event_reactions,voice_worker}.py`,
`MartinAI/tests/{test_dialogue_speech,test_persona_a14_integration,
test_pinned_runtime_selection,test_speech_engine}.py`.

Добавлены (25): 14 модулей и 5 тестовых файлов из §2, `MartinAI/persona/**`
(5 файлов — карточки, перенесённые из `chasm/profiles/`, исходники остались),
`MartinAI/runtime-assets.json` (манифест pinned-ассетов без ключей Chasm).

Не изменялись: исходники мода `src/`, `MartinBridge/`, `MartinBridge.Tests/`,
`MartinAI/martin_live/` (кроме двух файлов выше), веса, адаптер
`D:\Projects\Martin-Model-Training\...\adapter`, `learning_kto06/`, пользовательские
`.chasm-memory-a7*`, `.venv-lora/`. Архив `chasm_*` оставлен.

## 4. Результаты проверок

Все команды — из `D:\Projects\MARTIN-BRIDGE-CONTEXT-02\MartinAI`
(корень, который описывает `pyproject.toml`). Интерпретатор:
`D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe`.

| Команда | Код возврата | Результат |
| --- | --- | --- |
| `python -m pytest -q` | 0 | `2419 passed` за 78 с |
| `python -m ruff check martin_ai tests` | 0 | `All checks passed!` |
| `python -m ruff format --check martin_ai tests` | 0 | `150 files already formatted` |
| `python -m bandit -r martin_ai -q` | 0 | находок нет |

Замечание: запуск `pytest MartinAI` из корня репозитория даёт 3 падения в
`test_panel_a132.py` / `test_persona_a14_integration.py` — это свойство существующих
тестов (они вызывают `runpy.run_path('tests/...')` относительно cwd), а не регрессия;
из каталога `MartinAI` проходят.

Новые тестовые файлы: `test_direct_runtime_no_chasm.py` (5 проверок: активный путь не
грузит ни одного `chasm*` модуля, `.martin-state` вместо `.chasm-memory-*`, контракт
полей снимка, отказ по устаревшему/помеченному снимку, импорт старых настроек только
на чтение и однократно), `test_engine_rollback.py` (10 проверок отката движка),
плюс перенесённые из референса `test_audit_chat_only_01.py` (35) и
`test_contextual_dialogue.py`.

### Сквозные проверки на реальном пути (не в pytest)

Стенд: временная копия `MartinAI` (чистое состояние), loopback-заглушка MartinBridge
(`/v1/health`, `/v1/state`, Bearer-токен), реальный дочерний процесс
`python -m martin_ai.dialogue_memory`, реальный локальный `llama-server` с pinned
`Qwen3.5-4B-Q4_K_M.gguf`. Стенд удалён после проверок.

| Сценарий | Результат |
| --- | --- |
| первый запуск с чистым состоянием | код 0; создан `.martin-state` (registry, `launcher-settings.json`, `history/persona/dialogue.jsonl`); обычный ход через локальную модель: `generation_ms ≈ 398–552`, промпт 474 токена по `/tokenize`; ответы непустые |
| факт из Bridge | `«что у тебя с здоровьем?»` → `«Здоровье 41 из 100»`, `source=bridge`, `generation_ms=null` (модель не вызывалась) |
| повторный запуск с сохранёнными настройками | код 0; тот же namespace, история дописана (729 байт, целыми ходами), новых файлов настроек не создано |
| модель недоступна (LoRA без torch в окружении GUI) | код 0; `error=lora_runtime_missing` дважды (запуск + ход), факт Bridge всё равно отвечает, чат отклоняется с кодом причины |
| потеря Bridge | код 1; `error=http_error`, `game_context.available=false` (состояние «неизвестно») |
| смена игровой сессии во время ответа | `error=session_changed_reply_discarded`, устаревший ответ не показан и не записан |
| корректное закрытие | `/quit` → код 0; в GUI-проверке потоков после `close()` не осталось, воркеры не стартовали |
| импорт старых настроек в GUI | `.martin-state` создан, `.chasm-memory-a7` побайтово не изменён, значения (движок `openai`, юмор `moderate`, карточка `legacy`) перенесены, маркер записан; повторный запуск ничего не копирует и не перезаписывает |
| откат движка при сбое запуска | покрыто `test_engine_rollback.py`: сохранённый прежний движок возвращается, `restore_engine_pending` снимается после готовности |

### LoRA

Окружение `D:\Projects\MARTIN-BRIDGE-CONTEXT-02\.venv-lora`
(`torch 2.10.0+cu128`, `transformers 5.26.0`, `peft 0.22.0`).

- `python -m martin_ai.lora_engine --inspect` → код 0,
  `{"ok": true, "adapter": {"peft_type": "LORA", "task_type": "CAUSAL_LM",
  "base_model": "Qwen/Qwen3.5-4B", "rank": 8, "alpha": 16, "inference_mode": true},
  "dependencies": {"torch": true, "transformers": true, "peft": true}}`.
- `python -m martin_ai.lora_engine --smoke` → код 0,
  `{"ok": true, "reply_chars": 53, "adapter_loaded": true, "lora_modules": 104,
  "rank": 8, "alpha": 16, "device": "cpu"}` — **устройство: CPU, реально
  адаптированных слоёв: 104**, ответ непустой (совпадает с прежним baseline).
- Один запрос по новому прямому пути: дочерний процесс `martin_ai.dialogue_memory`
  под этим интерпретатором и с настоящим `voice_dialogue.child_environment(
  lora_profile=True)`, режим `lora`, заглушка Bridge → `answer` получен
  (`generation_ms ≈ 150 с` на CPU), `errors=[]`.

### Токены

Случайный 64-hex `MARTINBRIDGE_TOKEN` стенда не найден ни в одном файле
`.martin-state` (настройки, registry, история, логи `llama.*`, `speech-settings.json`)
и ни в одном файле копии проекта, кроме самого файла стенда. `chat_engine.request_body`
дополнительно отклоняет тело, содержащее известный секрет; `chat_engine.chat`
проверяет ответ.

## 5. Что осталось непроверенным

1. **Живая проверка в игре не выполнялась.** Все проверки — на заглушке Bridge и
   временном состоянии. Реальные ответы MartinBridge (здоровье, биом, восприятие)
   берутся из того же контракта, но фактический запуск в Valheim не проводился.
2. **Magnitude.** Режим сохранён и ходит на `http://127.0.0.1:10100/inference/v1/chat/completions`
   с проверкой `/health`. Документации протокола в репозитории нет, службы Magnitude в
   этой среде нет — форма запроса выведена из того, что прежний путь отдавал Chasm базу
   `…/inference` и OpenAI-совместимый маршрут. **Требует проверки на живой службе.**
3. **OpenAI.** Проверен существующими тестами с заглушкой (`tests/test_openai_engine.py`,
   включая отказы, отсутствие ключа и секретов); реальный запрос в api.openai.com не
   выполнялся.
4. **LoRA из GUI в окружении GUI.** Интерпретатор GUI (`MartinVoice\.venv`) не содержит
   torch, поэтому режим `lora` там штатно отказывает `lora_runtime_missing` и GUI
   возвращает прежний движок. Прямой путь LoRA проверен под `.venv-lora`; чтобы
   включить LoRA из GUI, нужно запускать GUI этим интерпретатором (например, задать
   `MARTIN_PYTHONW`) либо установить torch/transformers/peft в окружение GUI —
   решение за пользователем.
5. **Голос.** Piper/Silero не прослушивались; проверено только, что дочерний процесс
   поднимает озвучивание и не падает без него (при недоступности — «озвучивание
   недоступно», текстовый диалог работает).
6. **KTO.** Проверен на тестовых данных и заглушке обучения (существующие
   `test_kto_gui_stage.py`, `test_kto_window_flow.py` — проходят), реальное обучение
   не запускалось.
7. **Живой `--inspect`/`--smoke` в окружении GUI** не проходит (нет torch) — это то же
   ограничение, что п. 4; сами команды выполняются только под `.venv-lora`.

## 6. Найденные и исправленные по пути дефекты

1. **LoRA не могла загрузиться в дочернем процессе GUI.** `voice_dialogue.child_environment`
   фильтрует переменные окружения и не пропускал `USERNAME`/`USERDOMAIN`. Из-за этого
   `getpass.getuser()` (его использует torch при выборе каталога кэша) падал на
   отсутствующем `pwd`, ленивый импорт `transformers`/`peft` завершался `ImportError`,
   и профиль рапортовал `lora_runtime_missing` даже при установленных torch/peft.
   Добавлены два имени в whitelist.
2. **Порядок чтения настроек в GUI.** `unified_gui.Panel` и `dialogue_gui.Panel` читали
   движок/юмор/озвучивание/карточку до создания state root, поэтому на первом запуске
   после переезда показывали значения по умолчанию, а дочерний процесс — уже
   импортированные. `state_root()` вызывается до первого чтения.
3. **`context_budget_overflow` для LoRA.** Бюджет считался консервативной оценкой
   1.6 симв./токен; на реальном промпте карточки и снимка она отказывала. Для профиля
   LoRA добавлен точный подсчёт токенов его же токенизатором.
4. **`speech_outcome` не доходил до панели.** `remote_speech` отправлял этот кадр, но
   `voice_dialogue.accept_memory_event` его отбрасывал, поэтому подтверждение доставки
   игровой реакции могло не закрыться. Добавлен `valid_speech_outcome` (перенесён из
   референса).
5. **`EventHistory` без блокировки.** Дайджест читался из другого потока, чем запись.
   Добавлены блокировка и `digest_with_identity()`; заголовок блока теперь прямо
   говорит, что события — прошлые наблюдения.
6. **`http_error` не считался потерей контекста.** Ответ Bridge с ошибкой не сбрасывал
   диагностику в «неизвестно». Добавлен в `CONTEXT_LOSS_CODES` и в тексты `ui_state`.

## 7. Открытые вопросы

1. **LoRA: устройство и «размышления».** Загрузчик использует
   `torch_dtype="auto"` и не переносит модель на GPU — фактическое устройство CPU
   (104 слоя, ответ непустой, но медленно). Кроме того, `apply_chat_template` для
   Qwen3.5 включает режим рассуждений, и в прямом пути LoRA в ответ попадает
   цепочка `<think>` (у llama-server это отключено `--reasoning off`). Нужно решение:
   переносить модель на CUDA и/или отключать/срезать reasoning для LoRA.
2. **Magnitude.** Подтвердить протокол `/inference` (маршрут, тело, имя модели) на
   живой службе; сейчас маршрут выведен косвенно (§5.2).
3. **Интерпретатор для LoRA из GUI.** Устанавливать torch/transformers/peft в окружение
   GUI, указывать `MARTIN_PYTHONW` на `.venv-lora` или добавить отдельный выбор
   интерпретатора для LoRA?
4. **Промпт локального движка.** Прямой путь использует `--jinja` (шаблон из GGUF) и не
   использует pinned `chasm/qwen35-chasm.jinja`. Для одного системного сообщения шаблон
   эквивалентен (шим в том файле склеивал несколько system-фрагментов), но это
   изменение формата промпта относительно прежнего пути — подтвердить качество ответов
   в игре.
5. **Гвард действий пропускает подтверждённые `selected_mode` утверждения.** Наблюдение
   на стенде: при `mode_code=1` (GatherWood) и `controllers.harvest=false` модель
   ответила «сейчас я собираю древесину», и ответ прошёл как согласованный с данными.
   Это прежнее поведение `evidence_from_facts` (не менялось), но выглядит как
   несоответствие правилу «выбранный режим не доказывает работу». Нужно решение
   владельца правил.
6. **История хранит только принятые ответы модели.** Детерминированные (Bridge) ответы и
   отклонённые ходы в историю не попадают — так было и раньше, но стоит подтвердить как
   ожидаемое поведение.

## 8. Аудит

По заданию: MiMo реализует, Codex независимо проверяет фактический diff. Это первая
сдача (цикл 1 из максимум трёх). Замечания Codex принимаются по DIFF-ID
`efe5e43d000303c0`.
