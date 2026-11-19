# A12 I0/I1 — сквозная offline-проверка

Дата: 19.11.2026. Handoff revision 2; ветка codex/a12-unified-voice.

Результат: 32/32 сценариев пройдено. Все 14 фраз / 7 действий проверены при занятой памяти.

Реальный subprocess CLI, JSON Lines UTF-8; exit=0, stderr пуст. Число выходных кадров равно числу входных. Каждый результат dry_run=true, executed=false; текст реплик и фиктивные command_id не отражаются. Хеши исходников/тестов соответствуют сдаче MiMo revision 2.

| Сценарий | Результат |
|---|---|
| Начальная сессия, память занята | PASS: session_ack |
| Команда при занятой памяти: мартин за мной | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин следуй за мной | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин иди за мной | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин собирай дерево | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин руби дерево | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин руби деревья | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин добывай камень | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин добывай камни | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин займись ремонтом | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин ремонтируй | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин ремонтируй и пополняй | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин контакт | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин защита | PASS: exact_catalog_match |
| Команда при занятой памяти: мартин дистанция | PASS: exact_catalog_match |
| Диалог при занятой памяти | PASS: memory_busy |
| Выключение команд | PASS: session_ack |
| Команда OFF без fallback в диалог | PASS: command_channel_disabled |
| Диалог при готовой памяти | PASS: addressed_dialogue |
| Включение команд | PASS: session_ack |
| Ответ модели не становится командой | PASS: origin_not_admissible |
| Неадресованная фоновая речь | PASS: unaddressed |
| Неподдерживаемый язык | PASS: unsupported_language |
| Низкое качество | PASS: quality_rejected |
| Неточное совпадение не является командой | PASS: addressed_dialogue |
| Первая реплика с уникальным ID | PASS: exact_catalog_match |
| Повтор той же реплики | PASS: duplicate |
| Новое поколение сессии | PASS: session_ack |
| Поздний результат прошлого поколения | PASS: stale_generation |
| Старый ID после переподключения | PASS: duplicate |
| Чужая игровая сессия | PASS: session_mismatch |
| Новая реплика после переподключения | PASS: exact_catalog_match |

Это проверка маршрутизации на вымышленных STT-событиях, не распознавания голоса. Запись микрофона, Whisper, Piper, GUI, модель, Bridge и игра не запускались; реальные команды не отправлялись. Живой объединённый голосовой тест требует реализации и отдельной проверки следующих этапов.

Дополнительно ранее в независимом аудите этой же неизменённой сдачи: 1007 pytest passed, Ruff check/format и Bandit прошли; 30/30 проверок повреждённых кадров прошли. В этой сессии полный pytest повторно не запускался: исходники с момента аудита не изменились.
