# A1 — проверенные контракты Chasm для постоянного диалога

База движка: D:/Projects/chasm-readonly, d740b9742869e436576d93180f7b5886afdfa9db.
Аудит исходников, без подключения к активному runtime. Исполнение/диалог на A1/A2 не включается.

## Идентичность и хранение

- characterId — basename PNG: Martin.png → Martin (ui/journals.rs).
- Участник npc:martin в chasm_text — виртуальная консольная идентичность, а не
  bound companion_id. Нужен namespace(world_uid, companion_id). Session epoch
  изменяется при новых сессиях и не годится для постоянного ключа.
- profiles.rs:350 content_root использует profiles/<id>, если профиль существует;
  иначе падает обратно к общему data_root. Поэтому A2 требует присутствия профиля
  и matching profile.id и создаёт отдельный home/profile для каждой identity.
- journal_store и skills_store лежат в content_root/headless/{journals,skills}.json.
  Разделение только chat/group ID не изолирует дневники по мирам.
- Ни имя Martin, ни переданные вручную ID не доказывают реальную привязку: это
  обязанность A3 с проверками health/state до и после генерации.

## Точные маршруты для будущих A3/A4

| Метод и путь | Подтверждённый контракт | Ограничение |
|---|---|---|
| GET /health | ok + data_root | Для A3 сверить data_root выбранного home, не только доступность порта |
| POST /api/headless/v1/live-chats | Создаёт сцену/сегмент/присутствие | Нужны собственные ID, без автоматических повторов |
| GET /api/headless/v1/live-chats/:id | Возвращает map_live_chat; отсутствие — ошибка/not found | A3 обязан проверить владельца/участников; не слепо принимать наличие ID |
| POST .../:id/presence | Присутствие и characterId | Не является реальным свидетельством событий Valheim |
| POST .../:id/generate | message, participantId, forceCharacterId, forceParticipantId, responseFormat, extraContext, actionBookScopes | Будущий режим только text и scopes=[]; текст не исполнительный результат |
| GET /api/ui/v1/journals | characters[{characterId,characterName,entries}], lastPassAt?, passInFlight | Read-only; выбрать только owner собственного профиля |
| GET /api/ui/v1/skills | owners, settings, lastPassAt?, passInFlight | Не запрашивать/менять произвольный UI API |
| POST /api/game/v1/reflect | status=started/already_running | Фоновая цепочка: relationships → journal → creator; не квитанция завершения |

Подтверждения: chasm-web/src/lib.rs:538+, generate.rs:69, ui.rs:172,
ui/journals.rs:20–45, ui/skills.rs:78, gamemaster.rs:34–89, journal.rs:109–130.
Файлы Chasm не изменяются. В A2 HTTP-клиент этих маршрутов ещё не реализуется.

## Память и рефлексия: ограничения для следующего этапа

По поиску read_journals в закреплённом исходнике чтение найдено в journal,
skill_creator и UI; прямое включение журнала в headless generate не подтверждено.
Поэтому A3/A4 должны проверить влияние дневника на prompt. Если его нет,
планируется ограниченный исторический extraContext своего owner, не правка движка
и не вставка всего архива. Это решение совместимо с нынешним extraContext,
но его реализация и проверка качества вне A2.

passInFlight=false без новой отметки/записи не доказывает успешную рефлексию.
Отличить отсутствие материала от ошибки по одному ответу reflect невозможно.
Нужно проверять прирост/метаданные дневника и явно показывать неподтверждённый
исход, не повторять генерации и не сбрасывать watermark. Создание навыка не
гарантировано после одной записи; creator управляет отдельным курсором.

## Закрытые исполнительные пути

Chasm skill_executor.rs:261 создаёт намерение и witness.rs:1096 пишет
NVBRIDGE_REACTION_V1 в control/reactions. Это не MartinBridge API.
A2 не создаёт потребителя, не запускает движок, не включает execution и не
открывает игровой транспорт. Отсутствие исполнения A2 обеспечено отсутствием
процессов/сетевых операций в новом коде, а не надеждой на поведение LLM.

На A3 отдельно подтвердить все фоновые контуры запущенного Chasm: A2 готовит
safe settings, но не является sandbox для любого внешнего клиента Chasm UI.
Переход на cloud/execution должен давать отказ, а не изменение чужих настроек.
Аутентификация/владелец реального NPC и изоляция действующего сервера остаются
проверками A3; A1 не выдаёт подготовленный home за подключённый игровой профиль.

Вывод A1: контрактов достаточно для A2-изоляции хранилища без правок движка.
A3/A4 имеют явные проверки памяти/асинхронного результата; оснований обходить
старый manifest или менять DLL нет. Save/load и события игры остаются вне A.
