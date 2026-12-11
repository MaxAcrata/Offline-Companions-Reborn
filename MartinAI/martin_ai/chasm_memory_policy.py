"""Stage A storage policy. No transport or game execution.

Archived with the retired Chasm runtime. It keeps working on its own data, but
the error type is shared with the active path: one ``HomeError`` class for the
whole application, so a caller can never catch a look-alike.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .state_policy import HomeError  # noqa: F401 - re-exported for archive callers


@dataclass(frozen=True)
class Identity:
    world_uid: str
    companion_id: str

    def __post_init__(self):
        for value in (self.world_uid, self.companion_id):
            if (
                not isinstance(value, str)
                or not 1 <= len(value) <= 128
                or value != value.strip()
                or any(ord(c) < 32 for c in value)
            ):
                raise HomeError("invalid_identity")

    @property
    def namespace(self) -> str:
        raw = json.dumps([self.world_uid, self.companion_id], ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()

    @property
    def profile_id(self) -> str:
        return "martin-" + self.namespace[:24]


def bound(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if resolved == root.resolve() or not resolved.is_relative_to(root.resolve()):
        raise HomeError("path_outside_home")
    return resolved


def no_links(root: Path) -> None:
    pending = [root]
    while pending:
        path = pending.pop()
        if path.is_symlink() or path.is_junction():
            raise HomeError("linked_path")
        if path.is_dir():
            pending.extend(path.iterdir())


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def read_json(path: Path) -> dict:
    try:
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_object,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
        )
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise HomeError("invalid_json") from None


def validate_settings(settings: dict, identity: Identity) -> None:
    required_false = (
        ("llm", "orchestrator_enabled"),
        ("movement", "enabled"),
        ("movement", "offscreen_simulation"),
        ("persona", "enabled"),
        ("retrieval", "enabled"),
        ("self_improvement", "skill_execution_enabled"),
    )
    try:
        if (
            settings["profile"] != identity.profile_id
            or settings["llm"]["provider"] != "local"
        ):
            raise ValueError
        for group, key in required_false:
            if settings[group][key] is not False:
                raise ValueError
        for key in ("journaling_enabled", "skill_creation_enabled"):
            if type(settings["self_improvement"][key]) is not bool:
                raise ValueError
        if settings.get("api_keys") or settings["llm"].get("api"):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise HomeError("unsafe_settings") from None
