---
feature: martin-voice-commands-v1
status: in-progress
updated: 2026-11-08
source: feature/martin-voice-commands-v1
---

# Martin Voice Commands V1

## Report

**What was built** — Four voice commands wired end to end: «Мартин, за мной» →
`follow_player`, «Мартин, руби дерево» → `gather_wood`, «Мартин, добывай
камень» → `gather_stone`, «Мартин, ремонтируй» → `repair_restock`. A new
public facade `src/Companions/Companion/CompanionOrders.cs` (the only change
under `src/`) runs the exact radial-menu bodies — `ToggleFollow` / `SetActionMode`
— with SET semantics for work modes, so no NPC mechanic is reimplemented.
MartinBridge accepts the four commands over its existing authenticated,
loopback-only, main-thread-dispatched HTTP queue and observes work modes by
reading `HC_ActionMode` back (`mode_confirmed` / `observation_window_expired`;
`execution_verified` stays false). MartinAI maps nine exact normalized phrases
to the four commands deterministically; unknown phrases fail before any HTTP.
MartinVoice routes recognized STT output to MartinBridge on a worker thread and
falls through to the existing LLM reply path otherwise. Recording, PTT, STT
model, TTS and LLM code are untouched. Per-NPC addressing reuses
MartinBinder/CommandGate, so only the bound MARTIN instance is touched.

**Verification** — all freshly run from `D:\Projects\MartinBridge-Codex`:

| Command | Result |
|---|---|
| `dotnet build src/Companions/Companions.csproj -c Release --no-restore -p:DeployDir= -p:OutputPath=…` | PASS (0 errors) |
| `dotnet build MartinBridge/MartinBridge.csproj -c Release --no-restore` | PASS (0 errors) |
| `dotnet run --project tests/Companions.CompanionOrders.Tests/…` | PASS 41/41 |
| `dotnet run --project MartinBridge.Tests/… -- …/MartinBridge` | PASS 357/357 |
| `pytest` in `MartinAI/` | PASS 211/211 |
| `ruff check` + `ruff format --check` in `MartinAI/` | PASS |
| `bandit -r martin_ai` | PASS |
| `pytest -m "not hardware"` in `MartinVoice/` (PYTHONPATH=MartinAI) | PASS 227/227 (3 hardware deselected) |
| `ruff check` + `ruff format --check` in `MartinVoice/` | PASS |
| `bandit -r martin_voice` | PASS |

Total 836 assertions across 4 suites. Independent review and a focused re-review
of the fix area both confirm the delivered behaviour; one critical
(cross-command observation teardown) and one major (supersede-before-validation)
finding were fixed and pinned by bounded-region ordering checks.

**Not yet done** — T7, the in-game check of the four commands and the
Follow-after-Wood/Stone/Repair transition, requires running Valheim and is
left unchecked. `completed` over HTTP is deliberately not proof of NPC work.

## [S1] Problem

Игрок хочет управлять компаньоном MARTIN четырьмя голосовыми командами —
«Мартин, за мной», «Мартин, руби дерево», «Мартин, добывай камень»,
«Мартин, ремонтируй» — через уже работающий голосовой контур MartinVoice
(PTT → STT) и уже работающий мост MartinBridge. Сейчас эта цепочка
разорвана: MartinAI знает только `follow_player`, MartinBridge HTTP принимает
только `follow_player`, MartinVoice не подключён к MartinAI/MartinBridge, а
штатные обработчики кругового меню OCRS (`ToggleFollow`, `SetActionMode`)
недоступны из других сборок (`internal`/`private`, `InternalsVisibleTo` нет).
Текущий MartinBridge вызывает только `CompanionAI.SetFollowTarget`, что не
является штатной командой Follow.

## [S2] Design

### [S2.1] Карта вызовов: голосовая фраза → MartinAI → MartinBridge → OCRS

| Фраза | MartinAI (нормализация) | HTTP-команда | OCRS-обработчик (штатный) | Режим |
|---|---|---|---|---|
| «Мартин, за мной» (+2 синонима) | `follow_player` | `follow_player` | `ToggleFollow()` тело, без тумблера | `HC_ActionMode=0` |
| «Мартин, руби дерево» | `gather_wood` | `gather_wood` | `SetActionMode(1)` тело, SET-семантика | `HC_ActionMode=1` |
| «Мартин, добывай камень» | `gather_stone` | `gather_stone` | `SetActionMode(2)` тело, SET-семантика | `HC_ActionMode=2` |
| «Мартин, ремонтируй» | `repair_restock` | `repair_restock` | `SetActionMode(15)` тело, SET-семантика | `HC_ActionMode=15` |

Эталоны обработчиков: `src/Companions/UI/CompanionRadialMenu.cs`
`ToggleFollow()` :1733 и `SetActionMode(int)` :1752; диспетчер
`ExecuteSelectedAction()` :1453 (case 0/1/2/15). `DoRepairBuildings()` :1874 —
мёртвый код, не использовать. `ModeRestock=16` — легаси, при загрузке
мигрируется в 15 (`CompanionSetup.cs:1350`).

### [S2.2] Публичный фасад OCRS `CompanionOrders` (решение пользователя)

Новый файл `src/Companions/Companion/CompanionOrders.cs` — единственный
изменяемый файл OCRS. Существующие файлы `src/` не правятся. Фасад изнутри
сборки зовёт существующие `internal`-методы и повторяет тела
`ToggleFollow`/`SetActionMode` с сохранением порядка операций.

```csharp
namespace Companions
{
    public static class CompanionOrders
    {
        // Тело ToggleFollow при включённом Follow (не тумблер):
        // SetFollow(true) → MHR_JobRules.FollowSetByPlayer →
        //   если HasJob && !KeepsFollow(mode) → ApplyWorkMode(0) →
        //   иначе ApplyFollowMode(текущий mode)
        public static void OrderFollow(CompanionSetup npc);

        // Тело SetActionMode с SET-семантикой (не тумблер):
        //   если текущий mode == целевой — no-op;
        //   иначе ZDO HC_ActionMode=mode → MHR_JobRules.OnJobSet →
        //   Notify* по всем контроллерам → ApplyFollowMode(mode)
        public static void OrderWorkMode(CompanionSetup npc, int mode);
    }
}
```

Ограничения фасада (те же, что у `MinimalRecall.Recall`): только главный поток
Unity, только обычный Update после загрузки; вызывающий передаёт конкретный
экземпляр NPC; фасад не вводит очередь/epoch/фоновые операции — это
ответственность MartinBridge. Возвращает `void`; факт вызова ≠ исполнение.

Порядок операций обязан совпадать с меню, включая фейн-аут
`NotifyActionModeChanged()` по Harvest/Smelt/Farm/Fish/Cook/Hunt/Upkeep
(`CompanionRadialMenu.cs:1761-1768`) — иначе контроллеры не заметят смену
режима.

### [S2.3] Семантика Follow при активной работе (фактическое поведение OCRS, сохраняется)

- Wood (1) / Stone (2) входят в `MHR_JobRules.KeepsFollow` (`MHR_ToolKeeper.cs:960`):
  Follow **сосуществует** с рубкой/добычей. Мартин работает над целями рядом
  с игроком; при отходе игрока > `HarvestFollowRange+15` м (≈35 м) работа
  прерывается сама (`HarvestController.cs:773`).
- Repair (15) **не** входит: Follow **гасит** Repair через `OrderWorkMode(0)` →
  `UpkeepController.NotifyActionModeChanged()` → `Stop()`.
- Зеркально: назначение Repair гасит Follow (`OnJobSet` пишет
  `HC_FollowPausedByJob`); возврат к mode 0 восстанавливает Follow.
- Никаких новых механик NPC: всё это уже есть в OCRS.

### [S2.4] SET-семантика рабочих режимов (решение пользователя)

Голосовой императив «руби дерево» = начать/продолжить рубку. Повтор команды
в том же режиме — no-op (работа не прерывается). Меню-тумблер
(`SetActionMode`: повторный выбор выключает режим) **не изменяется** —
расхождение осознанное и документируется. `OrderWorkMode` при
`текущий == целевой` ничего не делает.

### [S2.5] Адресность: только NPC MARTIN

Используется существующий `MartinBinder` (sticky `HC_CompanionId`, имя —
только для начального выбора, никогда для перепривязки) + `CommandGate`
(свежий `Bound`, живой локальный игрок, стабильная сессия) + `StateProbe`
(кэш инстансов, проверка владельца/уникальности). Другие компаньоны не
затрагиваются. Фасад получает уже разрешённый экземпляр и не ищет NPC сам.

### [S2.6] MartinBridge: четыре HTTP-команды

Расширение `HttpCommandStore` whitelist `{follow_player, gather_wood,
gather_stone, repair_restock}` и `TickHttp`-диспетчера. Авторизация (Bearer
64-hex, constant-time), bounded queue (16), main-thread dispatch (≤4/кадр,
1 мс бюджет), session guards (epoch/world/queue TTL 2 с), UUID-идемпотентность
(128/60 с), `execution_verified=false` — **сохраняются без изменений**.

Жизненный цикл команд **обобщается** (FollowVerifier — follow-специфичен):

- `follow_player`: сохраняет текущую модель наблюдения (`FollowVerifier`,
  `observation` с уровнями `follow_target_set|movement_observed|
  approach_observed|indeterminate`, терминал `not_confirmed|aborted|refused`).
  Вызов меняется с `SetFollowTarget` на `CompanionOrders.OrderFollow`.
- `gather_wood|gather_stone|repair_restock`: модель *set-and-observe-mode*.
  После `OrderWorkMode` фиксируется `invocation=called`, затем на тиках
  читается `HC_ActionMode` и `observation.current` отражает фактический режим
  (`mode_1|mode_2|mode_15`, при ином значении — `mode_<n>`, без ключа —
  `mode_unknown`). Терминал наступает по
  подтверждению режима (`mode_confirmed`) либо по истечении окна
  (`observation_window_expired`) / смене сессии / замене инстанса.
  `terminal.verdict` — только `not_confirmed|aborted|refused`; статус
  `succeeded` и `execution_verified=true` **запрещены**. Смена режима в ZDO —
  наблюдаемый факт, не доказательство исполнения работы.

HTTP-контракт (поля записи команды) не ломается: новые значения `command` и
новые коды `observation.current` / `terminal.reason` добавляются, существующие
поля и их семантика сохраняются.

### [S2.7] MartinAI: детерминированное сопоставление четырёх фраз

`martin_ai/text_commands.py`: четыре frozenset-фразы → четыре команды.
Нормализация **без изменений** (casefold + фиксированный набор пунктуации →
пробелы + `str.split()`). Никакого fuzzy/подстрок/LLM/сети. Неизвестная фраза →
`MartinAIError("unknown_text_command")` до любого HTTP; исходная фраза и токен
не отражаются.

Словарь (нормализованные формы):

- `follow_player`: `мартин за мной`, `мартин следуй за мной`, `мартин иди за мной`
  (уже есть, не менять)
- `gather_wood`: `мартин руби дерево`, `мартин руби деревья`
- `gather_stone`: `мартин добывай камень`, `мартин добывай камни`
- `repair_restock`: `мартин ремонтируй`, `мартин ремонтируй и пополняй`

`BridgeClient` расширяется: убирается hard-code `command=="follow_player"`
(`client.py:212,288`) → валидация по множеству допустимых команд;
терминальные verdict-проверки обобщаются (`mode_confirmed` допустим для
work-команд). CLI: `text` принимает любую из четырёх фраз; добавляются
прямые подкоманды `wood|stone|repair` (аналог `follow`). Exit-коды и
безопасный JSON на stderr — без изменений.

### [S2.8] MartinVoice: PTT → STT → MartinAI → MartinBridge

Подключается существующий `TranscriptionWorker(on_result=...)`
(`martin_voice/speech/transcriber.py`). В `_on_transcription_result`
(`martin_voice/main.py:166`) добавляется командный путь **до** LLM-ответа:

1. `martin_ai.text_commands.parse_text_command(text)` — детерминированный,
   без I/O.
2. При совпадении — отправка в MartinBridge через `martin_ai` (subprocess
   `python -m martin_ai text "..."` **или** прямой импорт `BridgeClient`;
   выбирается прямой импорт — меньше накладных, тот же процесс Python).
3. Неизвестная фраза — **не** создаёт игровую команду; при включённом
   `reply_enabled` уходит в существующий LLM-путь как раньше, иначе только лог.

Запись WAV, PTT-машина, STT-модель, TTS, LLM-клиент **не изменяются**.
Новые ключи конфига MartinVoice: `command_enabled` (default `false`),
`command_bridge_port` (default `8765`), `command_bridge_token_env` (default
`MARTINBRIDGE_TOKEN`). Токен — только из переменной окружения, не в конфиг.
`BridgeClient` синхронный (до 15 с ожидания) — вызывается в отдельном
worker-потоке, чтобы не блокировать STT/PTT (паттерн `ReplyWorker`, epoch).

Отправка команды **не** считается исполнением: клиент возвращает JSON со
статусом; MartinVoice пишет его в лог, никаких голосовых подтверждений в V1.

### [S2.9] Согласованность сборок

Работа ведётся в worktree `D:\Projects\MartinBridge-Codex`, ветка
`feature/martin-voice-commands-v1`, база `be771e1` (`codex/martinai-stage-b2a`).
Ветка `feature/ocrs-minimal-recall` (`e85f819`) и ветки P0 не изменяются.
MinimalRecall / NativeRecallActions **не переносятся и не используются**.
`.ai-workflow` не изменяется.

### [S2.10] Инструкция запуска Windows

**Карта фраза → команда → метод OCRS**

| Голосовая фраза | HTTP-команда | Метод OCRS |
|---|---|---|
| «Мартин, за мной» | `follow_player` | `CompanionOrders.OrderFollow` → тело `ToggleFollow` |
| «Мартин, следуй за мной» | `follow_player` | то же |
| «Мартин, иди за мной» | `follow_player` | то же |
| «Мартин, руби дерево» / «руби деревья» | `gather_wood` | `CompanionOrders.OrderWorkMode(npc, 1)` → тело `SetActionMode(1)` |
| «Мартин, добывай камень» / «добывай камни» | `gather_stone` | `CompanionOrders.OrderWorkMode(npc, 2)` → тело `SetActionMode(2)` |
| «Мартин, ремонтируй» / «ремонтируй и пополняй» | `repair_restock` | `CompanionOrders.OrderWorkMode(npc, 15)` → тело `SetActionMode(15)` |

Неизвестная фраза не создаёт игровую команду (лог `command-dispatch: not a game
command`), при включённом `reply_enabled` уходит в существующий LLM-путь.

**Подготовка (один раз).**

1. Собрать `Companions.dll` (с `CompanionOrders`) и `MartinBridge.dll`:

```powershell
Set-Location 'D:\Projects\MartinBridge-Codex'
dotnet build src\Companions\Companions.csproj -c Release --no-restore --nologo `
  -p:DeployDir= -p:OutputPath=D:/Projects/MartinBridge-Codex/src/Companions/bin/Release/net472/
dotnet build MartinBridge\MartinBridge.csproj -c Release --no-restore --nologo
```

2. Скопировать **обе** DLL вручную в профиль r2modman (deploy автоматически
   отключён; замена DLL — только по явному решению пользователя):
   `...\r2modmanPlus-local\Valheim\profiles\<профиль>\BepInEx\plugins\OfflineCompanionsReborn\`

3. Сгенерировать секрет и включить HTTP в конфиге моста
   (`BepInEx\config\Martin.Bridge.cfg`, раздел `[Http]`):

```powershell
$secret = -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
Write-Host "HttpToken=$secret   (64 hex; сохранить в cfg и в переменную окружения)"
```

`HttpEnabled = true`, `HttpToken = <secret>`, `HttpHost = 127.0.0.1`,
`HttpPort = 8765`. Файл конфига не коммитить.

4. Положить токен в переменную окружения текущего пользователя:

```powershell
[Environment]::SetEnvironmentVariable('MARTINBRIDGE_TOKEN', $secret, 'User')
```

**Текстовая проверка (без голоса).**

```powershell
Set-Location 'D:\Projects\MartinBridge-Codex\MartinAI'
py -3.12 -m martin_ai text "Мартин, за мной"
py -3.12 -m martin_ai text "Мартин, руби дерево"
py -3.12 -m martin_ai text "Мартин, добывай камень"
py -3.12 -m martin_ai text "Мартин, ремонтируй"
py -3.12 -m martin_ai wood          # прямые подкоманды: wood/stone/repair/follow
py -3.12 -m martin_ai text "Мартин, телепортируйся"   # exit 1, команды нет
```

`completed` в ответе — **не** доказательство исполнения NPC;
`execution_verified` всегда `false`.

**Голосовая проверка.**

1. Включить команды в `MartinVoice\config.json`:

```json
{
  "command_enabled": true,
  "command_bridge_port": 8765,
  "command_bridge_token_env": "MARTINBRIDGE_TOKEN"
}
```

2. `martin_ai` должен быть импортируем (иначе команды отключатся с
   предупреждением в логе):

```powershell
$env:PYTHONPATH = 'D:\Projects\MartinBridge-Codex\MartinAI'
Set-Location 'D:\Projects\Offline-Companions-Reborn\MartinVoice'
.\.venv\Scripts\python.exe -m martin_voice
```

3. Зажать PTT (`Ctrl` слева), произнести фразу, отпустить. В консоли:
   `[STT] ...` → `[CMD] gather_wood: status=... invocation=called ...`.
4. Завершение — Ctrl+C; WAV дозаписывается, worker'ы останавливаются.

**Ветки и базы.** `feature/martin-voice-commands-v1` (база `be771e1`) в
worktree `D:\Projects\MartinBridge-Codex`. Не трогать:
`feature/ocrs-minimal-recall`, ветки P0, `.ai-workflow`.

## [S3] Out of Scope

- Emergency Recall P0, Work Fence, ThreatResponse, Container Claim Registry.
- Изменение экспериментальных веток P0.
- LLM, TTS, облачные сервисы в командном пути (существующие LLM/TTS
  MartinVoice остаются как есть, но в V1-команды не вовлечены).
- Имитация нажатий клавиш и кликов по радиальному меню.
- Новые механики NPC, новые рабочие режимы, новые поведения Follow.
- Deploy, push, merge, замена установленных DLL в игровом профиле.
- Голосовые подтверждения/реплики Мартина на команды.
- Обобщение на команды вне четырёх (Ore, Forage, Hunt, Smelt, …).
- Исправление NuGet-restore (обходится `--no-restore`, см. Journey log).

## Tasks

- [x] T1: `CompanionOrders.OrderFollow/OrderWorkMode` в OCRS — acceptance: новый файл собирается в `Companions.dll` (0 ошибок), тела повторяют `ToggleFollow`/`SetActionMode` с SET-семантикой, существующие файлы `src/` не изменены (covers: S2.2, S2.3, S2.4)
- [x] T2: Unit-тесты фасада (harness в духе `Companions.MinimalRecall.Tests`) — acceptance: проверены порядок операций, SET-no-op, гашение Repair при Follow, сосуществование Follow+Wood/Stone (covers: S2.2, S2.3, S2.4) (depends: T1)
- [x] T3: MartinBridge — whitelist 4 команд + диспетчер + work-mode observation — acceptance: `dotnet build` 0 ошибок; `MartinBridge.Tests` PASS; `follow_player` зовёт `OrderFollow`, три work-команды зовут `OrderWorkMode`; `execution_verified=false` во всех путях (covers: S2.6) (depends: T1)
- [x] T4: MartinAI — словарь 4 команд + обобщение `BridgeClient`/CLI — acceptance: `pytest` PASS (все старые + новые фразы), неизвестная фраза не создаёт HTTP, `ruff`/`bandit` PASS (covers: S2.7) (depends: T3)
- [x] T5: MartinVoice — командный путь STT→MartinAI→MartinBridge — acceptance: `pytest` PASS, запись/PTT/STT не изменены, новые ключи конфига, unknown-фраза не даёт игровой команды (covers: S2.8) (depends: T4)
- [x] T6: Инструкция запуска Windows + карта фраза→метод — acceptance: воспроизводимые команды для всех четырёх команд, указаны токен/порт/ветки (covers: S2.1, S2.8)
- [ ] T7: Игровая проверка четырёх команд + переход Follow после Wood/Stone/Repair — acceptance: заполненный чек-лист по S2.3; HTTP `completed` не выдаётся за исполнение (covers: S2.3, S2.6)

## Journey log

- **NuGet restore is broken on this machine** (`GetRestoreSettingsTask` →
  `Value cannot be null. (Parameter 'path1')`) for every project in the repo.
  All builds use `--no-restore` against a pre-existing `obj/` cache (copied
  where needed). The prior `MinimalRecall` work hit the same wall — do not
  spend time re-investigating; keep `--no-restore` and the obj caches.
- **Two worktrees, one git repo.** `D:\Projects\Offline-Companions-Reborn`
  (main checkout, `feature/ocrs-minimal-recall`) and
  `D:\Projects\MartinBridge-Codex` (linked worktree) share one repository.
  This feature lives on `feature/martin-voice-commands-v1` in the Codex
  worktree, branched from `codex/martinai-stage-b2a` because that is where
  MartinBridge HTTP and MartinAI live.
- **Review lesson.** The first regression checks were bare string-presence
  assertions and would have passed even with the bug reintroduced. Order
  invariants need bounded-region `IndexOf` chains anchored to the owning
  method — the re-review caught this and the checks were strengthened.
- **`SetActionMode` is a toggle, voice is SET.** The radial menu turns a work
  mode off when it is picked again; the voice orders are idempotent. This is
  intentional and documented in S2.4 — do not "fix" the menu to match.
