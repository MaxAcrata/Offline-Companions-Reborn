# Ai-character — результаты A0, A1, A2

Дата: 14 ноября 2026. Новый worktree: D:\Projects\Ai-character.
Локальная Git-ветка: Ai-character (имя с пробелом Git не допускает).
База: 999d594, исходный worktree TASK CHASM-BRIDGE-01 не переключался.
Коммит, push, merge и deploy не выполнялись.

## A0: контрольная база

- Зафиксированы SHA-256 352 tracked-файлов исходного проекта, Git SHA и исходный
  dirty-status в A0_SOURCE_BASELINE.json. Незакоммиченные файлы исходника не
  переносились; отдельно скопирован только согласованный текст плана.
- Исходные MartinAI проверки: 280 pytest PASS; Ruff check/format PASS (15 файлов);
  Bandit PASS. После работы все 352 исходных файла сверены с fingerprint.
- Новый worktree содержит исходники, но не копирует пользовательские runtime,
  API-ключи, .env, модели, .venv и .runtime-tools. Это не второй развёрнутый Chasm.
- Старые launcher, chasm_text, BridgeClient, MartinVoice, Bridge, OCRS и DLL
  не редактировались. Требований зависимостей не добавлялось.

## A1: контрактный аудит

Полный результат: A1_CONTRACTS_RU.md. Подтверждены маршруты чтения/создания
сцены, presence/generate, journals/skills и reflect, namespace/profile content_root.
Прямое включение журнала в generate не подтверждено. Для A3/A4 предусмотрена
явная проверка и при необходимости ограниченный исторический extraContext.
started/already_running не считается доказательством успешной рефлексии.

Изоляция journal/skills требует отдельного профиля/home на world_uid + companion_id,
не только разных chat ID. Фактическая привязка NPC и восстановление настоящего
Chasm-диалога остаются задачами A3; reflection остаётся A4. Обход старого manifest
не нужен. Изменять Chasm или игровые DLL для самого A2 не требуется.

## A2: реализовано

Новые модули:

- martin_ai/chasm_memory_policy.py — строгая identity, namespace, границы путей,
  отказ на links/junctions, безопасная JSON-диагностика, политика настроек.
- martin_ai/chasm_memory_store.py — раздельные home/profile, один раз скопированная
  карточка Martin, атомарный registry, межпроцессный lock и отдельный backup.
- martin_ai/chasm_memory_home.py — офлайн CLI init / inspect / backup.
- tests/test_chasm_memory_home.py — новые 28 регрессионных случаев.
- .gitignore — только .chasm-memory-a/; новые private данные не попадают в Git.

При первом init создаётся .chasm-memory-a/<SHA256 namespace> и свой profileId.
conversation_id — локальный зарезервированный ID, **не созданный чат Chasm**.
Поле phase=storage_only и отсутствие HTTP/запуска процессов не дают принять
подготовленное хранилище за работающий диалог/связанного NPC.

Сохранены отдельные adapter/registry.json и профили/data для будущего Chasm.
Повторный init только проверяет существующее хранилище, не перезаписывает
карточку, настройки, журналы и идентичность. Опция --card применяется только
при первом создании. Без неё используется карточка Martin из закреплённой базы,
а не незаметно прочитанная карточка/память активного пользователя.
Поддерживается PNG tEXt/chara с name=Martin; специальные chasm-расширения требуют
отдельного аудита и сейчас отвергаются.

Флаги Journaling и Skill creation могут храниться true/false, но первоначально
выключены. Skill execution всегда должен быть false; cloud, movement, persona,
orchestration и игровые action/quest каталоги дают отказ. Unsafe home не
исправляется автоматически. Это файловая политика A2, не sandbox запущенного
Chasm: проверка действующего сервера и всех его контуров относится к A3.

Все повторные операции берут один межпроцессный lock на namespace. Файл lock
может оставаться на диске: блокировку держит ОС, после завершения процесса она
снимается без удаления чужих PID-файлов. Запись JSON идёт через новый временный
файл + flush/fsync + replace; ошибки не обнуляют старый файл.

Инициализация готовит новый home в своём .preparing-* и публикует его переносом
только после проверки абсолютных путей и содержимого. При ошибке промежуточная
папка сохраняется отдельно; автоматической рекурсивной очистки нет.
Существующий неполный home не пересоздаётся. Неизвестная schema_version отвергается.
Автоматической миграции схемы пока нет; перед будущей миграцией нужна проверенная
резервная копия. backup создаёт новый registry snapshot, не меняет рабочий registry
и не является резервной копией всех будущих диалогов/карточек: весь home необходимо
копировать отдельно при остановленном Chasm.

## Как проверить A2

Используется прежнее окружение, ничего устанавливать не нужно:

```powershell
cd 'D:\Projects\Ai-character\MartinAI'
$py = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe'
& $py -m martin_ai.chasm_memory_home init --world-id DEMO-A2 --companion-id DEMO-Martin
& $py -m martin_ai.chasm_memory_home inspect --world-id DEMO-A2 --companion-id DEMO-Martin
& $py -m martin_ai.chasm_memory_home backup --world-id DEMO-A2 --companion-id DEMO-Martin
```

DEMO-A2/DEMO-Martin — явно тестовые идентификаторы. Такой home уже создан и
повторно открыт реальным CLI; его init идемпотентен. Он не привязан к игровому
Martin, не открывает HTTP и не запускает Chasm. Настоящие ID должен проверить A3.
Перенос карточки при новом namespace: дополнительно --card 'полный путь к Martin.png'.
Оригинал только читается; исходный профиль не меняется.

## Результаты

- Итоговый pytest: **308 passed**, 3,09 с (исходные 280 + новые 28).
- Ruff check / format --check: PASS, 19 Python-файлов.
- Bandit -q -r martin_ai: PASS.
- Реальные CLI init/inspect/повторный init: PASS; проверка backup отдельным CLI.
- Fingerprint исходных 352 файлов: PASS, без изменений.
- Проверены разделение миров/NPC; сохранение ID/карточки/настроек/файла журнала;
  защита от изменения identity/schema; повреждённый JSON/duplicate keys/NaN;
  unsafe settings, cloud и execution; ссылки; запрет игровых каталогов;
  сбой atomic replace; частичный home; backup без изменения рабочего registry;
  межпроцессная блокировка и её освобождение при завершении процесса.
- Инициализация тестируется с запретом сетевых соединений. Настоящий Chasm,
  LLM, Bridge, игра и микрофон не запускались для A2. Сохранение реального
  разговора/дневника по LLM ещё не тестировалось и не объявляется готовым.

## Откат и следующий шаг

Для отката достаточно не запускать новый офлайн CLI; исходный проект остаётся
на своей ветке с прежними командами. DEMO home и тестовые данные не удалять
автоматически. Новые изменения в Ai-character пока не закоммичены.

A3 не начинался. Его входной критерий: подтверждение A0–A2 и отдельная задача
на новый read-only текстовый адаптер/launcher с действующей проверкой binding,
восстановлением сцены и запретом игровых запросов. Нельзя подключить текущий
одноразовый chasm_text к A2-home изменением manifest.
