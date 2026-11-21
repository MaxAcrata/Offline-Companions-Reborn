---
feature: menu-voice-expansion
status: delivered
updated: 2026-11-21
source: codex/menu-voice-expansion
---

# Menu Voice Expansion — семь режимов меню и повтор-отмена

## Report

**What was built** — 14 голосовых команд с семантикой повтора-меню: семь toggle_* (ActionMode 3/5/6/7/8/9/17) + четыре старые (Follow/Wood/Stone/Repair) переведены на toggle (§S2.8) с короткими фразами («мартин за мной/дерево/камень/ремонт») и подтверждениями вкл/откл («Ок, я рядом.», «Ок, режим дерева включён.»…). Toggle-фасады `OrderWorkModeToggle`/`OrderFollowToggle` поверх штатных тел меню (решение по актуальному ZDO/GetFollow на main thread), allowlist 14, receipt с mode facts (режимы) или follow_on/follow_off (follow), озвучка только по совпавшему read-back (`execution_verified` false), каталог: 14 действий / 14 фраз, GUI-подпись/справка/статусы, pin A7_COMBAT_COMPAT. Боевые стойки не менялись (их повтор остаётся SET). После аудитов Codex закрыты F1–F3, F2-R (§S2.7), ревью S2.8 и cycle 4 (§S2.9/§S2.10): неоднозначный обрыв не ретраит, «озвучено» — только по завершённому выводу со свежим контекстом, отказ старого Bridge понятен; четыре legacy-id защищены capability-контрактом `legacy_toggle_contract: repeat_cancel_v1` (zero POSTs на pre-S2.8 сервере); граница сборки MartinBridge проверяется реально (`tools/check-compile-boundary.ps1`); каталог v3 (14/14).

**Verification** — compile-boundary (`tools/check-compile-boundary.ps1`): Companions + MartinBridge собираются exit 0 против DLL этой worktree (SHA256 в HANDOFF §4); CompanionOrders.Tests 120/120; MartinBridge.Tests 426/426; runtime Python 930 passed (6 hardware deselected); app Python 1233 passed; ruff check+format и bandit — чисто в обеих worktree. Регрессии F2-R (настоящий PlaybackArbiter): до фикса 15 failed → после 27 passed. Ревью S2.8 (4 условия) и аудит cycle 4 (S28-1/2/3) закрыты: capability-гейт legacy-toggle (zero POSTs на pre-S2.8 сервере), `TryReadFollow`-граница сборки, согласованная документация. Hardware/игровая проверка/установка DLL — NOT TESTED (стоп до отдельного согласования). Подробности, схема capability и рецепт деплоя: `docs/MENU_VOICE_EXPANSION_HANDOFF.md`.

## [S1] Problem

Семь режимов работы из радиального меню (Ore, Forage, Smelt, Hunt, Farm, Fish, Cook) переключаются только мышью. Голосовой маршрутизатор ограничен каталогом v1 (7 действий / 14 фраз); Ore/Food в нём отмечены как будущие schema-extensions. Нужны семь детерминированных RU-фраз: первое произнесение включает режим, повторное произнесение той же фразы при активном режиме отменяет его в штатный ActionMode=0 — как повторный выбор того же пункта меню.

## [S2] Design

### [S2.1] Команды и фразы

Точное совпадение после существующей конечной нормализации (casefold + фиксированный набор пунктуации → пробелы + `str.split()`). Без LLM, fuzzy и новых синонимов. Числа сверены с исходником (`CompanionRadialMenu.BuildSegments`): Ore=3, Forage=5, Smelt=6, Hunt=7, Farm=8, Fish=9, Cook=17.

| Пункт меню | Фраза (нормализованная) | ActionMode | command_id | Озвучка включения | Озвучка отмены |
|---|---|---:|---|---|---|
| Ore | `мартин металл` | 3 | `toggle_gather_ore` | «Ок, режим добычи металла включён.» | «Ок, добыча металла отменена.» |
| Forage | `мартин ягоды` | 5 | `toggle_forage` | «Ок, режим сбора ягод включён.» | «Ок, сбор ягод отменён.» |
| Smelt | `мартин плавка` | 6 | `toggle_smelt` | «Ок, режим плавки включён.» | «Ок, плавка отменена.» |
| Hunt | `мартин охота` | 7 | `toggle_hunt` | «Ок, режим охоты включён.» | «Ок, охота отменена.» |
| Farm | `мартин ферма` | 8 | `toggle_farm` | «Ок, режим работы на ферме включён.» | «Ок, работа на ферме отменена.» |
| Fish | `мартин рыба` | 9 | `toggle_fish` | «Ок, режим рыбалки включён.» | «Ок, рыбалка отменена.» |
| Cook | `мартин кухня` | 17 | `toggle_cook` | «Ок, режим готовки включён.» | «Ок, готовка отменена.» |

Forage = существующий игровой режим собирательства целиком (не только ягоды); Ore = существующая добыча руды. Имя команды механику не меняет.

### [S2.2] Семантика переключения (toggle)

1. Фраза при активном другом режиме/0 → включить названный режим; фраза при активном этом же режиме → ActionMode=0. Ровно повторяет `SetActionMode` (`CompanionRadialMenu.cs:1744`: `num2 = (num != mode) ? mode : 0`).
2. Решение принимается на Unity main thread по текущему ZDO (`HC_ActionMode`) конкретного связанного NPC непосредственно перед применением — не по кэшу GUI и не по локальному флагу.
3. Это отмена режима работы, не остановка движения/боя и не Follow: не менять Follow/стойку/автоподбор; сохраняются только штатные последствия `ApplyModeBody` (OnJobSet, NotifyActionModeChanged, ApplyFollowMode, уведомления контроллеров).
4. Одна utterance/один HTTP-idempotency-key меняет режим ровно один раз; повтор доставки возвращает прежний receipt. Новая PTT-фраза — новый ключ и новое переключение. Существующие cooldown/защита от дублей не должны блокировать отмену (проверить на фактическом пути).
5. Timeout/неизвестный результат: никаких автоматических повторов и компенсирующих toggle; короткое сообщение об ошибке + свежий режим; следующее действие — только по новой фразе.
6. Ручной выбор режима в меню учитывается следующей голосовой командой (решение по актуальному ZDO). Выход из мира / смена epoch/binding запрещают применение и устаревшие подтверждения.
7. (Исторично до S2.8) Прежние Follow/Wood/Stone/Repair и три боевые стойки сохраняют текущую семантику; их повтор не превращается в отмену. Актуально: четыре legacy-команды перешли на toggle (§S2.8); боевые стойки по-прежнему SET/no-op.

### [S2.3] Backend-контракт (worktree `MENU-VOICE-01`)

Без переработки контроллеров/AI; все обращения Unity — main thread; общая штатная последовательность меню, не голая запись ZDO.

(Исторично: таблица ниже — для периода, когда только семь toggle_* были toggle; актуальный состав — §S2.8/§S2.10: четыре legacy тоже toggle, стойки — нет.) Таблица возможностей backend (7 новых toggle-команд):

| command_id | Guards | mode_before | mode_after | Receipt (новое) | Проверяемая отмена |
|---|---|---:|---:|---|---|
| `toggle_gather_ore` | CommandGate + ValidateForCommand + владение + уникальный NPC (как `StartWorkModeCommand`; БЕЗ Commandable — parity с меню) | текущий `HC_ActionMode` | 3 при включении / 0 при отмене | `mode_before`, `mode_after`, `mode_effect` | повтор фразы при активном 3 → `mode_after=0`, `mode_effect=cancelled`, `observation.current=mode_0` |
| `toggle_forage` | ↑ | текущий | 5 / 0 | ↑ | ↑ (по 5) |
| `toggle_smelt` | ↑ | текущий | 6 / 0 | ↑ | ↑ (по 6) |
| `toggle_hunt` | ↑ | текущий | 7 / 0 | ↑ | ↑ (по 7) |
| `toggle_farm` | ↑ | текущий | 8 / 0 | ↑ | ↑ (по 8) |
| `toggle_fish` | ↑ | текущий | 9 / 0 | ↑ | ↑ (по 9) |
| `toggle_cook` | ↑ | текущий | 17 / 0 | ↑ | ↑ (по 17) |

`mode_before`/`mode_after` — фактические значения на момент применения; `mode_effect=activated` когда `mode_after!=0`, `cancelled` когда `mode_after==0`.

- **Фасад** (`src/Companions/Companion/CompanionOrders.cs`): новый toggle-метод поверх той же `ApplyModeBody`, что использует `OrderWorkMode`: читает текущий `HC_ActionMode` на main thread, вычисляет target по toggle-правилу, применяет последовательность меню, возвращает `mode_before`/`mode_after` вызывающему (out-параметры). SET-семантика `OrderWorkMode` не меняется.
- **Allowlist** (`MartinBridge/Http/HttpCommandStore.cs`): +7 `toggle_*` id. Всего 14.
- **Dispatch** (`MartinBridge/MartinBridgePlugin.cs`): маппинг command_id → ActionMode (3,5,6,7,8,9,17) с toggle-семантикой через новый фасад. Guards — идентичны `StartWorkModeCommand`: `CommandGate`, `ValidateForCommand`, владение, уникальный NPC. **Паритет guards с рабочим меню документирован**: режимы работы не проверяют Commandable (колесо не проверяет); исключение Commandable для боевых стоек НЕ переносится.
- **Receipt** (аддитивное расширение сериализации): новые поля `mode_before` (int|null), `mode_after` (int|null), `mode_effect` (`activated`|`cancelled`|null — null для некоманд-toggle). Существующие поля неизменны: `observation.current` (наблюдаемый режим), `session_epoch`, `terminal.verdict/reason` (`mode_confirmed` / `observation_window_expired` / отказы guards). Отсутствие capability / старый Bridge → понятный отказ, без fallback на чужие команды; поддержка не объявляется по версии GUI.
- **Совместимость**: старые клиенты игнорируют новые поля; строгую валидацию клиента проверить на совместимость до интеграции. Отсутствие capability/старый Bridge → внятный отказ.
- **Python-клиент** (app-сторона, A13 `MartinAI/martin_ai/client.py`): allowlist `_COMMANDS` → 14 id, приём новых полей receipt.

### [S2.4] Подтверждения и аудио

Фраза «Ок, …» — только после терминального успешного receipt и совпавшего read-back ожидаемого режима (включение N или отмена 0). 202/queued/called/accepted — не подтверждение. Timeout/refused/ошибка/потеря мира — короткое сообщение об ошибке без «Ок».

- Подтверждение режима, НЕ фактической добычи/улова/блюда: `execution_verified` остаётся false; никаких «металл добыт» по read-back.
- Единая очередь воспроизведения и выбранный пользователем TTS (Piper/Silero) и аудиовыход; без второго TTS/GUI/STT и без облачного запроса; независимо от диалогового движка.
- Новое PTT отменяет устаревшее подтверждение; один receipt — не более одной фразы; устаревший результат после отмены не озвучивается.
- **Шов реализации** (решение по коду): рантайм `martin_voice.command_dispatch._maybe_confirm` в COMBAT-базе — тот же механизм, что озвучивает стойки. Приложение уже подключается к нему: `martin_live.voice_worker` подменяет `_build_tts` выбранным Piper/Silero и политику `speech_enabled`/`_context_still_current`. Фразы вкл/отмены по `mode_effect` добавляются в таблицу подтверждений рантайма; каталог A13 хранит свою копию фраз для GUI/роутинга (принцип «каталог копирует проверенный источник»).

### [S2.5] Каталог, маршрутизатор, GUI (worktree `Ai-character-A13-menu`)

- (Исторично до S2.8) `martin_integration/catalog.py`: `CATALOG_VERSION` 1→2; 14 действий / 21 нормализованных фраз (существующие 14 сохранить, +7); Актуально: `CATALOG_VERSION` 3, 14 действий / 14 фраз (§S2.10). у каждого нового entry `required_capability="bridge.command.<id>"`, confirmation-режим вида toggle с фразами включения/отмены из S2.1; `PLANNED_SCHEMA_EXTENSIONS` привести в соответствие (food/ore реализованы как toggle-команды v2); конструционные гварды (счётчик фраз, согласованность id/phrase) обновить.
- Router/protocol/capability checks: обновить согласованно, версия каталога пробрасывается как сейчас; точная фраза при включённом режиме попадает ТОЛЬКО в игровой путь; «Мартин, расскажи про рыбу» — диалог. Ни ответ модели, ни дневник, ни импортированная история не запускают команды.
- GUI: подпись «Игровые команды (7 действий)» → «Игровые команды (14 действий)»; справка (вкладка «Команды и помощь») с фразами и объяснением «повтор фразы отменяет режим» + отменающей фразой каждого toggle; статусы показывают распознано / маршрут / отправлено / принято Bridge / подтверждён режим / действие не проверено; подтверждение отмены режима подписано отдельно и не смешивается с отменой озвучки. Флажок игровых команд включён при каждом запуске (решение пользователя 20.11.2026; default OFF не возвращается); reconnect сохраняет ручной выбор флажка; при выключенном флажке никакой игровой отправки. Выбор отдельного микрофона/выхода, ON/OFF и закрытие без второго worker сохраняются.

### [S2.6] Идентичность COMBAT-базы и границы проверки

`MartinAI/chasm/A7_COMBAT_COMPAT.json` не отключать. Обновить pin/lock только для проверенной новой COMBAT-базы (явный commit + sha256 манифест) после автотестов backend; контрольная версия остаётся запускаемой. Автотесты и статические проверки обязательны; установка DLL в профиль игры, реальная игровая проверка, deploy, push, merge и коммит — только после отдельного разрешения. Аппаратные/игровые прогоны помечать NOT TESTED до фактического выполнения.

### [S2.7] Поправки аудита Codex 20.11.2026 (F1–F3)

Независимый аудит (`docs/MENU_VOICE_EXPANSION_CODEX_AUDIT.md`, вердикт NOT READY) выявил три MEDIUM-замечания; исправлены в обеих worktree с регрессионными тестами:

- **F1 — неоднозначный обрыв после отправки.** `ServerUnavailable` получает флаг `ambiguous`: ошибка до `connect()` (ничего не ушло) допускает повтор с тем же UUID; ошибка после поднятия соединения (reset/disconnect во время запроса/ответа) для toggle-команд — без автоматических повторов (результат неизвестен, повтор мог бы переключить режим второй раз). Оба клиента (`martin_ai.client`) синхронны; legacy-команды сохраняют повтор. Тесты: 7 toggle-id с `ConnectionResetError` (ровно 1 POST) + pre-send `ConnectionRefusedError` (повтор с тем же UUID).
- **F2 — «озвучено» только по фактическому завершению вывода.** Событие `stance_confirmed`/`toggle_confirmed` эмитится из `Job.on_done` только при `Job.played` (чистое завершение `play_blocking` без ошибки и без отмены) — не по постановке в очередь `player.offer()`. UI/PTT не блокируются. Тесты: played/dropped/cancelled/error × включение/отмена режима и стойка.
- **F3 — понятный отказ старого Bridge.** `invalid_command` (HTTP 400 от Bridge без новых id) — известный отказ `not_sent` с текстом «Bridge не поддерживает эту команду; требуется совместимая сборка» (`panel_status.refusal`, `voice_events.describe`); не «неизвестный результат», без fallback и повторов. Сквозной тест: dispatch → событие → GUI-составление.
- **F2-R (re-audit, 21.11.2026) — устаревший контекст в callback завершения.** `on_done` дополнительно повторяет `valid()` (closed/input_epoch/session/binding) непосредственно перед emit: между стартом вывода и завершением контекст мог устареть (новый ввод, закрытие dispatcher, смена мира/привязки) — тогда успешное подтверждение подавляется (без повторов и компенсационной речи). Проверка идёт вне cv-lock арбитра и вне pynput. Регрессии — через настоящий `PlaybackArbiter` с управляемым fake-устройством: 9 условий × 3 семейства (toggle вкл/отмена, стойка); до фикса stale-условия публиковали событие (15 failed), после — 27 passed.

### [S2.8] Четыре старые команды — toggle и подтверждения (решение пользователя 21.11.2026)

Follow/Wood/Stone/Repair переходят на семантику семи новых: повтор фразы при активном состоянии отменяет его; подтверждения вкл/откл. Фразы команд заменены на короткие — одна на команду: «мартин за мной» / «мартин дерево» / «мартин камень» / «мартин ремонт» (длинные алиасы убраны). Ответы (стиль семи новых): «Ок, я рядом.» / «Ок, режим дерева включён.» / «Ок, режим камня включён.» / «Ок, режим ремонта включён.»; отмены: «Ок, следование отменено.» / «Ок, режим дерева отменён.» / «Ок, режим камня отменён.» / «Ок, режим ремонта отменён.».

- **Wood/Stone/Repair** — ActionMode 1/2/15: используют уже существующий toggle-фасад `OrderWorkModeToggle` (в `StartWorkModeCommand` для них включается `toggle=true`); receipt — `mode_before`/`mode_after`/`mode_effect` + наблюдение `mode_1`/`mode_2`/`mode_15`, причина `mode_confirmed` — как у семи новых.
- **Follow** — тумблер по `GetFollow()` (зеркало меню-`ToggleFollow`): новый фасад `OrderFollowToggle` (инверсия `GetFollow`, `SetFollow`, `FollowSetByPlayer`, условное выключение работы, `ApplyFollowMode`). Receipt: наблюдение `follow_on`/`follow_off`, причина `follow_confirmed`, закрытие по read-back флага (`TickFollowToggle` — параллель `TickWorkMode`). Свидетельства приближения (FollowVerifier) голосовая команда не ждёт — решение пользователя: подтверждение сразу по флагу. `mode_before`/`mode_after`/`mode_effect` — null (факты только для режимов).
- **Retry**: все 4 команды входят в `_NO_TIMEOUT_RETRY` (неизвестный исход после обрыва не ретраится — как toggle); pre-send повтор с тем же UUID сохранён для всех команд.
- **Подтверждения**: wood/stone/repair через `TOGGLE_CONFIRMATIONS` (`mode_confirmed` + `mode_N`/`mode_0`); follow отдельно (`follow_confirmed` + `follow_on`/`follow_off` → фраза по наблюдению). `execution_verified` false везде. GUI: `_report` эмитит `mode_confirmed` и для `follow_confirmed`; справка обновлена (повтор этих четырёх теперь отменяет; только боевые стойки без отмены повтором).
- **Границы**: три боевые стойки НЕ меняются (их повтор остаётся SET/no-op); отмена повтором для стоек — отдельное решение пользователя.

### [S2.9] Чтение флага follow через публичный фасад (S28-1)

`MartinBridge` — отдельная сборка; `CompanionSetup.GetFollow()`/`FollowHash` — `internal`. Правильный read-back — узкий публичный фасад в `CompanionOrders` (тот же assembly, что и CompanionSetup):

- `public static bool TryReadFollow(CompanionSetup npc, out bool following)` — null NPC / нет загруженного ZDO → `false` (никакого выдуманного успешного чтения); загруженный ZDO без поля FollowHash → реальный default (`true`, как `GetFollow()`); чтение — на main thread. `TickFollowToggle` использует фасад вместо `setup.GetFollow()`; при `false` — `Complete(aborted, npc_instance_replaced)` как при замене инстанса.
- Граница сборки проверяется реально: `tools/check-compile-boundary.ps1` собирает Companions затем MartinBridge (`-p:DeployDir=`, ссылка на `src/Companions/bin/Release/net472/Companions.dll` этой worktree), проверяет оба exit code, печатает пути и SHA256 выходных DLL; при любом отказе — ненулевой exit. Source-scan/тесты фасада НЕ заменяют эту проверку.

### [S2.10] Контракт совместимости legacy-toggle (S28-2)

Четыре legacy-id (follow_player/gather_wood/gather_stone/repair_restock) в S2.8 стали toggle, НО старый Bridge (до S2.8) принимает те же id с SET-семантикой (повтор не отменяет) и не возвращает `invalid_command`. Нужен явный серверный контракт:

- **Схема health**: аддитивное поле `"legacy_toggle_contract": "repeat_cancel_v1"` (bounded known value; не зависит от `bridge_version` — версия сама по себе не capability). Сервер: `HttpCommandStore.Health()`. Клиент (обе копии `martin_ai/client.py`): перед КАЖДЫМ возможным POST четырёх legacy-id (включая recheck здоровья перед retry-попыткой): значение != `repeat_cancel_v1` (отсутствует/malformed/unknown) → `MartinAIError("legacy_toggle_unsupported", …)` — понятный отказ «загруженный Bridge не поддерживает повтор-отмену для этой команды; требуется совместимая сборка», **ноль POST**, без речи. GUI: `panel_status.REASONS["legacy_toggle_unsupported"]`; dispatch: stage `not_sent` (известный отказ, не `unknown`).
- **Несогласованный success-receipt**: для work-toggle id (7 toggle_* + gather_wood/gather_stone/repair_restock) при `status=completed` + `reason=mode_confirmed` клиент требует согласованных mode facts (все три, типы, enum, связка cancelled⇔mode_after==0) — иначе `ProtocolError` (протокольная/совместимость-проблема), без успешной речи и без повтора. Queued/refused — facts не требуются. Follow: `follow_confirmed` + `follow_on`/`follow_off` (без mode facts).
- **Версия каталога**: `CATALOG_VERSION` 2→3 — отпечаток пересмотренного контракта (14 фраз, legacy-toggle); guard/тесты/примеры обновлены. Это ДОПОЛНЯЕТ серверную проверку, не заменяет её.
- **Не меняется**: F1 (ambiguous без повторов; pre-send retry с тем же UUID + recheck сессии/контракта), F3, ids/фразы, семь toggle_* и три стойки (stance: repeat SET/no-op), без fallback/компенсаций/LLM.

## [S3] Out of Scope

- LLM, fuzzy matching, новые синонимы/алиасы фраз.
- Превращение повтора боевых стоек в отмену — отдельное решение пользователя (четыре старые команды перешли на toggle — §S2.8).
- Изменение боевой логики OCRS/AI/контроллеров, Follow/стойки/автоподбора.
- Перенос A12/A13-памяти и настроек пользователя.
- Установка DLL в профиль игры, deploy, push, merge, коммиты без явного разрешения.
- Объявление `execution_verified=true`, облачные запросы для подтверждений.

## Tasks

- [x] T1: Таблица возможностей backend и минимальный список C#-правок — acceptance: таблица command_id/guards/mode_before/mode_after/receipt/отмена готова, перечень правок `src/` предъявлен и согласован (covers: S2.3)
- [x] T2: Toggle-фасад `OrderWorkModeToggle` в CompanionOrders — acceptance: зеркало toggle-правила `SetActionMode` на main thread, C#-тесты с фейками зелёные (covers: S2.2) (depends: T1)
- [x] T3: MartinBridge allowlist + dispatch + поля receipt — acceptance: transport-тесты покрывают 7 команд, mode_before/mode_after, отмену в 0, guards-паритет (covers: S2.3) (depends: T2)
- [x] T4: Полный прогон backend (C#/transport тесты, сборки) — acceptance: команды и exit codes зафиксированы (depends: T3)
- [x] T5: Каталог v2 + router/protocol/capability + allowlist клиента — acceptance (исторична для периода v2: 14 действий / 21 фраза, версия 2; актуальное состояние — §S2.8/§S2.10: версия 3, 14 фраз, legacy-toggle): unknown-фразы не роутятся (covers: S2.5) (depends: T4)
- [x] T6: Озвучка включения/отмены через существующую TTS-очередь — acceptance: «Ок,…» только по верному read-back, одна фраза на receipt, PTT отменяет устаревшее, `execution_verified` false (covers: S2.4) (depends: T5)
- [x] T7: GUI: подпись 14 действий, справка с фразами и repeat-отменой, статусы доставки — acceptance: строки обновлены, отмена режима не смешана с отменой озвучки (covers: S2.5) (depends: T5)
- [x] T8: Python-тесты и статические проверки app — acceptance: pytest/ruff/bandit зелёные в затронутых пакетах, команды и коды выхода записаны (depends: T6, T7)
- [x] T9: Обновление pin A7_COMBAT_COMPAT под проверенную новую COMBAT-базу — acceptance: явная идентичность (commit+sha256), проверка не отключена, контрольная версия воспроизводима (covers: S2.6) (depends: T4)
- [x] T10: HANDOFF для Codex — acceptance: ветки/SHAs, список изменений, таблица команд/отмены, результаты тестов (passed/failed/skipped/NOT TESTED), pin/ограничения, без секретов (depends: T8, T9)
- [x] T11: F1 — неоднозначный обрыв не ретраит toggle (оба клиента + тесты) — acceptance: 7 toggle-id с reset → 1 POST; pre-send connect-ошибка повторяет с тем же UUID (covers: S2.7)
- [x] T12: F2 — «озвучено» только по завершённому выводу (Job.on_done/played) — acceptance: played → событие; dropped/cancelled/error → без события, для вкл/отмены и стойки (covers: S2.7)
- [x] T13: F3 — invalid_command старого Bridge как понятный отказ — acceptance: stage not_sent + «Bridge не поддерживает эту команду…» в GUI, без fallback; сквозной тест (covers: S2.7)
- [x] T14: F2-R — on_done повторяет valid() перед emit + регрессии через настоящий PlaybackArbiter — acceptance: stale-контекст (epoch/binding/freshness/input/close) → 0 событий, валидный вывод → ровно 1; до фикса воспроизводится (15 failed), после 27 passed (covers: S2.7)
- [x] T15: C# `OrderFollowToggle` + тесты CompanionOrders — acceptance: фасад зеркалит меню-`ToggleFollow` (инверсия `GetFollow`, условное выключение работы), тесты on/off/другой режим/гварды зелёные (covers: S2.8)
- [x] T16: Bridge — follow toggle-путь + wood/stone/repair `toggle=true` + transport-тесты — acceptance: follow закрывается по флагу (`follow_on`/`follow_off` + `follow_confirmed`), wood/stone/repair идут через `OrderWorkModeToggle` с mode facts, source-boundary зелёный (covers: S2.8) (depends: T15)
- [x] T17: Runtime — короткие фразы, подтверждения 4 команд, retry-набор — acceptance: словарь/каталог с одной фразой на команду, подтверждения вкл/откл (follow по флагу), `_NO_TIMEOUT_RETRY` = 14, тесты зелёные (covers: S2.8) (depends: T16)
- [x] T18: A13 — каталог/клиент/справка + тесты — acceptance: 4 записи с `toggle_readback` и фразами, retry-набор клиента синхронен, справка без «отмена повтором ещё не реализована» для этих команд (covers: S2.8) (depends: T17)
- [x] T19: Полная верификация — acceptance: C#/Python/ruff/bandit обеих сторон, команды и exit codes зафиксированы (depends: T18)
- [x] T20: Спека/HANDOFF/pin/коммиты — acceptance: артефакты обновлены, pin на новый backend SHA, коммиты по разрешению (depends: T19)
- [x] T21: S28-1 — `TryReadFollow` + реальная сборка обеих DLL + `tools/check-compile-boundary.ps1` — acceptance: MartinBridge собирается против Companions.dll этой worktree (exit 0, SHA256 зафиксированы), скрипт пропагирует отказ, фасад-тесты on/off/unavailable зелёные (covers: S2.9)
- [x] T22: S28-2 — capability-гейт legacy-toggle + catalog v3 + тесты — acceptance: старый/битый health → отказ с нулём POST для всех четырёх id; поддерживаемый сервер → обычная отправка; несогласованный receipt → ProtocolError без речи; стойки/7-toggle без изменений; GUI-сообщение на месте (covers: S2.10) (depends: T21)
- [x] T23: S28-3 — согласованность HANDOFF/спеки — acceptance: 14/14, legacy-toggle, факты только у режимов, capability-контракт, F9, исторические секции, свежие результаты сборки (covers: S2.9, S2.10) (depends: T22)
- [x] T24: Полная верификация — acceptance: обе сборки exit 0 с exit codes, C#/Python/ruff/bandit обеих сторон, команды зафиксированы (depends: T23)
- [ ] T25: Pin/HANDOFF/коммиты — acceptance: pin на verified backend SHA, HANDOFF с ответом S28-1/2/3, коммиты по разрешению (depends: T24)

## Journey log

- Рантайм `martin_ai`/`martin_voice` A13 импортирует из COMBAT-worktree (`voice_worker.bootstrap`: sys.path + sha256-пин `A7_COMBAT_COMPAT.json`); каталог/роутер — в приложении. Отсюда: transport-контракт и озвучка подтверждений живут в COMBAT-базе, каталог/GUI — в A13; allowlist `_COMMANDS` держится согласованным в обоих местах.
- Шов подтверждений уже существует: `FencedDispatcher` перехватывает `_context_still_current`, `BorrowedPlayer` режет NORMAL-речь по `speech_enabled`, `_build_tts` подменяется выбранным Piper/Silero. Расширение `_maybe_confirm` рантайма — единственный путь без второго TTS/очереди.
- Контрольная ветка во время работы получила коммит `c7406a2` (A13.2: флажок команд default ON, вкладка «Команды и помощь», мок порт-пробы в `test_openai_engine`). База `codex/menu-voice-expansion` перенесена fast-forward с `1200806` на `c7406a2`: требование handoff «Не возвращать старый default OFF»; справка T7 идёт в существующую вкладку; фейл `test_openai_engine` (WinError 10048 «порт занят») на старой базе — предсуществующий, устранён моком из того же коммита. Пересечение с рабочими правками ветки отсутствует; `test_panel_a132.py` приведён к каталогу v2 (вместе с этой веткой).
- Pin `A7_COMBAT_COMPAT` — sha256 считаются по СЫРЫМ байтам рабочего дерева каталога, на который смотрит bootstrap (`COMBAT = COMBAT-VOICE-01`): переводы строк (LF/CRLF) между worktree одного коммита различаются для отдельных файлов (тулинг сохранял LF), и `read_bytes()` это видит. Деплой новой базы — принудительный чекаут; при неполном checkout два файла могут остаться со старыми окончаниями строк и дать честный отказ bootstrap (см. HANDOFF §6.3).
- Ревью полного диффа подагентом до финализации нашло три MINOR-условия (retry-политика app-клиента, тесты mode_facts, формулировка guard-сообщения) — закрыты с перепроверкой; заодно добавлена связка `cancelled ⇔ mode_after == 0` в оба клиента. Полезно: давать ревьюеру сразу пути/SHAs/дифф-команды и список критериев — вердикт пришёл без догадок.
- Аудит Codex (NOT READY, три MEDIUM) закрыт по §S2.7. Урок: «невизуальный» контракт (флаг ambiguous у ServerUnavailable; Job.played до emit) лучше фиксировать тестами исходов (played/dropped/cancelled/error), чем только словами в спеке — аудит их и проверил именно так. `wire.fail` фикстуры расширен фазой connect, чтобы различать pre-send и post-send потери.
- Re-audit (F2-R): callback завершения обязан повторять valid() перед emit — «played без error/cancelled» не равно «контекст ещё свежий». Окно изменения контекста между стартом вывода и callback воспроизводится только через НАСТОЯЩИЙ PlaybackArbiter (FakePlayer завершает job внутри offer); регрессии F2-R построены на управляемом fake-устройстве с started/release-событиями — без sleep-гонок и утечек потоков. Демонстрация «до/после» (15 failed → 27 passed) обязательна для аудита.
- S2.8 (четыре старые команды): follow перешёл на тумблер по `GetFollow()` (решение пользователя: подтверждение сразу по флагу, не по приближению) — F9 (общий `StartFollowTest`) тоже переключает, а не включает принудительно; это подтверждено пользователем в Grill. Урок ревью: словари `text_commands` живут в ОБЕИХ worktree (COMBAT и A13) — правка только одной копии даёт зелёные тесты при расхождении CLI и каталога; синхронизировать обе. Словарь фраз:14 действий / 14 фраз (одна на команду).
- Аудит cycle 4 (S28-1/2/3): (1) source-scan/тесты фасада НЕ доказывают компиляцию плагина — `setup.GetFollow()` internal ломал MartinBridge (CS1061); нужен реальный compile-boundary (`tools/check-compile-boundary.ps1`) и публичный `TryReadFollow`; (2) переиспользование legacy-id меняет семантику на том же сервере — старый Bridge молча принимает SET-повтор; спасает только серверный capability-контракт (`legacy_toggle_contract`), проверяемый ДО каждого POST; версия каталога (v3) — отпечаток контракта, не замена capability; (3) документация должна описывать ОДНО актуальное состояние (14/14, legacy-toggle) — исторические формулировки помечать явно.
