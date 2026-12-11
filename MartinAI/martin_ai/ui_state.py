"""A9 presentation rules: status priority, explicit session choices and safe errors."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .engine_settings import ERRORS as ENGINE_ERRORS


@dataclass(frozen=True)
class Status:
    title: str
    detail: str = ""
    color: str = "#cccccc"


ERRORS = {
    "invalid_persona_profile_settings": (
        "Настройки карточки Martin некорректны; данные не сброшены."
    ),
    "stt_model_unavailable": (
        "Не удалось загрузить локальную модель распознавания small. "
        "Микрофон выключается; проверьте кэш модели и повторите ON. "
        "Текстовый диалог остаётся доступным."
    ),
    "silero_worker_failed": (
        "Silero: ошибка протокола или синтеза. Нажмите «Переподключить»."
    ),
    "silero_timeout": "Silero: истекло время ожидания синтеза.",
    "silero_invalid_audio": "Silero вернул некорректный звук.",
    "silero_runtime_missing": "Не найдено локальное окружение Silero.",
    "silero_model_changed": "Модель Silero не прошла проверку целостности.",
    "output_device_changed": (
        "Выбранный выход изменился; выберите его заново при OFF."
    ),
    "invalid_humor_settings": (
        "Настройка юмора некорректна. При OFF выберите режим во вкладке «Характер»."
    ),
    "microphone_release_failed": (
        "Ошибка освобождения микрофона. "
        "Аудиопроцесс завершается; затем нажмите «Переподключить»."
    ),
    "output_device_unavailable": (
        "Выбранный выход отсутствует или неоднозначен. При OFF выберите другой выход."
    ),
    "output_selection_required": (
        "Для прежнего числового индекса нужно заново выбрать выход. Автоподмены нет."
    ),
    "invalid_output_selection": (
        "Настройка вывода некорректна. При OFF выберите выход заново."
    ),
    "microphone_identity_mismatch": (
        "Открытый микрофон не совпал с выбором. "
        "Захват остановлен; выберите устройство заново."
    ),
    "audio_worker_failed": (
        "Аудиопроцесс остановился. Выключите микрофон и переподключитесь; "
        "текст и память сохранены."
    ),
    "http_error": (
        "MartinBridge ответил ошибкой. Проверьте, что мир загружен "
        "и профиль New активен."
    ),
    "state_unavailable": (
        "Нет активной игровой сессии или Martin недоступен. "
        "Загрузите мир и подойдите к нему."
    ),
    "local_unavailable_no_retry": (
        "Bridge недоступен. Проверьте запуск игрового профиля New."
    ),
    "new_epoch_choose_continue_or_new_conversation": (
        "Игровая сессия изменилась. Нажмите «Переподключить» и "
        "явно выберите продолжение истории."
    ),
    "session_changed_reply_discarded": (
        "Сессия изменилась во время ответа. Ответ отброшен, "
        "автоматического повтора нет."
    ),
    "previous_outcome_unknown_choose_new_conversation": (
        "Исход прошлого вопроса неизвестен. Переподключитесь и "
        "выберите действие; вопрос автоматически не повторится."
    ),
    "recovery_required_new_conversation": (
        "Предыдущий ответ отклонён, сцена в карантине. Начните новую "
        "беседу с архивом; отклонённая сцена не продолжается, "
        "автоматического повтора нет."
    ),
    "reflection_unresolved_use_status": (
        "Рефлексия ещё не подтверждена. Проверьте её состояние перед новым вопросом."
    ),
    "home_busy": (
        "Память уже открыта. Используйте её окно либо штатно "
        "закройте его перед повторным запуском."
    ),
    "invalid_bridge_cfg": (
        "Не удалось прочитать настройки Bridge профиля New. Токен не выводится."
    ),
    "combat_version_changed": (
        "Внешний голосовой компонент изменился. Нужна проверка совместимости."
    ),
    "combat_files_missing": (
        "Внешний голосовой компонент неполон. Нужна проверка совместимости."
    ),
    "invalid_combat_manifest": (
        "Манифест совместимости голосового компонента некорректен; нужна проверка."
    ),
    "speech_model_missing_or_changed": (
        "Модель озвучивания не прошла проверку целостности. "
        "Текстовый диалог продолжает работать."
    ),
    "speech_failed": (
        "Ответ сохранён текстом, но звук не воспроизведён. "
        "Проверьте Marshall и озвучивание."
    ),
    "speech_unavailable": (
        "Озвучивание недоступно. Текстовый диалог продолжает работать."
    ),
    "stt_failed": (
        "Распознавание недоступно. Нажмите OFF, проверьте микрофон и локальную модель."
    ),
    "voice_conflict": (
        "Открыта другая MartinVoice/COMBAT GUI. Закройте её перед ON режима диалога."
    ),
    "transport_failed": (
        "Связь с локальным процессом прервана. Данные не "
        "сброшены; автоматического повтора нет."
    ),
    "queue_overflow": (
        "Панель не успела обработать события. Ввод остановлен; "
        "переподключитесь без повтора вопроса."
    ),
}


ERRORS.update(ENGINE_ERRORS)


def safe_code(code):
    if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", code):
        return "local_runtime_error"
    # Unknown exception bodies/user text must never reach the persisted snapshot.
    return code if code in ERRORS else "local_runtime_error"


def error_message(code):
    return ERRORS.get(
        safe_code(code),
        (
            "Ошибка локального диалога. Данные сохранены; "
            "подробности во вкладке «Диагностика»."
        ),
    )


def summary(mode, stt, speech, error="", *, closing=False, restarting=False):
    if closing:
        return Status("Завершаю работу", "Ожидаю штатного завершения памяти и STT.")
    if restarting:
        return Status("Переподключаюсь", "Прежний вопрос не будет отправлен повторно.")
    if mode == "choice":
        return Status(
            "Нужно ваше решение", "Выберите действие с историей ниже.", "#e3b341"
        )
    if error:
        return Status("Требуется внимание", error_message(error), "#ed9c9c")
    if mode == "starting":
        return Status("Загружаю память", "Первый запуск модели может занять время.")
    if mode == "stopped":
        return Status(
            "Память закрыта", "Нажмите «Переподключить», чтобы открыть её снова."
        )
    if stt == "recording":
        return Status("Слушаю", "Отпустите PTT, чтобы завершить вопрос.", "#4cc38a")
    if stt == "recognizing":
        return Status("Распознаю речь", "Новый вопрос не ставится в скрытую очередь.")
    if mode == "command":
        return Status("Выполняю команду", "Результат появится в диалоге.")
    if mode == "busy":
        return Status(
            "Думаю", "Можно остановить звук; повторно отправлять вопрос не нужно."
        )
    if speech in {"loading", "synthesizing"}:
        return Status("Готовлю голос", "Текст ответа уже может быть доступен.")
    if speech == "speaking":
        return Status(
            "Говорю", "PTT или «Остановить речь» отменит воспроизведение.", "#4cc38a"
        )
    if stt == "starting":
        return Status("Загружаю распознавание", "Дождитесь готовности STT перед PTT.")
    return Status(
        "Готов к разговору",
        "Удерживайте PTT для разговора."
        if stt == "ready"
        else "Можно написать вопрос или включить микрофон.",
        "#4cc38a",
    )


def choice_for(prompt):
    if prompt.startswith("Новая сессия."):
        return {
            "topic": "epoch",
            "message": "Мир перезагружен. Продолжить прежнюю историю?",
            "options": [
                {"value": "1", "label": "Продолжить историю", "confirm": False},
                {"value": "2", "label": "Новая беседа", "confirm": True},
                {"value": "3", "label": "Закрыть память", "confirm": False},
            ],
        }
    if prompt.startswith("Ответ не подтверждён."):
        return {
            "topic": "pending",
            "message": (
                "Исход прошлого вопроса неизвестен. Повторять его автоматически нельзя."
            ),
            "options": [
                {"value": "1", "label": "Новая беседа с архивом", "confirm": True},
                {"value": "2", "label": "Закрыть память", "confirm": False},
            ],
        }
    if prompt.startswith("Ответ отклонён."):
        return {
            "topic": "pending",
            "message": (
                "Отклонённая сцена не продолжается. Новая беседа сохранит "
                "её в архиве; автоматического повтора нет."
            ),
            "options": [
                {"value": "1", "label": "Новая беседа с архивом", "confirm": True},
                {"value": "2", "label": "Закрыть память", "confirm": False},
            ],
        }
    if prompt.startswith("Рефлексия не подтверждена."):
        return {
            "topic": "reflection",
            "message": "Результат рефлексии пока не подтверждён.",
            "options": [
                {"value": "1", "label": "Проверить состояние", "confirm": False},
                {"value": "2", "label": "Принять неизвестный исход", "confirm": True},
                {"value": "3", "label": "Закрыть память", "confirm": False},
            ],
        }
    raise ValueError("unknown_session_choice")


def valid_choice(value):
    if not isinstance(value, dict) or set(value) != {"topic", "message", "options"}:
        return False
    if not isinstance(value["topic"], str) or value["topic"] not in {
        "epoch",
        "pending",
        "reflection",
    }:
        return False
    options = value["options"]
    return (
        isinstance(value["message"], str)
        and len(value["message"]) <= 300
        and isinstance(options, list)
        and 1 <= len(options) <= 3
        and all(
            isinstance(o, dict)
            and set(o) == {"value", "label", "confirm"}
            and isinstance(o["value"], str)
            and o["value"] in {"1", "2", "3"}
            and isinstance(o["label"], str)
            and 1 <= len(o["label"]) <= 80
            and type(o["confirm"]) is bool
            for o in options
        )
        and len({o["value"] for o in options}) == len(options)
    )


def microphone_label(device):
    name = " ".join(device["name"].split())
    if "@System32" in name:
        match = re.search(r";\(([^()]*)\)\)\s*$", name)
        if match:
            name = match[1]
    return name + " · " + device["hostapi"]
