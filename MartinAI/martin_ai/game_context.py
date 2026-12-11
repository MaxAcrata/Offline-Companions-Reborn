"""Optional companion.telemetry facts; never infer LOS, causes or safety."""

from __future__ import annotations

import math
from typing import Any

CONTROLLERS = ("harvest", "repair", "upkeep", "smelt", "farm", "cook", "hunt", "fish")
MAX_TEXT = 256
MAX_TEXT_KEEP = 160
MAX_NUMBER = 1e6
MAX_COMFORT = 100
MAX_REASON_AGE_S = 180
MAX_DESCRIPTION_AGE_S = 90


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _bool(value: Any) -> bool | None:
    return value if type(value) is bool else None


def _text(value: Any) -> str | None:
    if not isinstance(value, str) or not value or len(value) > MAX_TEXT:
        return None
    # Reject role delimiters, multiline directives and control characters. All
    # surviving strings remain JSON DATA, never interpolated into instructions.
    if any(not c.isprintable() or c in "<>{}`" for c in value):
        return None
    return value[:MAX_TEXT_KEEP]


def _number(value: Any, maximum: float = MAX_NUMBER) -> int | float | None:
    # Ints are range-checked without float conversion: math.isfinite(10**400)
    # raises OverflowError and would reject the whole snapshot instead of one field.
    if type(value) is int:
        return value if 0 <= value <= maximum else None
    if type(value) is float and math.isfinite(value) and 0 <= value <= maximum:
        return value
    return None


def optional_facts(raw: Any) -> dict:
    """Build a full UNKNOWN-first frame from optional Bridge telemetry."""
    raw_obj = _obj(raw)
    combat, equipment = _obj(raw_obj.get("combat")), _obj(raw_obj.get("equipment"))
    activity, rest = _obj(raw_obj.get("activity")), _obj(raw_obj.get("rest"))
    reported = _obj(activity.get("reported"))
    reason_age = _number(reported.get("reason_age_s"), MAX_REASON_AGE_S)
    doing_age = _number(reported.get("description_age_s"), MAX_DESCRIPTION_AGE_S)
    return {
        "combat": {
            "in_combat": _bool(combat.get("in_combat")),
            "hunt_mode": _bool(combat.get("hunt_mode")),
            "has_target": _bool(combat.get("has_target")),
            "target_name": _text(combat.get("target_name"))
            if combat.get("has_target") is True
            else None,
            "retreating": _bool(combat.get("retreating")),
            "retreat_reason": _text(combat.get("retreat_reason")),
        },
        "equipment": {
            key: _text(equipment.get(key))
            for key in ("weapon_name", "shield_name", "tool_name")
        },
        "activity": {
            "controllers": {
                key: _bool(_obj(activity.get("controllers")).get(key))
                for key in CONTROLLERS
            },
            "harvest_state": _text(activity.get("harvest_state")),
            "reported_description": _text(reported.get("description"))
            if doing_age is not None
            else None,
            "description_age_s": doing_age,
            "reported_reason": _text(reported.get("reason"))
            if reason_age is not None
            else None,
            "reason_age_s": reason_age,
        },
        "rest": {
            **{key: _bool(rest.get(key)) for key in ("resting", "sleeping", "rested")},
            "comfort": _number(rest.get("comfort"), MAX_COMFORT),
            "remaining_s": _number(rest.get("remaining_s")),
        },
    }


def telemetry_available(raw: Any) -> bool:
    """True only when Bridge sent a non-empty telemetry object."""
    return isinstance(raw, dict) and bool(raw)


# Session/context/source loss: the last GUI summary can no longer be trusted.
CONTEXT_LOSS_CODES = frozenset(
    {
        "state_unavailable",
        "binding_changed",
        "session_changed",
        "session_changed_reply_discarded",
        "new_epoch_choose_continue_or_new_conversation",
        "previous_outcome_unknown_choose_new_conversation",
        "local_unavailable_no_retry",
        "local_http_error",
        "http_error",
        "bridge_client_required",
    }
)


def diagnostic_view(facts: dict, *, telemetry: bool, epoch: int | None = None) -> dict:
    """Compact GUI whitelist derived from an already-validated snapshot."""
    block = facts.get("telemetry")
    if not isinstance(block, dict):
        block = {}
    combat = block.get("combat")
    if not isinstance(combat, dict):
        combat = {}
    equipment = block.get("equipment")
    if not isinstance(equipment, dict):
        equipment = {}
    rest = block.get("rest")
    if not isinstance(rest, dict):
        rest = {}
    activity = block.get("activity")
    if not isinstance(activity, dict):
        activity = {}
    controllers = activity.get("controllers")
    if not isinstance(controllers, dict):
        controllers = {}
    if telemetry:
        states = {key: _bool(controllers.get(key)) for key in CONTROLLERS}
        active: list | None = [key for key in CONTROLLERS if states[key] is True]
        # Completeness is about controller knowledge, not about telemetry presence.
        partial = any(states[key] is None for key in CONTROLLERS)
    else:
        active = None  # UNKNOWN, never rendered as "нет"
        partial = True
    return {
        "available": True,
        "source": "Bridge",
        "observed_at_utc": facts.get("observed_at_utc"),
        "epoch": epoch if type(epoch) is int else None,
        "telemetry": telemetry,
        "selected_mode": facts.get("selected_mode"),
        "in_combat": combat.get("in_combat"),
        "has_target": combat.get("has_target"),
        "target_name": combat.get("target_name"),
        "weapon_name": equipment.get("weapon_name"),
        "controllers_active": active,
        "controllers_partial": partial,
        "harvest_state": activity.get("harvest_state"),
        "resting": rest.get("resting"),
        "sleeping": rest.get("sleeping"),
        "rested": rest.get("rested"),
    }


def unavailable_view() -> dict:
    return {
        "available": False,
        "source": "Bridge",
        "observed_at_utc": None,
        "epoch": None,
        "telemetry": False,
        "selected_mode": None,
        "in_combat": None,
        "has_target": None,
        "target_name": None,
        "weapon_name": None,
        "controllers_active": None,
        "controllers_partial": True,
        "harvest_state": None,
        "resting": None,
        "sleeping": None,
        "rested": None,
    }
