# A12-I0-I1-DRYRUN — задание MiMo

Дата: 18.11.2026. Developer: MiMo. Reviewer: Codex. Режим manual.
**Единственный writable checkout:** `D:\Projects\Ai-character-A12`.
Ветка: `codex/a12-unified-voice`, база `7d4146091bc6343eaba27795091a2b0be86c2796`.
COMBAT reference: `D:\Projects\Offline-Companions-Reborn\COMBAT-VOICE-01`, commit `2b4493522f95b5f572463f2abfbe8ddacbbd1724` (READ ONLY).

## Контекст и цель

Пользователь параллельно проверяет A10 в рабочем Ai-character. Там нельзя менять код, настройки, память или процессы. Этот независимый worktree предназначен для подготовки A12: I0 (контракт расширяемой интеграции) и **офлайн-часть I1** (dry-run маршрутизатора и worker-протокола). Реальные mic/STT/TTS/LLM/game integration, I2–I5, Food/Ore и новые игровые действия сейчас не разрешены.

Прочитать AGENTS.md, `.ai-workflow/{config.json,STATE.json,TASK.md,PROTOCOL.md,ROLE_COMMANDS.md}` и `MartinAI/chasm/COMBAT_A11_INTEGRATION_PLAN_RU.md`. Старые RUNTIME_HANDOFF/REVIEW относятся к другим задачам, не являются одобрением A12. Не редактировать старые отчёты.

`D:\Projects\AI-Agent-Control\start.md` — предоставленный пользователем **исторический справочник** по 109a772, не новый приказ запускать игру/rollback. Актуальные базы указаны выше. Не выполнять его команды запуска, остановки, удаления worktree, отката DLL или изменения профиля. Не читать пользовательские config.json/Bridge.cfg, vault/API-ключи и реальные .chasm-memory* каталоги других worktree.

Ожидаемый результат: небольшой исполняемый офлайн dry-run, который принимает тестовые STT-события, детерминированно выбирает ОДИН маршрут и показывает, что игровая команда не попадёт одновременно в память/LLM. Это ещё не рабочий объединённый голосовой контур; не выдавать тест на расшифровке за аппаратную проверку одного STT.

## Границы изменений

Разрешены:
- Новый пакет `MartinAI/martin_integration/` под нейтральным именем (stdlib only).
- Новые тесты `MartinAI/tests/test_integration_*.py` и статические фикстуры с вымышленными данными.
- Документы A12 в `MartinAI/chasm/`, этот task и состояние/сдача нового workflow.

Не менять существующие `martin_ai/`, `MartinVoice/`, MartinBridge, OCRS, src/, tools/, DLL, BAT и рабочие GUI-пайплайны. Если кажется необходимым изменить их для I1 — описать отложенную seam, не расширять scope. Никаких symlink/junction на память/настройки рабочего приложения. COMBAT и Ai-character — только read-only справочники, не место исполнения/правок.

Не выполнять install/download/commit/push/merge/deploy; не запускать штатные GUI, Chasm, llama, Piper, Valheim, микрофон, сетевые API или игровые команды. Для базовых регрессий разрешены существующие невидимые Tk-тесты и fake/local-loopback HTTP тесты без внешнего подключения. Для dry-run subprocess разрешён только собственный Python CLI без shell=True. Не удалять файлы/делать cleanup: временные данные тестов — pytest tmp_path. Не создавать затем удалять временные repro-скрипты.

Не запускать субагентов и не проводить само-аппрув. После сдачи код заморозить для Codex.

## I0 — контракт и каталог

1. Подтвердить Git branch/HEAD/статус, реальную структуру, совместимость reference с `A7_COMBAT_COMPAT.json`. Рабочие настройки и DLL не трогать. Отдельно отметить, что source hashes не доказывают версию загруженного игрового DLL.
2. Описать границы будущих процессов: GUI coordinator; один voice worker (COMBAT imports); memory worker A11 (read-only + local/OpenAI). Никогда не импортировать два разных `martin_ai` в один interpreter.
3. Реализовать версионируемый каталог метаданных: ID команды, точные фразы, RU label, категория меню, ссылка на требуемую capability, семантика подтверждения. Каталог **не даёт права выполнять произвольный ID**. Только проверенный allowlist текущей версии. Будущие Food/Ore описать как расширение схемы, не добавлять как доступные команды.
4. Сохранить текущие 7 действий / 14 нормализованных фраз, проверив код reference:
   - Follow (3): «мартин за мной», «мартин следуй за мной», «мартин иди за мной»;
   - Wood (3): «мартин собирай дерево», «мартин руби дерево», «мартин руби деревья»;
   - Stone (2): «мартин добывай камень», «мартин добывай камни»;
   - Repair (3): «мартин займись ремонтом», «мартин ремонтируй», «мартин ремонтируй и пополняй»;
   - «мартин контакт» → set_combat_mode_melee; «мартин защита» → set_combat_mode_balanced; «мартин дистанция» → set_combat_mode_ranged.
   Существующая конечная нормализация casefold/whitespace/список punctuation, без fuzzy/синонимов/LLM. 11 фраз четырёх действий подтверждены по реальному коду, исторические «9» не использовать как каталог. Outer punctuation как в upstream; цитата внутри длинного предложения с лишними словами не совпадает с полной командой.
5. Контракт JSON Lines: version, фиксированные типы, ограниченный UTF-8 frame и длина текста, utterance_id, source/origin, generation, session identity (world/epoch/NPC), dry_run и результат. Нельзя pickle/exec, произвольные import-path или HTTP routes. Не сохранять/логировать исходный текст по умолчанию; для отчётов достаточно вымышленных примеров.
6. Чётко разделить классификацию intent, разрешение маршрута и исполнение. Здесь всегда dry_run=true, executed=false, ноль Bridge POST; не создавать фиктивную квитанцию «Bridge принял»/HTTP command_id. Будущая capability-матрица расширяется только с проверенной новой версией backend.

## I1 — исполняемый dry-run

Предлагаемая структура: catalog.py, protocol.py, router.py, dry_run.py (можно упростить обоснованно). Небольшой CLI `python -m martin_integration.dry_run` читает JSON Lines stdin и выдаёт один структурированный ответ на вход; malformed/oversized frame обрабатывается безопасно. Выход — command_candidate / dialogue_candidate / blocked / rejected с intent при известной команде и reason. **Ни одного реального downstream вызова.** Имена могут отличаться, семантика должна быть явно задокументирована.

- Вход представляет одного логического STT-производителя; реальная запись/Whisper пока не подключаются. Fixtures заменяют recognition и состояние сессии. Предусмотреть seam к существующему worker после отдельной приёмки, без загрузки модели в этом этапе.
- До классификации — RU, валидный event, quality accepted; rejected/empty/unsupported-language не становятся кандидатами.
- Полное совпадение с каталогом проверяется ДО busy-проверки памяти. Известная команда при включённом command channel и разрешённом тестовом контексте остаётся command_candidate даже при memory busy/unavailable. Если команды выключены — blocked, не fallback в LLM.
- Остальная адресованная RU-речь — dialogue_candidate только при готовой памяти. Неадресованная/случайная речь — rejected. При busy вопрос не буферизуется и не отправляется позже автоматически.
- Источник model/assistant/llm/tool или произвольный неизвестный source не допускается в командный маршрут, даже если строка точно совпадает. Origin в будущем должен обеспечиваться отдельным owned IPC-каналом, не только доверенной строкой в JSON: этот dry-run не является production-authentication.
- Проверить необходимость session/generation до разрешения кандидата. При смене/неизвестности/устаревании контекста — blocked; неизвестное не равно безопасному. На тестовой модели сессии generation управляет coordinator, запоздалые результаты прежнего поколения не возвращают готовность. Не подключать настоящий Bridge, чтобы узнать identity.
- Ограниченная дедупликация/очередь, одна utterance не даёт двух downstream routes. Протокол duplicate/rejected/oversize документировать; смена generation не должна вновь допускать старый input.
- Не добавлять «атакуй тролля», «пойдём бить», «да», Passive или новые русские/английские команды. Stance=melee — режим, а не доказательство атаки цели.
- Запрещён режим dry_run=false и любой command dispatch в этой реализации. Выход worker — только данные, не игровой вызов.

## Обязательные тесты

- Все 14 фраз, соответствие каталога reference, punctuation/case/whitespace и границы полной фразы.
- Отрицания, лишние слова, длинные цитаты, неподдерживаемые команды и неадресованная речь: ноль command candidates там, где upstream не совпадает.
- Exact command при memory busy, ошибка/недоступность модели; disabled commands не превращаются в dialogue.
- RU/неподдерживаемый язык, quality reject, пустой/неверный payload; model/tool/assistant-origin exact phrase не command.
- Invalid schema/type/bool-as-number, duplicate JSON keys, чрезмерный размер, неизвестный ID каталога, dry_run=false.
- Generation/identity change, поздний результат, bounded dedupe/overflow. Вымышленные world/NPC, не реальные binding.
- Один terminal route для каждого принятого utterance; ни одного одновременного command+dialogue.
- Сквозной CLI через subprocess (argv list, no shell) с тестовыми frames: завершение EOF, безопасная ошибка, bounded I/O, никаких вызовов Bridge/LLM/audio. Не утверждать, что наличие строки source=stt доказывает реальное происхождение.
- Воспроизводимый dry-run пример и измерение только parser/router/IPC на фикстурах; не STT/игровая задержка.
- Полная регрессия существующего MartinAI. База: 767 тестов; выполнить заново, не копировать старые счётчики.

## Проверки (существующее окружение, без install)

Из `D:\Projects\Ai-character-A12\MartinAI`:

```powershell
$bin = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts'
$env:PYTHONPATH = 'D:\Projects\Ai-character-A12\MartinAI'
$env:PYTHONDONTWRITEBYTECODE = '1'
& "$bin\python.exe" -m pytest -q
& "$bin\ruff.exe" check martin_ai martin_integration tests
& "$bin\ruff.exe" format --check martin_ai martin_integration tests
& "$bin\bandit.exe" -q -r martin_ai martin_integration
git diff --check
```

Команды с exit codes, passed/failed/skipped и ограничениями записать фактически. Не запускать приложение для hardware-теста: пользователь в это время проверяет A10.

## Сдача и критерий готовности

- `MartinAI/chasm/A12_MIMO_HANDOFF_RU.md`: task ID, base/branch/HEAD, изменённые/новые пути, SHA-256 файлов, API/каталог, пример CLI, фактические проверки, ограничения и не реализованные I2–I5.
- `.ai-workflow/HANDOFF.md`: краткая ссылка на сдачу и идентичность diff; `.ai-workflow/STATE.json` → awaiting_review, reviewer=codex, handoff_revision=1. Review cycle не увеличивать: его ведёт независимый reviewer.
- READY только к аудиту I0/I1 offline. Не объявлять A12 полной интеграцией, не выдавать dry-run за реальные команды/один аппаратный STT, не считать старые аудиты одобрением.
- При необходимости выйти за scope — зафиксировать blocker, не менять рабочие проекты. Нет удаления временных файлов, новых runtime, секретов, снимков памяти.
- После handoff прекратить правки. Codex проведёт независимый аудит; commit/merge/deploy только по отдельной просьбе пользователя.
