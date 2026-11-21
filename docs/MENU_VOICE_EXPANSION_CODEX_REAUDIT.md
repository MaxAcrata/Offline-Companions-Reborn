# Codex re-audit — Menu Voice Expansion, cycle 2

Дата отчёта: 2026-11-21 (Europe/Vilnius).
Вердикт: **NOT READY — осталось одно MEDIUM/P2 по F2**.

## Проверенная поставка

- App `D:/Projects/Ai-character-A13-menu`, branch `codex/menu-voice-expansion`, HEAD `11f8daf`; исправления `0aa32df` поверх `f48d2d6`.
- Backend `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01`, HEAD `98905201176f03917289fc30c6f5796dbeae211c`; diff от `dc739db`.
- Рабочие деревья чисты при проверке. Изменения исходников в ходе аудита не выполнялись.
- Проверены обновлённый handoff, код, новые тесты и предыдущие F1–F3. Старый READY из handoff не используется как доказательство.
- Служебные workflow-файлы по-прежнему относятся к A13.2/другой worktree. Не изменялись; этот документ — отдельный аудит по запросу пользователя.

## Статус предыдущих замечаний

| Замечание | Результат |
|---|---|
| F1: повтор после неоднозначного disconnect | CLOSED: connect до отправки отделён от потери соединения после connect; ambiguous ServerUnavailable не повторяет POST toggle. Обе копии _request/submit_follow совпадают по AST. Pre-send retry с тем же UUID сохранён. |
| F2: преждевременное «озвучено» | PARTIAL: событие перенесено в callback реального завершения; очередь/ошибка/cancelled не считаются успешным выводом. Однако callback не проверяет актуальность результата — остаточное замечание ниже. |
| F3: старый Bridge | CLOSED: invalid_command → not_sent, понятное сообщение о совместимой сборке; добавлена регрессия без fallback и TTS. |

## F2-R — MEDIUM / P2: callback завершения публикует устаревшее подтверждение

Файл: `MartinVoice/martin_voice/command_dispatch.py:397–409` в backend.

В on_done проверены только finished.played/error/cancelled. Нет повторной проверки
valid(), которая уже объединяет closed/input_epoch и свежую session/binding.
Между начальной проверкой job и callback могут смениться epoch/привязка,
прийти новый ввод или закрыться dispatcher. Даже когда valid() уже false,
callback всё равно отправляет toggle_confirmed/stance_confirmed.

Независимое воспроизведение **с настоящим PlaybackArbiter** и fake аудиоустройством:

1. Создать валидный receipt toggle_forage, cancellation, epoch=7.
2. Начать штатный Job через _maybe_confirm и реальный поток арбитра.
3. В fake play_blocking поменять состояние клиента на epoch=8 и вернуть управление
   без ошибки/выставления cancelled. Это моделирует смену мира во время звука;
   реальный микрофон, звук и Bridge не используются.
4. Дождаться job.done и окончания потока арбитра.

Результат: `played=True`, `valid_after_epoch_change=False`,
`toggle_confirmed_emitted=True`. Значит GUI может вывести успешное подтверждение
предыдущей игровой сессии после её потери. Это не доказательство повторной отправки
команды или её выполнения в другом мире; дефект относится к устаревшему событию.

Дополнительные deferred-callback пробы: после нового note_new_input и после close
также `valid_at_callback=False`, но подтверждение отправлено.

Исправление: перед emit в on_done повторно проверить актуальность job через
существующий valid() наряду с played/error/cancelled. Не выполнять эту проверку
из pynput callback или под cv-lock арбитра; текущий on_done вызывается вне cv-lock.
Если свежесть проверить нельзя — не публиковать успешное подтверждение.

Регрессии нужны через **настоящий арбитр** с fake output и управляемыми событиями:
обычное завершение → ровно одно событие; смена epoch/binding, новый ввод,
закрытие dispatcher между стартом вывода и callback → ни одного успешного события.
Охватить toggle activation/cancellation и stance. Существующий FakePlayer завершает
job непосредственно внутри offer, поэтому не воспроизводит это окно изменения контекста.

## Независимые проверки текущей ревизии

- App: `python -m pytest tests -q -m "not hardware" -p no:cacheprovider` из MartinAI:
  **1240 passed, 42.18 s, exit 0**.
- Runtime: PYTHONPATH=MartinAI;MartinVoice, тот же pytest для обеих tests-папок:
  **859 passed, 6 deselected, 21.85 s, exit 0**.
- Ruff check/format: app PASS (90 files), runtime PASS (86 files).
- Bandit production packages app/runtime: PASS.
- Pin: 48/48 source hashes совпали с backend 9890520; версия pin соответствует handoff.
- Изолированные пробы остаточного F2-R воспроизведены без HTTP, модели, микрофона или звука.

C# исходники/transport не изменились в исправлениях F1–F3, поэтому ранее пройденные
95/95 и 422/422 и C# сборки не повторялись в этом цикле. Это результаты предыдущего
аудита, а не новые прогоны. Аппаратная/игровая проверка по-прежнему NOT TESTED.
Наличие нового pin пока не делает ветку запускаемой с прежним shared COMBAT runtime;
контрольный runtime не менялся и его целостность не отключалась.

## Решение об интеграции

Подготовка A13 остаётся допустимой и уже отделена в codex/a13-menu-integration-prep.
Закрыть F2-R, обновить backend SHA/pin/handoff, повторно проверить изменённый callback
и регрессии. Только затем принимать реальный интеграционный diff с актуальной A13.
Проходящие текущие тесты не закрывают воспроизведённое окно stale callback.

Этот аудит не выполнял commit, merge, deploy, запуск GUI или изменение игровых DLL.
Исходный отчёт первого цикла сохранён без перезаписи.
