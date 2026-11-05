# MartinBridge — Stage A-0

Минимальный экспериментальный BepInEx-плагин-мост к OCRS (Offline Companions Reborn 1.5.8).
Читает состояние компаньона, привязывается к постоянному `HC_CompanionId` Мартина и проверяет
одну безопасную команду — `CompanionAI.SetFollowTarget()` — с подтверждением реального движения NPC.

Исходные ограничения Stage A-0 соблюдены: **без reflection, без записи ZDO, без HTTP,
без Harmony-патчей**; игровые объекты трогаются только из `Update()` (главный поток Unity);
ничего не устанавливается в игровой профиль автоматически.

## Состав

| Файл | Назначение |
|---|---|
| `MartinBridgePlugin.cs` | BepInEx-плагин: lifecycle, `Update()`-цикл, горячая клавиша, лог |
| `StateProbe.cs` | проба состояния: public API + чтение ZDO (`HC_*`) |
| `MartinBinder.cs` | чистая логика привязки к постоянному ID (7 явных состояний) |
| `FollowVerifier.cs` | подтверждение команды только по движению NPC |
| `ModeNames.cs` | имена режимов `HC_ActionMode` (по `CompanionSetup.cs:88-112`) |
| `build.ps1` | сборка + автоматические проверки (единая точка входа) |
| `check_assembly.ps1` | проверка метаданных собранной DLL |
| `CHECKLIST.md` | ручной чек-лист в Valheim |

Автоматические проверки логики — в соседнем проекте `MartinBridge.Tests/` (net8.0, без NuGet-зависимостей).

## Требования

- Windows 11, .NET SDK 8, установленный Valheim с BepInEx (путь в `Environment.props`).
- Собранный `src/Companions/bin/Release/net472/Companions.dll` (уже есть в репозитории;
  **не собирайте `Companions.csproj` из этого сценария** — у него есть deploy-таргет в профиль).
- NuGet доступ к `https://api.nuget.org` при первом restore
  (`Microsoft.NETFramework.ReferenceAssemblies`, уже может быть в кэше).

## Сборка и проверки

```powershell
cd D:\Projects\Offline-Companions-Reborn\MartinBridge
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

`build.ps1` собирает плагин, прогоняет 61 автоматическую проверку логики и ограничений и
сверяет метаданные сборки. Артефакт: `MartinBridge\bin\Release\net472\MartinBridge.dll`.

> Примечание: скрипт восстанавливает переменные `ProgramFiles` / `ALLUSERSPROFILE` и т.п.,
> если среда запуска их не передаёт — без них NuGet падает с «Value cannot be null (Parameter 'path1')».

## Установка в игру (ТОЛЬКО вручную)

1. В каталог `C:\Users\Admin\AppData\Roaming\r2modmanPlus-local\Valheim\profiles\New\BepInEx\plugins\MartinBridge\`
   положить **только** `MartinBridge.dll`.
2. **Не копировать** `Companions.dll` и игровые/Unity-сборки рядом (иначе сломается типовая
   идентичность `GetComponent<CompanionSetup>()`; `Private=false` в csproj — намеренно).
3. Убедиться, что OCRS (`OfflineCompanionsReborn/Companions.dll`) стоит в профиле — мост
   объявляет жёсткую зависимость `Maddhattr.OfflineCompanionsReborn` и не загрузится без него.

Удаление: удалить каталог `MartinBridge` из plugins — игра и OCRS продолжают работать.

## Поведение

- Раз в 5 с (настраивается) пишет в BepInEx-лог состояние привязанного Мартина:
  `hp`, позиция, режим (`HC_ActionMode`), `alive`, дистанция до игрока.
- Привязка: первичный выбор по имени (по умолчанию «Martin»), далее — только по постоянному
  `HC_CompanionId`. При неоднозначности / отсутствии / смерти команды **отклоняются**
  (ближайший однофамилец никогда не подставляется).
- `F9` (настраивается) — одна команда «следовать за игроком» (`SetFollowTarget`).
  Успехом считается **только** подтверждённое движение NPC (порог 2 м за 10 с, настраивается);
  сам вызов успехом не считается.

Конфиг: `BepInEx\config\Martin.Bridge.cfg` (создаётся при первом запуске).

## Известные ограничения

- `HC_ActionMode` читается как int: ZDO не отличает отсутствие ключа от 0 — «0 (Follow)»
  может означать и реальный режим Follow, и ещё не записанный ключ.
- Вызов `SetFollowTarget` идёт в обход штатной цепочки Direct*-команд (`MHR_Owner.TakeControl`,
  `CancelExistingActions` — internal в OCRS). Поведение в игре фиксируется чек-листом.
- Проверка совместимости сигнатур — компиляция + отключение плагина при
  `MissingMethodException`/`TypeLoadException` в `Update()` (reflection запрещён).
