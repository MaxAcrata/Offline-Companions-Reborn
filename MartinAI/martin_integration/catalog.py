"""Versioned command metadata catalog (A12 I0).

The catalog is exact-match lookup over a *verified* phrase allowlist. It grants
no execution rights by itself: a command id is routable only if it belongs to
the allowlist of the CURRENT ``CATALOG_VERSION`` and the router separately
admits the frame. Unknown ids are never routable.

Phrase set and normalization are copied from the verified COMBAT reference
(commit 2b4493522f95b5f572463f2abfbe8ddacbbd1724): 7 actions / 14 normalized
phrases. Normalization is finite and deterministic - casefold + a fixed
punctuation set to spaces + ``str.split()``. No fuzzy matching, no synonyms, no
LLM. A quote inside a longer sentence with extra words never matches; outer
punctuation alone does (same as upstream).

Planned Food/Ore groups are documented as future SCHEMA EXTENSIONS only. They
are deliberately absent from the routable allowlist of this version.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

CATALOG_VERSION = 1

# Exactly the upstream finite transform (martin_ai.text_commands /
# martin_voice.combat_modes in the COMBAT reference).
_PUNCTUATION = str.maketrans(dict.fromkeys(",.;:!?…-–—«»„“”‘’\"'()[]{}", " "))


def normalize(text: str) -> str:
    """Apply the finite upstream normalization; returns '' for non-strings."""
    if not isinstance(text, str):
        return ""
    return " ".join(text.casefold().translate(_PUNCTUATION).split())


@dataclass(frozen=True)
class Confirmation:
    """Spoken-confirmation semantics of one command.

    ``stance_readback`` fires only for a completed receipt whose observed
    HC_CombatStance read-back matches ``expected_observation``; it never sets
    ``execution_verified=true``. The four legacy actions use ``none``.
    """

    mode: str
    note: str
    expected_observation: str | None = None
    phrase: str | None = None


@dataclass(frozen=True)
class CommandEntry:
    """Metadata of one catalog command id."""

    command_id: str
    phrases: tuple[str, ...]
    ru_label: str
    menu_category: str
    required_capability: str
    confirmation: Confirmation

    def __post_init__(self) -> None:
        if not self.phrases:
            raise ValueError("command entry needs at least one phrase")
        for phrase in self.phrases:
            if normalize(phrase) != phrase:
                raise ValueError(f"phrase must be pre-normalized: {phrase!r}")


_NO_CONFIRMATION = Confirmation(
    mode="none",
    note=(
        "No spoken confirmation; the four legacy actions never claim "
        "execution_verified."
    ),
)


def _stance(
    command_id: str,
    phrase: str,
    observation: str,
    spoken: str,
) -> CommandEntry:
    return CommandEntry(
        command_id=command_id,
        phrases=(phrase,),
        ru_label=spoken,
        menu_category="combat_mode",
        required_capability=f"bridge.command.{command_id}",
        confirmation=Confirmation(
            mode="stance_readback",
            note=(
                "Spoken only after a completed receipt with matching stance "
                "read-back; execution_verified stays false."
            ),
            expected_observation=observation,
            phrase=spoken,
        ),
    )


ENTRIES: tuple[CommandEntry, ...] = (
    CommandEntry(
        command_id="follow_player",
        phrases=(
            "мартин за мной",
            "мартин следуй за мной",
            "мартин иди за мной",
        ),
        ru_label="Иди за мной",
        menu_category="movement",
        required_capability="bridge.command.follow_player",
        confirmation=_NO_CONFIRMATION,
    ),
    CommandEntry(
        command_id="gather_wood",
        phrases=(
            "мартин собирай дерево",
            "мартин руби дерево",
            "мартин руби деревья",
        ),
        ru_label="Собирай дерево",
        menu_category="gather",
        required_capability="bridge.command.gather_wood",
        confirmation=_NO_CONFIRMATION,
    ),
    CommandEntry(
        command_id="gather_stone",
        phrases=(
            "мартин добывай камень",
            "мартин добывай камни",
        ),
        ru_label="Добывай камень",
        menu_category="gather",
        required_capability="bridge.command.gather_stone",
        confirmation=_NO_CONFIRMATION,
    ),
    CommandEntry(
        command_id="repair_restock",
        phrases=(
            "мартин займись ремонтом",
            "мартин ремонтируй",
            "мартин ремонтируй и пополняй",
        ),
        ru_label="Ремонтируй и пополняй",
        menu_category="maintenance",
        required_capability="bridge.command.repair_restock",
        confirmation=_NO_CONFIRMATION,
    ),
    # Stance phrases (COMBAT-VOICE-02): a mode switch, NOT an attack on a
    # target. "Ок, атака." confirms the melee MODE only.
    _stance(
        "set_combat_mode_melee",
        "мартин контакт",
        "stance_3",
        "Ок, атака.",
    ),
    _stance(
        "set_combat_mode_balanced",
        "мартин защита",
        "stance_0",
        "Ок, защита.",
    ),
    _stance(
        "set_combat_mode_ranged",
        "мартин дистанция",
        "stance_2",
        "Ок, дистанция.",
    ),
)

ALLOWED_COMMAND_IDS: frozenset[str] = frozenset(entry.command_id for entry in ENTRIES)

PHRASE_TO_COMMAND: dict[str, str] = {
    phrase: entry.command_id for entry in ENTRIES for phrase in entry.phrases
}

if len(PHRASE_TO_COMMAND) != 14:  # pragma: no cover - construction guard
    raise RuntimeError("A12 catalog must hold exactly 14 normalized phrases")

# Future schema extension, NOT a command of this version. Food/Ore become
# routable only with a new CATALOG_VERSION backed by a verified backend
# capability matrix - never by editing this mapping alone.
PLANNED_SCHEMA_EXTENSIONS: dict[str, dict[str, object]] = {
    "food": {
        "status": "planned",
        "routable": False,
        "note": "Food actions are a future schema extension; disabled in v1.",
    },
    "ore": {
        "status": "planned",
        "routable": False,
        "note": "Ore actions are a future schema extension; disabled in v1.",
    },
}


def lookup_command_id(text: str) -> str | None:
    """Return the command id for an exact normalized phrase, else None."""
    return PHRASE_TO_COMMAND.get(normalize(text))


def get_entry(command_id: str) -> CommandEntry | None:
    """Return catalog metadata for an allowlisted id, else None."""
    for entry in ENTRIES:
        if entry.command_id == command_id:
            return entry
    return None


def iter_entries() -> Iterator[CommandEntry]:
    """Iterate the catalog in a stable order."""
    return iter(ENTRIES)


# Guard against accidental id/phrase drift at import time.
if ALLOWED_COMMAND_IDS != frozenset(PHRASE_TO_COMMAND.values()):
    raise RuntimeError("catalog id/phrase sets diverged")
