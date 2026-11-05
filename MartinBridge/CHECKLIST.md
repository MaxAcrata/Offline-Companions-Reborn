# MartinBridge Stage A-0 (rev5) — ручной чек-лист в Valheim

Все пункты выполняются **в игре** вручную (автоматические проверки пройдены — `STAGE_A0_REPORT.md`).
Статус: ☐ не выполнено / ☑ выполнено. Доказательство — строки `BepInEx\LogOutput.log` и наблюдение.

**Подготовка**
- [ ] `build.ps1` отработал без ошибок; `MartinBridge.dll` вручную скопирован в
      `...\profiles\New\BepInEx\plugins\MartinBridge\` (только он; `Companions.dll` рядом не копировать).
- [ ] OCRS активен; есть компаньон с именем `Martin`.

**1. Загрузка и совместимость**
- [ ] Оба плагина загружены, MartinBridge **после** OCRS; строка `MartinBridge 0.1.3-a0 loaded`.
- [ ] Ошибок в логе нет; OCRS работает как обычно.

**2. Привязка (sticky ID)**
- [ ] До первой привязки два «Martin» → `Ambiguous`, F9 → `REFUSED`; после переименования — Bound.
- [ ] `bind-state: Bound` + `id=<GUID>` (запомнить). Второй «Martin» после привязки не меняет ID.
- [ ] Временная выгрузка → `InstanceUnloaded (id kept)`, F9 → `REFUSED`; возврат → тот же `id=<GUID>`.
- [ ] Смерть → `Dead` + снимок `alive=False`; воскрешение → тот же `id=<GUID>`.
- [ ] Перезапуск игры → `restored binding: <GUID>`; однофамилец не подменяет.
- [ ] Дубликат ID → `DuplicateId`, F9 → `REFUSED`.
- [ ] F10 → `BINDING RESET` + лог `#cmd-N ABORTED: observation cancelled (binding reset: F10)`;
      затем **F9 может сразу перепривязаться по имени** (ожидаемое поведение rev4 —
      промежуточный probe не требуется).

**3. Состояние**
- [ ] `hp/pos/mode/alive/d` совпадают с игрой (±0.5); после смерти `alive=False`;
      без ключа режима — `mode=unknown (key absent)`.

**4. follow_player (F9) — наблюдения без статуса успеха**
- [ ] Обычный подход: `#cmd-N CALLED ...` → возможно `MOVEMENT OBSERVED` (может отсутствовать!)
      → `APPROACH OBSERVED (observation only, NOT proven follow execution)` → терминал
      `NOT CONFIRMED ... follow execution is NOT proven ... Highest observation: ApproachObserved`.
      **Статуса успеха в логе быть не должно.**
- [ ] **Погоня игрока:** Мартин удаляется, игрок догоняет → максимум `MOVEMENT OBSERVED`,
      итог `NOT CONFIRMED`; «APPROACH OBSERVED» не появляется.
- [ ] **INDETERMINATE (A4-1):** после зафиксированного `APPROACH OBSERVED` при устаревших
      данных кэша текущий статус становится `INDETERMINATE ... uniqueness NOT freshly verified`
      (строка в логе видна; при следующем штатном скане возможен возврат к `APPROACH OBSERVED`).
- [ ] Неподвижный Мартин рядом, F9 → через окно `NOT CONFIRMED: window ... expired`.
- [ ] Повторный F9 → лог `#cmd-N ABORTED: observation cancelled (superseded by new command)` —
      со старым номером команды; новый `#cmd-N+1 CALLED`.
- [ ] Смена/выгрузка экземпляра во время проверки → `#cmd-N ABORTED: observation cancelled
      (NPC instance replaced / no longer loaded ...)`; в тексте присутствует «NOT undone».
- [ ] **Окно (A4-2):** выставить `FollowConfirmWindowSeconds=0` (или отрицательным) в конфиге
      до запуска — наблюдение длится ~10 с (нормализовано), покадровых сканов/лагов нет;
      изменить значение конфига во время наблюдения — текущая команда завершается по
      окну, зафиксированному при старте.

**5. Сессии, игрок, производительность**
- [ ] Выход в меню во время проверки → `SESSION LOST` + `#cmd-N ABORTED: ... (session lost ...)`;
      повторный вход **в тот же мир** → `session started: epoch #N+1` (старое наблюдение не живёт).
- [ ] Смена мира → `WORLD CHANGED` + `#cmd-N ABORTED: ... (world changed ...)`; ID остаётся.
- [ ] Смена/смерть локального игрока во время проверки → `#cmd-N ABORTED: ... (player ...)`.
- [ ] 10 минут игры: ошибок нет; **замерить** FPS/GC при 5+ NPC и частом F9 (цифры внести в отчёт).
- [ ] Откат: удалить `MartinBridge` из plugins → игра и OCRS без следов.

**6. Ограничения A-0**
- [ ] HTTP/патчей/записей ZDO нет (скан при сборке).
- [ ] В multiplayer: `GetFollowTarget()` не доказывает исполнение на авторитетном peer —
      зафиксировать фактическое поведение отдельно.

---
Итог перенести в `STAGE_A0_REPORT.md` (раздел «Невозможно проверить без запуска Valheim»).
