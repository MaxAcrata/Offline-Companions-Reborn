# A12 — независимый аудит Codex, цикл 2

Дата: 19.11.2026. Task: A12-I0-I1-DRYRUN. Handoff revision 2.
Developer: MiMo; reviewer: Codex. **Вердикт: READY для I0/I1 offline.**
R1, R2, R3 закрыты. Новых блокирующих замечаний не обнаружено. Это рекомендация по результатам аудита, не разрешение на merge/deploy и не приёмка реального голосового/игрового контура.

## Идентичность

Worktree D:\Projects\Ai-character-A12; ветка codex/a12-unified-voice.
HEAD/base 7d4146091bc6343eaba27795091a2b0be86c2796; изменения не закоммичены.
SHA-256 handoff: df6e758f5fef5c17718eff58cc2e78c0332fc2b31948f88a2be40979db4f4231 — совпадает с .ai-workflow/HANDOFF.md.
11/11 файлов manifest и 48/48 COMBAT reference совпали. Повторная проверка manifest перед записью аудита также успешна. Сдача не STALE.
По сравнению с первой сдачей runtime-исправления ограничены protocol.py. Каталог, router и dry_run.py сохранили прежние хеши. Проверены новые регрессии protocol/CLI и GC-защита в test_integration_cli/test_integration_contract. Существующие martin_ai/MartinVoice, игровые исходники, DLL, BAT не изменены по Git status.

## Закрытие предыдущих замечаний

| ID | Результат независимой проверки |
|---|---|
| R1 HIGH | CLOSED: _parse_json преобразует RecursionError в ProtocolError/malformed_json. JSON глубиной 4000 и 4095 (8001/8191 байт) отклонён, следующий корректный кадр обработан, EOF exit 0. Глобальный recursion limit не повышается. |
| R2 HIGH | CLOSED: строгая проверка Unicode scalar sequence до изменения состояния; _peek не отражает невалидный ID; сериализатор обеспечивает UTF-8-кодируемую строку. High/low surrogates в ID, каждом поле session и других строковых полях безопасно отклонены. Корректная команда после повреждённого кадра допускается, что также проверяет сохранение прежней сессии. |
| R3 MEDIUM | CLOSED: version обязан быть int, исключая bool. Для session_state и utterance значения 1.0, true, false, '1', null отклонены как invalid_schema; тесты корректной версии 1 и неподдерживаемой целой 2 прошли. |

Независимые subprocess-пробы не используют хелперы тестов MiMo: argv list, shell=False, бинарный UTF-8 ввод/вывод. Всего 30 сценариев; каждый содержит корректную сессию, ошибочный кадр и последующую корректную команду. Во всех случаях exit=0, ровно 3 ответа, ожидаемый код отказа, последний route=command_candidate, stderr пуст.

## Независимые автоматические проверки

Существующее окружение D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts; cwd A12\MartinAI; PYTHONPATH=A12\MartinAI, PYTHONDONTWRITEBYTECODE=1.

| Команда / проверка | Результат |
|---|---|
| python.exe -m pytest -q | exit 0; **1007 passed in 42.63s**; failed/skipped=0 |
| ruff.exe check martin_ai martin_integration tests | exit 0 |
| ruff.exe format --check martin_ai martin_integration tests | exit 0; 69 files already formatted |
| bandit.exe -q -r martin_ai martin_integration | exit 0 |
| git diff --check | exit 0; предупреждения LF/CRLF в workflow |
| Независимые R1–R3 subprocess-пробы | 30/30 успешно |
| Handoff / manifest / COMBAT source hashes | совпали; 11/11 и 48/48 |

GC guard: автоматический GC временно отключается только в тестовых subprocess-хелперах, прежнее enabled-состояние восстанавливается в finally. Runtime не менялся. Независимый полный прогон прошёл без Tcl/Tk-краша; причинность старого сбоя и гарантированная воспроизводимость во всех расписаниях потоков отдельно не доказаны, минидампы в этом аудите не анализировались.

## Неблокирующее замечание L1 — LOW: неполный список артефактов сдачи

MartinAI/chasm/A12_MIMO_HANDOFF_RU.md:93 утверждает, что затронуты только перечисленные разрешённые области. Фактический Git status дополнительно содержит девять untracked файлов в корне worktree:
_col_dir.txt, _col_exp.txt, _collected.txt, _pytest_none.txt, _pytest_out.txt, _pytest_out2.txt, _pytest_r1only.txt, _pytest_v2.txt, _pytest_verbose.txt.
Они отсутствуют в списке сдачи/manifest. Это не дефект маршрутизации и не делает замороженный source manifest устаревшим. Перед подготовкой коммита согласовать обращение с диагностическими артефактами и перечислить их отдельно; не включать автоматически через git add . Содержимое этих логов в данном аудите не анализировалось; не утверждается, кто их создал. Reviewer их не удалял и не менял.

## Границы готовности

Подтверждена offline-часть I0/I1: каталог 7 действий/14 фраз, JSON Lines, fail-closed маршрутизация, ноль реальных downstream и executed=false. I2–I5 не приняты. Ни один аппаратный STT, реальное озвучивание, IPC-аутентификация или игровой dispatch этим результатом не доказаны.
Сохраняются ранее описанные ограничения: lifetime dedupe capacity=256; строковая тестовая session_epoch; claimed origin/addressed; будущая production-интеграция требует отдельной проверки. Хеши COMBAT исходников не доказывают версию DLL, загруженную игрой.
Не запускались штатные GUI, Chasm, Whisper/Piper, Valheim, микрофон, внешние API и игровые команды. Пользовательские секреты/настройки/память не читались. Зависимости не устанавливались. Исходники и тесты reviewer не исправлял. Commit/push/merge/deploy не выполнялись.

Workflow: review_cycle=2/3, stage=awaiting_user, last_verdict=READY. Следующее решение — за пользователем; MiMo на новый этап автоматически не запускается.

---

## История: аудит цикла 1

# A12 — независимый аудит Codex, цикл 1

Дата: 19.11.2026. Task: A12-I0-I1-DRYRUN. Developer: MiMo; reviewer: Codex.
**Вердикт: NOT READY.** Требуются исправления устойчивости входного протокола. Это аудит только I0/I1 offline, не приёмка объединённого голосового приложения.

## Идентичность сдачи

Worktree: D:\Projects\Ai-character-A12. Ветка codex/a12-unified-voice.
HEAD/base: 7d4146091bc6343eaba27795091a2b0be86c2796.
Handoff revision 1, SHA-256 A12_MIMO_HANDOFF_RU.md:
dcc5e84d9b640f6433f92356fb1ec979c94f36300853c11a95e2b17fb6fe5240.
Все 11 хешей исходников/тестов/контракта из handoff совпали. Все 48 хешей COMBAT reference из A7_COMBAT_COMPAT.json совпали. Сдача не STALE. Каталог из 7 действий/14 фраз, нормализация и подтверждения стоек сверены непосредственно с text_commands.py и combat_modes.py reference.
По Git status изменения ограничены workflow и новыми файлами A12; существующие martin_ai, MartinVoice, DLL, BAT, src/tools не менялись.

## Замечания

### R1 — HIGH: вложенный JSON завершает весь CLI вместо безопасного rejected

Файл: MartinAI/martin_integration/protocol.py:140–144 (_parse_json).
json.loads может выбросить RecursionError, который не преобразуется в ProtocolError. Router ловит только ProtocolError, поэтому CLI завершается и следующие строки не обрабатываются.
Независимая репродукция через subprocess [sys.executable, '-m', 'martin_integration.dry_run'], shell=False:

```python
bad = '[' * 4000 + '0' + ']' * 4000  # 8001 байт, меньше MAX_FRAME_BYTES=8192
stdin = bad + '\n' + json.dumps(valid_session_state) + '\n'
```

Фактически: exit=1, stdout=0 строк, stderr: RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string.
Ожидается один безопасный rejected на повреждённый кадр и session_ack на следующий корректный кадр, exit=0 при EOF. Исправление: ограничить вложенность и/или безопасно преобразовать RecursionError при разборе JSON в ошибку протокола; добавить CLI-регрессию с последующим корректным кадром. Не повышать глобальный recursion limit.

### R2 — HIGH: escaped surrogate в ID/сессии приводит к UnicodeEncodeError

Файлы: MartinAI/martin_integration/protocol.py:168–177 (_require_nonempty_str), :337–339 (to_json_line); MartinAI/martin_integration/dry_run.py:85.
JSON с ASCII-последовательностью \\ud800 является корректно доставленным UTF-8 кадром, но json.loads создаёт Python-строку с одиночным surrogate. Проверка строки допускает её, результат отражает этот ID/сессию, ensure_ascii=False и строгий UTF-8 stdout вызывают UnicodeEncodeError.
Репродукции (только вымышленные данные):

```python
# После корректного session_state:
bad = dict(valid_utterance, utterance_id='\ud800')
# Либо первый session_state с session.world_uid='\ud800'.
wire = json.dumps(bad) + '\n'  # ensure_ascii=True по умолчанию
```

Фактически: utterance-кадр размером 372 байта → exit=1; выводится только предыдущий session_ack, последующий корректный кадр потерян. Для первого session_state с таким world_uid тоже exit=1. Ошибка: UnicodeEncodeError: 'utf-8' codec can't encode character '\\ud800' ... surrogates not allowed.
Ожидается безопасный отказ и продолжение потока. Исправление: проверять Unicode scalar validity до изменения состояния; исключить отражение невалидного ID через _peek/ProtocolError, поскольку простая проверка ID с последующим echo того же ID не решает сбой. Выходной сериализатор также должен гарантировать кодируемый UTF-8. Добавить end-to-end тесты одиночных high/low surrogates в utterance_id и каждом поле session с последующим корректным кадром.

### R3 — MEDIUM: version=1.0 принимается вопреки строгой схеме типов

Файл: MartinAI/martin_integration/protocol.py:225–226.
Проверяется bool и равенство, но не целочисленный тип: в Python 1.0 == 1. Независимый CLI-тест корректного session_state с version=1.0 вернул session_ack ok=true. Задание требует строгой схемы/type validation; остальные числовые поля уже отклоняют неверный тип.
Исправление: требовать int, исключая bool, затем проверять номер версии. Тестировать session_state и utterance с 1.0, true, '1', null и корректным 1. Вердикт ошибочного кадра должен быть безопасным и документированным.

## Что подтверждено

- Только stdlib, нейтральный пакет, без импортов martin_ai/martin_voice или downstream Bridge/LLM/audio/network в новых исходниках.
- Dry-run всегда executed=false; реального dispatch и фиктивных квитанций нет.
- Точные команды рассматриваются до memory busy; выключенный командный канал блокирует команду без fallback в диалог.
- RU/quality/origin/session/generation fences и replay registry присутствуют; model/tool-origin не получает командный маршрут.
- Food/Ore остаются планируемыми, не маршрутизируются. Семантика стоек не объявляется доказательством атаки.

## Независимые проверки

Рабочий каталог D:\Projects\Ai-character-A12\MartinAI; инструменты из существующего MartinVoice\.venv\Scripts. PYTHONPATH указывает только на A12/MartinAI; PYTHONDONTWRITEBYTECODE=1. Новые зависимости не устанавливались.

| Проверка | Результат |
|---|---|
| python.exe -m pytest -q | exit 0; 959 passed in 39.61s; failed/skipped=0 |
| ruff.exe check martin_ai martin_integration tests | exit 0 |
| ruff.exe format --check martin_ai martin_integration tests | exit 0; 69 files already formatted |
| bandit.exe -q -r martin_ai martin_integration | exit 0 |
| git diff --check | exit 0; только предупреждения LF/CRLF |
| SHA-256 handoff/manifest/reference | handoff совпал; 11/11 и 48/48 совпали |
| Дополнительные subprocess-пробы | R1/R2: воспроизводимые exit 1; R3: ошибочный ok=true |

Дополнительные пробы выполнены кодом stdin без создания repro-файлов и без изменения тестов MiMo. Успешный общий pytest не покрывает найденные случаи. Исходники, тесты и handoff разработчика в ходе аудита не исправлялись.

## Ограничения и последующая работа

- Лимит dedupe=256 является общим за время жизни Router: после заполнения все новые ID отклоняются, даже после нового generation. Это явно задокументированный fail-closed выбор offline-контракта, не дополнительный блокер I0/I1; перед постоянным worker нужен согласованный lifecycle/reset без возможности replay.
- Строковый session_epoch и claimed origin/addressed — тестовая модель. Преобразование настоящего Bridge epoch и доверенный IPC должны проверяться отдельно при подключении реального worker.
- Не запускались штатные GUI/Chasm/Valheim/микрофон/Piper/OpenAI, не выполнялись игровые команды. Реальный один STT, озвучивание и безопасность игрового dispatch этим аудитом не доказаны. I2–I5 не реализованы и не принимаются.
- Source hashes не доказывают, какой DLL загружен игрой. Пользовательские ключи, конфиги и память не читались.

Следующий шаг: MiMo исправляет R1–R3 в разрешённых исходниках, добавляет регрессионные тесты, повторяет полный набор проверок, сдаёт handoff revision 2 с новыми хешами и останавливает правки для повторного аудита. Commit/merge/deploy не выполнялись.
