# Martin AI Core — архитектура ситуационного интеллекта для Valheim

**Статус:** исследование и проектирование. Реализация не начата; документ ждёт согласования.
**Дата исследования:** 2026-11-04.
**Источники:**
- OCRS: `D:\Projects\Offline-Companions-Reborn` (Companions 1.5.8, ветка `main`, `src/` чистая).
- MartinVoice: `D:\Projects\Offline-Companions-Reborn\MartinVoice` (Stage 1–3 в коде; Stage 3 не закоммичен).
- Референс: `https://github.com/chasmlol/chasm` (ветка `main`, читался только через web; код **не** копировался).

Номера строк указаны по состоянию на дату исследования.

---

## 0. Резюме и главный вывод

**Совместимость подтверждена.** Предлагаемая архитектура не требует переписывания ни одного работающего компонента:

- **OCRS не меняется вообще.** Весь игровой функционал (NPC, бой, сбор, инвентарь, движение, 14 режимов работы) уже реализован в моде и остаётся единственным исполнителем в игровом процессе. Интеграция выполняется **отдельным BepInEx-плагином `MartinBridge.dll`**, который вызывает уже существующий публичный API мода (`Direct*`-команды, `CompanionStatus`, геттеры состояния) и не требует правок файлов `src/Companions/`.
- **MartinVoice не переписывается.** PTT, запись WAV, STT (faster-whisper), TTS (Piper/MiMo), клиент LLM и паттерн отмены ответа остаются как есть и переиспользуются как библиотека голосового ввода-вывода. Существующие швы (`TranscriptionWorker(on_result=...)`, `ChatBackend`-протокол, `ReplyWorker`) — ровно те места, куда подключается ядро.
- **Chasm используется только как источник архидей.** Лицензия Chasm — **AGPL-3.0** (объявлена в `Cargo.toml`, отдельного LICENSE-файла в репозитории нет). Перенос кода или его производных в OCRS/MartinVoice недопустим; реализация ведётся с нуля (clean-room), с собственными именами, схемами данных и структурой модулей.

Ключевой пробел, который придётся закрыть (см. §11): **в OCRS нет внешнего моста** (ни HTTP, ни сокетов, ни файлового протокола — проверено grep'ом по `src/`), **нет шины событий** (только Harmony-хуки), а **MartinVoice полностью отвязана от игры** (single-turn LLM без памяти и контекста). Всё остальное — готовые кирпичи.

---

## 1. Анализ текущей архитектуры OCRS и MartinVoice

### 1.1 OCRS (Offline Companions Reborn)

**Общее.** BepInEx-плагин для Valheim на C# (`net472`, `src/Companions/Companions.csproj:8`), решение `Companions.sln`. Точка входа — `CompanionsPlugin : BaseUnityPlugin` (`src/Companions/Core/CompanionsPlugin.cs:15-18`, GUID `Maddhattr.OfflineCompanionsReborn`, версия 1.5.8, Harmony `PatchAll` — `CompanionsPlugin.cs:101-104`). Структура: `Core/` (конфиг, локализация, речь), `Companion/` (спавн/тир/еда/смерть), `AI/` (движение и бой), `Jobs/` (режимы работы), `UI/`, `Patches/`, `Diagnostics/`. Мод **выпущен и работает** (v1.5.8, `docs/DEV_NOTES.md` содержит версионную историю).

**NPC и поведение компаньона.**
- Компаньон — постоянный компонент `CompanionSetup : MonoBehaviour` (`src/Companions/Companion/CompanionSetup.cs`); состояние в ZDO-хэшах (`ActionModeHash` `:33`, `FollowHash` `:62`, `CombatStanceHash` `:60`, `AutoPickupHash` `:39`).
- Режимы работы (14 штук): `ModeFollow=0, GatherWood=1, Stone=2, Ore=3, Stay=4, Forage=5, Smelt=6, Hunt=7, Farm=8, Fish=9, RepairBuildings=15, Restock=16, Cook=17` (`CompanionSetup.cs:88-112`); переключение — `ApplyFollowMode(int mode, bool force=false)` (`CompanionSetup.cs:822`).
- Главный цикл решений — `CompanionAI : BaseAI`, `UpdateAI(float dt)` (`src/Companions/AI/CompanionAI.cs:1253`) с жёсткой цепочкой приоритетов: вода/лава → сон → корабль → UI → опасности → отложенные приказы (тележка `:1375`, цель движения `:1414`, сброс в сундук `:1441`, надгробие `:1527`) → бой (`:1590`) → `MHR_SpearThrow`/`MHR_ToolKeeper`/`MHR_Loot` → job-контроллеры (`:1684`) → следование `MHR_Follow.Update` (`:1695`).
- Спавн/персистентность: `CompanionManager` (`Purchase` `:84`, `SpawnCompanion` `:114`, респавн `:155-206`), ростер на мир+персонажа — `MHR_Roster` (`Companion/MHR_Roster.cs:16-60`).

**Бой.** `CompanionCombatAI` (`Engage` `:467`, `UpdateCombat` `:507`, `OnDamaged` `:870`, `Disengage` `:905`, `DoAttack` `:1406`), выбор цели — `CompanionCombatTargets.PickTarget` (`:258`), политика угрозы — `MHR_Threat` (`AI/MHR_Mover.cs:3545`): компаньон сам не затевает драки, кроме целей, угрожающих игроку/группе (`CompanionAI.cs:1611-1616`). Тактики уровня игрока: `CompanionCombatTactics` (фланг `:512`, дистанция `:575`, уклонение `:847`, отступление к хозяину `:1291`).

**Сбор ресурсов.** `Jobs/HarvestController.cs` (конечный автомат `HarvestState` `:10`, `Update` `:699`, сканирование `Physics.OverlapSphereNonAlloc` `:2920/:3225`, выбор инструмента `FindBestTool` `:1974`, направленный сбор `SetDirectedTarget(GameObject)` `:587`). **Обратная связь по фактам попаданий:** `Patches/HarvestHitRegister.cs` — Harmony-postfix'ы на `TreeLog/TreeBase/Destructible/MineRock/MineRock5.Damage` → `HarvestController.OnHitRegistered` (`:2171`) — мод реально знает, какие удары «сработали». Прочие jobs: Farm/Hunt/Fish/Cook/Smelt/Repair/Upkeep/`MHR_ToolKeeper`.

**Инвентарь.** Чтение/запись через `Humanoid.GetInventory()`; автоэкипировка `CompanionSetup.AutoEquipBest` (`:924`), слоты `:466-496`, колбэк изменений `RegisterInventoryCallback`/`OnInventoryChanged` (`:1415/:1436`), сброс в сундук — `SetPendingDeposit` (`CompanionAI.cs:935`, исполнение `:1441-1526`), перегруз как у игрока — `Patches/CompanionEncumbrance.cs:33`.

**Движение.** Собственный ведущий слой `AI/MHR_Mover.cs` (`Go` `:137/:145`) поверх **штатного** `Pathfinding.instance.GetPath` (`:988-991`); рулёжка через `ai.MoveTowards`+`SetWalk` (`:548-553`). Опасности (лава `:688/:2440`, огонь `:2584`, шипы `:2339`, обрывы `:2643`), лестницы/цепи, телепорт при отрыве (`CompanionAI.TeleportToFollowTarget` `:2026`), корабли (`MHR_Board`/`MHR_Deck`).

**Взаимодействие с миром.** Двери (`AI/DoorHandler.DirectUseDoor` `:39`), сундуки (`MHR_Chests.Open`, `MHR_ToolKeeper.cs:999`), тележки (`SetPendingCart` `:742`), ульи (`SetHiveOrder` `:313`), кровати/огонь (`CompanionRest`), надгробия (`UpdateTombstoneRecovery` `:943`, `LootTombstone` `:1113`), станции крафта (Repair/Smelt/Cook), фонари (`TorchOpener.cs`).

**Чтение игрового состояния (готово, но разбросано по геттерам).**
| Параметр | Где читается |
|---|---|
| Здоровье | `GetHealth()/GetMaxHealth()` — напр. `CompanionFood.cs:259,484`, `CompanionRest.cs:555-556` |
| Выносливость | `CompanionStamina.GetStaminaPercentage` (`CompanionStamina.cs:79`); игрок — `PlayerCombatLog.cs:45` |
| Экипировка | `CompanionSetup.cs:466-496`, `WeaponLogic.cs:84` |
| Инвентарь | `Humanoid.GetInventory()` (276 мест) |
| Позиция | `transform.position` (напр. `CompanionAI.cs:1345`) |
| Биом | `WorldGenerator.instance.GetBiome(pos)` (`CompanionTalk.cs:390`, `CompanionSetup.cs:604`) |
| Время/погода | `EnvMan.IsNight()` (`CompanionAI.cs:567`), `IsWet`/`IsCold` (`CompanionTalk.cs:376-384`) |
| Интерьер/глобальные ключи | `InInterior` (`CompanionAI.cs:1581`), `ZoneSystem.GetGlobalKey` (`CookController.cs:2719`) |
| Ближайшие враги | `CompanionAI.FindNearbyEnemy` (`:677`), `CompanionCombatTargets.PickTarget` (`:258`), `PlayerCombatLog.Nearest` (`:53`) |
| Текущая задача | ZDO `ActionModeHash` + готовый статус `CompanionStatus` (`s_doing`/`s_why` — `Companion/CompanionStatus.cs:25-51`) |

**События.** Собственной шины событий **нет** (`static event|EventHandler` → только UI-делегаты и `ModConfig.LogLevel.SettingChanged`). Есть Harmony-хуки и делегаты игры: смерть игрока (`Patches/PlayerDeathHooks.cs:5-11`), респавн (`PlayerRespawnHooks.cs`), урон компаньону (`CompanionAI.OnDamaged` `:2439`), смерть компаньона (`CompanionSetup.cs:523,550`), попадания по ресурсам (`HarvestHitRegister.cs`), изменения инвентаря (`:1415`). Начало/конец боя наблюдаемы только как вызовы `_combatAI.Engage/Disengage`.

**Поверхность исполнения действий (in-process API).** Это готовый «Action Surface» для будущего исполнителя:
- `CompanionAI`: `SetMoveTarget(Vector3)` `:928`, `SetFollowTarget(GameObject)` `:260`, `DirectEngage(Character)` `:1217`, `SetPendingDeposit` `:935`, `SetPendingCart` `:742`, `SetPendingShipBoard` `:922`, `SetHiveOrder` `:313`, `SetDirectedTombstoneRecovery` `:1240`, `Cancel*` `:283-351`, `TeleportToFollowTarget()` `:2026`, `MHR_SetCrouch` `:2320`, `SetPatrolPointAt` `:251`, `BlacklistPosition` `:2557`.
- `CompanionSetup`: `ApplyFollowMode(int,bool)` `:822`, `SetCombatStance(int)` `:1877`, `SetFollow(bool)` `:425`.
- Прочее: `HarvestController.SetDirectedTarget` `:587`, `DoorHandler.DirectUseDoor` `:39`, `CompanionCombatAI.Engage/Disengage/Recall`, `CompanionRest` (сидеть/спать), `RepairController.DirectRepairAt`.
- Полный словарь команд диспетчеризуется в `UI/CompanionInteract.HandleDirectCommand` (`CompanionInteract.cs:633`): `DirectAttack` `:1191`, `DirectCart` `:1217`, `DirectDoor` `:1301`, `DirectSit` `:1336`, `DirectSleep` `:1366`, `DirectRepair` `:1418`, `DirectHive` `:1456`, `DirectSmelt` `:1497`, `DirectBoard` `:1525`, `DirectTombstoneRecovery` `:1620`, `DirectDeposit` `:1649`, `DirectGatherMode` `:1746`, `DirectGround` `:1783`.

**Внешний управляющий интерфейс.** **NOT FOUND** — ни HTTP/TCP/сокетов/именованных каналов/`FileSystemWatcher` в `src/` (grep по `HttpListener|TcpListener|Socket|NamedPipe|FileSystemWatcher|localhost|WebSocket` — ноль совпадений), ни упоминаний Martin/голоса в коде мода. Готовые точки подключения для моста: `CompanionTalk.Say/SayOrder/SayProblem` (`CompanionTalk.cs:100-112`, пишет в игровой чат), `SpeechConfig` (`Core/SpeechConfig.cs`), `CompanionStatus`, и `Direct*`-поверхность выше.

**Потоковая модель.** **Всё выполняется в главном потоке Unity. Ни одного фонового потока, корутин, async** (grep `new Thread|Task.Run|StartCoroutine|async |ConcurrentQueue` — NOT FOUND). 41 `Update()/LateUpdate()/FixedUpdate()`-компонент с таймерной нарезкой работы (`_scanTimer` и т.п.). Следствие для ядра: любой тяжёлый код в процессе игры обязан быть вне главного потока; допрос состояния — дешёвые геттеры, нарезанные по таймеру.

**Тестов у мода нет** (проверка — ручными заходами в игру и `LogOutput.log`).

### 1.2 MartinVoice

**Общее.** Консольное Python-приложение 3.12 (`python -m martin_voice`), пакет `martin_voice/`: `main.py` (сборка и цикл), `push_to_talk.py`, `audio_input.py`, `audio_storage.py`, `speech/transcriber.py`, `llm/client.py`, `llm/persona.md`, `reply.py`, `tts/piper_synth.py`, `tts/mimo_tts.py`, `audio_output.py`, `config.py`, `applog.py`. Зависимости: sounddevice, pynput, faster-whisper, ctranslate2, av, piper-tts, httpx2 (`requirements.txt:1-7`).

**Пайплайн (Stage 1–3, реализовано в коде):**
1. **PTT:** pynput-слушатель `suppress=False` (`push_to_talk.py:164-167`), колбэки только кладут события в очередь (`:146-161`); автомат `PttController` (`:56-138`, одна зажатая клавиша = одна запись, автостоп по `max_duration_s`).
2. **Запись WAV:** `MicStream` (`RawInputStream` int16, `audio_input.py:95-152`) → `WavRecorder`/`WavWriter` (`audio_storage.py:180-316/:48-177`) — PCM 16 бит / моно / 16 кГц, отдельный поток записи, `tail_ms=120`.
3. **STT:** faster-whisper `small` / CPU / `int8` (`speech/transcriber.py:107-114`), фоновая загрузка модели, строгий `validate_wav` (`:64-97`), `TranscriptionWorker` с ограниченной очередью (`:223-256`).
4. **LLM:** OpenAI-совместимый клиент `OpenAiChatClient` (`llm/client.py:58`), единый билдер URL `POST {base}/v1/chat/completions` (`:89-93`), ключ из переменной окружения (имя — в конфиге, значение не хранится), `stream: False` (`:117`), температура 0.7, `max_tokens` 300. **Истории диалога нет — single-turn** (`client.py:110-114`).
5. **TTS + воспроизведение:** Piper (локальный, `tts/piper_synth.py:45`) и MiMo (облачный, `tts/mimo_tts.py:28`), плеер `WavPlayer.play_blocking()/abort()` (`audio_output.py:41,56`).
6. **Сборка:** `ReplyWorker` (`reply.py:94`) — LLM → TTS → воспроизведение; новый PTT сбрасывает устаревший ответ (epoch + drain очереди + `abort()`, `reply.py:122-140`); всё инференсное — в воркерах, PTT никогда не блокируется (кроме хвоста записи 120 мс).

**Фактический статус этапов (сверка кода с документами):**
- **Stage 1 (PTT+WAV) — реализован и закоммичен** (`6a107ca`, `b826a63`). `AUDIT_STAGE1.md:3` всё ещё говорит «NOT READY» — это устаревшая пометка о непроведённом аппаратном тесте.
- **Stage 2 (STT) — реализован и закоммичен** (`4ea69fa`), отчёт `STAGE2_REPORT.md`, ручные тесты с моделью выполнены.
- **Stage 3 (STT→LLM→TTS) — реализован в коде, НЕ закоммичен** (`git status`: `martin_voice/llm/`, `tts/`, `reply.py`, `audio_output.py`, `STAGE3_REPORT.md` — untracked; `main.py`, `config.py` — modified). Ручные тесты с Piper и моком выполнены; из известных пробелов (`STAGE3_REPORT.md` §8): облачный эндпоинт не проверен вживую, нет AEC, нет истории диалога, `persona.md` — черновик.
- **Stage 4 (интеграция с игрой / память) — не начат** (`AGENTS.md:23-24` — только с разрешения пользователя).

**Интеграция с игрой: отсутствует полностью.** Никакого IPC/сокетов/файлового протокола с OCRS (проверено). MartinVoice — автономный голосовой контур; единственная «сеть» — исходящие HTTP к LLM/TTS и тестовый мок-сервер.

### 1.3 Сводка: что это значит для Martin AI Core

- Исполнительская сила (движение, бой, сбор, 14 режимов, инвентарь, мир) **уже есть** в OCRS — проектировать её заново не нужно, нужен только контролируемый доступ извне.
- Голосовой контур **уже есть** в MartinVoice — нужен только контекст игры и многоходовая память вокруг LLM-вызова.
- Отсутствуют и потому проектируются: мост игра↔процесс, модель событий, контекстный движок, сценарии, каталог+исполнитель действий, память событий, личность/привычки.

---

## 2. Анализ механизмов Chasm (архитектурный референс)

Репозиторий: `https://github.com/chasmlol/chasm`, ветка `main`. Rust-workspace (`axum` + React/Tauri), не Python и не C# — что само по себе защищает от соблазна копирования.

### 2.1 Лицензия и допустимое использование

- Отдельного файла `LICENSE` в репозитории **нет**; лицензия объявлена в `Cargo.toml` → `[workspace.package] license = "AGPL-3.0"`. README подтверждает: «AGPL-3.0 (see Cargo.toml). Game data, character cards, and extracted voices are not included…».
- **AGPL-3.0 — strong copyleft** (с сетевой оговоркой): распространяется на *код* (форму выражения), но не на идеи, концепции и архитектурные паттерны.
- **Вывод для проекта:** перенимать *механизмы и паттерны* можно; копировать/адаптировать код, структуру файлов или нетривиальные конструкции нельзя. Martin AI Core — независимая реализация на других языках, с другими именами и схемами данных. Фиксируем намерение clean-room («спроектировано по опубликованным концепциям chasm, код не копировался»). Это не юридическая консультация.

### 2.2 Разобранная архитектура

**Game State.** Единого класса `GameState` нет — состояние послойное и «на ход» (per-turn): снапшот `TurnRequest`/`TurnLocation` (`crates/chasm-web/src/game_bridge.rs`) с плоской таблицей `metadata.macros` (`{{health}}`, `{{quests}}`…), булевыми флагами `NpcStateFlags` (`crates/chasm-prompt/src/scenario_variants.rs`: `teammate, following, sneaking, weapon_drawn, sitting…`, `from_metadata()`) и списком `metadata.targeting.nearby_npcs`. Подстановка макросов — `apply_macros()` (`crates/chasm-prompt/src/macros.rs`), без рекурсии. Сохранение — JSON/JSONL-сторы под ключ сейва + checkpoint/rollback в `save_sync.rs`.

**Dynamic Scenarios.** Шаблон сценария (`scenario.rs`) + фиксированный каталог вариантов `VARIANT_CATALOG` (`scenario_variants.rs`): 10 ситуаций с приоритетами (`traveling`=100, `companion_sneaking`=90, … `player_swimming`=30), у каждой `id`, `condition_hint`, `default_priority`, `default_template`. Выбор — `select_scenario(...)`: сортировка по приоритету, первая подходящая по **условию-перечислению** (не свободные выражения); ровно один сценарий на ход. Условия читаются только из игрового состояния, не из текста чата.

**Event Log.** `crates/chasm-web/src/event_log.rs`, хранение JSONL (`current.jsonl`, `checkpoints/`, `discarded/`). Схема после `normalize_event`: `id` (дедуп), `seq` (строгий рост), `type` (23 известных типа в `witness.rs::STATIC_EVENT_TYPES`), `summary` (≤400 символов), `realTime`/`gameTime`, `location`, `actors[]`, `witnessedBy[]`, `data{}`. Приём батчами по HTTP, дедуп по `id` делает повторную доставку безопасной; чекпойнты откатываются вместе с сейвами.

**Witness Memory.** `crates/chasm-web/src/witness.rs`. Разделение такое: **наблюдённое** = событие, заштампованное плагином списком `witnesses[]` (кто был рядом и мог видеть/слышать; `effective_witnesses()` фильтрует: не сам субъект события, требование видимости, диалоги не «свидетельствуются»); каждому свидетелю событие доставляется как durable-наррация в его историю (бандлы `extra.chasm.witnessed: true`). **Сообщённое игроком** — это просто обычный текст чата (отдельного стора слухов нет); журнал (`journal.rs::format_transcript`) различает источники при суммаризации. Событийные реакции: `TriggerRule` (`enabled`, `chance_percent`, `cooldown_secs`, `require_sight`) — ближайший свидетель говорит сам, без LLM-на каждый писк.

**Action Catalog.** `crates/chasm-st-compat/src/action_books.rs` + инъекция в промпт `action_book_injection.rs`. Запись каталога: `actionId` (`movement.follow_target`), `content` (описание для модели), `riskTier`, **`scopes`** (`global|game:<id>|admin|godmode`), `parametersSchema` (JSON), **`preconditions[]`/`effects[]`** (прозаические ограничения в промпт), `execution` (игровой скрипт), `examples_when_to_use`. Доступность действия вычисляется серверно (keyword/векторный матч + scope-фильтр + лимит 10–40). Модель эмитит **не более одного** структурированного действия за ход; **исполняет и валидирует мод** (порог уверенности 0.65). Важно: preconditions в Chasm — уровень промпта, не runtime-код.

**Skills.** `chasm-st-compat/src/skills.rs` (хранилище `skills.json`), `skill_creator.rs` (периодический «куратор» на LLM, грамматически ограничен списком разрешённых триггеров и действий, создаёт привычки только из устоявшихся повторяющихся намерений) и `skill_executor.rs` — **срабатывание без LLM** прямо из `event_log::ingest_events`: совпадение типа события + фильтра + **owner_witnessed()** (владелец должен быть свидетелем) + кулдаун; эффект — «мысль» в историю владельца и толчок к ходу, а не прямое действие.

**Bridge API.** `docs/building-a-bridge-mod.md`: HTTP `127.0.0.1:7341` + rendezvous-каталог `%LOCALAPPDATA%\chasm\bridge` (heartbeat-файл). Один вызов `POST /api/game/v1/turn` → NDJSON-стрим (`speech.delta`, `audio.chunk`, `action`, `reply`, `turn.completed`). Метаданные хода: `location`, `metadata.macros`, `metadata.npcState`, `nearby_npcs`. Для C++-плагина — файловый протокол (`chasm-fnv-bridge/src/protocol.rs`, позиционные текстовые файлы). Исполнение действий всегда на стороне мода.

**Прочее, что стоит перенять.** Локальный стек LLM/TTS/STT по умолчанию (llama.cpp `:5001`), облачные провайдеры — каталог в `chasm-core/src/providers.rs`; безопасность — scopes (admin/godmode не предлагаются в обычных ходах), `riskTier`, один action/ход, кулдауны; сборка контекста `assemble_prompt` (`chasm-prompt/src/lib.rs`) — упорядоченные компоненты с бюджетами (персона, сценарий, лор ≤10, действия ≤10, история ≤40); цепочка самосовершенствования после сейва: gamemaster → journal → skill_creator → skill_executor.

---

## 3. Таблица: механизм Chasm → применение в Martin

| Механизм Chasm | Назначение | Применение в Martin | Способ реализации (без копирования кода) |
|---|---|---|---|
| Per-turn снапшот состояния (`TurnRequest`, `metadata.macros`, `NpcStateFlags`) | Компактная картина мира для модели | **Game State Snapshot** | Новый `StateProbe.cs` в MartinBridge собирает JSON из готовых геттеров OCRS (`GetHealth`, `CompanionStamina`, `GetBiome`, `EnvMan`, `CompanionStatus`…); Python-сторона хранит последний снимок и дельты |
| `VARIANT_CATALOG` + `select_scenario` (приоритеты, enum-условия) | Смена поведения по ситуации | **Dynamic Scenarios** | Новый каталог `scenarios.json` (id, приоритет, enum-условие, шаблон поведения) + детерминированный селектор на Python; условия — фиксированный перечень, вычисляются из снапшота |
| Event Log JSONL (`id`,`seq`,`type`,`summary`,`witnessedBy`) | Хроника событий | **Game Events + Event Log** | Новая схема `martin.event/1` (см. §7), приём с моста, кольцевой буфер → JSONL в `data/`; дедуп по `id`, строгий `seq` |
| Witness Memory (`witnessedBy`, бандлы-наррации) | Разделение «видел сам / рассказал игрок» | **Witness Memory** | Теги `source: observed \| player_report` и `witnessed_by` при нормализации; игрок-репорт извлекается из диалога отдельным правилом; в контекст подаётся пометка источника |
| Action Catalog (`actionId`, `scopes`, `preconditions`, `riskTier`, один action/ход) | Ограниченный словарь действий для модели | **Action Catalog** | Новый `actions.json`: id, JSON-схема параметров, предусловия (**проверяются кодом**, не прозой), допустимые сценарии, risk_tier, таймаут, привязка к `Direct*`-методу OCRS |
| «Модель эмитит действие — исполняет мод» | Разделение решений и исполнения | **Action Executor** | Новый Python-исполнитель: валидация → команда на мост → таймаут/отмена → проверка результата по Game State/Events. LLM не имеет доступа к мосту напрямую |
| Skills + `skill_executor` (событийный триггер, owner_witnessed, кулдаун) | Устойчивые привычки без LLM | **Stage G: привычки** | Детерминированные правила `habits.json`: событие+условие → разрешённое действие/реплика; кулдаун, обязательное «Martin был свидетелем»; LLM-куратор — опционально позже |
| Bridge API (HTTP 127.0.0.1, фиксированные контракты, действия исполняет мод) | Канал игра↔AI-процесс | **Game Bridge** | Новый BepInEx-плагин `MartinBridge.dll` (HttpListener, только 127.0.0.1) + Python-клиент; команды — фиксированный enum, маршаллинг в главный поток Unity |
| Локальный LLM по умолчанию, облачный — каталог провайдеров | Local First | **LlmBackend** | Существующий клиент MartinVoice (OpenAI-совместимый): локальный llama.cpp/Ollama и облако различаются только `llm_base_url`; отключение LLM не трогает игровую логику |
| `assemble_prompt` с бюджетами компонентов | Не перегружать модель | **Context Engine** | Новый сборщик контекста с бюджетом токенов: персона + сценарий + срез состояния + последние события + допустимые действия |

Из Chasm **не** переносится: SillyTavern-совместимость, lorebook/character-card экосистема, embedding-ретривал (ONNX), музыкальный сервис, Tauri-UI, FNV-специфика.

---

## 4. Целевая архитектура Martin AI Core

### 4.1 Общие принципы

1. **OCRS — единственный исполнитель в игре.** Ядро и LLM не касаются игровых объектов напрямую; только команды из каталога через Executor → мост → `Direct*`-методы мода.
2. **MartinVoice — слой голоса.** PTT/STT/WAV/TTS не изменяются; ядро подключается существующими швами (`on_result`, клиент LLM, плеер).
3. **Детерминированное ядро, LLM — на краю.** Классификация ситуации, выбор сценария, валидация действий, проверка результата, привычки — обычный код. LLM нужен только для: (а) реплик Мартина, (б) предложения действий в формате каталога, (в) позднее — необязательного «куратора» привычек.
4. **События важнее опроса.** Значимые события приходят с моста (Harmony-перехватчики на **ванельные** методы игры + фиксация из `CompanionStatus`); опрос состояния — дешёвый (1–2 Гц) и только там, где событий нет.
5. **Критические события прерывают диалог.** Приоритет: опасность > выживание > текущая задача > исследование > общение. Инициативные реплики Мартина возможны без обращения игрока (правила, не LLM).
6. **Local First.** Облачный OpenAI-совместимый API допустим на старте; вся архитектура не меняется при переходе на локальный backend (тот же клиент, другой `llm_base_url`). Игра и голос работают и без LLM.
7. **Ни одного блокирующего вызова в игровом потоке.** В мосте — только дешёвые геттеры и очередь команд; инференс/сеть — в воркерах Python-процесса (паттерн `ReplyWorker`/epoch-отмены из Stage 3).
8. **Минимум данных наружу.** В LLM уходит компактный контекст (срез + события + допустимые действия), а не весь игровой мир; логи — локально.

### 4.2 Компоненты

**Game Bridge (C#, новый плагин `MartinBridge.dll`)**
- HTTP `127.0.0.1` (фиксированный порт в конфиге), JSON, без аутентификации наружу (слушает только loopback; при желании — простой общий токен в конфиге обеих сторон).
- `StateProbe` — сборка `GameStateSnapshot` из готовых API OCRS/игры.
- `EventPatches` — Harmony-postfix'ы на **ванельные** методы (урон, смерть, подбор предмета, начало/конец боя по `Character`/`Humanoid`/`Player`), нормализация в `GameEvent` в кольцевой буфер; событий от чужого кода мода не трогаем (кроме чтения публичных `CompanionStatus`).
- `CommandDispatcher` — фиксированный словарь команд → вызовы `Direct*`/`ApplyFollowMode`/др. **Только в главном потоке**: HTTP-колбэк кладёт команду в потокобезопасную очередь, `Update()`-компонент моста её исполняет.
- Результат команды фиксируется action-id; проверка результата — на Python-стороне по снапшоту/событиям.

**Game State Store (Python)** — последний снимок + версия `seq`, сравнение дельт, производные флаги (`danger`, `low_health`, `night`, `in_combat`, `traveling`…). Флаги считает Python, мост остаётся «тупым» источником фактов.

**Game Events Ingest (Python)** — опрос `/events?since=seq` (1–2 Гц), дедуп, нормализация, кольцевой буфер в памяти; позже — персистентность (Stage F).

**Context Engine (Python)** — объединяет снимок и события в «текущую ситуацию»: классификатор ситуации (правила по флагам), приоритеты (опасность/выживание/задача/исследование/общение), сборка `MartinContext` с бюджетом на LLM. Не создаёт запрос к LLM при каждом изменении состояния — только по значимым изменениям и репликам.

**Dynamic Scenarios (Python + конфиг)** — каталог режимов: `exploration`, `combat`, `gathering`, `travel`, `rest`, `return_home`, `danger`… У каждого: приоритет, условие (enum-выражения над флагами), стиль речи (шаблон/инструкция для промпта), политика прерывания диалога, допустимые классы действий. Пользователь правит формулировки/приоритеты/вкл-выкл; условия остаются кодом.

**Event Log и Witness Memory (Python + JSONL)** — `data/event_log/current.jsonl`; схема §7. Разделение источников: `observed` (пришло с моста — Марти́н реально «видел») vs `player_report` (извлечено из реплик игрока — со слов). Личная история персонажа = журнал событий с его участием/свидетельством; в контекст подаётся сжатая выборка (последние N + счётчики), позже — поиск по журналу.

**Action Catalog (Python + конфиг `actions.json`)** — декларации действий: id, заголовок, JSON-схема параметров, **предусловия (код-проверяемые)**, допустимые сценарии, `risk_tier` (`low|medium|high`), таймаут, правило проверки результата, привязка к команде моста. В LLM передаются только действия, допустимые в текущем сценарии и состоянии (фильтр до промпта).

**Action Executor (Python)** — принимает структурированное намерение (от LLM в формате каталога, от игрока голосом, от правил), проверяет: (1) действие существует, (2) сценарий/риск допускают, (3) параметры проходят схему, (4) предусловия выполняются по текущему снимку. Затем — одна активная команда на мост, таймаут, отмена, **проверка фактического результата** (снимок/события: «ушёл в точку» — позиция сошлась; «собрать» — событие `item_gained`/дельта инвентаря; «в бой» — `CombatStance`/`engaged`). Отчёт о результате уходит в диалог. Очередь с отменой устаревших намерений (epoch).

**Personality (конфиг)** — `persona.md` (характер, привычки, манера речи, отношение к игроку) + `persona.json` (структурированные черты, которые можно менять без правки кода). Персона участвует в промпте; связь с опытом — через выборку из Event Log («помнишь, как…»). Эволюция привычек — Stage G.

**Dialogue Manager (Python)** — многоходовая история (короткое окно) + `MartinContext` + персона → LLM (существующий клиент MartinVoice) → разбор ответа: реплика (+ опционально одно действие из каталога) → TTS/воспроизведение через MartinVoice. Отделён от голосового ввода и от исполнителя действий.

### 4.3 Режимы работы без LLM

| Ситуация | Реакция без LLM |
|---|---|
| Игрок ранен / опасность | Инициативная реплика из пула `SpeechConfig`-подобных шаблонов; действие из habits (например «следовать») |
| Критическое событие во время диалога | Отмена текущего ответа (epoch), короткое предупреждение |
| Облако/локальный LLM недоступен | Диалог деградирует до STT-лога и шаблонных реплик; игровые функции OCRS не затронуты |
| Голос не используется | Каталог действий доступен текстовыми командами (позже) |

---

## 5. Схема взаимодействия компонентов

```mermaid
flowchart TB
  subgraph GAME["Valheim — главный поток Unity"]
    V[Игровой мир]
    OC["OCRS Companions.dll<br/>без изменений"]
    MB["MartinBridge.dll<br/>новый плагин"]
    V <--> OC
    OC <--> MB
  end
  subgraph CORE["MartinAI — Python-процесс"]
    BC[GameBridge Client]
    GS[Game State Store]
    GE[Events Ingest]
    CE[Context Engine]
    SC[Dynamic Scenarios]
    MEM[Event Log / Witness Memory]
    AC[Action Catalog]
    AE[Action Executor]
    PE[Personality]
    DL[Dialogue Manager]
  end
  subgraph VOICE["MartinVoice — как библиотека, без правок"]
    PTT[PTT + WAV]
    STT[STT whisper]
    LLM[LLM Client]
    TTS[TTS Piper + плеер]
  end
  MB <-->|"HTTP 127.0.0.1, JSON"| BC
  BC --> GS
  BC --> GE
  GS --> CE
  GE --> CE
  GE --> MEM
  CE --> SC
  CE --> DL
  MEM --> DL
  PE --> DL
  SC --> AC
  DL -->|"намерение действия"| AC
  AC --> AE
  AE -->|"команда (enum)"| BC
  PTT --> STT --> DL
  DL --> LLM
  DL --> TTS
```

**Поток одного обмена (игрок говорит):**

1. PTT (MartinVoice) → WAV → STT → текст реплики (`TranscriptionWorker.on_result`).
2. Dialogue Manager фиксирует реплику в историю; если реплика содержит отчёт о событии — Event Log помечает `player_report`.
3. Context Engine по последнему снимку + событиям выбирает сценарий и собирает `MartinContext` (бюджет токенов).
4. LLM получает: персону + сценарий + контекст + историю + **фильтр допустимых действий**; возвращает реплику и (опционально) одно действие из каталога.
5. Если есть действие → Action Executor валидирует → команда на мост → `Direct*` в главном потоке → проверка результата → отчёт в историю и в реплику следующего хода.
6. Реплика → TTS → воспроизведение. Новое нажатие PTT или критическое событие отменяет всё незавершённое (epoch).

**Поток инициативы Мартина (без реплики игрока):** событие с моста → Ingest → правила сценариев/habits → приоритет «опасность» прерывает тишину/диалог → шаблонная реплика (без LLM) или короткий запрос к LLM с уже готовым контекстом.

---

## 6. Предлагаемая структура каталогов и модулей

```
D:\Projects\Offline-Companions-Reborn\
├── src/Companions/                  # OCRS — НЕ ИЗМЕНЯЕТСЯ
├── MartinVoice/                     # голосовой слой — НЕ ИЗМЕНЯЕТСЯ (допускаются только
│   └── martin_voice/                #   согласованные аддитивные правки, см. §8, Stage D)
│
├── MartinBridge/                    # НОВЫЙ — BepInEx-плагин (C#, net472)
│   ├── MartinBridge.csproj          #   ссылки: BepInEx, 0Harmony (из пака), Companions.dll
│   ├── BridgePlugin.cs              #   BaseUnityPlugin, lifecycle, Update()-drain очереди
│   ├── BridgeServer.cs              #   HttpListener (127.0.0.1), маршрутизация JSON API
│   ├── StateProbe.cs                #   сборка GameStateSnapshot из геттеров OCRS/игры
│   ├── EventPatches.cs              #   Harmony-postfix'ы на ванельные методы → GameEvent
│   └── CommandDispatcher.cs         #   enum команд → Direct*/ApplyFollowMode/... (main thread)
│
└── MartinAI/                        # НОВЫЙ — Martin AI Core (Python 3.12)
    ├── pyproject.toml
    ├── martin_ai/
    │   ├── app.py                   #   сборка и главный цикл процесса
    │   ├── bridge/                  #   client.py, models.py (клиент моста, схемы)
    │   ├── state/                   #   store.py (снимок, дельты, флаги)
    │   ├── events/                  #   ingest.py, normalize.py (события)
    │   ├── context/                 #   engine.py (ситуация, приоритеты, сборка контекста)
    │   ├── scenarios/               #   catalog.py, selector.py (Dynamic Scenarios)
    │   ├── memory/                  #   event_log.py, witness.py (журнал, источники)
    │   ├── actions/                 #   catalog.py, validator.py, executor.py
    │   ├── personality/             #   loader.py (persona.md + persona.json)
    │   └── dialogue/                #   manager.py, prompt.py (история, промпт, разбор ответа)
    ├── config/
    │   ├── scenarios.json           #   каталог сценариев
    │   ├── actions.json             #   каталог действий
    │   ├── persona.md / persona.json
    │   └── martin_ai.json           #   порт моста, частоты, бюджеты, llm_base_url…
    ├── data/
    │   └── event_log/               #   current.jsonl (ротация по размеру)
    └── tests/                       #   pytest; игровые сценарии — ручные чек-листы
```

**Почему так.** `MartinBridge` — отдельный проект, чтобы `src/Companions/` остался нетронутым (достаточно собрать DLL рядом с модом; версия Companions.dll фиксируется). `MartinAI` — отдельный Python-проект, чтобы MartinVoice оставался работающим standalone-приложением; ядро импортирует его модули (`martin_voice.push_to_talk`, `speech.transcriber`, `llm.client`, `tts.piper_synth`, `audio_output`) как библиотеку. Каждый модуль §6 существует под конкретный компонент ТЗ §2 — лишних абстрактных слоёв нет.

---

## 7. Контракты интерфейсов и форматы данных

### 7.1 HTTP API моста (MartinAI ↔ MartinBridge)

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/martin/v1/health` | проверка связи, версии мода/моста |
| GET | `/api/martin/v1/state` | текущий `GameStateSnapshot` |
| GET | `/api/martin/v1/events?since=<seq>` | новые события с последнего `seq` |
| POST | `/api/martin/v1/actions` | принять команду (async): `{action_id, params, request_id}` → `202 {request_id}` |
| GET | `/api/martin/v1/actions/{request_id}` | статус/результат команды |
| POST | `/api/martin/v1/actions/{request_id}/cancel` | отмена (если ещё в очереди) |

Все тела — JSON UTF-8. Ошибки: `{error: {code, message}}`. Мост слушает **только 127.0.0.1**. Латентность цели: state ≤ 50 мс, события (опрос) ≤ 500 мс.

### 7.2 `GameStateSnapshot` (`martin.state/1`)

```json
{
  "schema": "martin.state/1",
  "seq": 42,
  "real_time": "2026-11-04T18:22:31Z",
  "player": {
    "health": 92, "max_health": 100, "stamina_pct": 0.81,
    "biome": "Meadows", "position": {"x": 120.4, "y": 28.1, "z": -45.0},
    "in_interior": false, "is_wet": false, "is_cold": false,
    "inventory": {"slots_used": 12, "weight": 145.2,
                   "notable": ["Cooked meat x6", "Iron mace"]},
    "env": {"is_night": false, "env_name": "Meadows clear"}
  },
  "companions": [{
    "id": "comp_martin", "name": "Martin",
    "health": 78, "max_health": 90, "stamina_pct": 0.64,
    "mode": "gather_wood",
    "status": {"doing": "рубит дерево", "why": ""},
    "combat": {"engaged": true, "target": "Greydwarf"},
    "position": {"x": 118.2, "y": 28.0, "z": -43.5},
    "equipment": {"weapon": "Huntsman bow", "armor": "..."},
    "inventory": {"slots_used": 9, "weight": 82.0, "notable": ["Wood x34"]}
  }],
  "nearby": {
    "enemies": [{"name": "Greydwarf", "distance": 12.4, "health_pct": 1.0}],
    "resources": [{"type": "TreeLog", "distance": 8.1}],
    "structures": [{"type": "piece_wall", "distance": 15.0}]
  }
}
```

Производные флаги (`danger`, `low_health`, `in_combat`, `night`, `traveling`…) считаются в Context Engine — в снимке их нет намеренно.

### 7.3 `GameEvent` (`martin.event/1`)

```json
{
  "schema": "martin.event/1",
  "id": "a7c3…uuid",
  "seq": 17,
  "type": "damage_taken",
  "summary": "Martin получил урон от Greydwarf (18)",
  "real_time": "2026-11-04T18:22:33Z",
  "location": {"x": 118.2, "y": 28.0, "z": -43.5},
  "actors": [
    {"role": "target", "name": "Martin"},
    {"role": "source", "name": "Greydwarf"}
  ],
  "witnessed_by": ["martin", "player"],
  "source": "observed",
  "data": {"amount": 18, "health_after": 60}
}
```

Типы на старте (расширяются): `combat_start`, `combat_end`, `damage_taken`, `damage_dealt`, `death_companion`, `death_player`, `death_enemy`, `item_gained`, `item_lost`, `resource_gathered`, `task_started`, `task_finished`, `task_failed`, `mode_changed`, `low_health`, `location_changed`, `command_issued`, `command_finished`, `command_failed`, `player_report`. `source: "player_report"` — событие, извлечённое из слов игрока (тогда `witnessed_by` может быть пустым, ставится `reported_by: "player"`).

### 7.4 `MartinContext` (внутренний формат → промпт)

```json
{
  "schema": "martin.context/1",
  "scenario": {"id": "combat", "priority": 100},
  "priority_axis": "danger",
  "state_digest": "Игрок 92/100 HP. Мартин 78/90, режим: рубит дерево, в бою с Greydwarf (12 м). Биом: Meadows, день, сухо. Рядом врагов: 1.",
  "recent_events": ["[observed] Martin получил урон от Greydwarf (18)"],
  "memory_snippets": ["[observed 2 дня назад] Вместе отбились от скелетов у надгробия"],
  "allowed_actions": [{"id": "companion.engage", "params_schema": "..."}],
  "speech_style": "короткие фразы, спокоен в бою"
}
```

### 7.5 Запись Action Catalog (`config/actions.json`)

```json
{
  "id": "companion.gather",
  "title": "Собирать ресурс",
  "risk_tier": "low",
  "params_schema": {
    "type": "object",
    "properties": {"target": {"type": "string", "enum": ["nearest_tree", "nearest_rock", "point"]}},
    "required": ["target"]
  },
  "preconditions": ["companion.alive", "companion.not_in_combat", "target.exists"],
  "allowed_scenarios": ["gather", "exploration", "idle", "task"],
  "timeout_s": 120,
  "result_check": {"kind": "event_or_delta", "event_type": "resource_gathered",
                    "or": {"inventory_delta_gte": 1}},
  "bridge_command": {"cmd": "gather_directed", "ocrs_binding": "HarvestController.SetDirectedTarget"},
  "llm_hint": "Когда игрок просит собрать дерево/камень или стоит задача добычи."
}
```

### 7.6 Формат ответа LLM

Модель отвечает строгим JSON (детерминированный разбор, без свободного текста «вокруг»):

```json
{
  "speech": "Сейчас закончу с этим деревом и прикрою тебя.",
  "action": {"id": "companion.gather", "params": {"target": "nearest_tree"}}
}
```

`action` опционален и не более одного. Невалидный JSON → повтор запроса один раз → отказ действия (реплика всё равно произносится). LLM **никогда** не подключается к мосту напрямую.

### 7.7 Швы MartinVoice (используются как есть)

- `PttController(on_event=...)` — события `recording_stopped {path, duration_s, reason}` (`martin_voice/push_to_talk.py`).
- `TranscriptionWorker(on_result=...)` — результат STT (`martin_voice/speech/transcriber.py`).
- `OpenAiChatClient` (`martin_voice/llm/client.py`) — для многоходового диалога потребуется **аддитивный** метод `complete_messages(messages)` (существующий `complete()` single-turn не трогаем); это единственное возможное изменение в MartinVoice и оно выносится на отдельное согласование (Stage D).
- `TtsBackend`/`PiperSynthesizer` (`tts/`), `WavPlayer.play_blocking()/abort()` (`audio_output.py`).
- Соглашения Stage 3 сохраняются: `llm_base_url` — корень сервера (без `/v1/`), ключ — только через переменную окружения, отмена по epoch не блокирует цикл.

---

## 8. Поэтапный план разработки

Этапы выстроены так, чтобы каждый давал независимо проверяемый результат и мог быть отключён без поломки предыдущих. Порядок A→B→C→D→E→F→G сохранён из ТЗ с одним уточнением: **B и C считаются раздельными вехами одной поставки «восприятие»** (можно делать в одном PR с двумя чек-листами приёмки). E поставлен после D намеренно: диалог не мутирует игру и проверяется раньше, чем действия; технически E зависит только от A и C и может начинаться параллельно с D.

### Stage A — Game Bridge и Game State

- **Цель:** мод отдаёт корректный `GameStateSnapshot` по запросу и принимает подтверждённые команды фиксированного словаря. Доказать, что мост не мешает игре.
- **Новые файлы:** `MartinBridge/*` (§6: BridgePlugin, BridgeServer, StateProbe, CommandDispatcher; EventPatches — заглушка), `MartinAI/martin_ai/bridge/`, `MartinAI/martin_ai/state/`, `MartinAI/martin_ai/app.py` (каркас), `MartinAI/tests/test_bridge_client.py`, `test_state_store.py`.
- **Изменяемые:** нет (ни `src/Companions/`, ни `MartinVoice/`).
- **Интерфейсы:** HTTP API §7.1 (`health`, `state`, `actions` — пока `cmd: ping` и `cmd: move_to` как пилот), схема `martin.state/1` §7.2.
- **Зависимости:** BepInEx + 0Harmony из пака игры; `Companions.dll` 1.5.8 как assembly-ссылка (версия зафиксирована).
- **Риски:** `HttpListener` в игровом процессе (решение: слушать только 127.0.0.1, обработка на threadpool, исполнение — в главном потоке через очередь); связка с внутренностями Companions.dll при обновлении мода (решение: контрактные проверки версии при старте моста).
- **Тесты:** Python-unit (клиент, валидация схемы, store дельт); ручной чек-лист в игре (сверка 10 полей снимка с HUD/инвентарём).
- **Готовность:** `GET /state` — 10/10 полей совпадают с игрой; `ping` и `move_to` исполняются и видны в игре; нагрузка на main-thread ≤ 1 мс на тик моста; FPS в игре не просаживается на глаз и по счётчику (<1%); `git status` по `src/Companions/` и `MartinVoice/` — чистый.
- **Откат:** удалить `MartinBridge.dll` из `BepInEx/plugins` — игра и OCRS работают как раньше. Python-процесс не запущен → нулевое влияние.

### Stage B — Game Events

- **Цель:** значимые игровые события нормализуются в `GameEvent` и доставляются в процесс ядра с дедупом и порядком.
- **Новые файлы:** `MartinBridge/EventPatches.cs` (реализация), `MartinAI/martin_ai/events/` (ingest, normalize), тесты `test_events_ingest.py`, `test_normalize.py`.
- **Изменяемые:** нет (ни `src/Companions/`, ни `MartinVoice/`).
- **Интерфейсы:** `GET /events?since=seq`; типы §7.3 (первый набор: `combat_start/end`, `damage_taken`, `death_*`, `item_gained`, `mode_changed`, `task_*`).
- **Зависимости:** Stage A.
- **Риски:** конфликты Harmony-postfix'ов с уже имеющимися патчами OCRS (решение: только ванельные цели, тесты с загруженным OCRS); шум событий (решение: дедуп по `id`, троттлинг однотипных, `summary` ≤ 400 символов); пропуск событий при лагах (решение: дельта-опрос `CompanionStatus` как страховка).
- **Тесты:** unit-нормализации (таблица вход→выход); ручной сценарий: завязать бой, получить урон, убить врага, подобрать лут — все события в логе в правильном порядке `seq`.
- **Готовность:** перечисленные типы фиксируются с задержкой ≤ 500 мс; повторная доставка не создаёт дублей; main-thread ≤ 2% времени кадра; событийная нагрузка на процесс ядра ограничена (батч-опрос 1–2 Гц).
- **Откат:** выключить `EventPatches` конфигом моста — состояние (Stage A) продолжает работать.

### Stage C — Context Engine и Dynamic Scenarios

- **Цель:** ядро определяет текущую ситуацию и собирает компактный контекст для Мартина; поведенческие режимы переключаются детерминированно.
- **Новые файлы:** `MartinAI/martin_ai/context/`, `MartinAI/martin_ai/scenarios/`, `config/scenarios.json`, `tests/test_context_engine.py`, `test_scenarios.py`.
- **Изменяемые:** нет (ни `src/Companions/`, ни `MartinVoice/`).
- **Интерфейсы:** внутренние `MartinContext` (§7.4); вход — снимок+события (A/B).
- **Зависимости:** A (обязательно), B (желательно; без B работает на дельтах снимка).
- **Риски:** «дрожание» сценария при пограничных флагах (решение: гистерезис/минимальное время в сценарии); переполнение контекста (решение: бюджет токенов, дайджест вместо сырых данных).
- **Тесты:** детерминированные pytest на фикстурах-снимках: ≥8 ситуаций (бой, низкое HP, ночь, сбор, путешествие, отдых, возвращение, тишина) → ожидаемый сценарий и осмысленный дайджест; LLM не требуется.
- **Готовность:** все 8 фикстур дают ожидаемый сценарий; размер контекста укладывается в заданный бюджет (конфиг); смена сценария происходит не чаще N секунд (гистерезис подтверждён тестом).
- **Откат:** вернуться к диалогу без контекста (заглушка «пустой контекст») — Stage D при этом деградирует, но не ломается.

### Stage D — Situational Dialogue

- **Цель:** голосовой диалог Мартина учитывает реальную обстановку; критические события прерывают обычный разговор; инициативные реплики возможны без обращения игрока.
- **Новые файлы:** `MartinAI/martin_ai/dialogue/`, `MartinAI/martin_ai/personality/`, `config/persona.md`, `config/persona.json`; `MartinAI/tests/test_dialogue_manager.py`, `test_prompt.py`.
- **Изменяемые:** `martin_voice/llm/client.py` — **только** аддитивный метод `complete_messages()` (если инспекция подтвердит необходимость; существующие `complete()`, PTT, STT, WAV не трогаются). Любое изменение вне этого списка — на отдельное согласование.
- **Интерфейсы:** швы MartinVoice §7.7; формат ответа LLM §7.6.
- **Зависимости:** C; Stage 1–3 MartinVoice (готовы).
- **Риски:** облачный эндпоинт не проверен вживую (Stage 3, §8.1 отчёта) — решение: сначала `--mock-llm`-стиль проверки, потом живой ключ; латентность цепочки (решение: как в Stage 3 — всё в воркерах, отмена по epoch); «болтовня» модели без учёта контекста (решение: сценарные инструкции + запрет на выдумку состояния).
- **Тесты:** unit-промпта (контекст попадает в системную часть; бюджет соблюдён); ручной e2e: в бою вопрос «как дела?» → ответ про бой и врага по имени из снимка; угроза во время ответа → прерывание.
- **Готовность:** ответы содержат факты из снимка/событий (не выдумки); при `danger`-событии диалог прерывается (замер: отмена ≤ 0 мс блокировки PTT, как в Stage 3); при выключенном LLM — шаблонные реплики, игра работает; diff по `MartinVoice/` — только согласованный аддитивный метод либо ноль изменений.
- **Откат:** конфиг `dialogue.enabled=false` → MartinVoice работает в режиме Stage 3 (standalone), ядро молчит.

### Stage E — Action Catalog и Action Executor

- **Цель:** Мартин выполняет разрешённые игровые действия по команде игрока/правил, с валидацией до исполнения и проверкой фактического результата.
- **Новые файлы:** `MartinAI/martin_ai/actions/`, `config/actions.json`, `tests/test_action_validator.py`, `test_action_executor.py`; расширение `CommandDispatcher.cs` под полный словарь команд (только `MartinBridge/`).
- **Изменяемые:** только `MartinBridge/CommandDispatcher.cs` (новый проект из Stage A); `src/Companions/` и `MartinVoice/` не трогаются.
- **Интерфейсы:** запись каталога §7.5; команды моста (полный `Direct*`-набор: move/follow/engage/gather/deposit/door/sit/sleep/repair/hive/smelt/board/tombstone/gather_mode/cancel).
- **Зависимости:** A (обязательно), C (гейтинг по сценариям); D — для голосовой подачи команд (не блокирует разработку E).
- **Риски:** недопустимое действие от модели (решение: LLM видит только фильтр каталога; исполнитель повторно валидирует; `risk_tier: high` — только по явной команде игрока); зависшее действие (решение: таймаут + cancel + авто-сброс); ложная проверка результата (решение: проверка по событиям/снимку, а не по «команда отправлена» — преемственность правила Stage v4 «success must be verified from real state»).
- **Тесты:** unit-валидатора (матрица: действие × сценарий × предусловия → allow/deny); ручные сценарии для ≥3 действий (move_to, gather, engage/flee) с проверкой результата; тест отмены.
- **Готовность:** LLM-запрос на действие вне каталога/вне сценария отклоняется с понятной репликой; `move_to`/`gather`/`engage` подтверждены результатом в игре; отмена устаревшего действия работает; напрямую к мосту у LLM доступа нет (проверяется архитектурно: единственный клиент моста — Executor).
- **Откат:** `actions.enabled=false` — диалог (Stage D) остаётся, команды не исполняются.

### Stage F — Event Log и Witness Memory

- **Цель:** личная история Мартина: устойчивое хранение событий с разделением «наблюдал сам / рассказал игрок», выборка памяти в контекст.
- **Новые файлы:** `MartinAI/martin_ai/memory/`, `data/event_log/`, `tests/test_event_log.py`, `test_witness.py`.
- **Изменяемые:** нет (ни `src/Companions/`, ни `MartinVoice/`).
- **Интерфейсы:** схема §7.3 (`source`, `witnessed_by`, `reported_by`); формат `memory_snippets` в контексте (§7.4); извлечение `player_report` из реплик — простые правила (триггеры «я видел…», «мне сказали…»), не LLM.
- **Зависимости:** B (поток событий), C (инъекция в контекст).
- **Риски:** рост файла (решение: ротация по размеру, сжатие старых записей в саммари — позже); приватность (решение: только локальные файлы, наружу не уходит).
- **Тесты:** unit (append/dedup/seq/ротация/выборка); ручной: сессия игры → перезапуск процесса → память на месте, в контексте видны `observed` vs `player_report`.
- **Готовность:** журнал переживает перезапуск; разделение источников подтверждено на живом примере; в контекст подаётся ≤ N событий (бюджет); производительность записи не влияет на цикл (асинхронная запись).
- **Откат:** `memory.enabled=false` — контекст без `memory_snippets`, остальное работает.

### Stage G — Skills и автономное поведение

- **Цель:** устойчивые привычки Мартина, формирующиеся из опыта; поведение становится индивидуальным без переписывания логики.
- **Новые файлы:** `config/habits.json` (детерминированные правила: событие+условие → действие/реплика, кулдаун, требование свидетельства), `MartinAI/martin_ai/scenarios/habits.py`; опционально (отдельное согласование) — LLM-куратор `memory/curator.py` по образцу «journal → skill_creator» из Chasm, работающий офлайн-циклами на истории событий.
- **Изменяемые:** нет (ни `src/Companions/`, ни `MartinVoice/`).
- **Зависимости:** F (история), E (исполнение действий), D (реплики).
- **Риски:** самопроизвольные действия (решение: привычки исполняются только через каталог действий с его ограничениями; `risk_tier` сохраняется; кулдауны; «Martin — свидетель» обязательное условие как в Chasm `owner_witnessed`); мутация персоны без контроля (решение: persona.json пишется только куратором в отдельную версию, включается вручную).
- **Тесты:** unit-правил (триггер/кулдаун/свидетель); ручной: ≥1 привычка работает без LLM (например: «когда HP игрока < 30% — Мартин следует и предупреждает»).
- **Готовность:** привычка срабатывает стабильно в 3 из 3 заходов; LLM не участвует; всё конфигурируемо и выключаемо.
- **Откат:** удаление/выключение `habits.json` — система возвращается к Stage F.

### Сводка зависимостей

```mermaid
flowchart LR
  A[Stage A<br/>Bridge + State] --> B[Stage B<br/>Events]
  A --> C[Stage C<br/>Context + Scenarios]
  B --> C
  C --> D[Stage D<br/>Situational Dialogue]
  A --> E[Stage E<br/>Actions]
  C --> E
  B --> F[Stage F<br/>Event Log + Witness]
  C --> F
  F --> G[Stage G<br/>Habits]
  D --> G
  E --> G
```

---

## 9. Риски, ограничения и технические компромиссы

1. **Лицензия Chasm (AGPL-3.0).** Нельзя копировать код и производные структуры. Компромисс: clean-room реализация по концепциям; фиксация происхождения идей в этом документе; при сомнениях в конкретной конструкции — переписывать самостоятельно. Риск для продукта нулевой, если правило соблюдается.
2. **Связка MartinBridge ↔ Companions.dll.** Мост вызывает публичные методы мода; сильное обновление OCRS может их сломать. Компромисс: версия DLL проверяется на старте моста, при несовпадении мост отключается с ошибкой в лог (игра продолжает работать). Полная изоляция через патчи только ванельных методов снижает связку ещё больше.
3. **Harmony-конфликты.** OCRS уже патчит часть методов. Компромисс: `EventPatches` целится только в ванельные `Character/Humanoid/Player`, префикс/постфикс без замены, приоритеты задокументированы; обязательный ручной прогон с загруженным OCRS на каждом этапе.
4. **Потоки в игровом процессе.** В OCRS их нет; мост добавляет threadpool для HTTP. Компромисс: все игровые вызовы маршаллятся в главный поток через очередь и исполняются в `Update()` моста; бюджет — ≤ 2% кадра; при превышении — снижение частоты опроса.
5. **Латентность диалога.** Цепочка STT→LLM→TTS ≈ 2.5–4 с (замеры Stage 2/3). Компромисс: поведение не «реального времени», а «осмысленного ответа»; критические ситуации обходятся правилами без LLM (мгновенно).
6. **Ограничение LLM.** Облако — данные о мире уходят наружу (минимизированно: дайджест, не весь снимок); недоступность сети. Компромисс: переключение `llm_base_url` на локальный сервер (llama.cpp/Ollama) без изменения архитектуры; бюджет GPU: на RTX 3080 Ti 12 ГБ — игра + локальная модель ~6 ГБ (whisper и Piper — CPU); приоритет всегда у игры.
7. **Одноэтапность действия.** Модель может «хотеть» сложных планов. Компромисс: одно действие за вызов (как в Chasm); многошаговые цепочки — итерациями диалога/правил, не агентным планировщиком (ТЗ: не превращать систему в набор LLM-агентов).
8. **Мультитаргетность (несколько компаньонов).** OCRS поддерживает ростер. Компромисс: в конфиге фиксируется «Мартин» = один компаньон (`companion_id`); действия по умолчанию адресованы ему; масштабирование — позже, за счёт параметра `companion` в каталоге.
9. **Тесты игрового слоя.** Модельные тесты не покрывают Unity/Valheim. Компромисс: на каждом этапе — письменный ручной чек-лист с измеримыми пунктами (§10) + unit-тесты всего Python-ядра (как принято в MartinVoice: ruff/pytest/bandit).
10. **Данные в LLM.** Не отправлять избыточный контекст: в промпт идёт дайджест + события + фильтр действий; сырые координаты/полные инвентари — только в дайджест-форме; ключи API — только через переменные окружения.

**Осознанно не делается:** свой event-bus внутри OCRS, переписывание combat/jobs мода, замена PTT/STT/WAV, агентная оркестрация из LLM, эмбеддинговый ретривал на старте, TTS-эксперименты (Qwen3-TTS и др. — вне рамок).

---

## 10. Критерии приёмки этапов (сводный чек-лист)

| Этап | Ключевой критерий (измеримый) | Доказательство |
|---|---|---|
| A | Снимок состояния совпадает с игрой по 10/10 полей; `ping`/`move_to` работают; main-thread ≤ 1 мс/тик; FPS-потеря <1% | ручной чек-лист в игре + лог моста |
| B | ≥6 типов событий в `seq`-порядке, дедуп работает, задержка ≤ 500 мс, ≤2% кадра | ручной сценарий боя/лута + лог событий |
| C | ≥8 фикстур-ситуаций → верный сценарий; контекст ≤ бюджета; без LLM | pytest |
| D | Ответы содержат факты из контекста; прерывание при danger; без LLM — шаблоны; PTT/STT/WAV не тронуты | ручной e2e + diff-отчёт |
| E | Действия только из каталога; deny на невалидных; ≥3 действия с проверкой результата; отмена работает | pytest + ручные сценарии |
| F | Журнал переживает рестарт; observed/player_report разделены; выборка ≤ N | pytest + ручной сценарий |
| G | ≥1 привычка без LLM, 3/3 срабатываний, кулдауны; всё выключаемо | pytest + ручной сценарий |
| Все | `src/Companions/` и (кроме согласованного аддитива) `MartinVoice/` без изменений; каждый этап обратим | `git status` / откат-инструкция |

---

## 11. Что уже предоставляет OCRS/MartinVoice и что разрабатывать

### Уже есть (используется без изменений)

| Возможность | Где |
|---|---|
| Полный жизненный цикл компаньона: спавн, найм, ростер, респавн, смерть | `CompanionManager.cs`, `MHR_Roster.cs`, `CompanionSetup.cs` |
| Цикл принятия решений NPC с приоритетами (вода/лава/сон/бой/jobs) | `CompanionAI.UpdateAI` (`:1253`) |
| 14 режимов работы (сбор дерева/камня/руды, ферма, охота, рыбалка, плавка, кузнечное дело, ремонт, пополнение, готовка и др.) | `CompanionSetup.cs:88-112`, `Jobs/*` |
| Бой: выбор цели, угроза, блок, фланг, дистанция, лук/копьё | `CompanionCombatAI/Targets/Tactics`, `MHR_Threat` |
| Сбор ресурсов с подтверждением попаданий | `HarvestController.cs`, `HarvestHitRegister.cs` |
| Инвентарь (компаньон и частично игрок): чтение, автоэкипировка, сброс в сундук, перегруз | `CompanionSetup`, `SetPendingDeposit`, `CompanionEncumbrance` |
| Движение и навигация по миру, опасности, лестницы, корабли, тележки | `MHR_Mover.cs`, `MHR_Board/Deck`, `MHR_Jump` |
| Взаимодействие с миром: двери, сундуки, ульи, кровати, станции, надгробия, фонари | `DoorHandler`, `MHR_Chests`, `CompanionRest`, `Repair/Smelt/Cook` |
| Чтение состояния: HP, выносливость, экипировка, биом, ночь/сырость/холод, интерьер, ближайшие враги, текущая задача | геттеры §1.1 (таблица) |
| Речь в игровой чат с приоритетами | `CompanionTalk.Say*`, `SpeechConfig` |
| Голосовой контур: PTT, WAV, STT (faster-whisper, CPU int8), LLM-клиент (OpenAI-совместимый), TTS (Piper/MiMo), плеер с отменой | MartinVoice Stage 1–3 (§1.2) |
| Паттерны потоков и отмены для инференса (воркеры, очереди, epoch) | `reply.py`, `transcriber.py` |

### Разрабатывается действительно новое (Martin AI Core)

| Компонент | Почему его нет | Объём (оценка) |
|---|---|---|
| `MartinBridge.dll` (HTTP + очередь команд + пробы состояния + событийные патчи) | в OCRS нет ни IPC, ни шины событий | средний: C#, ~5–6 файлов, без правок мода |
| Game State Store + производные флаги | состояние разбросано по геттерам | малый |
| Events Ingest + нормализация | событийной модели нет | малый–средний |
| Context Engine + Dynamic Scenarios | нет | средний |
| Action Catalog + Validator + Executor с проверкой результата | есть только «сырой» in-process API | средний |
| Event Log + Witness Memory (JSONL, observed/player_report) | нет | малый–средний |
| Dialogue Manager (многоходовая история + контекст-промпт + разбор действия) | LLM в MartinVoice — single-turn без контекста | средний |
| Personality (persona.md/json, связь с историей) | `persona.md` — черновик без механики | малый |
| Habits/привычки (Stage G) | нет | средний (после F) |
| Аддитивный `complete_messages()` в `llm/client.py` | текущий клиент single-turn | минимальный (единственное возможное изменение MartinVoice, по согласованию) |

---

## 12. Открытые вопросы к согласованию

1. **Размещение `MartinAI/` и `MartinBridge/`** — предложено рядом с `MartinVoice/` в репозитории OCRS (как и MartinVoice сегодня). Альтернатива: отдельные репозитории. Что выбираем?
2. **Способ связи моста с модом** — рекомендован вариант «отдельный плагин + assembly-ссылка на Companions.dll». Если при реализации доступа не хватит, потребуется минималистичный `internal`-модуль внутри OCRS (с отдельного согласования).
3. **Аддитивный метод `complete_messages()`** в MartinVoice — разрешить (минимальное изменение) или обойтись отдельным клиентом в `MartinAI` (дублирование ~40 строк, но MartinVoice — ноль изменений)?
4. **Имя персонажа и поведение по умолчанию** — контент `persona.md` (характер, манера речи) нужно будет утвердить на Stage D.
5. **Порт моста и токен** — фиксированный порт (например 8765) + общий токен в конфиге обоих сторон?

---

*Документ подготовлен по итогам исследования исходников OCRS (v1.5.8), MartinVoice (Stage 1–3) и архитектуры chasmlol/chasm (main, AGPL-3.0, только как референс). Код не писался, исходники не изменялись. Ожидается согласование до начала любых работ.*
