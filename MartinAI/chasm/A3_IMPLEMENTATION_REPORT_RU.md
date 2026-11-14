# A3 — отчёт о начале реализации

Дата: 14.11.2026. Ветка Ai-character, D:/Projects/Ai-character/MartinAI.
Контрольный коммит A0–A2: 0c7e427f84e22992af177095bded29c061b02789.
Статус на дату первоначального отчёта: код A3 реализован, приёмка была отложена.
Обновление 15.11.2026: реальный положительный прогон и PS-launcher прошли;
актуальные результаты и оставшиеся проверки — A3_REAL_VALIDATION_RU.md.
A3 пока не закоммичен. Merge/deploy и установка зависимостей не выполнялись.

## Добавленные файлы

- martin_ai/chasm_dialogue_transport.py — явный allowlist методов, путей и payload;
  фиксированный loopback, bounded JSON, timeout, без proxy/redirect/POST retries.
- martin_ai/chasm_dialogue.py — реальная свежая binding-проверка через прежний
  snapshot(), постоянная сцена, строгий sidecar, явный новый epoch/архивирование,
  pending до отправки и отказ от скрытых повторов.
- martin_ai/chasm_dialogue_runtime.py — SHA-256 модели/Chasm/архивов и executable
  llama-модулей, отдельное окружение, отказ при чужом Chasm, Windows Job Object.
- martin_ai/chasm_memory.py — отдельный CLI, lifetime lock и один активный ход.
- chasm/Start-ChasmDialogueA.ps1 — отдельный launcher; прежний не изменялся.
- tests/test_chasm_dialogue.py — 45 новых автоматических проверок.
- tests/integration_dialogue_a3.py — явный ручной сценарий двух запусков настоящих
  Chasm/Qwen с тестовым Bridge, сохранением сцены и измерением времени.
- chasm/A3_README_RU.md и этот отчёт — запуск, ограничения, приёмка и откат.

## Подтверждено

- pytest: **353 passed**, 6,87 с (308 прежних + 45 новых).
- Ruff check: PASS; Ruff format --check: PASS, 25 файлов; Bandit: PASS.
- Реальный локальный HTTP server в тесте: health/state по loopback с Bearer,
  свежая привязка; запрещённые методы отсекаются до открытия соединения.
- Реальный Windows-процесс: job принимает suspended child, продолжает и завершает
  его при закрытии; блокировка home освобождается после выхода.
- Тесты сцены: рестарт адаптера на fixture; чужие/повреждённые данные; другой
  world/NPC, stale/dead/owner_mismatch и epoch change; отсутствие старого transcript;
  disk failure до POST, неизвестный исход, отсутствие автоматического повтора;
  изменение execution/settings; запрет параллельной реплики и утечки env-ключей.
- При попытке интеграции локальные закреплённые файлы успешно проверены;
  launcher обнаружил действующий прежний Chasm и вернул another_chasm_running
  до запуска модели/Chasm. Чужие процессы не останавливались.

## Не подтверждено

Реальная генерация и восстановление сцены Chasm, время запуска/ответа,
качество памяти Qwen, работа с реальным Valheim binding и влияние на прежний
MartinVoice ещё не измерены. Пользователь выбрал оставить прежний Chasm работающим
и отложить реальную проверку. Не считать A3 принятым до этих проверок.

## Уточнения архитектуры

GET сцены Chasm не возвращает characterId участников — нужен собственный disk store.
ProfilePaths.resolve выбирает fallback для каждого отсутствующего пути отдельно;
A3 заранее создаёт только новые пустые scene/group-chat хранилища своего профиля,
а обнаруженный legacy fallback блокирует до разбора. Исходные данные не мигрируются.

Schema A2 не меняется; schema1 dialogue-v1.json — отдельный жизненный цикл A3.
Таким образом inspect/backup A2 продолжают работать, его phase описывает bootstrap.
Неизвестная версия любого registry отвергается без сброса.

В pinned Chasm lib.rs:390–488 фоновые игровые петли находятся под
fnv_bridge::in_process_enabled(); значение CHASM_FNV_BRIDGE=0 отключает их.
Desktop apply_default_env (apps/chasm-desktop/src/lib.rs:41) выставляет 1 только
если переменная отсутствует. generate.rs:2770+ в text-режиме не создаёт structured;
dispatch_chasm_world_steps:2603 прекращает работу без structured/actions.
Это основание для выделенного запуска; реальная интеграционная проверка остаётся
обязательной. Другие локальные клиенты/ручные изменения через UI не изолированы ОС.
