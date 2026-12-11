"""Validated chara_card_v2 character definition loaded from the project data."""

from __future__ import annotations

import json
from pathlib import Path

from .state_policy import HomeError

PROFILES = {
    "persona": "valheim-martin-persona-v1",
    "legacy": "valheim-martin-readonly",
}
_REQUIRED = (
    "description",
    "personality",
    "scenario",
    "system_prompt",
    "post_history_instructions",
)
MAX_FIELD_CHARS = 8000


def path_for(project: Path, mode: str) -> Path:
    profile = PROFILES.get(mode)
    if profile is None:
        raise HomeError("invalid_persona_profile_settings")
    return project / "persona" / profile / "Martin.card.json"


def load(project: Path, mode: str) -> dict:
    """Return the card data block; only the fields Martin actually prompts with."""
    path = path_for(project, mode)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        raise HomeError("unsupported_card") from None
    data = raw.get("data") if isinstance(raw, dict) else None
    if (
        not isinstance(data, dict)
        or raw.get("spec") != "chara_card_v2"
        or data.get("name") != "Martin"
        or any(
            not isinstance(data.get(field), str) or not data[field].strip()
            for field in _REQUIRED
        )
        or any(len(data[field]) > MAX_FIELD_CHARS for field in _REQUIRED)
    ):
        raise HomeError("unsupported_card")
    return {field: data[field] for field in _REQUIRED}


def examples_path(project: Path) -> Path:
    return project / "persona" / PROFILES["persona"] / "examples.json"
