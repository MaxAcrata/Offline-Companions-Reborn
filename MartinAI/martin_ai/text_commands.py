"""Exact Russian text commands, with a finite punctuation/whitespace normalization."""

from typing import Literal

from .errors import MartinAIError

# Treat punctuation as word boundaries; never merge fragments or guess spellings.
_PUNCTUATION = str.maketrans(dict.fromkeys(",.;:!?…-–—«»„“”‘’\"'()[]{}", " "))
_FOLLOW_PHRASES = frozenset(
    {
        "мартин за мной",
        "мартин следуй за мной",
        "мартин иди за мной",
    }
)


def parse_text_command(phrase: str) -> Literal["follow_player"]:
    """Map one complete supported phrase to follow_player, or fail without I/O.

    Casefold, listed punctuation and str.split whitespace are the only transforms.
    The original phrase is never included in errors (it may contain a secret).
    """
    if isinstance(phrase, str):
        normalized = " ".join(phrase.casefold().translate(_PUNCTUATION).split())
        if normalized in _FOLLOW_PHRASES:
            return "follow_player"
    raise MartinAIError(
        "unknown_text_command",
        "Unsupported text command; use an exact MARTIN follow phrase.",
    )
