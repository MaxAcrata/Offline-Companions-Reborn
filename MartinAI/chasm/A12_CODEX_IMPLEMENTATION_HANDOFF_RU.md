# A12-LIVE-I1-I4-SILERO — Codex handoff revision 1

## Решение пользователя — 19.11.2026

Пользователь явно поручил сделать коммит и отменил независимый аудит MiMo для live A12. Такой аудит не проводился; это решение пользователя, не самоодобрение Codex. Указанные ниже требования последующего аудита считаются историческим планом, отменённым этим решением. Открытые пункты I5 и ограничения остаются в силе. Разрешён только локальный коммит, без push/merge/deploy.

19.11.2026. Developer Codex; independent reviewer MiMo. Ветка codex/a12-silero-integration, worktree D:\Projects\Ai-character-A12, база/HEAD 7d4146091bc6343eaba27795091a2b0be86c2796. Изменения не закоммичены. Код заморожен для независимого аудита. Исторический READY Codex относится к I0/I1 offline и не является самоодобрением этого live-кода.

## Сдача

- Реализация/ограничения: A12_LIVE_IMPLEMENTATION_RU.md.
- Реальные проверки, неудачные попытки и ручные результаты: A12_LIVE_TEST_RESULTS_RU.md.
- SHA-256 исходников/тестов/lock-файлов: A12_LIVE_SOURCE_MANIFEST.json.
- Запуск: D:\Projects\Ai-character-A12\Start-A12-Unified.bat.

Новый пакет martin_live: isolated voice_worker, LivePolicy поверх frozen Router, нейтральный RU quality adapter, Silero driver и изолированный CPU worker. Новый unified_process/unified_gui/remote_speech и узкие seams в voice_dialogue/character_launcher/dialogue_gui. Взяты source-only Silero-изменения fork codex/silero-tts (незакоммиченный fork D:\Projects\Ai-character, база 7d41460); fork и его память не редактировались. Модель/venv Silero используются из существующей .silero read-only; без downloads/installs. Piper сохранён.

COMBAT/OCRS/Bridge API/C#/DLL не изменены; новые команды не добавлялись. Только прежние 7 действий/14 фраз, explicit opt-in, текст/LLM не dispatch. Новая A12 имеет отдельный профиль памяти; миграции прежней истории не было. Закрытие через EOF/штатный cleanup; обычный OFF не делает kill.

## Автотесты и реальные синтезы

Последний полный прогон: 1067 passed in 51.49s, exit 0, warnings background threads трактовались как errors. Ruff check/format, Bandit, git diff --check exit 0; 82 Python files formatted. С тех пор implementation-файлы сверены с candidate manifest: изменений нет. Менялись отчёты и отдельный выбор host API в пользовательском профиле A12.

Bootstrap --check подтвердил COMBAT namespace в отдельном worker и hashes. Реальные синтезы aidar/xenia/Piper прошли без воспроизведения; метрики и завершение children в отчёте. Аппаратные пробы и первые ошибки отделены от автоматических результатов.

## Ручные результаты и честные границы

Пользователь подтвердил голосовой диалог с Silero xenia, 7/7 command intents и голосовые read-back подтверждения трёх стоек, прерывание Silero командой без самоповтора после сравнения host API. Ответ «готово» на цикл OFF/ON/ответ/OFF/закрытие; независимо после закрытия не осталось Python/Chasm/llama, Valheim работает.

Непройденная первая попытка длинного ответа+PTT сопровождалась задержкой восстановления звука. Chasm/model отвечали, scene ready. WDM-KS был выбран при первых наблюдениях; DirectSound пользователь сообщил успешным. Однако итоговый сохранённый host API оказался WDM-KS: расхождение описано без выдуманной причины. После закрытия уникальный MAJOR III DirectSound явно закреплён в профиле A12, проверено чтение; повторный запуск с этим сохранением ещё не проверен.

Открытая I5: combat cue в настоящем бою; команда именно во время вычисления LLM (прерывание озвучки проверено); switching local/OpenAI в объединённом A12; выход/возврат мира; повторное восстановление последнего DirectSound выбора. Нельзя объявлять все пункты I5 выполненными. Системная совместимость WDM-KS/Bluetooth и полная истина ответов A10 (нет врагов/есть щит) не доказаны. Произвольные UI-настройки Chasm не синхронизируются с новым isolated home автоматически.

## Фокус независимого аудита

- Fences перед enqueue/POST/подтверждением, races epoch/NPC/generation, отсутствие новых downstream намерений из моделей.
- Один логический STT и audio owner, корректный OFF/close, фактическая изоляция пакетов/секретов.
- Новая speech queue и muted/canceled/replaced jobs; Player borrowing и отсутствие скрытых повторов.
- TTS apply/reconnect: старые callback audio имеют общий source без номера поколения, а ожидаемый stop может порождать общее stt_failed сообщение. Наблюдалась такая строка во время настроек; это явный риск presentation/lifecycle для проверки, не объявлен исправленным.
- Полный контракт нового owned-control JSON, модели error handling, безопасная загрузка Silero только по pinned SHA.

Обычные диагностические _*.txt в корне worktree оставлены нетронутыми, не входят в source manifest и не предназначены для коммита. Не применять git add . без отбора. Старый handoff MiMo и результаты offline-аудита сохранены.

Commit/push/merge/deploy не выполнялись. Reviewer должен независимо прочитать код/diff, повторить проверки, дать отдельный verdict; developer не подписывает свои изменения. Новые исходники после этого handoff не менять до аудита.
