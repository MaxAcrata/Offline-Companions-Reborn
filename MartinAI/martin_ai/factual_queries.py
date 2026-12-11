"""A13.3 finite read-only questions; render only snapshot_facts-validated data."""

from datetime import UTC, datetime

from martin_integration.catalog import normalize

from .bridge_snapshot import MODES

QUESTIONS = {
    "health": (
        "сколько у тебя здоровья",
        "что у тебя с здоровьем",
        "что у тебя со здоровьем",
        "какой уровень здоровья",
        "какой уровень здороья",
        "сколько у тебя осталось здоровья",
        "сколько здоровья осталось",
        "сколько здоровья у тебя",
        "какое у тебя здоровье",
        "сколько у тебя хп",
        "какие у тебя хп",
        "какой у тебя хп",
        "как твое здоровье",
        "как твоё здоровье",
        "как твое хп",
        "как твоё хп",
        "покажи здоровье",
        "покажи хп",
    ),
    "mode": (
        "какой у тебя режим",
        "какой у тебя сейчас режим",
        "что у тебя за режим",
        "какой режим у тебя выбран",
    ),
    "target": (
        "есть ли у тебя цель",
        "есть ли у тебя сейчас цель",
        "есть ли у тебя подтверждённая цель",
        "есть ли у тебя подтвержденная цель",
        "есть ли у тебя сейчас подтверждённая цель",
        "какая у тебя цель",
        "кто твоя текущая цель",
    ),
    "equipment": ("что у тебя экипировано", "какая у тебя экипировка"),
    "weapon": ("какое у тебя оружие", "что у тебя в руках"),
    "shield": ("есть ли у тебя щит", "какой у тебя щит", "у тебя есть щит"),
    "inventory": (
        "что у тебя в инвентаре",
        "что у тебя в сумке",
        "покажи инвентарь",
    ),
    "enemies": (
        "есть ли враги рядом",
        "есть ли рядом враги",
        "есть ли вокруг враги",
        "сколько врагов рядом",
        "сколько рядом врагов",
        "что известно об окружающих врагах",
        "где стоит тролль",
        "где тролль",
        "сколько троллей рядом",
        "где стоят враги",
        # MARTIN-PERCEPTION-GROUPS-01: ordinary equivalent questions route to
        # the same validated enemy view. Exact-phrase matching only; questions
        # about players/companions keep their own intents or free dialogue.
        "кто рядом",
        "кто рядом из врагов",
        "какие враги рядом",
        "какие враги вокруг",
        "что за враги рядом",
        "сколько врагов вокруг",
    ),
    "position": (
        "где ты стоишь",
        "где ты находишься",
        "где ты сейчас",
        "как далеко ты от меня",
    ),
    "work": (
        "что известно о твоей работе",
        "какие контроллеры активны",
        "ты сейчас работаешь",
    ),
    "rest": ("ты сейчас отдыхаешь", "ты отдыхаешь", "ты спишь", "ты отдохнул"),
    # MARTIN-CREATURE-IDENTIFICATION-01 (§7): deterministic opponent-identity
    # routes. Answers combine validated target telemetry with catalog
    # reference rules; stars without an authoritative field stay UNKNOWN.
    "target_species": (
        "кто твоя цель",
        "что это за противник",
        "что это за враг",
        "что за существо твоя цель",
        "кто на тебя напал",
    ),
    "target_stars": (
        "сколько у него звёзд",
        "сколько у него звезд",
        "сколько звёзд у цели",
        "сколько звезд у цели",
        "сколько у цели звёзд",
        "сколько у цели звезд",
    ),
    "star_rules_1": (
        "чем опасен однозвёздный противник",
        "чем опасен однозвездный противник",
        "что значит одна звезда у существа",
        "что значит одна звёзда у существа",
    ),
    "star_rules_2": (
        "чем опасен двухзвёздный противник",
        "чем опасен двухзвездный противник",
        "что значат две звезды у существа",
        "что значат две звёзды у существа",
    ),
    "star_rules_any": (
        "что дают звёзды существам",
        "что дают звезды существам",
        "как работают звёзды у существ",
        "как работают звезды у существ",
        "что означают звёзды у противника",
        "что означают звезды у противника",
    ),
    # CONTEXT-GROUNDING-01: player state is never exported by the bridge;
    # answer deterministically instead of letting the model guess from
    # Martin's own snapshot.
    "player_health": (
        "сколько у меня здоровья",
        "сколько у меня сейчас здоровья",
        "сколько у меня хп",
        "сколько у меня сейчас хп",
        "какое у меня здоровье",
        "какое у меня сейчас здоровье",
        "как моё здоровье",
        "как мое здоровье",
        "что у меня со здоровьем",
        "что у меня с здоровьем",
        "сколько у меня осталось здоровья",
        "я ранен",
        "я сильно ранен",
        "у меня мало здоровья",
        "что со мной",
        "как я",
    ),
    "overview": (
        "какой у тебя сейчас режим и есть ли у тебя цель",
        "что известно о твоём текущем режиме и есть ли у тебя подтверждённая цель",
        "что известно о твоем текущем режиме и есть ли у тебя подтвержденная цель",
        "какой режим у тебя выбран и что известно о твоей работе ты сейчас отдыхаешь",
    ),
}
PHRASES = {
    phrase: intent for intent, phrases in QUESTIONS.items() for phrase in phrases
}


def classify(text):
    if not isinstance(text, str):
        return None
    value = normalize(text)
    if value.startswith("мартин "):
        value = value.removeprefix("мартин ")
    return PHRASES.get(value)


def _equipment(facts, field, label):
    value = facts["telemetry"]["equipment"][field]
    return (
        f"{label} по данным Bridge: «{value}»."
        if value
        else (
            f"{label}: достоверных данных нет. "
            "Отсутствие поля не означает отсутствие предмета."
        )
    )


def _target(facts):
    combat = facts["telemetry"]["combat"]
    if combat["has_target"] is False:
        return (
            "Подтверждённой текущей цели нет. Это не означает, что вокруг нет врагов."
        )
    if combat["has_target"] is True:
        name = combat["target_name"]
        return (
            f"В телеметрии указана текущая цель: «{name}»."
            if name
            else "В телеметрии есть текущая цель; её имя не передано."
        ) + (" Видимость, расстояние до цели и число врагов не установлены.")
    return "Достоверных данных о текущей цели нет. Окружающие враги не установлены."


def _mode(facts):
    mode = MODES.get(facts["mode_code"])
    if mode is None:
        return "Достоверных данных о выбранном режиме нет."
    return f"Выбран режим {mode}. Это не подтверждает фактическое действие."


def _work(facts):
    controllers = facts["telemetry"]["activity"]["controllers"]
    names = {
        "harvest": "сбор ресурсов",
        "repair": "ремонт",
        "upkeep": "обслуживание",
        "smelt": "плавка",
        "farm": "ферма",
        "cook": "готовка",
        "hunt": "охота",
        "fish": "рыбалка",
    }
    active = [label for key, label in names.items() if controllers[key] is True]
    partial = any(controllers[key] is None for key in names)
    if active:
        text = "Активные контроллеры: " + ", ".join(active) + "."
        if partial:
            text += " По части контроллеров данных нет."
        return text + " Активность контроллера не доказывает выполненную работу."
    if partial:
        return "Нет достаточных данных об активности рабочих контроллеров."
    return "Все передаваемые рабочие контроллеры неактивны на момент проверки."


def _rest(facts):
    rest = facts["telemetry"]["rest"]
    labels = {
        "resting": "Отдых сейчас",
        "sleeping": "Сон сейчас",
        "rested": "Эффект бодрости",
    }
    return " ".join(
        f"{label}: " + {True: "да", False: "нет", None: "нет данных"}[rest[key]] + "."
        for key, label in labels.items()
    )


def _target_name(facts):
    """Combat target as TARGET telemetry data (GROUPS-01): never a
    surrounding-enemy observation and never asserted hostile by species."""
    telemetry = facts.get("telemetry") if isinstance(facts, dict) else None
    combat = telemetry.get("combat") if isinstance(telemetry, dict) else None
    combat = combat if isinstance(combat, dict) else {}
    if combat.get("has_target") is not True:
        return None
    name = combat.get("target_name")
    if isinstance(name, str) and name.strip():
        return f"«{name.strip()}»"
    return "«цель без имени»"


def _enemies_answer(facts):
    """Deterministic surrounding-enemy answer from the validated enemy view.

    MARTIN-PERCEPTION-GROUPS-01: explicit questions about nearby enemies use
    the SAME validated view as the warnings, including during combat (the
    automatic in_combat warning gate never suppresses a factual answer).
    UNKNOWN-first: partial coverage states a lower bound; missing/stale/
    foreign data is reported as missing data, never as an observed empty
    scene; a fresh complete scan scopes its result to the observation zone;
    a known combat TARGET is distinguished from surrounding enemies and never
    counted as an extra instance.
    """
    from martin_live import perception as perception_contract

    status = facts.get("perception_status") if isinstance(facts, dict) else None
    enemies = facts.get("perception_enemies") if isinstance(facts, dict) else None
    enemies = enemies if isinstance(enemies, list) else []
    target = _target_name(facts)
    if status in ("available", "partial"):
        line = perception_contract.enemy_answer_text(
            enemies, lower_bound=status == "partial"
        )
        unnamed = perception_contract.unclassified_count(enemies)
        if line is not None:
            # G2: a mixed known/unknown scene never silently drops the
            # confirmed-but-unnameable instances.
            if unnamed:
                return f"{line} Также подтверждены враги неизвестного вида: {unnamed}."
            return line
        if unnamed:
            # G2: confirmed enemies of unknown species are NOT an empty
            # scene; they are reported as present but unidentifiable.
            return (
                "В зоне наблюдения подтверждены враги, чей вид мне неизвестен: "
                f"{unnamed}. Я не могу их назвать или опознать."
            )
        if status == "partial":
            text = (
                "В доступной части обзора враги сейчас не подтверждены; "
                "обзор неполный, так что это не доказывает их отсутствие."
            )
        else:
            text = "В зоне наблюдения сейчас не подтверждено врагов."
        if target is not None:
            text += (
                f" Отдельно известна текущая цель по телеметрии: {target}; "
                "она не считается подтверждённым врагом вокруг."
            )
        return text
    if target is not None:
        return (
            f"Известна только текущая цель по телеметрии: {target}. "
            "Данные об окружающих врагах сейчас недоступны, "
            "поэтому я не подтвержу, кто ещё рядом."
        )
    return (
        "Сейчас у меня нет свежих данных об окружающих врагах: "
        "снимок недоступен или устарел."
    )


_PLAYER_HEALTH_UNKNOWN = (
    "Я не вижу твоё состояние: игра не передаёт мне здоровье игрока. "
    "Здоровье в моём снимке — только моё, я не могу приписать его тебе. "
    "Скажи сам, если тебе нужна помощь."
)


def _player_health_answer(facts):
    """Deterministic answer about the PLAYER's own health (CONTEXT-02).

    Reads only the validated ``facts['player']`` block.  Martin's flat
    health/max_health never stand in for the player's values, and unknown data
    keeps the honest refusal without any numbers.
    """
    player = facts.get("player") if isinstance(facts, dict) else None
    player = player if isinstance(player, dict) else {}
    health, max_health = player.get("health"), player.get("max_health")
    if (
        type(health) not in (int, float)
        or type(max_health) not in (int, float)
        or not 0 < max_health
        or not 0 <= health <= max_health
    ):
        return _PLAYER_HEALTH_UNKNOWN
    text = f"По данным Bridge у тебя {health:.0f} здоровья из {max_health:.0f}"
    pct = player.get("health_pct")
    if type(pct) is int and 0 <= pct <= 100:
        text += f" ({pct}%)"
    return text + ". Это твоё здоровье из снимка, а не моё."


def creature_visibility(facts, species_id):
    """Report what current perception confirms about one referenced species."""
    from martin_live import perception

    if species_id is None:
        return "О каком существе ты спрашиваешь?"
    status = facts.get("perception_status")
    if status not in {"available", "partial"}:
        return "Сейчас нет свежих данных обзора. Не могу подтвердить, что он рядом."
    enemies = facts.get("perception_enemies")
    groups = perception.enemy_groups(enemies)
    for group in groups:
        if group["species_id"] == species_id:
            line = perception.group_warning_text(
                group["species_code"], group["count"], lower_bound=status == "partial"
            )
            if line is not None:
                return line
    if status == "partial" or perception.unclassified_count(enemies):
        return "Не могу подтвердить, что он рядом. Данных обзора пока недостаточно."
    return "Сейчас я его не вижу. Где он, не знаю."


def render(intent, facts):
    if intent not in QUESTIONS:
        raise ValueError("unknown_factual_question")
    if intent.startswith("star_rules"):
        # Reference knowledge only: needs no current target and never
        # implies one exists. The catalog is not live telemetry.
        from . import creatures

        stars = {"star_rules_1": 1, "star_rules_2": 2}.get(intent)
        return (
            creatures.describe_star_rules(stars)
            + " Источник: справочник стандартных правил игры, версия каталога "
            + creatures.CATALOG_VERSION
            + " (сверена с билдом "
            + creatures.GAME_VERSION_VERIFIED
            + ")."
        )
    if intent in {"target_species", "target_stars"}:
        from . import creatures

        telemetry = facts.get("telemetry") if isinstance(facts, dict) else None
        combat = telemetry.get("combat") if isinstance(telemetry, dict) else None
        combat = combat if isinstance(combat, dict) else {}
        if intent == "target_species":
            text = creatures.describe_target(combat)
        elif combat.get("has_target") is not True:
            text = "Актуальных данных о цели сейчас нет."
        else:
            entry = creatures.identify_by_name(combat.get("target_name"))
            who = (
                " Вид цели: " + entry.ru_name.lower() + "."
                if entry is not None
                else " Точный вид цели по переданному имени не определён."
            )
            text = (
                "Количество звёзд мне не передано: контракт Bridge передаёт"
                " только имя цели." + who + " " + creatures.describe_star_rules(None)
            )
        observed = (
            datetime.fromisoformat(facts["observed_at_utc"])
            .astimezone(UTC)
            .strftime("%H:%M:%S UTC")
        )
        return text + f" Источник: Bridge, проверка {observed}."
    if intent == "health":
        # Round for presentation only; retain precise values in validated facts.
        return f"Здоровье {facts['health']:.0f} из {facts['max_health']:.0f}"
    elif intent == "mode":
        text = _mode(facts)
    elif intent == "target":
        text = _target(facts)
    elif intent in {"weapon", "shield"}:
        text = _equipment(
            facts, intent + "_name", "Оружие" if intent == "weapon" else "Щит"
        )
    elif intent == "equipment":
        text = " ".join(
            _equipment(facts, key + "_name", label)
            for key, label in (
                ("weapon", "Оружие"),
                ("shield", "Щит"),
                ("tool", "Инструмент"),
            )
        )
        text += " Это не полный инвентарь."
    elif intent == "inventory":
        text = (
            "Полный состав инвентаря Bridge не передаёт. "
            "Он неизвестен; экипировка не заменяет содержимое сумки."
        )
    elif intent == "enemies":
        text = _enemies_answer(facts)
    elif intent == "position":
        pos = facts["position_m"]
        text = (
            "Мои мировые координаты по снимку: "
            f"X={pos['x']:g}, Y={pos['y']:g}, Z={pos['z']:g}. "
            f"Расстояние до игрока: {facts['distance_to_player_m']:g} м. "
            "Это не координаты врагов."
        )
    elif intent == "work":
        text = _work(facts)
    elif intent == "rest":
        text = _rest(facts)
    elif intent == "player_health":
        text = _player_health_answer(facts)
    else:
        text = " ".join((_mode(facts), _target(facts), _work(facts), _rest(facts)))
    observed = (
        datetime.fromisoformat(facts["observed_at_utc"])
        .astimezone(UTC)
        .strftime("%H:%M:%S UTC")
    )
    return text + f" Источник: Bridge, проверка {observed}."


def question_help():
    return "\n".join(
        [
            "Проверяемые вопросы (ответ без LLM; состояние — по свежему Bridge,",
            "справка о звёздах — по локальному каталогу стандартных правил):",
            *("Мартин, " + phrases[0] + "?" for phrases in QUESTIONS.values()),
            "Источник и время UTC указаны для Bridge-вопросов, кроме здоровья.",
            "Эти ответы не записываются в подтверждённые факты или дневник.",
            "Другие формулировки остаются свободным диалогом модели.",
        ]
    )
