# HANDOFF для Codex — menu-voice-expansion (семь режимов меню, повтор-отмена)

Дата: 21.11.2026. Задания: `MartinAI/chasm/MENU_COMMANDS_MIMO_HANDOFF_RU.md`, `docs/MIMO_TASK_F2_STALE_CONFIRMATION_EN.md`, S2.8 (четыре старые команды → toggle), `docs/MIMO_TASK_S28_AUDIT_FIXES_EN.md` (S28-1/2/3).
Результат: реализация + автотесты выполнены; аудиты Codex cycle 1–3 (F1–F3, F2-R) закрыты;
раунд S2.8 прошёл compose-next-ревью (4 условия устранены). Аудит Codex cycle 4
(`docs/MENU_VOICE_EXPANSION_CODEX_AUDIT_CYCLE4.md`, NOT READY): S28-1/2/3 исправлены
(§S2.9/§S2.10 спеки); следующий шаг — аудит Codex cycle 5.
Контрольная GUI и профиль игры не изменялись; DLL не устанавливались; deploy/push/merge не выполнялись.

## 1. Ветки, worktree, идентичность

| Сторона | Worktree | Ветка | Base | Head |
|---|---|---|---|---|
| COMBAT backend | `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01` | `codex/menu-voice-expansion-backend` | `2b44935` (codex/combat-voice-01) | `ca3828775d5a54761b8d351cf5533c2f42ce6970` |
| A13 app | `D:/Projects/Ai-character-A13-menu` | `codex/menu-voice-expansion` | `c7406a2` (codex/a13-stability-context, fast-forward с 1200806) | поставка: `f48d2d6` + `0aa32df` + `11f8daf` + F2-R + S2.8 + S28 (см. `git log` ветки) |

Обе worktree — linked worktrees одного монорепозитория `Offline-Companions-Reborn`.
Контрольная GUI `D:/Projects/Ai-character-A13` (ветка `codex/a13-stability-context`,
незакоммиченные правки A13.3) не изменялась. COMBAT-VOICE-01 (контроль `2b44935`) не изменялся.

## 2. Исходники и изменения контракта

COMBAT backend (13 файлов, +673/−18, коммит `dc739db`):

- `src/Companions/Companion/CompanionOrders.cs` — новый toggle-фасад `OrderWorkModeToggle(npc, mode, out modeBefore, out modeAfter)` поверх штатной `ApplyModeBody`; правило `current != mode ? mode : 0` (зеркало `SetActionMode`, CompanionRadialMenu.cs:1757); решение по актуальному `HC_ActionMode` на main thread. Единственный файл под `src/` (согласован отдельно по AGENTS.md).
- `MartinBridge/Http/HttpCommandStore.cs` — allowlist +7 `toggle_*` (всего 14); `SetModeFacts(id, modeBefore, modeAfter)`; в receipt аддитивные поля `mode_before`, `mode_after`, `mode_effect` (`activated`|`cancelled`|null).
- `MartinBridge/MartinBridgePlugin.cs` — `StartWorkModeCommand`: маппинг toggle-команд (3,5,6,7,8,9,17), вызов фасада, фиксация фактов, `_workModeExpected = modeAfter`. Guards идентичны рабочему пути (CommandGate → уникальный NPC → ValidateForCommand → владение; БЕЗ Commandable — parity с колесом).
- `MartinAI/martin_ai/client.py` — allowlist 14, `_NO_TIMEOUT_RETRY` +7 toggle, строгая валидация mode_facts (три поля вместе либо отсутствуют; int/int; effect-enum; связка `cancelled ⇔ mode_after == 0`).
- `MartinVoice/martin_voice/combat_modes.py` — 7 фраз → intents; `TOGGLE_CONFIRMATIONS` (фразы вкл/отмены); `expected_toggle_observation`.
- `MartinVoice/martin_voice/command_dispatch.py` — `_maybe_confirm`: «Ок, …» только при completed + `terminal.reason=mode_confirmed` + совпавшем read-back (`mode_N`/`mode_0`) + актуальных сессии/привязке; одна фраза на receipt; `execution_verified` остаётся false.
- `MartinVoice/martin_voice/voice_events.py` — стадия `toggle_confirmed`.
- Тесты: `tests/Companions.CompanionOrders.Tests/Program.cs` (§18–22 toggle), `MartinBridge.Tests/TransportTests.cs` (ToggleWorkModes + source-boundary), `MartinBridge.Tests/Program.cs` (WiringScan), `MartinVoice/tests/test_combat_modes.py`, `MartinVoice/tests/test_stance_confirmation.py`, `MartinAI/tests/test_client.py`.

Поправки аудита Codex (F1–F3, коммит `9890520`, 9 файлов):

- `MartinAI/martin_ai/errors.py` + `MartinAI/martin_ai/client.py` — `ServerUnavailable(ambiguous=...)`: connect-ошибка (ничего не ушло) → повтор с тем же UUID; после поднятия соединения (reset/disconnect) toggle без повторов. Оба клиента синхронны; `wire.fail(..., phase="connect")` в тестовой фикстуре.
- `MartinVoice/martin_voice/playback_arbiter.py` — `Job.played` + `Job.on_done`; `played` ставится только после чистого `play_blocking`.
- `MartinVoice/martin_voice/command_dispatch.py` — событие подтверждения эмитится из `on_done` (только при played, без error/cancelled); `invalid_command` → stage `not_sent`.
- `MartinVoice/martin_voice/voice_events.py` — понятный текст для `not_sent/invalid_command`.
- Тесты: `MartinAI/tests/test_client.py` (7 toggle-id с reset + pre-send), `MartinVoice/tests/test_stance_confirmation.py` (played/dropped/cancelled/error × вкл/отмена + стойка), `MartinVoice/tests/test_combat_modes.py` (сквозной отказ старого Bridge).

Поправки re-audit Codex F2-R (коммит `7f32453`, 2 файла):

- `MartinVoice/martin_voice/command_dispatch.py` — `on_done` повторяет `valid()` (closed/input_epoch/session/binding) непосредственно перед emit: устаревший контекст между стартом вывода и завершением больше не публикует `stance_confirmed`/`toggle_confirmed`. Проверка вне cv-lock арбитра и вне pynput; без повторов и компенсационной речи.
- `MartinVoice/tests/test_stance_confirmation.py` — 27 регрессий через НАСТОЯЩИЙ `PlaybackArbiter` с управляемым fake-устройством (started/release): 9 условий × 3 семейства (toggle вкл/отмена, стойка). До фикса stale-условия публиковали событие (15 failed); после — 27 passed. FakePlayer (синхронный внутри offer) это окно не воспроизводит — поэтому тесты на реальном арбитре.

Поправки S2.8 — четыре старые команды → toggle (коммит `a7b9f35`, 21 файл):

- `src/Companions/Companion/CompanionOrders.cs` — новый `OrderFollowToggle` (зеркало меню-`ToggleFollow`: инверсия `GetFollow`, `SetFollow`, `FollowSetByPlayer`, условное выключение работы через `ApplyModeBody(0)`, `ApplyFollowMode`) с out-фактами before/after. Тесты §23–26 (115/115).
- `MartinBridge/MartinBridgePlugin.cs` — follow-путь: ownership + supersede + `OrderFollowToggle` + `TickFollowToggle` (read-back `follow_on`/`follow_off`, причина `follow_confirmed`, окно-фолбэк); wood/stone/repair → `toggle=true` в `StartWorkModeCommand` (порядок 1/2/15 через `OrderWorkModeToggle` + `SetModeFacts`); facade-false путь теперь `AbortActive` (ревью-условие). F9 использует тот же путь и переключает (решение пользователя).
- `MartinBridge/MartinBridgePlugin.Http.cs` — `OnCoreAbort` чистит `_followToggleActive`.
- `MartinAI/martin_ai/text_commands.py` — одна короткая фраза на команду («мартин за мной/дерево/камень/ремонт»); длинные алиасы убраны. `client.py` — `_NO_TIMEOUT_RETRY` = все 14 команд.
- `MartinVoice/martin_voice/combat_modes.py` — `TOGGLE_CONFIRMATIONS` + wood/stone/repair (режимы 1/2/15); `FOLLOW_CONFIRMATIONS` («Ок, я рядом.»/«Ок, следование отменено.»). `command_dispatch.py` — ветка follow в `_maybe_confirm` (`follow_confirmed` + `follow_on`/`follow_off` → фраза по наблюдению); `_report` эмитит `mode_confirmed` и для `follow_confirmed`.
- A13: `martin_integration/catalog.py` — 4 записи с `toggle_readback` (follow: `follow_on`/`follow_off`), 14 действий / 14 фраз, guard обновлён; `panel_status.py` — справка (повтор этих четырёх отменяет; только стойки без отмены); `martin_ai/text_commands.py` + тесты синхронизированы с каталогом (ревью-условие: копии словаря в обеих worktree); `README.md` — таблица/примеры фраз.
- Тесты: CompanionOrders §23–26; TransportTests (follow-toggle source-boundary, null-facts на follow_player); runtime — подтверждения вкл/откл для всех четырёх + follow-отрицательные + `test_legacy_commands_never_speak_via_stance_path` (ревью-условие); клиентские retry-тесты переведены на pre-send/ambiguity-семантику (все 14 в `_NO_TIMEOUT_RETRY`).

**Объём этой фразы — раунд F2-R.** Дифф F2-R — только `command_dispatch._maybe_confirm.on_done`
(+ повторная проверка `valid()` перед emit) и тесты `test_stance_confirmation.py`. Код F1
(`ServerUnavailable.ambiguous`/retry-гард в обоих клиентах) и F3 (`invalid_command` → `not_sent`
+ сообщения) не трогался. S28-1/2/3 и S2.8 меняли границу сборки, capability-контракт и
семантику четырёх legacy — см. §S2.9/§S2.10 спеки и §5 ниже. Маршрутизация фраз,
allowlist, receipt-контракт и guards — без изменений.

A13 app (8 файлов + спека + pin):

- `MartinAI/martin_integration/catalog.py` — `CATALOG_VERSION` 3 (отпечаток контракта S2.8/S2.10: 14 действий / 14 нормализованных фраз, legacy-toggle; в исторически просмотренном v2 было 21 фраза и SET-legacy); `_toggle()` c `toggle_readback` (`cancel_phrase`, `cancel_observation`); `PLANNED_SCHEMA_EXTENSIONS` приведён к факту.
- `MartinAI/martin_ai/client.py` — зеркало backend-клиента (allowlist 14, `_NO_TIMEOUT_RETRY`, валидация mode_facts).
- `MartinAI/martin_ai/unified_gui.py` — подпись «Игровые команды (14 действий)»; статус `toggle_confirmed` с раздельными подписями «Подтверждение режима озвучено» / «Подтверждение отмены режима озвучено» (отмена режима ≠ отмена озвучки).
- `MartinAI/martin_ai/panel_status.py` — справка: фразы каталога, пояснение повтор-отмены с отменяющей фразой каждого toggle (все 11 не-стойочных команд), только боевые стойки без отмены повтором, точное совпадение фразы; причина `legacy_toggle_unsupported` (§5).
- Тесты: `tests/test_integration_{catalog,contract,protocol}.py`, `tests/test_client.py`, `tests/test_panel_a132.py` (приведён к каталогу v3).
- `docs/compose/spec/menu-voice-expansion.md` — спецификация (status: delivered).
- `MartinAI/chasm/A7_COMBAT_COMPAT.json` — pin обновлён (см. §5).

### Раунд S28-1/2/3 (audit cycle 4) — файлы этого изменения

Backend (`MENU-VOICE-01`): `src/Companions/Companion/CompanionOrders.cs` (новый
`TryReadFollow`); `MartinBridge/MartinBridgePlugin.cs` (`TickFollowToggle` через фасад);
`MartinBridge/Http/HttpCommandStore.cs` (поле health `legacy_toggle_contract`);
`MartinAI/martin_ai/client.py` (capability-гейт + требование mode facts);
`MartinVoice/martin_voice/command_dispatch.py` (stage `legacy_toggle_unsupported`);
`MartinVoice/martin_voice/voice_events.py` (describe); тесты:
`MartinAI/tests/{conftest,test_client}.py`, `MartinVoice/tests/test_combat_modes.py`,
`MartinBridge.Tests/{TransportTests,Program}.cs`,
`tests/Companions.CompanionOrders.Tests/Program.cs` (§27); новый
`tools/check-compile-boundary.ps1`.

App (`Ai-character-A13-menu`): `MartinAI/martin_ai/client.py` (зеркало гейта);
`MartinAI/martin_ai/panel_status.py` (причина `legacy_toggle_unsupported`);
`MartinAI/martin_integration/catalog.py` (v3); тесты:
`MartinAI/tests/{conftest,test_client,test_integration_catalog,test_integration_contract,test_integration_protocol,test_panel_a132}.py`;
`docs/compose/spec/menu-voice-expansion.md` (§S2.9/§S2.10); этот HANDOFF.

Правки S28-1/2/3 закоммичены: backend `ca38287` (см. §1), app — коммит этой поставки.
Pin §5 обновлён на `ca38287` и покрывает S28-1/2/3.

## 3. Таблица команд и отмены

| Фраза (нормализованная) | command_id | ActionMode | Включение | Отмена |
|---|---|---:|---|---|
| `мартин металл` | `toggle_gather_ore` | 3 | Ок, режим добычи металла включён. | Ок, добыча металла отменена. |
| `мартин ягоды` | `toggle_forage` | 5 | Ок, режим сбора ягод включён. | Ок, сбор ягод отменён. |
| `мартин плавка` | `toggle_smelt` | 6 | Ок, режим плавки включён. | Ок, плавка отменена. |
| `мартин охота` | `toggle_hunt` | 7 | Ок, режим охоты включён. | Ок, охота отменена. |
| `мартин ферма` | `toggle_farm` | 8 | Ок, режим работы на ферме включён. | Ок, работа на ферме отменена. |
| `мартин рыба` | `toggle_fish` | 9 | Ок, режим рыбалки включён. | Ок, рыбалка отменена. |
| `мартин кухня` | `toggle_cook` | 17 | Ок, режим готовки включён. | Ок, готовка отменена. |
| `мартин за мной` | `follow_player` | — (флаг `GetFollow`) | Ок, я рядом. | Ок, следование отменено. |
| `мартин дерево` | `gather_wood` | 1 | Ок, режим дерева включён. | Ок, режим дерева отменён. |
| `мартин камень` | `gather_stone` | 2 | Ок, режим камня включён. | Ок, режим камня отменён. |
| `мартин ремонт` | `repair_restock` | 15 | Ок, режим ремонта включён. | Ок, режим ремонта отменена. |

Семантика: фраза при активном другом режиме/0 включает названный режим; повтор той же фразы
при активном этом режиме отменяет его (режим → ActionMode=0; follow → `GetFollow()=false`) —
повтор пункта меню. Решение — по актуальному ZDO/флагу на main thread. Одна utterance /
один idempotency-key меняет состояние не более одного раза; timeout — без повторов и
компенсаций. Все 11 не-стойочных команд (7 toggle_* + Follow/Wood/Stone/Repair) поддерживают
отмену повтором; три боевые стойки сохраняют SET/no-op (их повтор не отменяет стойку).

Receipt: у work-toggle (режимы) — `mode_before`, `mode_after`, `mode_effect` +
`observation.current = mode_N`/`mode_0` + `terminal.reason = mode_confirmed`; у Follow —
`follow_on`/`follow_off` + `follow_confirmed` (mode facts остаются null — это не режим);
`execution_verified` всегда false.

## 4. Результаты проверок (21.11.2026, закреплённое окружение `MartinVoice/.venv`, Python 3.12.10, dotnet 8.0.427)

| Проверка | Команда (workdir) | Результат |
|---|---|---|
| Compile-boundary (S28-1) | `tools/check-compile-boundary.ps1` (Companions → MartinBridge, `-p:DeployDir=`) | PASS, exit 0 |
| Сборка Companions | (внутри compile-boundary) `src\Companions\bin\Release\net472\Companions.dll` | PASS, exit 0, sha256 `198ffe85630c14c339870c07eabded57802765bbdcc98005fd2fda65ed66aee5` |
| Сборка MartinBridge | (внутри compile-boundary) `MartinBridge\bin\Release\net472\MartinBridge.dll` | PASS, exit 0, sha256 `a673749d498d8c7566ebc1c98db456d6a20541c0eab2f9bee2e3c21c426a4439` |
| C# фасад | `dotnet run --project tests\Companions.CompanionOrders.Tests -c Release` | PASS 120/120, exit 0 |
| Transport-тесты | `dotnet run --project MartinBridge.Tests -c Release -- <MartinBridge>` | PASS 426/426, exit 0 |
| Runtime Python | `pytest MartinVoice\tests MartinAI\tests -q -m "not hardware" -p no:cacheprovider` (MENU-VOICE-01) | PASS 930 passed, 6 deselected (hardware) |
| App Python | `pytest tests -q -m "not hardware" -p no:cacheprovider` (Ai-character-A13-menu\MartinAI) | PASS 1233 passed |
| ruff check / format | оба worktree, затронутые пакеты | PASS, exit 0 |
| bandit | оба worktree, martin_ai/martin_live/martin_voice | PASS, exit 0 |

Регрессии F2-R (реальный PlaybackArbiter): до фикса — **15 failed / 12 passed** (stale-контекст
публиковал подтверждение — воспроизведение re-audit); после фикса — **27 passed**.
Цифры выше включают эти 27 тестов.

Hardware-тесты (`pytest -m hardware`, микрофон) — **NOT TESTED** в этом прогоне.
Игровая проверка, установка DLL, реальный Valheim/Bridge — **NOT TESTED** (по заданию — стоп
до отдельного согласования; результаты не выдумываются).

Аудиты: Codex cycle 1 (F1–F3) и cycle 2 re-audit (F2-R) закрыты с регрессиями (§2, §S2.7 спеки).
Раунд S2.8 прошёл compose-next-ревью независимым подагентом: READY WITH CONDITIONS → 4 условия
устранены (синхронизация A13-словаря `text_commands`, `AbortActive` на facade-false, переписан
устаревший `test_old_commands_never_speak`, F9-тумблер подтверждён решением пользователя);
свежие прогоны выше. Аудит Codex cycle 3 (READY, состояние до S2.8) см. `MENU_VOICE_EXPANSION_CODEX_AUDIT_CYCLE3.md`;
по S2.8 ожидается cycle 4. C# свежие (не перенесены).

## 5. Pin A7_COMBAT_COMPAT (новая база)

- `combat_commit`: `ca3828775d5a54761b8d351cf5533c2f42ce6970` (codex/menu-voice-expansion-backend, включает F1–F3, F2-R, S2.8 и S28-1/2/3).
- Манифест: 48 файлов (MartinAI/martin_ai + MartinVoice/martin_voice); пересчёт sha256 выполнен
  по рабочему дереву проверенной базы `MENU-VOICE-01` (изменения контента этого раунда: command_dispatch.py,
  voice_events.py, client.py; см. §6.3 про переводы строк).
- Стратегия (решение пользователя 20.11.2026): pin обновлён сейчас, деплой файлов в
  `COMBAT-VOICE-01` — только вместе с разрешением на игровую проверку. Пока деплоя нет,
  фича-ветка с этим пином честно не проходит bootstrap (`combat_files_changed`) —
  проверка целостности не отключалась. Контрольная версия (A13 c пином `2b44935` +
  COMBAT-VOICE-01 @ `2b44935`) воспроизводима и работоспособна в любой момент.
- Рецепт деплоя: принудительный чекаут новой базы в рантайм-каталог, затем старт приложения
  (bootstrap сам сверит хеши), например `git -C D:/Projects/Offline-Companions-Reborn/COMBAT-VOICE-01 checkout -f ca3828775d5a54761b8d351cf5533c2f42ce6970`.

## 5.5 Контракт совместимости legacy-toggle (S28-2)

**Схема health (сервер)** — аддитивное поле в `GET /v1/health`
(`HttpCommandStore.Health()`):

```json
"legacy_toggle_contract": "repeat_cancel_v1"
```

Значение — bounded known contract: четыре legacy-id (follow_player, gather_wood,
gather_stone, repair_restock) отменяются повтором (S2.8). Не зависит от `bridge_version`
(версия сама по себе не capability). Pre-S2.8 Bridge (например `7f32453`) это поле не
отдаёт.

**Клиент (обе копии `martin_ai/client.py`)** — `_require_legacy_toggle_support(health)`:
перед КАЖДЫМ возможным POST четырёх legacy-id, включая recheck здоровья перед
retry-попыткой: значение != `repeat_cancel_v1` (отсутствует/malformed/unknown) →
`MartinAIError("legacy_toggle_unsupported", …)` — **ноль POST**, без речи, без
fallback/компенсации. GUI: `panel_status.REASONS["legacy_toggle_unsupported"]` =
«загруженный Bridge не поддерживает повтор-отмену для этой команды; требуется совместимая
сборка»; dispatch: stage `not_sent` (известный отказ).

**Несогласованный success-receipt** — для work-toggle id (7 toggle_* + wood/stone/repair)
при `status=completed` + `reason=mode_confirmed` клиент требует согласованных mode facts
(все три, типы, enum, `cancelled ⇔ mode_after==0`) — иначе `ProtocolError`
(протокольная/совместимость-проблема), без успешной речи и без повтора. Queued/refused —
facts не требуются. Follow: `follow_confirmed` + `follow_on`/`follow_off` (без mode facts).

**Матрица совместимости:**

| Сервер | health-поле | Поведение клиента (четыре legacy-id) |
|---|---|---|
| Pre-S2.8 (нет поля) | отсутствует | `legacy_toggle_unsupported`, 0 POST, GUI-сообщение |
| Malformed/unknown | не `repeat_cancel_v1` | то же |
| Новый (поддерживает) | `repeat_cancel_v1` | обычная отправка; receipt с mode facts → подтверждение |
| Лжец (поле есть, receipt без facts) | `repeat_cancel_v1` | `ProtocolError`, без речи/повтора |
| Любой сервер, стойки/7-toggle | не проверяется | поведение не изменено (F3: invalid_command для новых id) |

**Версия каталога**: `CATALOG_VERSION` 3 — отпечаток пересмотренного контракта
(14 фраз, legacy-toggle; v2 = 21 фраза, SET-legacy). Дополняет серверную проверку,
не заменяет её.

## 6. Ограничения и известные нюансы

1. Точное совпадение фраз после существующей нормализации — без LLM/fuzzy/синонимов.
   Варианты («ко мне», «расскажи про рыбу») не команды; разговор о рыбе/металле — диалог.
2. Подтверждение озвучивает смену режима, не факт добычи/улова/готовки;
   `execution_verified` остаётся false.
3. Переводы строк: `combat_voice.py` и `playback_arbiter.py` в контрольном COMBAT-VOICE-01
   сохранены ранее инструментами в LF, тогда как checkout даёт CRLF. Новый манифест считался
   по рабочему дереву MENU-VOICE-01 (checkout-конвенция, CRLF). При деплое НЕполным checkout
   (когда неизменённые по содержимому файлы не переписываются) эти два файла могут остаться
   LF и дать честный отказ bootstrap — лечится `git checkout -f -- <файл>` на деплое или
   пересчётом двух хешей по фактическому дереву деплоя. Хеши не обновлялись «вслепую».
4. Отмена повтором реализована для всех 11 не-стойочных команд (7 toggle_* + Follow/Wood/Stone/Repair);
   повтор боевых стоек сохраняет прежнюю семантику SET/no-op (отдельное решение пользователя).
5. Озвучка подтверждений идёт через существующую очередь/выбранный Piper/Silero; второго
   TTS/STT/GUI не запускалось. Новое PTT инвалидирует устаревшее подтверждение.
6. App-каталог хранит собственную копию фраз/подтверждений для GUI/роутинга (принцип
   «каталог копирует проверенный источник»); allowlist `_COMMANDS` согласован в обеих копиях
   клиента. Две копии `MartinAI/martin_ai/client.py` поддерживаются синхронно вручную —
   при развитии контракта править обе (см. Journey log спеки).
7. Тест `test_panel_a132` запускается из каталога `MartinAI\` (его подпроцесс использует
   cwd-относительный путь) — предсуществующая особенность теста, не дефект.
8. Статусы GUI: распознано / маршрут / отправлено / принято Bridge / подтверждён режим /
   действие не проверено присутствуют; отмена режима подписана отдельно от отмены озвучки.

## 7. Что дальше (за пределами этой поставки)

- Аудит Codex cycle 5 по S28-1/2/3-диффу этого HANDOFF — F1–F3, F2-R и S2.8 закрыты
  (cycle 4: NOT READY → S28-1/2/3 исправлены: compile-boundary OK, capability-гейт,
  согласованная документация); регрессии F2-R: 15 failed → 27 passed.
- После аудита и отдельного разрешения: деплой базы в COMBAT-VOICE-01 (рецепт §5),
  игровая проверка в согласованном тестовом профиле.
- push / merge / PR — только по явной команде пользователя.
