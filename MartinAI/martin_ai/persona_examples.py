"""Deterministic bounded example selector for Martin persona v1.

Selects at most one additional example per turn (the card's mes_example counts
as one of the two allowed).  Zero is valid.  No model, embedding or retrieval.

Selection is based on scene, topic-keyword overlap and anti-repetition.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_LIB_PATH = (
    Path(__file__).resolve().parents[1]
    / "chasm"
    / "profiles"
    / "valheim-martin-persona-v1"
    / "examples.json"
)

# Maximum TOTAL examples in the prompt (mes_example + dynamically selected).
MAX_TOTAL = 2

# Minimum topic-keyword overlap to consider an example relevant.
_MIN_OVERLAP = 1

# Scene compatibility: which example scenes are valid for a given runtime scene.
_SCENE_COMPAT = {
    "casual": {"casual"},
    "combat": {"casual"},
    "recovery": {"recovery", "casual"},
    "resting": {"casual"},
}

# Stop-humour request stems.
_STOP_HUMOR = ("хватит шутить", "не шути", "без шуток", "не до шуток", "не смешно")

# Humour request stems.
_REQUEST_HUMOR = ("пошути", "шутк", "анекдот", "расскажи смешн", "смешное")

# Long-answer request stems.
_LONG_ANSWER = (
    "подробно",
    "расскажи",
    "объясни",
    "историю",
    "история",
    "подробнее",
    "пошагово",
    "расскажи подробно",
)

# Short-answer request stems.
_SHORT_ANSWER = ("коротко", "двумя словами", "одним предложением", "покороче")

# Fiction request stems.
_FICTION = ("придумай", "выдумай", "сочини", "фантази", "сказк", "историю про")


def _load_library() -> list[dict]:
    data = json.loads(_LIB_PATH.read_text(encoding="utf-8"))
    return data["examples"]


def _topic_match(example_topics: str, user_tokens: set[str]) -> int:
    """Count overlapping stems between example topic words and user tokens."""
    topic_words = set(re.findall(r"\w+", example_topics.lower()))
    return len(topic_words & user_tokens)


def _detect_humor_stop(user_text: str) -> bool:
    value = user_text.lower()
    return any(stem in value for stem in _STOP_HUMOR)


def _detect_humor_request(user_text: str) -> bool:
    value = user_text.lower()
    return any(stem in value for stem in _REQUEST_HUMOR)


def _detect_long_answer(user_text: str) -> bool:
    value = user_text.lower()
    return any(stem in value for stem in _LONG_ANSWER)


def _detect_short_answer(user_text: str) -> bool:
    value = user_text.lower()
    return any(stem in value for stem in _SHORT_ANSWER)


def _detect_fiction(user_text: str) -> bool:
    value = user_text.lower()
    return any(stem in value for stem in _FICTION)


def _detect_topic(user_text: str) -> str:
    """Map user text to a topic tag for matching."""
    value = user_text.lower()
    if _detect_humor_stop(value):
        return "humor_stop"
    if _detect_humor_request(value):
        return "humor"
    if _detect_fiction(value):
        return "fiction"
    if _detect_long_answer(value):
        return "long_answer"
    if _detect_short_answer(value):
        return "short_answer"
    if any(
        w in value for w in ("щит", "меч", "топор", "броня", "снаряжение", "оружие")
    ):
        return "unknown_sensor"
    if any(w in value for w in ("враг", "тролл", "атак", "бой", "сраж")):
        return "action_boundary"
    if any(w in value for w in ("устал", "отдохн", "перерыв", "выздоров", "лечит")):
        return "recovery"
    if any(w in value for w in ("не согласен", "не думаю", "а если", "может лучше")):
        return "disagreement"
    if any(w in value for w in ("помнишь", "напомни", "как я люблю", "предпочит")):
        return "confirmed_facts"
    if any(w in value for w in ("тяжёлый", "плохой", "грустн", "одинок", "трудн")):
        return "support"
    return "camaraderie"


def select(
    user_text: str,
    scene: str,
    humor_mode: str,
    turn: int,
    recent_ids: tuple[str, ...] = (),
) -> list[dict]:
    """Return 0-1 example dicts (mes_example already counts as one).

    Deterministic: same inputs always produce the same output.
    Anti-repetition: examples in ``recent_ids`` are excluded.
    """
    if not isinstance(user_text, str) or not user_text.strip():
        return []

    # Total budget: mes_example (1) + selected (0-1) <= MAX_TOTAL.
    budget = MAX_TOTAL - 1  # room for one dynamic example
    if budget <= 0:
        return []

    library = _load_library()
    topic = _detect_topic(user_text)
    user_tokens = set(re.findall(r"\w+", user_text.lower()))
    allowed_scenes = _SCENE_COMPAT.get(scene, {"casual"})

    # Score each example: topic match + scene compat + keyword overlap.
    scored: list[tuple[int, int, dict]] = []
    for idx, ex in enumerate(library):
        if ex["id"] in recent_ids:
            continue
        if ex["scene"] not in allowed_scenes:
            continue
        # Humour suppression: skip humour examples when humor is off or stopped.
        if humor_mode == "off" and ex["topic"] in ("humor",):
            continue
        if _detect_humor_stop(user_text) and ex["topic"] in ("humor",):
            continue

        score = 0
        if ex["topic"] == topic:
            score += 3
        score += _topic_match(ex.get("note", "") + " " + ex["topic"], user_tokens)

        # Scene-specific boosts.
        if scene == "recovery" and ex["topic"] == "recovery":
            score += 2
        if _detect_humor_request(user_text) and ex["topic"] == "humor":
            score += 2
        if _detect_humor_stop(user_text) and ex["topic"] == "humor_stop":
            score += 2
        if _detect_fiction(user_text) and ex["topic"] == "fiction":
            score += 2
        if _detect_long_answer(user_text) and ex["topic"] == "long_answer":
            score += 2
        if _detect_short_answer(user_text) and ex["topic"] == "short_answer":
            score += 2

        if score >= _MIN_OVERLAP:
            scored.append((score, idx, ex))

    if not scored:
        return []

    # Deterministic: highest score first, then original order.
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [scored[0][2]]


def format_block(selected: list[dict]) -> str:
    """Format selected examples for extraContext injection."""
    if not selected:
        return ""
    parts = []
    for ex in selected:
        parts.append(
            f"\nEXAMPLE (style only, not facts or required phrasing):\n"
            f"Player: {ex['user']}\nMartin: {ex['martin']}"
        )
    return "".join(parts)
