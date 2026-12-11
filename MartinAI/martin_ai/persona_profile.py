"""Versioned persona selection; modes own separate homes, never migrate history."""

from __future__ import annotations

from pathlib import Path

from .state_policy import HomeError, read_json
from .state_store import STATE_NAME, atomic_json

MODES = {"persona": "Persona v1 · характер Martin", "legacy": "A14 · прежняя карточка"}
ENVIRONMENT_KEY = "MARTIN_PERSONA_PROFILE"


def path_for(project: Path) -> Path:
    return project / STATE_NAME / "persona-profile-settings.json"


def load(project: Path) -> dict:
    path = path_for(project)
    try:
        data = (
            read_json(path)
            if path.exists()
            else {"schema_version": 1, "mode": "persona"}
        )
    except HomeError:
        raise HomeError("invalid_persona_profile_settings") from None
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "mode"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or not isinstance(data["mode"], str)
        or data["mode"] not in MODES
    ):
        raise HomeError("invalid_persona_profile_settings")
    return data


def save(project: Path, mode: str) -> None:
    if mode not in MODES:
        raise HomeError("invalid_persona_profile_settings")
    path = path_for(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"schema_version": 1, "mode": mode})
