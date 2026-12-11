"""A13.2 presentation only: finite messages and help from the current catalog."""

from martin_integration.catalog import CATALOG_VERSION, iter_entries

AUTH_NOTICE = "токен Bridge не настроен; переподключитесь"

REASONS = {
    "missing_token": AUTH_NOTICE,
    "voice_control_denied": (
        "голосовой ввод служебных /команд запрещён; используйте текст"
    ),
    "command_channel_disabled": "игровые команды выключены — включите флажок",
    "memory_busy": "память обрабатывает предыдущий вопрос; повторите позже",
    "memory_unavailable": "память не готова; дождитесь запуска или переподключитесь",
    "session_unknown": "игровая сессия ещё не подтверждена",
    "session_mismatch": "игровая сессия изменилась; переподключитесь",
    "stale_context": "контекст игры устарел; переподключитесь",
    "stale_generation": "результат относится к предыдущему вводу",
    "duplicate": "эта запись уже обработана",
    "unaddressed": "нет обращения «Мартин» в начале фразы",
    "unsupported_language": "поддерживается только русская речь",
    "quality_rejected": "качество распознавания недостаточно",
    "empty_text": "распознанный текст пуст",
    "capacity_overflow": "слишком много записей в текущей сессии; переподключитесь",
    "origin_not_admissible": "источник текста не допускает игровую отправку",
    "unknown_catalog_id": "команда отсутствует в текущем каталоге",
    "intent_mismatch": "команда не совпала с распознанной фразой",
    "unknown_phrase": "фраза отсутствует в текущем каталоге",
    "bridge_unavailable": "Bridge недоступен",
    "unauthorized": "Bridge отклонил авторизацию; проверьте профиль New",
    "invalid_configuration": "настройка Bridge некорректна",
    "no_game_session": "нет активной игровой сессии",
    "queue_full": "очередь команд занята; команда не поставлена в очередь",
    "invalid_command": (
        "Bridge не поддерживает эту команду; требуется совместимая сборка"
    ),
    "legacy_toggle_unsupported": (
        "загруженный Bridge не поддерживает повтор-отмену для этой команды; "
        "требуется совместимая сборка"
    ),
    "transport_error": "связь с Bridge прервана; результат неизвестен",
    "observation_unavailable": "наблюдение Bridge недоступно; действие не проверено",
    "observation_queue_full": "очередь наблюдения занята; действие не проверено",
    "mode_confirmed": "выбранный режим подтверждён",
    "stance_confirmed": "боевая стойка подтверждена",
    "superseded": "команда заменена более новым запросом",
    "observation_window_expired": "окно наблюдения истекло; выполнение не установлено",
}


def refusal(reason):
    # Raw exception text / secrets must never become a user-facing reason.
    return REASONS.get(
        reason if isinstance(reason, str) else "",
        "проверка команды не пройдена; подробности в диагностике",
    )


def command_status(enabled, bound, *, closing=False, restarting=False):
    if not enabled:
        return "Игровые команды: выключены"
    if closing or restarting or not bound:
        return "Игровые команды: включены · ожидание подтверждённой игровой сессии"
    return "Игровые команды: включены · перед отправкой проверяется текущая сессия"


def model_status(mode, engine, model):
    name = {
        "local": "Локальная модель",
        "magnitude": "Magnitude",
        "lora": "Qwen3.5-4B + Martin LoRA",
    }.get(engine, "OpenAI API")
    state = {
        "starting": "ожидание готовности сеанса",
        "choice": "нужно решение по истории",
        "dialogue": "сеанс готов",
        "busy": "ожидание ответа",
        "command": "обработка запроса памяти",
        "stopping": "завершение сеанса",
        "stopped": "сеанс закрыт",
    }.get(mode, "состояние неизвестно")
    return f"Модель: {name} · {state}" + (
        f" · {model}" if engine not in ("local", "magnitude", "lora") else ""
    )


def command_help():
    lines = [
        f"Голосовые команды · каталог v{CATALOG_VERSION}",
        "ON → удерживайте левый CTRL → говорите → отпустите CTRL.",
        (
            "Без обращения — обычный диалог; "
            "с «Мартин» точные фразы ниже выполняют команды."
        ),
        (
            "Иные вопросы с обращением тоже остаются диалогом. "
            "Само имя не запускает действие."
        ),
        "Флажок игровых команд включён при запуске. Его можно выключить вручную.",
        "Текстовый ввод и ответы модели не запускают игровые действия.",
        "Ниже фразы текущего встроенного каталога; Bridge проверяется перед отправкой.",
        "",
    ]
    for entry in iter_entries():
        lines.append(entry.ru_label + ":")
        lines.extend("  • " + phrase for phrase in entry.phrases)
        if entry.confirmation.mode == "toggle_readback":
            lines.append(
                "  повтор той же фразы при активном режиме отменяет его → «"
                + entry.confirmation.cancel_phrase
                + "»"
            )
    lines.extend(
        [
            "",
            (
                "Рабочие режимы и четыре старые команды "
                "(за мной/дерево/камень/ремонт) переключаются как пункт меню: "
                "повтор фразы при активном состоянии отменяет его."
            ),
            (
                "Повтор боевых стоек сохраняет стойку; "
                "отмена повтором ещё не реализована — "
                "их отменяют только игровым меню."
            ),
            (
                "Фраза должна совпасть точно; обсуждение "
                "(«Мартин, расскажи про рыбу») остаётся диалогом "
                "и ничего не переключает."
            ),
            "Подтверждение режима не доказывает фактическую добычу/улов/готовку.",
        ]
    )
    return "\n".join(lines)
