"""Prompt assembly for the chat engine: one system message, bounded history."""

from __future__ import annotations

from .state_policy import HomeError

MAX_PROMPT_CHARS = 24000
MAX_HISTORY_CHARS = 6000
ANSWER_RESERVE = 448


def system_message(card: dict, context: str, style: str) -> dict:
    parts = [
        card["description"],
        card["personality"],
        card["scenario"],
        card["system_prompt"],
        context,
        style,
        card["post_history_instructions"],
    ]
    content = "\n\n".join(part.strip() for part in parts if part and part.strip())
    if not content or len(content) > MAX_PROMPT_CHARS:
        raise HomeError("context_budget_overflow")
    return {"role": "system", "content": content}


def _pairs(history) -> list[tuple[dict, dict]]:
    """Validate the history and group it into whole (user, assistant) turns."""
    items = list(history)
    if len(items) % 2:
        items = items[:-1]  # an unpaired tail is never sent
    pairs = []
    for index in range(0, len(items), 2):
        user, assistant = items[index], items[index + 1]
        for item in (user, assistant):
            if (
                not isinstance(item, dict)
                or item.get("role") not in {"user", "assistant"}
                or not isinstance(item.get("content"), str)
            ):
                raise HomeError("invalid_history")
        pairs.append((user, assistant))
    return pairs


def select_history(history, limit_chars: int = MAX_HISTORY_CHARS) -> list[dict]:
    """Newest whole turns that fit the character budget, oldest first.

    Turns are never split: an answer is never sent without its question.
    """
    kept: list[tuple[dict, dict]] = []
    total = 0
    for user, assistant in reversed(_pairs(history)):
        size = len(user["content"]) + len(assistant["content"])
        if total + size > limit_chars:
            break
        total += size
        kept.append((user, assistant))
    return [
        {"role": item["role"], "content": item["content"]}
        for user, assistant in reversed(kept)
        for item in (user, assistant)
    ]


def build(card: dict, context: str, style: str, history, text: str) -> list[dict]:
    """Card + grounding context + style, then the newest whole turns that fit."""
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        raise HomeError("invalid_input")
    messages = [system_message(card, context, style)]
    messages.extend(select_history(history))
    messages.append({"role": "user", "content": text})
    return messages


def fit(card, context, style, history, text, *, count, limit, reserve=ANSWER_RESERVE):
    """Return (messages, tokens) that fit the model window, or refuse.

    Whole history turns are dropped first, then the optional style blocks; the
    system message itself is never truncated.
    """
    if type(limit) is not int or limit < reserve + 1:
        raise HomeError("invalid_backend_options")
    history = select_history(history)
    style_kept = style
    while True:
        messages = build(card, context, style_kept, history, text)
        tokens = count(messages)
        if tokens + reserve <= limit:
            return messages, tokens
        if len(history) >= 2:
            history = history[2:]
            continue
        if style_kept:
            style_kept = ""
            continue
        raise HomeError("context_budget_overflow")
