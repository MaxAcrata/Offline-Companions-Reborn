"""Append-only dialogue history per (world, companion); no model, no network."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from .state_policy import HomeError
from .state_store import home_lock

MAX_MESSAGE_CHARS = 4000
LOAD_TURNS = 12
FILE_NAME = "dialogue.jsonl"


class HistoryStore:
    """One JSONL file per identity and card; a lock serializes append and rewrite."""

    def __init__(self, home: Path, scope: str = "persona"):
        if scope not in {"persona", "legacy"}:
            raise HomeError("invalid_persona_profile_settings")
        self.home = home
        self.path = home / "history" / scope / FILE_NAME
        self.lock = home / "history" / scope / ".lock"

    def _read(self) -> list[dict]:
        if not self.path.exists():
            return []
        turns = []
        try:
            raw = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise HomeError("history_unreadable") from None
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                raise HomeError("invalid_history") from None
            if (
                not isinstance(item, dict)
                or set(item) != {"user", "assistant"}
                or not isinstance(item["user"], str)
                or not isinstance(item["assistant"], str)
                or not item["user"]
                or not item["assistant"]
                or len(item["user"]) > MAX_MESSAGE_CHARS
                or len(item["assistant"]) > MAX_MESSAGE_CHARS
            ):
                raise HomeError("invalid_history")
            turns.append(item)
        return turns

    def load(self, limit: int = LOAD_TURNS) -> list[dict]:
        """Oldest-first chat messages for the prompt, newest turns only."""
        if type(limit) is not int or limit < 1:
            raise HomeError("invalid_history")
        turns = self._read()[-limit:]
        messages = []
        for item in turns:
            messages.append({"role": "user", "content": item["user"]})
            messages.append({"role": "assistant", "content": item["assistant"]})
        return messages

    def append(self, user: str, assistant: str) -> None:
        for value in (user, assistant):
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > MAX_MESSAGE_CHARS
            ):
                raise HomeError("invalid_history")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(
            {"user": user, "assistant": assistant}, ensure_ascii=False, allow_nan=False
        )
        with home_lock(self.lock):
            with self.path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(line + "\n")
                stream.flush()
                os.fsync(stream.fileno())

    def clear(self) -> None:
        """Archive the current file instead of deleting the user's conversation."""
        if not self.path.exists():
            return
        archive = self.path.with_name("dialogue-" + uuid.uuid4().hex + ".jsonl")
        self.path.replace(archive)
