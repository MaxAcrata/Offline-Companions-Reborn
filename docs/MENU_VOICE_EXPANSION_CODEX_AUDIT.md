# Codex audit — Menu Voice Expansion

Дата: 2026-11-20. Вердикт: **NOT READY — до исправления замечаний ниже**.

Аудит запрошен пользователем по `docs/MENU_VOICE_EXPANSION_HANDOFF.md` и
`docs/compose/spec/menu-voice-expansion.md`. Это независимая проверка поставки,
а не подтверждение работы в игре. Исходники, игровые профили и runtime не изменены.

## Идентичность

- App: `D:/Projects/Ai-character-A13-menu`, `codex/menu-voice-expansion`, HEAD `f48d2d6`, база `c7406a2`.
- Backend: `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01`, HEAD `dc739db14166050dd807f50e8e0420212ba4adf7`, база `2b44935`.
- Обе worktree чисты до аудита и после проверок, до добавления этого отчёта.
- Унаследованные `.ai-workflow` относятся к A13.2 и другой worktree; они не являются актуальной регистрацией этой поставки. Не переписывались. Роли текущей проверки: разработчик поставки — согласно handoff; Codex — аудитор по явной просьбе пользователя. Предыдущий READY из handoff не принят как доказательство.

## Замечания

### F1 — MEDIUM / P2: запрет retry покрывает timeout, но не неоднозначный обрыв соединения

Файлы: app `MartinAI/martin_ai/client.py:366–376`; backend-копия `MartinAI/martin_ai/client.py:367–377`.
Связанный mapping: `_request`, строки 208–211.

`ConnectionResetError`, `RemoteDisconnected` и другие OSError/HTTPException
преобразуются в ServerUnavailable. В submit_follow запрет `_NO_TIMEOUT_RETRY`
проверяется только для RequestTimeout, поэтому ServerUnavailable приводит ко
второму POST для toggle. Сервер мог применить первый запрос до обрыва ответа.
Спецификация S2.2.5 и исходное задание требуют отсутствия автоматических повторов
при неизвестном результате.

Изолированная проба без сети/игры: первый POST выбрасывает ServerUnavailable,
второй возвращает receipt. Результат: `posts_after_ambiguous_disconnect=2`,
`same_idempotency_key=true`. Идемпотентность снижает риск двойного применения;
это НЕ доказательство фактического двойного toggle. Дефект — нарушение согласованной
политики неизвестного результата и ненужный повтор POST.

Исправление: отличать ошибку до отправки от потери ответа после возможной отправки;
для неоднозначной отправки toggle прекращать автоматические POST. Сохранить UUID
для диагностики/чтения receipt; не создавать компенсирующий toggle. Синхронно исправить
оба клиента. Добавить тесты потери ответа после применения для всех семи id,
включая reset/disconnect, а не только TimeoutError.

### F2 — MEDIUM / P2: GUI утверждает «озвучено» до воспроизведения

Файлы: backend `MartinVoice/martin_voice/command_dispatch.py:390–399`;
app `MartinAI/martin_ai/unified_gui.py:497–503`.

`toggle_confirmed` отправляется сразу после player.offer(Job(...)), а GUI
показывает «Подтверждение [отмены] режима озвучено». Успешный offer означает
постановку в очередь: воспроизведение ещё может быть отменено новым CTRL,
потерей сессии либо завершиться ошибкой устройства. Сейчас GUI в этих случаях
может оставить утверждение, что пользователь уже услышал подтверждение.

Изолированная проба на существующих FakeTts/FakePlayer:
`toggle_confirmed_emitted=true`, `playback_done=false`, `jobs=1`.
Текущие тесты проверяют offer/наличие job, а не завершение вывода.

Исправление: на offer писать «подтверждение поставлено в очередь» либо разделить
события очереди/начала/завершения. «Озвучено» допустимо только по job.done без
job.error и job.cancelled, с актуальной сессией. Не блокировать UI/PTT ожиданием.
Проверить успешный вывод, отмену до старта, отмену во время речи и ошибку вывода;
для включения и отмены режима.

### F3 — MEDIUM / P2: старый Bridge не получает обещанной понятной диагностики

Файлы: app `MartinAI/martin_ai/panel_status.py:7–46`;
backend `MartinVoice/martin_voice/command_dispatch.py:214–223`;
metadata `MartinAI/martin_integration/catalog.py:128`.

`required_capability` задан, но остаётся metadata — проверки возможностей Bridge
перед отправкой нет. Старый Bridge возвращает HTTP 400 / invalid_command на новый
id. Dispatcher относит это к stage=unknown; panel_status не содержит invalid_command,
поэтому пользователь получает «Результат команды неизвестен / проверка команды
не пройдена» вместо объяснения несовместимой версии. Для известного отказа HTTP400
это также неверная степень неопределённости.

Исправление: конечная проверка поддержки либо явная обработка invalid_command
как отказа «Bridge не поддерживает эту команду; требуется совместимая сборка».
Не переключать на другую команду и не повторять автоматически. Добавить отрицательный
сквозной тест старого Bridge через dispatch → событие → GUI, без TTS и fallback.
Отсутствие capability не должно разрешать неподдерживаемый dispatch по версии каталога.

## Что проверено положительно

- 14 действий / 21 фраза; новые семь соответствуют таблице ActionMode.
- Toggle решается по текущему ZDO на Unity main thread и использует ApplyModeBody.
- Старые SET/stance-семантики не заменены повторной отменой.
- Терминальное подтверждение проверяет read-back и mode_effect; execution_verified остаётся false.
- Негативные маршруты и command OFF не переводят точную команду в диалог.
- Идемпотентность одного HTTP request id сохранена; повторная отдельная фраза получает новый id.
- SHA256-манифест: 48 файлов MENU-VOICE-01 совпали; контрольный COMBAT-VOICE-01
  отличается в 6 файлах, как и предупреждает handoff. Запуск новой ветки с текущим
  shared runtime пока ожидаемо заблокирован. Это известная граница поставки, не новый дефект.

## Независимые проверки

Окружение: существующее `MartinVoice/.venv`, Python 3.12; dotnet 8.

| Проверка | Результат |
|---|---|
| App: `python -m pytest tests -q -m "not hardware" -p no:cacheprovider` из MartinAI | 1231 passed, 46.18 s, exit 0 |
| Runtime: тот же pytest для `MartinVoice/tests MartinAI/tests`, PYTHONPATH обеих папок | 838 passed, 6 deselected, 22.16 s, exit 0 |
| `dotnet run --no-restore --project tests/Companions.CompanionOrders.Tests -c Release` | 95 passed / 0 failed |
| `dotnet run --no-restore --project MartinBridge.Tests -c Release -- <абсолютный путь MartinBridge>` | 422 passed / 0 failed, exit 0 |
| Ruff check / format app: martin_ai martin_integration martin_live tests | PASS, 90 files formatted |
| Ruff check / format backend: MartinAI/martin_ai MartinAI/tests MartinVoice/martin_voice MartinVoice/tests | PASS, 86 files formatted |
| Bandit app и runtime production packages | PASS |
| Companions и MartinBridge build Release --no-restore, `-p:ValheimDir=D:\Steam\steamapps\common\Valheim` | обе PASS, 0 errors; NU1900 vulnerability-feed warning |
| Пробы F1/F2 | обе воспроизвели замечания; без реального HTTP, аудио и игры |

Оговорки воспроизводимости: первый runtime-прогон без PYTHONPATH остановился на
11 import errors; правильный повтор указан выше. Первый transport-прогон был
ограничен sandbox для loopback; затем относительный аргумент не прошёл source-boundary
проверку (408/1). Полный повтор с разрешённым loopback и абсолютным аргументом дал 422/0.
Первый build использовал отсутствующий default C:-путь Valheim и не собрался;
повтор с фактическим D:-путём собрал обе DLL только в build-каталогах.
Зависимости не устанавливались; DeployDir в worktree не задан; в игру DLL не копировались.

## Следующая проверка

Исправить F1–F3 в изолированных ветках, добавить указанные регрессии, обновить handoff
и hashes при изменении runtime. Только затем отдельное согласование тестового deployment
и живой матрицы 7 × включение/повтор-отмена, ручное меню, новый CTRL, потеря мира,
Piper/Silero и освобождение микрофона. Эти аппаратные/игровые сценарии сейчас NOT TESTED.
Контрольную A13 с её незакоммиченными A13.3-изменениями не заменять этой старшей по
каталогу, но более ранней по диалоговым функциям веткой целиком.

Коммит, merge, push, deploy и запуск пользовательских GUI не выполнялись.
