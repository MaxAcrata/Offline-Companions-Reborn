# MartinAI — Stage B-1 + B-2a

Минимальный синхронный Python-клиент для MartinBridge Stage A (`fc70b70`, API `1`).
Четыре HTTP/JSON-метода и CLI `health`, `state`, `follow`, `text`. Python 3.12, Windows 11.
Для запуска нужна только стандартная библиотека; LLM/STT/TTS не подключены.
Канон: `../MartinBridge/STAGE_A_HTTP_JSON_SPEC.md` v1.1 и фактический Stage A.

## Запуск диалога и архитектура

Поддерживаемые точки входа (все запускают GUI, а не отдельный рантайм):

- `Start-A14-Persona.bat` — основной запуск MartinAI (карточка Persona v1).
  Интерпретатор берётся из `MARTIN_PYTHONW`, если переменная задана.
- `Start-A13.bat`, `Start-A12-Unified.bat` — тот же GUI для прежних профилей.
- `Start-A14-Magnitude.bat` — запуск установленной службы и выбор Magnitude в GUI.
  Если установлено несколько моделей, задай `MARTIN_MAGNITUDE_MODEL` с точным ID из
  `GET http://127.0.0.1:10100/inference/v1/models`. [Magnitude](https://github.com/magnitudedev/magnitude/issues/190)

Для запуска GUI с уже установленными зависимостями LoRA выполни в PowerShell
из корня целевого проекта.

```powershell
$env:MARTIN_PYTHONW = (Resolve-Path '.venv-lora/Scripts/pythonw.exe').Path
.\Start-A14-Persona.bat
```

В настройках движка выбери `Qwen3.5-4B + Martin LoRA`.

Диалог идёт напрямую: GUI запускает дочерний процесс `python -m martin_ai.dialogue_memory`,
тот вызывает `martin_ai.launcher`, затем `martin_ai.session` и `martin_ai.dialogue`, и
говорит с движком через `martin_ai.runtime` и `martin_ai.chat_engine` (один
`POST /v1/chat/completions`, без повторов). Chasm в рабочем пути не участвует: его
процессы, порты, пакеты и хранилище не используются.

| Модуль | Ответственность |
| --- | --- |
| `runtime.py` | выбор движка: локальный `llama-server` (pinned `runtime-assets.json`), OpenAI, Magnitude, `Qwen3.5-4B + Martin LoRA` |
| `chat_engine.py` | один непоточный запрос к OpenAI-совместимому маршруту. LoRA вызывает модель внутри дочернего процесса |
| `dialogue.py` | ход диалога, маршрутизация, проверки личности до и после генерации |
| `prompt.py`, `persona_card.py` | карточка `persona/` и сборка системного промпта |
| `dialogue_store.py` | история диалога JSONL, отдельно на карточку |
| `bridge_snapshot.py` | проверенный снимок Bridge (`CURRENT_SNAPSHOT`) |
| `state_store.py` | `.martin-state/`, атомарные JSON, блокировки, одноразовый импорт старых настроек |
| `session.py`, `launcher.py` | цикл сессии и запуск |

Состояние хранится в `.martin-state/`: настройки в корне, история — в
`.martin-state/<world+companion>/history/<карточка>/dialogue.jsonl`. Прежние настройки из
`.chasm-memory-a7/` копируются один раз при первом запуске (только чтение, с маркером
`migration-a7-v1.json`); сами старые каталоги не изменяются и не удаляются.

Модули `chasm_*` и `character_launcher.py` оставлены как архив прежней архитектуры и в
рабочем пути не используются.

## Запуск Windows / PowerShell

MartinBridge должен быть отдельно запущен с включённым HTTP и настроенным
`HttpToken` (64 hex-символа). MartinAI не запускает игру, не меняет конфиг плагина
и ничего не устанавливает в игровой профиль.

```powershell
Set-Location 'D:\Projects\MartinBridge-Codex\MartinAI'
py -3.12 -m venv .venv

# Введите СУЩЕСТВУЮЩИЙ HttpToken из локального конфига MartinBridge.
# Значение не попадает в историю команд PowerShell.
$bridgeSecret = Read-Host 'MartinBridge HttpToken' -AsSecureString
$env:MARTINBRIDGE_TOKEN = [System.Net.NetworkCredential]::new('', $bridgeSecret).Password
Remove-Variable bridgeSecret

.\.venv\Scripts\python.exe -m martin_ai health
.\.venv\Scripts\python.exe -m martin_ai state
.\.venv\Scripts\python.exe -m martin_ai follow
.\.venv\Scripts\python.exe -m martin_ai text "Мартин, за мной"
.\.venv\Scripts\python.exe -m martin_ai text "Мартин, дерево"
.\.venv\Scripts\python.exe -m martin_ai text "Мартин, камень"
.\.venv\Scripts\python.exe -m martin_ai text "Мартин, ремонт" --no-wait

# Другой порт / socket timeout; глобальные опции перед подкомандой.
.\.venv\Scripts\python.exe -m martin_ai --port 8765 --timeout 2 follow --wait-seconds 15
.\.venv\Scripts\python.exe -m martin_ai follow --no-wait

# По окончании работы удалите переменную из текущей оболочки.
Remove-Item Env:MARTINBRIDGE_TOKEN
```

Токен читается только из `MARTINBRIDGE_TOKEN` (в библиотеке — аргумент конструктора).
Нет опции командной строки для секрета, файлового конфига с токеном и логирования
запросов. Не сохраняйте секрет в исходниках, Git, скриншотах или отчётах.
Локальные `.env*` и `*.log` игнорируются Git; приложение их не создаёт и не читает.

Клиент соединяется строго с `127.0.0.1:<port>`; hostname/URL не настраиваются.
Системные HTTP-прокси и redirects не используются, Bearer не пересылается на
другой адрес. Каждый запрос закрывает соединение. Ответ ограничен 1 MiB,
проверяется JSON/API-версия и ключевые поля команды. Ошибки не раскрывают сырые
ответы, исключения ОС или токен. Таймаут сокета: по умолчанию 2с, допустимо 0.1–10с.
Это таймаут операций сокета, а не жёсткий дедлайн всего процесса.

## Семантика CLI

- `health`: доступность HTTP и игровая сессия; `game_session=none` — допустимый
  информационный ответ, код выхода 0.
- `state`: последний снимок; `stale=true` означает исторические данные.
  Снимок не используется как разрешение выполнить команду.
- `follow`: новое намерение с новым UUID v4. При отсутствии сессии POST не отправляется.
  По умолчанию опрашивается GET статуса до терминального исхода, не более 15с;
  `--wait-seconds` допускает 0.1–30с, `--no-wait` возвращает только квитанцию POST.
  Окончательное решение о вызове по-прежнему принимает главный поток MartinBridge.

- `text "фраза"`: детерминированно распознаёт только три фразы из следующего
  раздела и вызывает тот же путь `follow`. Поддерживает `--no-wait` и
  `--wait-seconds` с теми же правилами. Каждая распознанная фраза — новое
  намерение с новым UUID. Неизвестная фраза даёт `unknown_text_command`, код 1,
  до создания клиента, проверки токена и любых HTTP-запросов.

Результат — JSON в stdout, ошибка — безопасный JSON в stderr. При ошибке ожидания
сохраняется известный `command_id`, чтобы его можно было запросить библиотекой.
Коды выхода: 0 — ответ получен / наблюдение завершено; 1 — ошибка клиента/HTTP,
таймаут или утрата истории; 2 — ошибка argparse; 3 — терминальный refused/aborted;
130 — Ctrl+C. Ctrl+C и таймаут ожидания не отменяют игровую команду.

**Ни `202`, ни `invocation=called`, ни `completed` не подтверждают Follow.**
`completed` означает окончание наблюдения с verdict `not_confirmed`.
`execution_verified` остаётся строго `false`; несовместимый ответ с `true`
отклоняется. Код выхода 0 также не является доказательством исполнения.

## Текстовые команды B-2a

Актуальный словарь игровых действий (14 id / 14 фраз) — `martin_integration/catalog.py`
(вкладка GUI «Игровые команды (14 действий)»). Раздел ниже описывает **только**
CLI-путь `martin_ai.text_commands` этапа B-2a.

| Полная фраза | API-команда |
| --- | --- |
| Мартин, за мной | follow_player |
| Мартин, дерево | gather_wood |
| Мартин, камень | gather_stone |
| Мартин, ремонт | repair_restock |

`martin_ai.text_commands.parse_text_command(phrase)` — чистая функция без I/O.
Она применяет `casefold`, заменяет перечисленные знаки пунктуации пробелами,
сворачивает пробельные последовательности через `str.split()` и сравнивает всю
полученную строку с четырьмя фиксированными фразами (по одной на команду). Ввод не выводится в ошибках.

Поддерживаемая пунктуация: запятая, точка, точка с запятой, двоеточие,
восклицательный/вопросительный знаки, многоточие `…`, дефис и тире `-–—`,
кавычки `«»„“”‘’` и ASCII-кавычки, скобки `()[]{}`. Пробельная нормализация
включает табуляцию, переносы строк и неразрывные пробелы. Знаки заменяются
границами слов, а не склеивают фрагменты: `Мар-тин` не превращается в `Мартин`.

Например, `«МАРТИН,   СЛЕДУЙ ЗА МНОЙ!»` распознаётся. Опечатки, латинские
буквы-двойники, дополнительные слова, другие обращения, несколько команд
и фразы без обращения «Мартин» отклоняются. `Мартин, не иди за мной` также
отклоняется. LLM, нечёткое сопоставление и поиск подходящей подстроки отсутствуют.

Слой текста не меняет ответ BridgeClient: сохраняются фактические `observation`,
`terminal`, `execution_verified` и остальные поля. `completed` не является
доказательством исполнения NPC.

## Идемпотентность и история

Окно сервера: активная команда + 60с после завершения, только в текущей сессии.
GET-история — максимум 128 записей / 60с после завершения; результат может быть
вытеснен раньше TTL. 404 означает неизвестный/истёкший/вытесненный результат,
а не успех и не разрешение повторить команду. Клиент не восстанавливает его POST-ом.
503 очереди/истории/UUID-таблицы обрабатывается как временный отказ.

При сетевом сбое, таймауте или 503 `submit_follow` делает максимум один
автоматический повтор с тем же UUID и тем же телом. Повтору предшествует проверка
прежних `session_epoch` и `world_uid`. 401/409/другие HTTP-ошибки и некорректные
ответы автоматически не повторяются. Консервативное окно повторов клиента —
**10 монотонных секунд от создания FollowRequest**, существенно меньше серверных 60с.
Повторы его не продлевают. После окна запрос отклоняется локально до нового POST.

Известное принятие сохраняется только внутри FollowRequest: повторная отправка
этого объекта возвращает копию исходной квитанции без сети. Для текущего результата
используйте `get_command()` / `wait_for_command()`. Общего накапливающегося кэша нет.
Каждый новый запуск CLI `follow` или распознанного `text` — новое намерение и новый UUID; после неизвестного
исхода нельзя автоматически перезапускать CLI как «повтор» прежнего запроса.

```python
import os
from martin_ai import BridgeClient
from martin_ai.errors import RequestTimeout, ServerUnavailable

client = BridgeClient(os.environ["MARTINBRIDGE_TOKEN"])
request = client.new_follow()  # Новый UUID и зафиксированная сессия.
try:
    receipt = client.submit_follow(request)
except (RequestTimeout, ServerUnavailable):
    # При необходимости повторяем ТОТ ЖЕ объект в пределах его 10с окна.
    # Ошибку повторного вызова обрабатывает вызывающий код.
    receipt = client.submit_follow(request)

result = client.wait_for_command(receipt["command_id"], timeout=15)
assert result["execution_verified"] is False
```

## Проверки без Valheim

Внешние зависимости нужны только для разработки: pytest — mock/socket-тесты,
ruff — lint/format, bandit — статический анализ. Для работы клиента они не нужны.

```powershell
Set-Location 'D:\Projects\MartinBridge-Codex\MartinAI'
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\ruff.exe check martin_ai tests
.\.venv\Scripts\ruff.exe format --check martin_ai tests
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\bandit.exe -r martin_ai

# Тесты из другого CWD:
Set-Location 'C:\Windows'
& 'D:\Projects\MartinBridge-Codex\MartinAI\.venv\Scripts\python.exe' -m pytest `
  -c 'D:\Projects\MartinBridge-Codex\MartinAI\pyproject.toml' `
  'D:\Projects\MartinBridge-Codex\MartinAI\tests' -q
```

Тесты используют mock HTTPConnection и собственный HTTP-сервер на случайном
loopback-порту. Проверяются все маршруты, framing/Host/Content-Length, auth,
ошибки/таймауты, UUID/повторы/смена сессии/TTL, 404 истории и реальный CLI
отдельным процессом из временного каталога. Действующий игровой сервер не нужен.
Фактические результаты: [B-1](STAGE_B1_REPORT.md) и [B-2a](STAGE_B2A_REPORT.md).

## Ограничения

- По данным пользователя, Stage A проверен в игре. В проверках B-2a живое
  подключение нового text CLI к Valheim/Unity не выполнялось: использовался
  тестовый HTTP-сервер. Клиент не подтверждает фактическое выполнение Follow.
- Stage A не предоставляет process-instance ID или атомарную фиксацию ожидаемой
  сессии в POST. Перезапуск сервера с тем же epoch/world может быть неотличим от
  прежнего процесса; смена сессии между health и POST остаётся гонкой. Проверки
  клиента уменьшают риск, но exactly-once между перезапусками не гарантируют.
  Если epoch изменился в ответе POST, клиент сообщает об ошибке; уже принятый
  запрос этим не отменяется.
- FollowRequest не сохраняется на диск. Один клиент/запрос используется одним
  управляющим потоком. После перезапуска клиента неизвестный исход не повторяется
  автоматически; сначала нужно выяснить состояние игры.
- Новые стадии, память и игровые интеграции требуют отдельного задания после
  проверки B-2a. Никакие LLM/STT/TTS-компоненты этим модулем не загружаются.
