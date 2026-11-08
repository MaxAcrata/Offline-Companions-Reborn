"""Exact Russian text commands, with a finite punctuation/whitespace normalization."""

from typing import Literal

from .errors import MartinAIError

# Treat punctuation as word boundaries; never merge fragments or guess spellings.
_PUNCTUATION = str.maketrans(dict.fromkeys(",.;:!?…-–—«»„“”‘’\"'()[]{}", " "))

CommandName = Literal["follow_player", "gather_wood", "gather_stone", "repair_restock"]

_FOLLOW_PHRASES = frozenset(
    {
        "мартин за мной",
        "мартин следуй за мной",
        "мартин иди за мной",
    }
)
_GATHER_WOOD_PHRASES = frozenset(
    {
        "мартин руби дерево",
        "мартин руби деревья",
    }
)
_GATHER_STONE_PHRASES = frozenset(
    {
        "мартин добывай камень",
        "мартин добывай камни",
    }
)
_REPAIR_RESTOCK_PHRASES = frozenset(
    {
        "мартин ремонтируй",
        "мартин ремонтируй и пополняй",
    }
)

_PHRASE_TO_COMMAND: dict[str, CommandName] = {
    **{phrase: "follow_player" for phrase in _FOLLOW_PHRASES},
    **{phrase: "gather_wood" for phrase in _GATHER_WOOD_PHRASES},
    **{phrase: "gather_stone" for phrase in _GATHER_STONE_PHRASES},
    **{phrase: "repair_restock" for phrase in _REPAIR_RESTOCK_PHRASES},
}


def parse_text_command(phrase: str) -> CommandName:
    """Map one complete supported phrase to its command, or fail without I/O.

    Casefold, listed punctuation and str.split whitespace are the only transforms.
    The original phrase is never included in errors (it may contain a secret).
    Unknown phrases raise before any client construction or HTTP request.
    """
    if isinstance(phrase, str):
        normalized = " ".join(phrase.casefold().translate(_PUNCTUATION).split())
        command = _PHRASE_TO_COMMAND.get(normalized)
        if command is not None:
            return command
    raise MartinAIError(
        "unknown_text_command",
        "Unsupported text command; use an exact MARTIN command phrase.",
    )
