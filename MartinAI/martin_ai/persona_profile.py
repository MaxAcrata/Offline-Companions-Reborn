"""Versioned persona selection; modes own separate homes, never migrate history."""

from __future__ import annotations

import os
from pathlib import Path

from .chasm_memory_policy import HomeError, read_json
from .chasm_memory_store import atomic_json

MODES = {"persona": "Persona v1 · характер Martin", "legacy": "A14 · прежняя карточка"}
ENVIRONMENT_KEY = "MARTIN_PERSONA_PROFILE"


def path_for(project: Path) -> Path:
    return project / ".chasm-memory-a7/persona-profile-settings.json"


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
    path.parent.mkdir(exist_ok=True)
    atomic_json(path, {"schema_version": 1, "mode": mode})


def memory_arguments(project: Path, environment=None) -> list[str]:
    env = os.environ if environment is None else environment
    # An explicitly frozen child mode wins over a later GUI preference change.
    mode = env.get(ENVIRONMENT_KEY)
    if mode is None:
        mode = load(project)["mode"]
    if mode not in MODES:
        raise HomeError("invalid_persona_profile_settings")
    return ["--memory-only", *(["--candidate"] if mode == "persona" else [])]
