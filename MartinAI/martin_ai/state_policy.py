"""Storage policy shared by every Martin state file. No transport, no game calls."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


class HomeError(Exception):
    """Public diagnostics contain codes only, never JSON bodies or secrets."""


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
