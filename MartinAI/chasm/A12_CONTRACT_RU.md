# A12-I0-I1-DRYRUN — контракт интеграции (I0)

Дата: 18.11.2026. Developer: MiMo. Reviewer: Codex. Режим manual.
Ветка `codex/a12-unified-voice`, база `7d4146091bc6343eaba27795091a2b0be86c2796`.
COMBAT reference (READ ONLY): `D:\Projects\Offline-Companions-Reborn\COMBAT-VOICE-01`,
commit `2b4493522f95b5f572463f2abfbe8ddacbbd1724`.

Документ описывает границы и контракт для будущей объединённой интеграции.
Реализованный в этой итерации код — только офлайн dry-run
(`MartinAI/martin_integration/`), без mic/STT/TTS/LLM/game вызовов.

## 1. Проверенные контрольные точки

- Git этого worktree: ветка `codex/a12-unified-voice`, HEAD `7d41460` совпадает
  с базой задания; рабочий статус содержит только файлы workflow и новые файлы
  A12 (см. handoff). Исходники `martin_ai/`, `MartinVoice/`, MartinBridge, OCRS,
  `src/`, `tools/`, DLL, BAT и GUI-пайплайны не изменялись.
- Reference COMBAT: HEAD `2b44935`, ветка `codex/combat-voice-01`, git status
  чистый. Все **48 SHA-256** из `MartinAI/chasm/A7_COMBAT_COMPAT.json`
  совпали с файлами reference (`ok=48 mismatch=0 missing=0`).
- Фразы сверены с реальным кодом reference: `martin_ai/text_commands.py`
  (4 действия / 11 фраз) и `martin_voice/combat_modes.py` (3 фразы стоек).
- База существующих тестов MartinAI до изменений: **767 collected**.
- Важно: совпадение source hashes **не доказывает**, какая версия игрового DLL
  сейчас загружена Valheim. Автоматический capability-probe игровой командой
  не выполнялся и не разрешён.

## 2. Границы будущих процессов

Целевая архитектура (из `COMBAT_A11_INTEGRATION_PLAN_RU.md`, без изменений):

| Процесс | Окружение | Ответственность |
|---|---|---|
| GUI coordinator | A11 | одна панель, переключатели «Игровые команды», generation/сессия |
| Один voice worker | COMBAT imports | PTT → один микрофон → один Whisper → router → команды/диалог/отказ; один Piper |
| Memory worker | A11 | read-only память/факты/дневник; local/OpenAI только текстом; озвучка через voice worker |

**Изоляция пакетов (инвариант):** никогда не импортировать два разных
`martin_ai` в один interpreter. Voice worker должен стартовать отдельным
bootstrap с собственным `sys.path` (COMBAT), не через `-m martin_ai.*` A11.
Общий контракт живёт под нейтральным именем `martin_integration` и не
импортирует ни `martin_ai`, ни `martin_voice` (закреплено тестом
`test_importing_package_never_loads_martin_ai_or_martin_voice`).

Отложенная seam к существующему worker: будущий адаптер преобразует реальные
STT-события и состояние coordinator-а в те же JSON Lines кадры
`utterance` / `session_state`, которые принимает dry-run CLI. Загрузка моделей
в этом этапе не производится.

## 3. Каталог команд (версионируемый)

Реализация: `MartinAI/martin_integration/catalog.py`, `CATALOG_VERSION = 1`.

Каждая запись метаданных: `command_id`, точные нормализованные фразы,
`ru_label`, `menu_category`, `required_capability`, семантика подтверждения.
Каталог **не даёт права выполнять произвольный ID**: маршрутизируется только
проверенный allowlist текущей версии (`ALLOWED_COMMAND_IDS`); неизвестный ID
отклоняется (`unknown_catalog_id`). Будущая capability-матрица расширяется
только вместе с проверенной новой версией backend.

Текущие 7 действий / 14 нормализованных фраз (сверено с reference):

| command_id | фразы | RU label | категория | подтверждение |
|---|---|---|---|---|
| follow_player (3) | «мартин за мной», «мартин следуй за мной», «мартин иди за мной» | Иди за мной | movement | нет |
| gather_wood (3) | «мартин собирай дерево», «мартин руби дерево», «мартин руби деревья» | Собирай дерево | gather | нет |
| gather_stone (2) | «мартин добывай камень», «мартин добывай камни» | Добывай камень | gather | нет |
| repair_restock (3) | «мартин займись ремонтом», «мартин ремонтируй», «мартин ремонтируй и пополняй» | Ремонтируй и пополняй | maintenance | нет |
| set_combat_mode_melee | «мартин контакт» | Ок, атака. | combat_mode | read-back stance_3 |
| set_combat_mode_balanced | «мартин защита» | Ок, защита. | combat_mode | read-back stance_0 |
| set_combat_mode_ranged | «мартин дистанция» | Ок, дистанция. | combat_mode | read-back stance_2 |

- Нормализация — конечная, как в upstream: `casefold` + фиксированный набор
  пунктуации (`,.;:!?…-–—«»„“”‘’"'()[]{}`) в пробелы + `str.split()`.
  Без fuzzy/синонимов/LLM. Внешняя пунктуация («Мартин, за мной!») совпадает;
  цитата внутри длинного предложения с лишними словами — нет. Исторические «9»
  фраз не используются: фактический словарь — 11 + 3.
- Стойки — это **режим**, не доказательство атаки цели. Фраза «Ок, атака.»
  озвучивается только после completed-квитанции с совпавшим read-back стойки;
  `execution_verified` остаётся false. «атакуй тролля», «пойдём бить», «да»,
  Passive и новые RU/EN команды не добавляются.
- Будущие **Food/Ore** описаны как расширение схемы
  (`PLANNED_SCHEMA_EXTENSIONS`, `routable: false`) и НЕ входят в allowlist.

## 4. Контракт JSON Lines

Реализация: `MartinAI/martin_integration/protocol.py`. UTF-8, один JSON-объект
на строку; stdin → stdout. Никаких pickle/exec, произвольных import-path или
HTTP routes в контракте нет.

Ограничения: `MAX_FRAME_BYTES = 8192`, `MAX_TEXT_CHARS = 512`,
`MAX_ID_CHARS = 128`, `PROTOCOL_VERSION = 1`.

**Жёсткость входной границы** (аудит цикл 1, R1–R3):

- Глубоко вложенный JSON (например `'['*4000 + '0' + ']'*4000`, 8001 байт)
  приводит `json.loads` к `RecursionError`; он преобразуется в безопасный
  отказ `malformed_json`, поток продолжает работу, EOF даёт exit 0.
  Глобальный recursion limit **не** повышается.
- Каждое строковое поле должно быть корректной последовательностью Unicode
  scalar (строгий UTF-8); escaped одиночные surrogate (`\ud800`) отклоняются
  с `invalid_encoding` **до** изменения состояния и не отражаются через
  `_peek` / `ProtocolError`. `to_json_line` дополнительно гарантирует
  кодируемый в UTF-8 результат.
- `version` обязан быть точным `int` (bool и float `1.0` → `invalid_schema`);
  целое число другой версии → `unsupported_version`.

**Входные кадры** (поле `type`, фиксированный whitelist):

- `session_state` — контекст coordinator-а: `version`, `generation` (int ≥ 0),
  `session {world_uid, session_epoch, companion_id}` (строки; в тестах —
  вымышленные `w-demo-01` / `epoch-demo-07` / `npc-demo-martin`),
  `command_channel_enabled` (bool), `memory_status` (ready|busy|unavailable|error),
  `dry_run` (только `true`).
- `utterance` — один логический STT-результат: `version`, `utterance_id`,
  `origin` (в этой версии допускается только `stt`), `text`, `language`,
  `quality`, `generation`, `session`, `addressed` (bool), `dry_run` (только
  `true`), опционально `catalog_id` (заявленный ID каталога).

**Выходные кадры** — ровно один на каждый входной:

- `route_result` (для `utterance` и для структурно неверных строк):
  `utterance_id`, `route` ∈
  `command_candidate | dialogue_candidate | blocked | rejected`,
  `intent` (ID каталога при точном совпадении текста, иначе `null`),
  `reason`, `generation`, `session`, `catalog_version`,
  `dry_run: true`, `executed: false`.
- `session_ack` (для `session_state`): `ok`, `reason`, `generation`, `session`.

Инварианты:

- Исходный текст **не сохраняется и не логируется** по умолчанию: в выходе и
  stderr его нет (закреплено тестом).
- Никакой фиктивной квитанции «Bridge принял» / HTTP `command_id` в выходе нет.
- Каждая принятая реплика даёт ровно один терминальный маршрут; одновременного
  command+dialogue не существует (поле `route` одно).
- `origin: "stt"` в фикстуре **не доказывает** реальное происхождение от STT.
  В production origin должен обеспечиваться отдельным owned IPC-каналом, а не
  доверенной строкой JSON; этот dry-run не является production-authentication.

**Коды отклонения (rejected):** `empty_frame`, `malformed_json` (включая
слишком глубокую вложенность: `RecursionError` при разборе безопасно
преобразуется в отказ), `invalid_encoding` (байты не декодируются как UTF-8
либо строка содержит не-скалярные кодовые точки / одиночные surrogate;
невалидные ID/поля не отражаются в ответе), `duplicate_json_key`,
`invalid_schema` (включая не-int `version`), `unknown_type`,
`unsupported_version`, `oversize_frame`, `text_too_long`, `dry_run_forbidden`,
`duplicate`, `capacity_overflow`, `unsupported_language`, `quality_rejected`,
`empty_text`, `origin_not_admissible`, `unknown_catalog_id`, `intent_mismatch`,
`unaddressed`.

**Коды блокировки (blocked):** `session_unknown`, `session_mismatch`,
`stale_generation`, `command_channel_disabled`, `memory_busy`,
`memory_unavailable`.

## 5. Разделение классификации / разрешения / исполнения

Реализация: `MartinAI/martin_integration/router.py` — три явные стадии:

1. **Классификация** (`classify`): точное совпадение нормализованного текста с
   каталогом. Без I/O. `intent` заполняется при известной команде независимо
   от итогового маршрута — это метаданные, не разрешение на исполнение.
2. **Разрешение маршрута** (`resolve`): сначала session/generation, затем
   ровно один терминальный маршрут (таблица ниже).
3. **Исполнение** (`execute`): в этой реализации — no-op seam; всегда
   `dry_run=true`, `executed=false`, ноль downstream-вызовов. Запрещён режим
   `dry_run=false` и любой command dispatch.

Порядок и таблица решений:

```text
структурная валидация (schema/limits/dry_run=true)   → rejected
bounded dedupe / overflow                            → rejected
language=ru, quality=accepted, непустой текст        → rejected
точное совпадение каталога (= intent)                ← стадия 1
origin != stt                                        → rejected (даже при точном совпадении)
catalog_id заявлен: неизвестен / не совпал           → rejected
session/generation: неизвестно / сменилось / устарело → blocked  (неизвестное ≠ безопасному)
известная команда + command channel ON               → command_candidate  (память busy/недоступна НЕ мешает)
известная команда + command channel OFF              → blocked (БЕЗ fallback в LLM/диалог)
прочая адресованная RU-речь + memory ready           → dialogue_candidate
прочая адресованная RU-речь + memory busy/нет        → blocked (вопрос НЕ буферизуется)
неадресованная / случайная речь                      → rejected
```

- Полное совпадение с каталогом проверяется **до** busy-проверки памяти.
- При выключенном командном канале известная команда становится `blocked`,
  а не диалогом.
- Порядок «точное совпадение → command-маршрут» не зависит от флага
  `addressed` (как и upstream: точная фраза сама адресована Мартину).
- Источник `model/assistant/llm/tool` или неизвестный не попадает в командный
  маршрут даже при точном совпадении строки.
- Generation монотонен: кадры прежнего поколения не возвращают готовность;
  смена generation не «вновь допускает» старый input (dedupe-реестр
  ограничен и переживает смену поколения; переполнение → `capacity_overflow`,
  без неограниченной очереди).
- Одна utterance не даёт двух downstream-маршрутов: id входит в bounded-реестр
  один раз; повтор → `duplicate`.

## 6. Границы этой итерации

Не реализовано (отдельные этапы I2–I5 и только после приёмки):

- I2 — единое озвучивание (один Piper/arbiter, инъекция speech-interface).
- I3 — реальный dispatch 7 действий через COMBAT transport (семантика
  квитанций/подтверждений сохраняется без изменений).
- I4 — локальный боевой сигнал и телеметрия.
- I5 — совместная приёмка (hardware/игровые сценарии).

Не выполнялось: запуск GUI/Chasm/llama/Piper/Valheim/микрофона, сетевых API,
игровых команд, install/download/commit/push/merge/deploy. `start.md` из
`D:\Projects\AI-Agent-Control` — исторический справочник, его команды
запуска/отката не выполнялись. Пользовательские config.json/Bridge.cfg, vault,
API-ключи и `.chasm-memory*` других worktree не читались.
