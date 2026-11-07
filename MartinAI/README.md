# MartinAI — Stage B-1

Минимальный синхронный Python-клиент для MartinBridge Stage A (`fc70b70`, API `1`).
Четыре HTTP/JSON-метода и CLI `health`, `state`, `follow`. Python 3.12, Windows 11.
Для запуска нужна только стандартная библиотека; LLM/STT/TTS не подключены.
Канон: `../MartinBridge/STAGE_A_HTTP_JSON_SPEC.md` v1.1 и фактический Stage A.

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

Результат — JSON в stdout, ошибка — безопасный JSON в stderr. При ошибке ожидания
сохраняется известный `command_id`, чтобы его можно было запросить библиотекой.
Коды выхода: 0 — ответ получен / наблюдение завершено; 1 — ошибка клиента/HTTP,
таймаут или утрата истории; 2 — ошибка argparse; 3 — терминальный refused/aborted;
130 — Ctrl+C. Ctrl+C и таймаут ожидания не отменяют игровую команду.

**Ни `202`, ни `invocation=called`, ни `completed` не подтверждают Follow.**
`completed` означает окончание наблюдения с verdict `not_confirmed`.
`execution_verified` остаётся строго `false`; несовместимый ответ с `true`
отклоняется. Код выхода 0 также не является доказательством исполнения.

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
Каждый новый запуск CLI `follow` — новое намерение и новый UUID; после неизвестного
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
Фактические результаты и ограничения: [STAGE_B1_REPORT.md](STAGE_B1_REPORT.md).

## Ограничения

- Живое подключение к Valheim/Unity не проверено; Stage A manual smoke остаётся
  отдельной проверкой. Клиент не подтверждает фактическое выполнение Follow.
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
  проверки B-1. Никакие LLM/STT/TTS-компоненты этим модулем не загружаются.
