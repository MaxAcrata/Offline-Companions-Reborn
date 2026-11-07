# MartinAI — Stage B-2a: Text Command Handler

Дата: 2026-11-07 (Europe/Moscow). Python 3.12.10 / Windows 11.
Ветка: `codex/martinai-stage-b2a`, создана от `22b1798`
(`codex/martinai-stage-b1`).

## Результат и контракт

Чистая функция `martin_ai.text_commands.parse_text_command(phrase)` возвращает
`follow_player` только для трёх нормализованных полных фраз:

- «Мартин, за мной»;
- «Мартин, следуй за мной»;
- «Мартин, иди за мной».

Нормализация ограничена casefold, пробелами str.split() и явным набором знаков:
`,.;:!?…-–—«»„“”‘’`, ASCII-кавычки и скобки `()[]{}`. Пунктуация заменяется
пробелами. Нет слияния фрагментов, поиска подстроки, нечёткого сопоставления,
LLM или сети в парсере. Отрицание, дополнительные слова, опечатки, другое имя,
латинские двойники и несколько команд отклоняются.

CLI `text "фраза"` разбирает фразу до создания BridgeClient и любых HTTP-запросов.
Неизвестный ввод даёт unknown_text_command / exit 1 даже без токена; текст ошибки
не содержит исходную фразу или секрет. Распознанная команда использует общий с
follow путь BridgeClient.follow() и wait_for_command(). --no-wait и --wait-seconds
имеют прежнюю семантику. Новая команда получает новый UUID, сетевой повтор
сохраняет UUID по существующим правилам B-1; клиент HTTP не изменялся.

JSON-результат не преобразуется текстовым слоем: сохраняются observation,
terminal, invocation, execution_verified и остальные поля. completed не является
доказательством исполнения, execution_verified остаётся false. Refused/aborted
возвращают исходный результат и exit 3; сетевые/HTTP-ошибки — безопасный JSON
и exit 1. Известный command_id сохраняется при ошибке ожидания.

## Изменённые файлы

- martin_ai/text_commands.py — новый детерминированный разбор без I/O;
- martin_ai/cli.py — text и общий путь отправки/ожидания;
- tests/test_text_commands.py — разбор, отказы, HTTP, ошибки и поля результата;
- tests/test_loopback.py — три text-фразы в существующем subprocess/socket тесте;
- README.md — запуск Windows, нормализация и ограничения B-2a;
- STAGE_B2A_REPORT.md — этот отчёт.

Новых зависимостей нет. Использованы существующие инструменты из
`D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts`
только для запуска проверок; исходники/конфиги MartinVoice не менялись.

## Проверки

Команды из MartinAI (полный префикс tools: каталог Scripts выше):

```powershell
ruff.exe check martin_ai tests
ruff.exe format --check martin_ai tests
python.exe -m pytest -q
bandit.exe -r martin_ai
py -3.12 -m martin_ai text --help
```

Для запуска тестов из C:\Windows:

```powershell
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe' -m pytest `
  -c 'D:\Projects\MartinBridge-Codex\MartinAI\pyproject.toml' `
  'D:\Projects\MartinBridge-Codex\MartinAI\tests' -q
```

- Pytest: **195 passed, 0 failed** (122 прежних B-1 + 73 новых B-2a), 1.63с.
- Из C:\Windows: **195 passed, 0 failed**, 1.78с.
- Ruff 0.17.3: check PASS, format --check PASS (11 Python-файлов).
- Bandit 1.9.4: PASS, 0 issues, без nosec/пропусков.
- Python 3.12 CLI help: PASS.
- git diff --check и staged diff --check: PASS; область изменений — только MartinAI.

Новые тесты покрывают все три фразы и варианты регистра/пробелов/пунктуации,
отклонение неизвестных фраз без создания клиента, отсутствие отражения токена,
POST follow_player с UUID через настоящий BridgeClient, GET результата,
точное сохранение observation/terminal/execution_verified, no-wait, refused/aborted,
недоступность сервера, таймауты, повтор с тем же UUID, отсутствие сессии, 401,
404 без повторного POST, неверный wait и отсутствие аргумента phrase.
Реальный CLI отдельным процессом из временного CWD проверен для каждой фразы
на локальном тестовом HTTP-сервере, без игры.

## Запуск Windows

После установки существующего HttpToken в переменную окружения
MARTINBRIDGE_TOKEN (безопасный ввод описан в README):

```powershell
Set-Location 'D:\Projects\MartinBridge-Codex\MartinAI'
py -3.12 -m martin_ai text "Мартин, за мной"
py -3.12 -m martin_ai text "Мартин, следуй за мной" --wait-seconds 15
py -3.12 -m martin_ai text "Мартин, иди за мной" --no-wait
```

## Ограничения и оставшиеся риски

- Распознаются только три полные нормализованные фразы. Новые синонимы,
  вежливые слова, опечатки и неподдерживаемые знаки требуют явного изменения
  словаря/правил; автоматического угадывания нет.
- По данным пользователя, MartinBridge HTTP API проверен в игре. Собственная
  проверка нового text CLI выполнена с mock/loopback-сервером; игровой вызов
  B-2a не выполнялся. completed и наблюдаемое приближение не доказывают Follow.
- Сохраняются ограничения B-1: история 128 / 60с, окно повторов 10с, отсутствие
  exactly-once между перезапусками сервера и гонка между health и POST.
  Новый запуск text после неизвестного исхода создаст новый UUID и может повторить
  действие; нельзя использовать его как автоматический повтор старого намерения.
- Микрофон, STT, TTS, LLM и облачные API не подключались. C# MartinBridge, OCRS,
  MartinVoice и .ai-workflow не изменялись. Deploy/push/merge не выполнялись.
