# Stage A: исправления R-004 и R-008

Дата: 2026-11-07 (Europe/Moscow). Ветка: `feature/martinbridge-codex`.
База: `9e1f4921af67f1b985e53104841e1754631d4254`.
Этот отчёт дополняет исторический `STAGE_A_REPORT.md` для исходной реализации.

## Изменения

- R-004: отдельно очищаются GET-история и UUID-таблица, включая результаты,
  ранее вытесненные из GET-истории. Обе таблицы ограничены 128 записями;
  очередь по-прежнему ограничена 16. Новых зависимостей нет.
- Контракт явно записан до изменения кода в ТЗ v1.1, README и implementation notes:
  UUID защищён всю активную жизнь команды и 60 монотонных секунд после любого
  терминального исхода. Повторы не продлевают TTL. Активные/неистёкшие UUID
  не вытесняются; при заполнении новые UUID получают 503, известные дедуплицируются.
  В пределах окна повтор возвращает исходный результат даже при GET=404.
  После TTL тот же UUID — новый запрос с новым command_id и возможным новым вызовом.
  Смена сессии очищает UUID, как прежде; между перезапусками они не сохраняются.
- R-008: Program передаёт аргументы в TransportTests; SourceBoundary использует
  абсолютный каталог проекта MartinBridge из args[0], переданный build.ps1,
  без поиска вверх от CWD. При отсутствии корректного пути проверка завершается
  ошибкой, а не пропускается.
- Localhost-only, обязательный Bearer, Unity/OCRS только через главный поток,
  F9/F10, session guards и execution_verified=false сохранены.

## Проверки

```powershell
# CWD: D:\Projects\MartinBridge-Codex
powershell -NoProfile -ExecutionPolicy Bypass -File MartinBridge\build.ps1 `
  -ValheimDir 'D:\Steam\steamapps\common\Valheim' `
  -CompanionsAssemblyPath 'D:\Projects\Offline-Companions-Reborn\src\Companions\bin\Release\net472\Companions.dll' `
  -NoRestore

# CWD: C:\Windows (вне worktree)
dotnet run --project 'D:\Projects\MartinBridge-Codex\MartinBridge.Tests\MartinBridge.Tests.csproj' `
  -c Release --no-build --no-launch-profile -- 'D:\Projects\MartinBridge-Codex\MartinBridge'
```

- build.ps1: PASS, exit 0; плагин net472 — 0 предупреждений / 0 ошибок;
  ASSEMBLY CHECK OK. Companions.dll используется только как read-only reference.
- Все автоматические проверки: **344 passed, 0 failed** (было 306; добавлено 38).
- Запуск из C:\Windows: **344 passed, 0 failed**, включая сканирование исходников.
- Новые сценарии: queued/observing старше 60с, TTL от завершения, граница
  59.999/60с, отсутствие продления при повторе, конфликт UUID, повтор после TTL,
  переполнение 128 UUID, освобождение только истёкшего слота среди активных,
  защита и последующая очистка всех 128 UUID после вытеснения GET-истории,
  refused/aborted/completed, 1024 последовательные команды без смены epoch,
  отсутствие повторного dispatch и сохранение ограничений после длительной сессии.
- Существующие проверки протокола, auth, реальных loopback-сокетов, очереди,
  lifecycle, F9/F10, границ потоков и session guards также прошли.
- git diff --check: PASS; статус проверен, изменения только в перечисленных файлах.

## Изменённые файлы

- MartinBridge/Http/HttpCommandStore.cs
- MartinBridge.Tests/Program.cs
- MartinBridge.Tests/TransportTests.cs
- MartinBridge/README.md
- MartinBridge/STAGE_A_HTTP_JSON_SPEC.md
- MartinBridge/STAGE_A_IMPLEMENTATION_NOTES.md
- MartinBridge/STAGE_A_R004_R008_REPORT.md

## Ограничения и оставшиеся риски

- Повтор старого намерения после TTL или смены сессии может вызвать команду снова.
  Клиенту нужен отдельный UUID на новое намерение и ограниченное окно повторов.
- При 128 активных/неистёкших UUID временный 503 остаётся необходимым ограничением.
  Очистка ленивая (Enqueue/Get/TryTake); память ограничена и без обращений.
- Игровой smoke (R-002) не выполнялся; net8-тесты и net472 build не доказывают
  поведение Unity Mono, FPS/GC или фактическое выполнение follow в игре.
- OCRS/MartinVoice и .ai-workflow/TASK/HANDOFF/REVIEW/STATE не изменялись.
  Deploy, push, merge и полный OCRS solution build не выполнялись.
