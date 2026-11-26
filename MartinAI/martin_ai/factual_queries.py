"""A13.3 finite read-only questions; render only snapshot_facts-validated data."""

from datetime import UTC, datetime

from martin_integration.catalog import normalize

from .chasm_text import MODES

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


def render(intent, facts):
    if intent not in QUESTIONS:
        raise ValueError("unknown_factual_question")
    if intent == "health":
        text = f"По снимку здоровья: {facts['health']:g} из {facts['max_health']:g}."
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
        text = (
            "Bridge не передаёт список окружающих врагов, их число и координаты. "
            "Эти данные неизвестны."
        )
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
            "Проверяемые вопросы A13.3 (ответ без LLM, только свежий Bridge):",
            *("Мартин, " + phrases[0] + "?" for phrases in QUESTIONS.values()),
            "Ответ содержит источник и время проверки UTC.",
            "Эти ответы не записываются в подтверждённые факты или дневник.",
            "Другие формулировки остаются свободным диалогом модели.",
        ]
    )
