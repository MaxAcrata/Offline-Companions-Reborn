# A12-I0-I1-DRYRUN — сдача MiMo (handoff, revision 2)

Дата: 19.11.2026. Developer: MiMo. Reviewer: Codex (независимый аудит после
`awaiting_review`). Ручной режим. Код после этой сдачи заморожен.

Это **revision 2** — ответ на аудит Codex цикл 1 (`A12_CODEX_AUDIT_RU.md`,
вердикт NOT READY): исправлены R1–R3, добавлены регрессионные тесты, повторены
проверки. Review cycle остаётся 1 (его ведёт reviewer).

## Идентичность

| Параметр | Значение |
|---|---|
| Task ID | `A12-I0-I1-DRYRUN` |
| Ветка | `codex/a12-unified-voice` |
| Base commit | `7d4146091bc6343eaba27795091a2b0be86c2796` |
| HEAD на момент сдачи | `7d4146091bc6343eaba27795091a2b0be86c2796` (изменения не закоммичены) |
| Writable checkout | `D:\Projects\Ai-character-A12` (только он) |
| COMBAT reference | `2b4493522f95b5f572463f2abfbe8ddacbbd1724` (READ ONLY) |
| Handoff revision | 2 |
| Review cycle | 1 (не тронут; ведёт reviewer) |

## Ответ на замечания аудита цикл 1

### R1 — HIGH: вложенный JSON завершал весь CLI (RecursionError) — **fixed**

- **Причина:** `_parse_json` не преобразовывал `RecursionError` из `json.loads`
  в `ProtocolError`; необработанное исключение убивало процесс (exit 1, 0 строк
  вывода).
- **Исправление:** `MartinAI/martin_integration/protocol.py` — `_parse_json`
  ловит `RecursionError` наравне с `json.JSONDecodeError`/`ValueError` и
  возбуждает `ProtocolError(REASON_MALFORMED_JSON)`. Глобальный recursion
  limit **не** изменялся. Дополнительно ограничен учёт размера кадра
  (`frame_bytes_too_large` использует `surrogatepass`, чтобы сама проверка
  размера не могла упасть на не-скалярной строке).
- **Доказательства:** репродукция из аудита (8001-байтный `'['*4000+'0'+']'*4000`
  + корректный `session_state`) → exit 0, вывод: `rejected/malformed_json`,
  затем `session_ack ok=true`. Тесты:
  `test_integration_protocol.py::test_r1_deeply_nested_json_is_safe_rejected`,
  `::test_r1_nested_json_does_not_touch_recursion_limit`,
  `test_integration_cli.py::test_r1_cli_nested_json_safe_rejected_then_continues`.

### R2 — HIGH: lone surrogate в ID/сессии рушил UTF-8 stdout — **fixed**

- **Причина:** escaped `\ud800` проходил проверку строки; результат отражал
  невалидный ID/поля сессии, `ensure_ascii=False` + строгий UTF-8 stdout
  давали `UnicodeEncodeError` (exit 1).
- **Исправление:** `protocol.py` — `_is_scalar_string` (строгая кодировка в
  UTF-8) проверяется в `_require_str` **до** изменения состояния; `_peek`
  не возвращает не-скалярный `utterance_id` (через `ProtocolError` он не
  отражается); `to_json_line` гарантирует кодируемый результат (fallback на
  `ensure_ascii=True`). Состояние роутера не мутирует до валидации.
- **Доказательства:** репродукция из аудита (utterance с `utterance_id='\ud800'`
  и `session_state` с `world_uid='\ud800'`) → exit 0, `rejected/invalid_encoding`,
  `utterance_id=null`, следующий корректный кадр обрабатывается. Тесты:
  `test_r2_surrogate_in_utterance_id_rejected`, `test_r2_surrogate_in_session_fields_rejected`
  (каждое поле session × high/low surrogate), `test_r2_surrogate_in_other_string_fields_rejected`,
  `test_r2_to_json_line_always_encodable`, CLI-регрессии
  `test_r2_cli_surrogate_utterance_id_rejected_then_continues`,
  `test_r2_cli_surrogate_session_field_rejected_then_continues`
  (с последующим корректным кадром).

### R3 — MEDIUM: version=1.0 принимался как 1 — **fixed**

- **Причина:** проверка `1.0 == 1` в Python пропускала float/bool.
- **Исправление:** `protocol.py` — `version` обязан быть точным `int`
  (bool и float отклоняются как `invalid_schema`), затем проверяется номер
  версии (`unsupported_version` для другого целого).
- **Доказательства:** репродукция из аудита (`session_state` с `version=1.0`)
  → `session_ack ok=false reason=invalid_schema`. Тесты (оба типа кадров):
  `test_r3_version_must_be_exact_int` (1.0, true, false, '1', null),
  `test_r3_wrong_integer_version_is_unsupported` (2),
  `test_r3_correct_version_1_accepted` (1),
  CLI-регрессия `test_r3_cli_version_type_errors_rejected_then_continues`.

### Зафиксированный побочный сбой (не замечание аудита, устранён в этой сдаче)

При повторении проверок `python -m pytest -q` детерминированно падал процесс
(`STATUS_BREAKPOINT 0x80000003`) в **tcl86t.dll** (подтверждено разбором
минидампов WER). Причина: GC, запущенный во вспомогательном reader-потоке
`subprocess.communicate`, трогал Tcl/Tk-объекты, оставшиеся от существующих
невидимых Tk-тестов (`tests/test_gui_clipboard.py`); Tcl assert срабатывает
при визите такого объекта вне своего потока. Сбой усиливался добавлением
новых тестов (сдвиг GC-тайминга) и не зависел от содержимого R1–R3.
Устранено **в разрешённых файлах тестов**: вокруг `subprocess.run` в
`test_integration_cli.run_cli` и `test_integration_contract._guarded_subprocess_run`
автоматический GC временно отключается (локально, только на время вызова
дочернего процесса). Проверено: `pytest tests` проходит детерминированно;
`--ignore=tests/test_gui_clipboard.py` также проходит без защиты.

## Изменённые/новые пути

Только разрешённые области: `MartinAI/martin_integration/`,
`MartinAI/tests/test_integration_*`, документы A12 в `MartinAI/chasm/`,
состояние `.ai-workflow/`. Существующие `martin_ai/`, `MartinVoice/`,
MartinBridge, OCRS, `src/`, `tools/`, DLL, BAT и GUI-пайплайны **не тронуты**.

**Пакет `MartinAI/martin_integration/` (stdlib only):**

| Файл | SHA-256 | Изменён в rev 2 |
|---|---|---|
| `__init__.py` | `4ae792e2b139fbe5d32ffc5dcdcc7c9ad36ec4bef35fe93205dc5bd2fdad6190` | нет |
| `catalog.py` | `3ad053071d8c683f61c853ce866b5932f2a2006468a819366a7e71f83ef8d289` | нет |
| `protocol.py` | `d3323402e597773c36d8fe5a11ae7f565519a37f39587d10efbad44e91af3397` | **да (R1–R3)** |
| `router.py` | `85984b11739b535a22bd7135809a9c9f77f658b4a72a2096af3685c046381247` | нет |
| `dry_run.py` | `2bc195c4d684dd2aaef7b3acf2411c19274067edab4d605e94ca3e9181fcb297` | нет |

**Тесты `MartinAI/tests/` (фикстуры с вымышленными данными):**

| Файл | SHA-256 | Изменён в rev 2 |
|---|---|---|
| `test_integration_catalog.py` | `75923a7ce6208d7a7a844f2527d270905329ee03d476e9b6a8db16f9ae7c2850` | нет |
| `test_integration_protocol.py` | `f2ee78e3a3fa92f102309fde734ccd3b369ba46fe7d94842e3a01f882cb80b8e` | **да (R1–R3)** |
| `test_integration_router.py` | `e3236731cb9c14e2672ebee9126dda7c288787f9175367a86c0f3719540fcd2a` | нет |
| `test_integration_cli.py` | `0002b5950418479095de426c7e42c2865cc6cc59d8e9b841d534b673e306ad25` | **да (R1–R3 + GC-guard)** |
| `test_integration_contract.py` | `0d832e60787f75d42d6c42cceffd524fb60c248151c19a9e20e148cad13a0dbf` | **да (GC-guard)** |

**Документы A12 в `MartinAI/chasm/`:**

| Файл | SHA-256 | Изменён в rev 2 |
|---|---|---|
| `A12_CONTRACT_RU.md` | `6c5dc8ae67a40a242fcad876daba106e107f442430ebaadc4280db9e46d8ec2a` | **да (жёсткость границы)** |

## API и каталог

Без изменений с revision 1 (см. `A12_CONTRACT_RU.md`, зафиксирован выше):
`martin_integration.catalog` (CATALOG_VERSION=1, 7 действий / 14 фраз),
`martin_integration.protocol` (JSON Lines, PROTOCOL_VERSION=1, лимиты,
строгие типы, UTF-8-безопасный вывод), `martin_integration.router`
(classify → resolve → execute; dry_run=true, executed=false), CLI
`python -m martin_integration.dry_run`.

## Пример CLI (воспроизводимый)

```powershell
$bin = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts'
$env:PYTHONPATH = 'D:\Projects\Ai-character-A12\MartinAI'
Get-Content example.jsonl | & "$bin\python.exe" -m martin_integration.dry_run
```

Пример из revision 1 остаётся валидным; дополнительные кадры аудита:

```text
вход:  "["*4000+"0"+"]"*4000                      → rejected/malformed_json
вход:  session_state (корректный)                 → session_ack ok=true
вход:  utterance_id="\ud800" (escaped на wire)    → rejected/invalid_encoding, utterance_id=null
вход:  version=1.0 (session_state)                → session_ack ok=false/invalid_schema
вход:  любой корректный кадр после                → обрабатывается штатно
```

## Фактические проверки (существующее окружение, без install)

Из `D:\Projects\Ai-character-A12\MartinAI`, `$bin = 'D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts'`,
`PYTHONPATH='D:\Projects\Ai-character-A12\MartinAI'`, `PYTHONDONTWRITEBYTECODE=1`:

| Команда | Exit | Результат |
|---|---|---|
| `& "$bin\python.exe" -m pytest -q` | 0 | **1007 passed, 0 failed, 0 skipped** (49.8 s) |
| `& "$bin\ruff.exe" check martin_ai martin_integration tests` | 0 | All checks passed! |
| `& "$bin\ruff.exe" format --check martin_ai martin_integration tests` | 0 | 69 files already formatted |
| `& "$bin\bandit.exe" -q -r martin_ai martin_integration` | 0 | без замечаний |
| `git diff --check` | 0 | без ошибок whitespace (2 предупреждения LF/CRLF о заранее изменённых `.ai-workflow/*`) |

Состав прогона: база **767** существующих MartinAI-тестов + **240** текущих
`test_integration_*` (было 192 в сдаче 1; в revision 2 добавлены регрессии
R1–R3 и убраны два необязательных параметра version, итог 1007 = 767 + 240).
Результаты Codex по сдаче 1 (959 passed, 11/11 и 48/48 хешей) подтверждены и
**не заменяют** этот новый прогон.

Покрытие новых регрессий (аудит требовал): глубокая вложенность → безопасный
rejected + продолжение + exit 0 на EOF, без повышения recursion limit; high/low
surrogate в `utterance_id` и в каждом поле `session` с последующим корректным
кадром (CLI end-to-end), невалидный ID не отражается; `version` 1.0 / true /
'1' / null → `invalid_schema` для обоих типов кадров, корректный `1` принят,
`2` → `unsupported_version`.

## Ограничения (явно)

- Это **только READY к аудиту I0/I1 offline**. Это не полная интеграция A12,
  не рабочий голосовой контур и не аппаратная проверка одного STT.
- Dry-run тесты на расшифровку фикстур не доказывают реальное распознавание
  речи: запись/Whisper/Piper/микрофон не подключались.
- `origin: "stt"` в кадре — значение фикстуры, не аутентификация; production
  origin должен ехать на owned IPC-канале (отложенная seam, I2+).
- Source hashes `A7_COMBAT_COMPAT.json` доказывают только исходники reference;
  загруженная версия игрового DLL ими не проверялась.
- Аппаратные/игровые приёмки не выполнялись (пользователь параллельно
  проверяет A10 в рабочем Ai-character, который этим заданием не затрагивался).
- `start.md` (`D:\Projects\AI-Agent-Control`) — исторический справочник; его
  команды запуска/остановки/удаления/отката не выполнялись.
- Пользовательские `config.json`/`Bridge.cfg`, vault/API-ключи и реальные
  `.chasm-memory*` других worktree не читались. Симлинков/junction не создавалось.
- Не выполнялись install/download/commit/push/merge/deploy; ничего не удалялось.
  Субагенты не запускались, само-аппрув не проводился.
- Лимит dedupe=256 и «строковый» session_epoch/origin/addressed остаются как
  в сдаче 1 — это явно задокументированные fail-closed решения offline-контракта,
  не блокеры I0/I1 (отмечено и в аудите; архитектура не расширялась).
- Побочный краш Tcl/Tk+GC устранён отключением автоматического GC вокруг
  `subprocess.run` **в тестовых хелперах**; это не runtime-модуль и не
  изменение существующих Tk-тестов. Если reviewer потребует иного решения
  (например, изоляцию Tk-тестов), — это отдельное изменение вне текущего scope.

## Не реализовано (I2–I5, требуют отдельного разрешения)

- **I2** — единое озвучивание: один Piper/PlaybackArbiter, инъекция
  speech-interface в memory worker, отмена устаревших jobs.
- **I3** — реальный dispatch 7 действий через прежний COMBAT transport
  (только по явному включению командного канала; квитанции/подтверждения
  стоек без изменений, `execution_verified` остаётся false).
- **I4** — локальный боевой сигнал COMBAT_STARTED и телеметрия (TTL/cooldown).
- **I5** — совместная приёмка: hardware-чек-лист, контрольные WAV, baseline
  latency, независимый аудит diff и отдельное разрешение на commit/merge/deploy.

## Готовность

Готово к повторному независимому аудиту Codex (I0/I1 offline, цикл 2/3).
Review cycle остаётся 1 — его изменяет только reviewer. После этой сдачи код
заморожен; правки — только по результатам аудита. Commit/merge/deploy не
выполнялись.
