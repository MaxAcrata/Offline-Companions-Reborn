# Martin AI Core — Stage B-1: отчёт

Дата: 2026-11-07 (Europe/Moscow).
Рабочий каталог: `D:\Projects\MartinBridge-Codex`.
Ветка: `codex/martinai-stage-b1`.
База: `fc70b706097cfa86a3498d7c1a3c01f5f37b9f15`.
Контракт: Stage A API 1, `MartinBridge/STAGE_A_HTTP_JSON_SPEC.md` v1.1
и фактическая реализация C# на базе fc70b70.

## Что сделано

- Отдельный Python-модуль `MartinAI/martin_ai`, не связанный с MartinVoice/OCRS.
- Авторизованные GET health/state, POST follow_player и GET команды по ID.
- HTTPConnection только к 127.0.0.1, настраиваемый порт 1024–65535, таймаут сокета
  2с (0.1–10с), закрытие соединения после запроса, без proxy/redirect.
- Обработка 401/403, HTTP-ошибок, timeout/disconnect/unavailable, отсутствия
  игровой сессии, смены epoch/world, 404 истории и несовместимого ответа API.
- UUID v4 для нового намерения, исходный UUID/тело для повтора. Максимум
  один автоматический повтор при сетевом сбое/таймауте/503 на вызов submit_follow,
  с проверкой прежней сессии; окно 10с от создания FollowRequest, без продления.
  После известного принятия — только историческая квитанция или GET, без POST.
- GET history 128 / 60с учитывается: 404 сообщает неизвестный исход, не запускает
  новую команду. Ожидание 15с, максимум 30с; прерывание не отменяет команду.
- completed/not_confirmed не трактуется как выполненный Follow.
  execution_verified=false проверяется, true/отсутствие поля отклоняется.
- CLI health/state/follow с JSON-выводом и безопасными ошибками; при ошибке
  ожидания сохраняется известный command_id. Секрет только из переменной
  MARTINBRIDGE_TOKEN, без аргумента CLI, файлового конфига и логирования.
- Ограничение ответа 1 MiB, проверка JSON/версии/ключевых полей, отклонение
  нечисловых значений, дублированных ключей, отражённого секрета и неверных ID.
- Инструкция Windows 11 / PowerShell, включая безопасный ввод токена,
  запуск, тесты, правила повторов и ограничения: `README.md`.

## Файлы и зависимости

Новые файлы только в MartinAI (14):

- martin_ai/__init__.py, __main__.py — экспорт библиотеки / точка входа;
- martin_ai/client.py — HTTP, UUID, session/retry guards, чтение/ожидание;
- martin_ai/errors.py — типизированные безопасные ошибки;
- martin_ai/cli.py — CLI, токен из окружения, коды выхода;
- tests/conftest.py — mock HTTPConnection, случайные тестовые токены;
- tests/test_client.py — API, ошибки, UUID/TTL/session/history;
- tests/test_cli.py — команды, вывод, ошибки и коды выхода;
- tests/test_loopback.py — настоящий HTTP-сокет тестового сервера, потерянный
  ответ POST, CLI subprocess из временного каталога;
- pyproject.toml — настройки pytest/ruff;
- requirements-dev.txt — pytest, ruff, bandit только для разработки;
- .gitignore — локальные окружения, кеши, .env*, логи;
- README.md и STAGE_B1_REPORT.md — запуск, контракт клиента, отчёт.

Внешних runtime-зависимостей нет. Пакеты не устанавливались. Для проверок
использованы уже установленные инструменты из
`D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts` только
для запуска; исходники/конфиги MartinVoice не менялись.
Python 3.12.10, pytest 8.4.2, ruff 0.17.3, bandit 1.9.4.

## Фактические проверки

Рабочий каталог для первых четырёх команд — MartinAI:

```powershell
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\ruff.exe' check martin_ai tests
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\ruff.exe' format --check martin_ai tests
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe' -m pytest -q
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\bandit.exe' -r martin_ai

# CWD = C:\Windows
& 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe' -m pytest `
  -c 'D:\Projects\MartinBridge-Codex\MartinAI\pyproject.toml' `
  'D:\Projects\MartinBridge-Codex\MartinAI\tests' -q

# CWD = MartinAI; обычный Python 3.12, без установки runtime-пакетов
py -3.12 -m martin_ai --help
```

| Проверка | Результат |
| --- | --- |
| Ruff check | PASS, 0 замечаний |
| Ruff format --check | PASS, 9 Python-файлов |
| Pytest из MartinAI | **122 passed**, 0 failed, 0.92с |
| Pytest из C:\Windows | **122 passed**, 0 failed, 0.90с |
| Bandit production-кода | PASS, 0 issues / 0 skipped / без nosec |
| Реальные сокеты тестового сервера | PASS: четыре маршрута, Host, Bearer, Content-Length |
| Потерянный POST-ответ после принятия | PASS: два одинаковых POST, одно принятие |
| CLI отдельным процессом / другой CWD | PASS: health/state/follow, proxy игнорируется |
| Запуск py -3.12 -m martin_ai --help | PASS |
| Git diff --check / staged diff --check | PASS |
| Область Git-изменений | Только MartinAI |

Valheim, игровой профиль и действующий MartinBridge не запускались.
C# не менялся; полный OCRS solution build не выполнялся.
Deploy, push и merge не выполнялись. .ai-workflow/TASK/HANDOFF/REVIEW/STATE
и исходники MartinVoice/OCRS не изменялись.

## Риски и ограничения

- Mock/socket-тесты проверяют клиентский протокол, но не доказывают работу с
  живой Unity Mono-сессией, FPS/GC и фактическое исполнение Follow. Stage A
  manual smoke остаётся отдельным непроведённым шагом.
- Окно 10с меньше серверных 60с, но дедуп сервера всё равно ограничен сессией
  и процессом. При перезапуске с тем же epoch/world клиент не всегда обнаружит
  смену процесса. Между health и POST есть гонка смены сессии, поскольку Stage A
  не принимает ожидаемую сессию в теле POST. Exactly-once при перезапусках
  не гарантируется; уже принятая команда при обнаружении гонки не отменяется.
- Таймауты относятся к операциям сокета; мягкие дедлайны повторов/ожидания
  проверяются между запросами. CLI не является фоновой службой.
- FollowRequest живёт только в памяти, один клиент/запрос — один control thread.
  После неизвестного исхода нельзя повторять старое намерение новым вызовом
  follow()/перезапуском CLI: это новый UUID и потенциально новый вызов.
- GET=404 не позволяет отличить вытеснение по 128 от истечения 60с или
  перезапуска сервера. Клиент сообщает неизвестный исход, не восстанавливая
  историю за счёт повторного исполнения.

Перед следующей стадией: пользовательская проверка health/state/follow на
подготовленном тестовом мире, проверка неизвестного исхода и принятие этих
ограничений. LLM/STT/TTS, память и дальнейшие интеграции требуют отдельного задания.
