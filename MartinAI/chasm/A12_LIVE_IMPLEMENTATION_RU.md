# A12 — единый голосовой контур и Silero

19.11.2026. Worktree D:\Projects\Ai-character-A12, ветка codex/a12-silero-integration, база 7d4146091bc6343eaba27795091a2b0be86c2796.

## Запуск и границы

Двойной щелчок Start-A12-Unified.bat. Старые Start-Ai-Character-Voice.bat / Start-Ai-Character.bat оставлены отдельными точками запуска прежнего режима. Перед A12 закрыть прежние голосовые панели через OFF. Самостоятельная COMBAT GUI и A12 worker используют общий COMBAT GuiInstance mutex. Старые A11/fork GUI, не использующие этот mutex, одновременно не запускать: их глобальная совместимость требует отдельной проверки обоих порядков запуска.

Новый worktree использует собственный .chasm-memory-a7. История/факты рабочего D:\Projects\Ai-character не копировались, не мигрировались и не изменялись. Для переноса прежнего профиля требуется отдельная контролируемая операция с резервной копией; новый запуск не обещает автоматически увидеть прежнюю историю.

Выбор модели диалога local/OpenAI и прежнее согласие на облачную передачу сохранены. Аудио локально. В панели есть выбор Piper, Silero aidar и Silero xenia. Применять голос при OFF; процесс аудио заменяется только после завершения прежнего, затем память переподключается. Выбор сохраняется в speech-engine-settings.json. Ошибка Silero не вызывает скрытый fallback на Piper. Вывод — сохранённое устройство speech-settings.json либо системный звук Windows; эксперимент с монитором в этот этап не включён.

## Реализация

- I1: один процесс martin_live/voice_worker.py загружает COMBAT MartinAI/MartinVoice, один PTT/STT при ON. Скриптовый bootstrap проверяет 48 исходников и закреплённые аудиоартефакты, помещает COMBAT первым в sys.path; A11 martin_ai в этом процессе не загружается. Нейтральный offline martin_integration оставлен неизменным.
- LivePolicy использует проверенный offline Router. На старте PTT фиксируются generation, world/epoch/NPC, готовность памяти и разрешение команд. Точные 14 фраз/7 действий классифицируются прежде busy-памяти. Известная выключенная команда не уходит в LLM. Неадресованная/не-RU/отвергнутая шумовым профилем речь не допускается. Смена generation/binding инвалидирует старые реплики. Live dedupe ограничен 65536 ID на жизнь audio worker; при переполнении fail-closed, без eviction старых ID.
- I2: RemoteSpeech в памяти не открывает проигрыватель/синтезатор. Он выдаёт только проверенный текст и binding через owned stdout. GUI связывает ответ с turn ID, voice worker принимает только текущий ID/сессию. PTT/новый ввод/OFF/ошибка памяти отменяют старый звук. Один Backend сериализует синтез диалога и подтверждений; один COMBAT PlaybackArbiter владеет WavPlayer.
- I3: разрешение «Игровые команды» выключено при запуске и новой привязке. Используется прежний CommandDispatcher, idempotency/retry/receipt/observation без переписывания API. Дополнительный FencedClient перед POST проверяет актуальное разрешение, generation и свежий world/epoch/NPC. Текстовое поле и ответы модели не имеют интерфейса command dispatch. Исход неизвестного HTTP не повторяется новым намерением автоматически; сохраняется прежний transport policy.
- I4: прежний start_combat / StatePoller / GameStateStore / CombatConsumer и WAV COMBAT_STARTED. Локальный сигнал включается отдельно, без LLM/API реакции. HIGH проходит проверку текущей привязки; NORMAL — диалог/проверенное подтверждение стойки. Семантика «режим/read-back» отделена от атаки и фактического действия. observation_window_expired не доказывает невыполнение Follow.
- OFF закрывает PTT/mic/STT текущей сессии штатным runtime cleanup; audio process остаётся для текстового диалога. Повторный ON не создаёт второго STT. Полное закрытие GUI даёт EOF owned worker; он завершает микрофон, poller, dispatcher, arbiter и дочерний Silero. Обычный OFF не использует kill.

## Silero из fork

Источник: незакоммиченные Python-изменения ветки codex/silero-tts в D:\Projects\Ai-character, база 7d41460. Перенесены только исходники/тесты/lock-документы выбора голоса; fork остался неизменным. Torch не импортируется в GUI/STT/основное окружение: Silero работает в собственном CPU subprocess.

Проверенная v5_4_ru.pt, aidar/xenia, 48000 Гц PCM16 mono, CPU/2 потока. Отдельные .silero/venv и модель повторно не устанавливались: при отсутствии локальных активов A12 использует существующие D:\Projects\Ai-character\MartinAI\.silero read-only. SHA-256 модели проверяется перед запуском и загрузкой; сохранены SILERO_MODEL_LOCK.json и SILERO_CPU_REQUIREMENTS.lock. Нет автоматических загрузок, torch.hub.load или установки pip в рабочее окружение. Отсутствующий/изменённый runtime даёт ошибку и текст без озвучивания.

Реальный синтез без воспроизведения: aidar load=2.156 s, synth=0.954 s, audio=2.562 s; xenia load=2.015 s, synth=0.907 s, audio=2.200 s. Это один контрольный текст, не статистика задержки диалога/STT. После каждой пробы owned Silero завершён. TTS child получает allowlist системных env, без Bridge/OpenAI ключей; Bridge token получает только command-capable audio process. Ключ OpenAI хранится/используется прежним memory-контуром.

## Проверки и приёмка

Автотесты: все 7 намерений, busy/disabled, смена сессии/NPC/generation, повторы, RU gate, поздняя озвучка, запрет модельного command-control, fresh binding, дополнительная проверка перед POST, один backend load, кооперативный OFF, удалённая speech factory, текстовые turn без dispatch. Плюс прежние offline/GUI/память/OpenAI и перенесённые Silero-тесты.

Выполнен bootstrap --check: импортируются COMBAT MartinAI и MartinVoice. Он не открывает микрофон/вывод и не делает Bridge/API запросов. Проверки автоматического набора записываются в A12_LIVE_TEST_RESULTS_RU.md.

I5 пока не принят: нужны реальные GUI, голосовой диалог с Piper/Silero, 7 действий с ручной оценкой, команды при busy LLM, прерывание CTRL, OFF/ON, выход/возврат мира, выбор продолжения истории, закрытие и проверка процессов. Пока это реализация для проверки, не независимое одобрение выпуска. Нельзя утверждать, что passing mocks доказывают один физический поток или выполнение NPC. Установленные DLL и загруженная версия игры этим изменением не меняются/не доказываются. Источники COMBAT/OCRS/Bridge и игровые DLL не редактировались. Commit/merge/deploy не выполнялись.
