"""Bounded Martin humor instructions; no model, game or memory-store execution."""

import json
from pathlib import Path

from martin_integration.catalog import lookup_command_id, normalize

from .chasm_memory_policy import HomeError, read_json
from .chasm_memory_store import atomic_json

MODES = {"off": "Выключен", "rare": "Редкий", "moderate": "Умеренный"}
# Original examples authored for this project, not copied from external corpora.
EXAMPLES = (
    ("Опять дождь.", "Зато пыль прибило. Всю, включая наши планы."),
    ("Давай коротко.", "Договорились. Даже вступление сократил."),
    ("Просто поговорим.", "Давай. Разговор хотя бы не требует верстака."),
    (
        "Вещей собралось много.",
        "У приключений есть недостаток: редко влезают в карман.",
    ),
    ("Опять забыл дорогу.", "Назовём это разведкой. Звучит гораздо увереннее."),
    ("Не будем спешить.", "Согласен. Пусть подвиги немного постоят в очереди."),
)
SERIOUS_STEMS = (
    "бой",
    "сраж",
    "атак",
    "умира",
    "умер",
    "опас",
    "здоров",
    "хп",
    "щит",
    "оруж",
    "инвентар",
    "координат",
    "сроч",
    "ошиб",
    "серьёз",
    "серьез",
    "тролл",
    "враг",
)
DISABLED = (
    "\nMARTIN_HUMOR_POLICY: отвечай по существу без шуток, иронии и поддразнивания. "
    "Точность CURRENT_SNAPSHOT и ограничения read-only имеют приоритет."
)


def settings_path(project):
    return Path(project) / ".chasm-memory-a7/humor-settings.json"


def load(project):
    path = settings_path(project)
    if not path.exists():
        return {"schema_version": 1, "mode": "rare"}
    data = read_json(path)
    if (
        set(data) != {"schema_version", "mode"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or not isinstance(data["mode"], str)
        or data["mode"] not in MODES
    ):
        raise HomeError("invalid_humor_settings")
    return data


def save(project, mode):
    if not isinstance(mode, str) or mode not in MODES:
        raise HomeError("invalid_humor_settings")
    path = settings_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"schema_version": 1, "mode": mode})


def eligible(text, facts):
    value = normalize(text)
    if (
        lookup_command_id(text) is not None
        or "/" in text
        or any(
            phrase in value
            for phrase in (
                "без шуток",
                "не шути",
                "не до шуток",
                "хватит шутить",
                "не смешно",
            )
        )
    ):
        return False
    combat = facts.get("telemetry", {}).get("combat", {})
    if combat.get("in_combat") is True:
        return False
    return not any(
        word.startswith(stem) for word in value.split() for stem in SERIOUS_STEMS
    )


def context(mode, text, facts, turn, *, include_example=True):
    if not isinstance(mode, str) or mode not in MODES:
        raise HomeError("invalid_humor_settings")
    if mode == "off" or not eligible(text, facts):
        return DISABLED
    value = normalize(text)
    requested = any(
        word.startswith(("пошути", "шутк", "анекдот")) for word in value.split()
    )
    interval = 4 if mode == "rare" else 2
    if not requested and turn % interval:
        return DISABLED
    policy = (
        "\nMARTIN_HUMOR_POLICY: ты спокойный доброжелательный напарник с сухим юмором. "
        "Если уместно, допустима одна короткая шутка, но она не обязательна. "
        "Без насмешек над игроком и без шуток в серьёзном разговоре. "
        "Не повторяй прежние шутки и не объясняй остроту. Не удлиняй ответ ради юмора. "
        "Не выдумывай наблюдения, инвентарь, врагов или выполненные действия. "
        "CURRENT_SNAPSHOT/read-only важнее стиля."
    )
    if not include_example:
        return policy
    example = EXAMPLES[(max(turn, 1) - 1) % len(EXAMPLES)]
    return (
        policy + " Следующий JSON — вымышленный "
        "пример манеры, не факты текущей игры и не реплика для дословного повтора: "
        + json.dumps(
            {"player_example": example[0], "martin_example": example[1]},
            ensure_ascii=False,
        )
    )


def append_context(base, block, limit=12000):
    # Style must never displace history/facts or cause an otherwise valid
    # Chasm payload to exceed its existing contract.
    if len(base) + len(block) <= limit:
        return base + block
    if len(base) + len(DISABLED) <= limit:
        return base + DISABLED
    return base
