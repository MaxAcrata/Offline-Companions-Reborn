"""Known-secret guards for text that may leave the process. No storage, no network."""

from __future__ import annotations

import os

from .state_policy import HomeError


def contains_known_secret(text: str) -> bool:
    """True when text contains a configured known secret value (exact match)."""
    for name in ("MARTINBRIDGE_TOKEN", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        secret = os.environ.get(name, "")
        if secret and secret in text:
            return True
    return False


def reject_known_secrets(text: str):
    if contains_known_secret(text):
        raise HomeError("known_secret_not_allowed_in_facts")
