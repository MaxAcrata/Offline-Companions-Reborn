# CHASM-BRIDGE-02 — текстовый read-only MVP

Рабочая копия: `D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01`.
Она создана от `48806e8`, где уже присутствуют MartinAI и HTTP MartinBridge.
OCRS, MartinBridge, MartinVoice и их активные настройки не изменяются.

## Предварительные условия Windows

- Запущенный Valheim с существующей HTTP-сборкой MartinBridge, включённым HTTP
  и явно привязанным Мартином. Используются порт 8765 и существующий bearer token.
  Этот MVP не устанавливает DLL в игру и не включает HTTP за пользователя.
- Python 3.12; можно использовать уже установленный
  `D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe`.
  Новых Python runtime-зависимостей нет: адаптер использует stdlib.
- Исходники Chasm ровно `d740b9742869e436576d93180f7b5886afdfa9db` и собранный из
  них `target\release\chasm.exe`. Для сборки необходимы Rust toolchain и Windows
  C++ Build Tools/SDK; они не устанавливаются этим проектом автоматически.
- Одна локальная instruct GGUF-модель, поддерживаемая вашим llama.cpp, и
  `llama-server.exe`. Требуется русский язык и chat template. Модель и бинарник
  пользователь предоставляет отдельно; скрипт ничего не скачивает. Начинать с
  небольшой модели и 4096 context; качество и скорость необходимо измерить.

Сборка Chasm из закреплённых исходников, в отдельной папке, без правок backend:

```powershell
git clone https://github.com/chasmlol/chasm.git D:\Projects\chasm-readonly
git -C D:\Projects\chasm-readonly checkout --detach d740b9742869e436576d93180f7b5886afdfa9db
cd D:\Projects\chasm-readonly
cargo build --release --locked -p chasm
```

Сборка backend не требует запуска FNV или установки моделей retrieval/голоса.
Не использовать upstream `start-chasm.bat`: он включает FNV Bridge.
Не использовать обычный пользовательский Chasm home/profile для этого теста.

## Запуск

В первом PowerShell:

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
.\chasm\Start-ChasmText.ps1 `
  -ChasmSource 'D:\Projects\chasm-readonly' `
  -LlamaServer 'D:\AI\llama.cpp\llama-server.exe' `
  -Model 'D:\AI\models\your-instruct-model.gguf'
```

Пути `D:\AI` — примеры, заменить фактическими. Скрипт проверяет SHA и отсутствие
tracked-правок Chasm, занятость портов, создаёт новый `.chasm-runs/<uuid>`, профиль
и PNG-карточку Martin, затем запускает ровно llama-server и Chasm скрытыми дочерними
процессами. CPU по умолчанию; `-GpuLayers N` задаётся явно. Логи только этих
процессов лежат в runtime. Ctrl+C останавливает только запущенные скриптом процессы.
Существующий Valheim/MartinBridge скрипт не трогает.

Во втором PowerShell выполните напечатанную команду, предварительно задав
существующий токен в переменной окружения (не отправляйте токен в чат):

```powershell
cd 'D:\Projects\Offline-Companions-Reborn\TASK CHASM-BRIDGE-01\MartinAI'
$env:MARTINBRIDGE_TOKEN = '<существующий 64-hex токен>'
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe' `
  -m martin_ai.chasm_text --runtime-dir '<runtime, напечатанный скриптом>'
```

`--once 'Сколько у тебя здоровья?'` задаёт один вопрос и возвращает exit code 0/1.
`/quit` завершает интерактивный клиент. Есть `--port`, `--chasm-port` и
`--chasm-timeout` (1..300 s). Перед вопросом дождитесь загрузки LLM: `/health`
llama-server на порту 5001 должен вернуть 200; `/health` Chasm на 7341 — 200.
Приложение не делает автоматических повторов generation после ошибки.

## Поведение и границы

Используются существующие `BridgeClient.health()` и `state()`. Snapshot должен
быть active, bound, non-stale, не старше 2 s, с согласованными world/epoch и живым
NPC. Проверяется схема разрешённых числовых полей. В `extraContext` попадают
только HP/max HP, известный mode code/name, координаты, дистанция и timestamp.
Имя/произвольные строки из игрового состояния не становятся инструкциями LLM.

Перед generate snapshot читается повторно; после ответа проверяются соединение,
freshness и identity. При ошибке или смене world/session/NPC ответ отбрасывается,
чат сбрасывается. Новый процесс имеет новый run UUID; новый чат получает отдельный
group ID, чтобы истории не смешивались через group projection. Это тестовая
история Chasm, не Valheim save-sync. При потере связи клиент не отвечает из кэша.

Используется buffered headless live-chat API, карточка Martin, только текст.
`gamestate` напрямую в prompt не инъецируется в закреплённой версии Chasm,
поэтому используется `extraContext`. FNV отключён; книги действий/queries пусты,
movement/self-improvement/retrieval выключены, событий/schedules/save-sync нет.
Изменение конфигурации/карточки после подготовки приводит к отказу клиента;
не менять настройки через Chasm UI во время этого запуска.

Адаптер не содержит отправки `/v1/commands` и игнорирует action-поля ответа.
Prompt не является средством блокировки действий: блокировка обеспечивается
отсутствием исполнителя, action books и FNV-интеграции. Внутренние timers Chasm
могут работать, но для них нет игровых данных или заданий. Не подключайте другие
моды/клиенты к этому изолированному backend. Это не защита от другого локального
процесса, намеренно меняющего файлы или настройки Chasm.

Бой, враги, оружие, инвентарь и biome неизвестны: Bridge их не экспортирует.
Выбранный режим — не доказательство выполнения работы. LLM может ошибаться даже
при корректном контексте; это проверяется живыми вопросами, не гарантируется
unit-тестом. Снимок отражает момент до generation; HP может измениться за время
ответа. Голос, команды, игровая логика, новая память/планировщик не реализуются.

## Проверки

```powershell
$py = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe'
& $py -m pytest -q --basetemp=.pytest-tmp-check
& $py -m ruff check martin_ai tests
& $py -m ruff format --check martin_ai tests
& $py -m bandit -r martin_ai
```

Живая приёмка (пока не выполнена):

1. Сверить ответ о HP/max HP с Valheim и snapshot; поменять HP, повторить вопрос.
2. Переключить режим через существующий UI OCRS, проверить название в ответе.
3. Спросить об инвентаре/врагах: ожидается признание отсутствия данных.
4. Выключить Bridge/выйти из мира: ожидается ошибка, без ответа по старому snapshot.
5. Попросить атаковать/добывать: игровых команд и действий быть не должно.
6. Сменить мир/сессию: появляется новый chat ID, прежний разговор не продолжается.
7. Остановить LLM/Chasm: клиент сообщает ошибку, Bridge продолжает работать.

## Результат разработки

На 10.11.2026: 259 тестов MartinAI проходят, включая 46 новых случаев адаптера;
ruff check/format и bandit проходят, PowerShell parser — PASS. HTTP-ответы Chasm
и Bridge подставные. Наличие данных в prompt подтверждено тестами, качество
реплик модели — нет. На машине не найдены запущенные Chasm/LLM/Valheim и готовые
модели; Rust toolchain отсутствует. Запрос GitHub latest release вернул 404.
Поэтому живой end-to-end результат пока **не подтверждён**. Модели/системные
toolchains не скачивались, активные игровые компоненты не изменялись.

Дополнительно прошёл smoke консольного subprocess через два настоящих loopback
HTTP-сервера с подставными данными: 10 HTTP-запросов, 0 POST `/v1/commands`.
Это проверка транспорта Windows, не настоящей LLM или игры.

Единственный MiMo review коммита `11e2084`: **NOT READY**. Исправлены обнаруженные
malformed-response crash и широкая проверка маршрутов; добавлены 9 регрессий.
Также Chasm CWD перенесён в runtime, проверяется SHA manifest, presence явно
включает player. Повторного аудита нет; исправления проверены разработчиком.
Исходный вердикт MiMo не заменяется собственным одобрением. Полный текст и
разбор замечаний: `.ai-workflow/REVIEW.md`, `.ai-workflow/HANDOFF.md`.

Добавленные файлы: `martin_ai/chasm_text.py`, `martin_ai/prepare_chasm.py`,
`tests/test_chasm_text.py`, этот README, `Start-ChasmText.ps1`, `profile.json`,
`Martin.card.json`; дополнен `.gitignore`. Коммит и единственная проверка MiMo
указываются в handoff/итоговом сообщении. Merge/push не выполняются.
