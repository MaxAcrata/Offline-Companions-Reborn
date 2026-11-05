# STAGE A-0 — отчёт: минимальный экспериментальный MartinBridge

**Дата:** 2026-11-04. **Статус:** прототип реализован; автоматические проверки пройдены;
игровые проверки НЕ выполнены (нужен запуск Valheim). Переход к Stage A — только после согласования.
**Ветка репозитория:** `feature/martin-voice-ptt` (не менялась; commit/push не выполнялись).
**Основание:** `MARTIN_AI_ARCHITECTURE.md`, `MARTIN_BRIDGE_FEASIBILITY.md`, замечания `CODEX_FEASIBILITY.md`.

---

## 1. Объём и соблюдённые ограничения

| Ограничение | Статус | Доказательство |
|---|---|---|
| Не изменять `src/Companions/` | соблюдено | `git status`: `src/` отсутствует в изменениях |
| Не изменять `MartinVoice/` | соблюдено | изменения в `MartinVoice/` присутствуют в дереве, но **донаследованы** от незакоммиченного Stage 3 (список файлов совпадает с аудитом до начала работы); ничего не перезаписывалось |
| Только public API + чтение ZDO | соблюдено | §3; скан исходников при сборке |
| Без reflection | соблюдено | скан `System.Reflection`/`BindingFlags` — 0 совпадений |
| Без записи ZDO | соблюдено | скан `GetZDO().Set` — 0 совпадений; в коде только `GetString`/`GetInt` |
| Без HTTP | соблюдено | скан `HttpListener`/`Sockets`/`NamedPipe` — 0 совпадений |
| Без Harmony-патчей | соблюдено | скан `HarmonyLib`/`HarmonyPatch` — 0 совпадений; `[BepInDependency]` есть, `[HarmonyPatch]` нет |
| Игровые вызовы только в главном потоке | соблюдено конструктивно | весь доступ к миру — внутри `Update()` (`MartinBridgePlugin.cs`); фоновых потоков в плагине нет |
| Без автоустановки в профиль | соблюдено | deploy-таргета в csproj нет; `plugins\MartinBridge` в профиле отсутствует (проверено) |
| Без commit/push/смены веток | соблюдено | `git branch --show-current` = `feature/martin-voice-ptt`; коммитов не создавалось |

Создано только новое: `MartinBridge/` (исходники + инструкции) и `MartinBridge.Tests/` (автопроверки).

## 2. Что реализовано

```
MartinBridge/                  BepInEx-плагин (net472), GUID Martin.Bridge v0.1.0-a0
├── MartinBridgePlugin.cs      lifecycle, Update()-цикл, горячая клавиша (F9), лог
├── StateProbe.cs              проба состояния: public API + чтение ZDO-ключей HC_*
├── MartinBinder.cs            привязка к постоянному HC_CompanionId (7 явных состояний)
├── FollowVerifier.cs          успех команды = только подтверждённое движение NPC
├── ModeNames.cs               имена режимов HC_ActionMode
├── build.ps1                  единая точка сборки + проверок
├── check_assembly.ps1         проверка метаданных DLL
├── README.md                  сборка и ручная установка
├── CHECKLIST.md               ручной чек-лист в Valheim
└── .gitignore                 bin/obj/логи сборки
MartinBridge.Tests/            net8.0 console, без NuGet-зависимостей
├── MartinBridge.Tests.csproj
└── Program.cs                 61 проверка: логика + scan ограничений
```

**Поведение плагина.** Жёсткая зависимость от `Maddhattr.OfflineCompanionsReborn` (загружается после OCRS).
Раз в 5 с пишет состояние привязанного Мартина (hp/pos/mode/alive/дистанция). Привязка:
первичный выбор по имени, далее — только по постоянному `HC_CompanionId`; при
`Ambiguous` / `NotLoaded` / `NameMatchWithoutId` / `Dead` / `BoundMissing` / `OwnerMismatch`
команды отклоняются, ближайший однофамилец **не подставляется** (требование CODEX §2).
Одна команда — `CompanionAI.SetFollowTarget(player)` по F9; фиксируются состояния
`CALLED → CONFIRMED by NPC movement` / `NOT CONFIRMED` / `REFUSED`. При
`MissingMethodException`/`TypeLoadException` плагин сам отключается (сигнатурная защита без reflection).

## 3. Таблица полей снимка (требование CODEX §3)

| Поле | Источник | Доступ | Смысл | Допустимый возраст | Поведение при отсутствии |
|---|---|---|---|---|---|
| `id` | ZDO `HC_CompanionId` | чтение ZDO | постоянная идентичность Мартина | кадр опроса (5 с) | `<empty>` → привязка невозможна (`NameMatchWithoutId`) |
| `name` | ZDO `HC_Name` | чтение ZDO | имя для первичного выбора (не идентичность) | кадр опроса | пустое имя не матчится |
| `owner` | ZDO `HC_Owner` | чтение ZDO | владелец (строка `GetPlayerID()`; пусто = «мой», `MHR_Owner.cs:56`) | кадр опроса | пустое = локальный |
| `hp` | `Character.GetHealth()/GetMaxHealth()` | public (OCRS-патч обогащает max) | здоровье | кадр опроса | `unknown` (нет компонента) |
| `pos` | `transform.position` | public | позиция | кадр опроса | `unknown` |
| `mode` | ZDO `HC_ActionMode` (int) | чтение ZDO | режим работы | кадр опроса | **см. ограничение §5**: ZDO не отличает нет-ключа от 0 |
| `alive` | `Character.IsDead()` | public | живость | кадр опроса | `False` при отсутствии персонажа |
| `d` | дистанция до `Player.m_localPlayer` | public | близость | кадр опроса | `-1` без игрока |
| `combat_engaged` | — | **недоступно** (`_combatAI.IsEngaged` internal) | — | — | в A-0 не выводится; не выдумывается `false` |
| `doing`/`why` | `CompanionStatus` | **internal** + TTL 90/180 с | — | — | в A-0 не используется (CODEX §3: это текстовый кэш, не состояние кадра) |
| `target` | `GetTargetCreature()` public | семантика ≠ цель боевого контроллера | — | — | в A-0 не используется как «в бою» |

## 4. Автоматические проверки — ВЫПОЛНЕНЫ (2026-11-04)

Команда: `powershell -ExecutionPolicy Bypass -File MartinBridge\build.ps1`

| # | Проверка | Результат |
|---|---|---|
| 1 | Сборка `MartinBridge.dll` (net472, Release) | **PASS** — 0 ошибок, 0 предупреждений |
| 2 | Компиляция обращений к API = сверка модификаторов доступа | **PASS** — `SetFollowTarget`, `DirectEngage`… public вызваны; всё `internal` недостижимо без reflection (компилятор отказал бы) |
| 3 | Логика привязки (MartinBinder), 12 сценариев | **PASS** 12/12 — включая Ambiguous/OwnerMismatch/NameMatchWithoutId/Dead/BoundMissing |
| 4 | Логика подтверждения движения (FollowVerifier), 4 сценария | **PASS** 4/4 — включая честный отказ при «дистанция упала, но NPC не двигался» |
| 5 | Имена режимов (ModeNames) | **PASS** 4/4 |
| 6 | Скан ограничений по исходникам (reflection/Harmony/HTTP/запись ZDO) | **PASS** 41/41 — по 5 файлам |
| 7 | Метаданные сборки (check_assembly.ps1) | **PASS** — ссылки только: `BepInEx 5.4.23.5`, `Companions 0.0.0.0`, `assembly_valheim/assembly_utils`, `UnityEngine.CoreModule`, `UnityEngine.InputLegacyModule`, `mscorlib`; копий игровых сборок рядом нет |
| 8 | Идентичность эталонного `Companions.dll` | **PASS** — SHA-256 `0E4E258D2BD04B875C562A94D21790362AC5AA16B46E7E4B04BA664ADC96299B` **совпал** с хэшем установленного бинарника из `CODEX_FEASIBILITY.md` §6 |
| 9 | Отсутствие деплоя в игровой профиль | **PASS** — `plugins\MartinBridge` в профиле `New` отсутствует |
| 10 | Чистота git по ограничениям | **PASS** — добавлены только `MartinBridge/`, `MartinBridge.Tests/`; `src/Companions/` не изменён |

Итог: **61/61** тестов логики и ограничений + сборка + assembly-check.

## 5. Игровые проверки — НЕ ВЫПОЛНЕНЫ (нужен запуск Valheim)

Полный чек-лист — `MartinBridge/CHECKLIST.md`. Ключевые непроверенные пункты:

| # | Проверка | Почему важно | Статус |
|---|---|---|---|
| 1 | Загрузка MartinBridge после OCRS в живом BepInEx | `[BepInDependency]` и порядок загрузки | ☐ |
| 2 | Привязка к `HC_CompanionId` в игре (в т.ч. после смерти/воскрешения — ID тот же) | постоянство идентичности | ☐ |
| 3 | `Ambiguous` при двух «Martin» → команды отклонены | требование 3 | ☐ |
| 4 | Сверка `hp`/`pos`/`mode` с HUD и UI мода | точность снимка | ☐ |
| 5 | `SetFollowTarget()` из отдельной DLL реально двигает NPC | требование 4 — главный вопрос прототипа | ☐ |
| 6 | Искренний `NOT CONFIRMED` в покое (вызов не засчитан успехом) | требование 4 | ☐ |
| 7 | Поведение follow в режиме Gather (без `CancelExistingActions`/`TakeControl`) | отступление от штатного Direct*-пути (CODEX §4) | ☐ |
| 8 | Выход/вход в мир, перепривязка | жизненный цикл | ☐ |
| 9 | FPS и отсутствие ошибок за 10 минут игры | требование 5/7 | ☐ |
| 10 | Откат (удаление DLL) | безопасность | ☐ |

## 6. Известные ограничения и компромиссы

1. **`HC_ActionMode`: ZDO не отличает отсутствие ключа от 0** — `mode=0 (Follow)` может означать и реальный Follow, и ещё не записанный ключ. Честно задокументировано; не выдумывается «unknown».
2. **Вызов `SetFollowTarget` — не полный Direct*-путь.** Штатная цепочка дополнительно делает `MHR_Owner.TakeControl` и `CancelExistingActions` (оба `internal`, а reflection запрещён). Пункт чек-листа 5.7 фиксирует фактическое поведение; для multiplayer-владения потребуется решение на Stage A.
3. **Сигнатурная совместимость без reflection** — компиляция + отключение при `MissingMethodException`/`TypeLoadException`; точечной сверки сигнатур нет (reflection запрещён).
4. **`CompanionStatus` / `doing`-`why` / `combat_engaged` недоступны** (internal) — в снимок не включены и не подменены нулями/фолсами.
5. **Сборка против BepInEx 5.4.23.5 (Steam), профиль New несёт 5.4.23.6** — различие минорное, не доказывает несовместимость; проверить на фактическом runtime (чек-лист 1.1).
6. **Среда сборки:** в оболочке агента отсутствуют `ProgramFiles`/`ALLUSERSPROFILE`/`CommonProgramFiles`, из-за чего NuGet падает «Value cannot be null (Parameter 'path1')» (`XPlatMachineWideSetting`). `build.ps1` восстанавливает переменные; в обычной консоли Windows это не требуется.

## 7. Уточнения к прежним документам

- **Ветка:** `MARTIN_AI_ARCHITECTURE.md` (строка про «git на main») устарел — фактически `feature/martin-voice-ptt` (совпадает с CODEX §0). Правка документа — отдельным согласованием.
- **Публичность API:** подтверждён тезис CODEX — `Direct*`-диспетчеры и `SetMoveTarget`/`ApplyFollowMode`/`CompanionStatus` недоступны извне; Stage A-0 работает только на подтверждённой public-поверхности (§2 таблицы в `MARTIN_BRIDGE_FEASIBILITY.md`).

## 8. Следующий шаг

Жду согласования. До него: игровые проверки по `CHECKLIST.md` (можно начинать без кодинга —
достаточно скопировать `MartinBridge.dll` в профиль вручную), затем решение по замечаниям §5–6
и только затем — Stage A (HTTP-мост, события, полный каталог действий).
