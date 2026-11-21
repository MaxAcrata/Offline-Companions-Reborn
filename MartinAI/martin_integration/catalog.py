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

v3 (menu-voice-expansion S2.8/S2.10): the seven radial-menu work toggles
(``toggle_*``): one phrase per command; repeating the phrase while the mode is
active cancels to ActionMode 0, mirroring the wheel's own toggle. The former
Food/Ore "planned" groups are realized by these toggle commands.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

CATALOG_VERSION = 3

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
    ``execution_verified=true``. ``toggle_readback`` (v2 work-mode toggles) fires
    only for a completed receipt whose observed ActionMode read-back matches the
    applied target: ``expected_observation`` on activation and
    ``cancel_observation`` on cancellation; which one was applied is decided by
    the receipt's own ``mode_effect`` facts. Follow uses its follow-flag read-back.
    """

    mode: str
    note: str
    expected_observation: str | None = None
    phrase: str | None = None
    cancel_phrase: str | None = None
    cancel_observation: str | None = None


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


def _toggle(
    command_id: str,
    phrase: str,
    mode: int,
    on_spoken: str,
    off_spoken: str,
    *,
    menu_category: str = "work_mode",
    ru_label: str | None = None,
) -> CommandEntry:
    """One work-mode toggle (v2): the phrase enables ``mode`` when another mode/0
    is active and cancels to ActionMode 0 when ``mode`` itself is active — the
    exact SetActionMode toggle. Two confirmations, one read-back each."""
    return CommandEntry(
        command_id=command_id,
        phrases=(phrase,),
        ru_label=ru_label or on_spoken,
        menu_category=menu_category,
        required_capability=f"bridge.command.{command_id}",
        confirmation=Confirmation(
            mode="toggle_readback",
            note=(
                "Spoken only after a completed receipt whose observed mode "
                "read-back matches the applied target (mode_N on activation, "
                "mode_0 on cancellation); execution_verified stays false."
            ),
            expected_observation=f"mode_{mode}",
            phrase=on_spoken,
            cancel_phrase=off_spoken,
            cancel_observation="mode_0",
        ),
    )


ENTRIES: tuple[CommandEntry, ...] = (
    # S2.8: the four legacy commands are toggles with one short phrase each.
    CommandEntry(
        command_id="follow_player",
        phrases=("мартин за мной",),
        ru_label="Иди за мной",
        menu_category="movement",
        required_capability="bridge.command.follow_player",
        confirmation=Confirmation(
            mode="toggle_readback",
            note=(
                "Spoken only after a completed receipt whose observed follow-flag "
                "read-back matches the applied target (follow_on on activation, "
                "follow_off on cancellation); execution_verified stays false."
            ),
            expected_observation="follow_on",
            phrase="Ок, я рядом.",
            cancel_phrase="Ок, следование отменено.",
            cancel_observation="follow_off",
        ),
    ),
    _toggle(
        "gather_wood",
        "мартин дерево",
        1,
        "Ок, режим дерева включён.",
        "Ок, режим дерева отменён.",
        menu_category="gather",
        ru_label="Собирай дерево",
    ),
    _toggle(
        "gather_stone",
        "мартин камень",
        2,
        "Ок, режим камня включён.",
        "Ок, режим камня отменён.",
        menu_category="gather",
        ru_label="Добывай камень",
    ),
    _toggle(
        "repair_restock",
        "мартин ремонт",
        15,
        "Ок, режим ремонта включён.",
        "Ок, режим ремонта отменён.",
        menu_category="maintenance",
        ru_label="Ремонтируй и пополняй",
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
    # Work-mode toggles (menu-voice-expansion): the radial wheel's own toggle.
    # Repeating the phrase while the mode is active cancels to ActionMode 0.
    _toggle(
        "toggle_gather_ore",
        "мартин металл",
        3,
        "Ок, режим добычи металла включён.",
        "Ок, добыча металла отменена.",
    ),
    _toggle(
        "toggle_forage",
        "мартин ягоды",
        5,
        "Ок, режим сбора ягод включён.",
        "Ок, сбор ягод отменён.",
    ),
    _toggle(
        "toggle_smelt",
        "мартин плавка",
        6,
        "Ок, режим плавки включён.",
        "Ок, плавка отменена.",
    ),
    _toggle(
        "toggle_hunt",
        "мартин охота",
        7,
        "Ок, режим охоты включён.",
        "Ок, охота отменена.",
    ),
    _toggle(
        "toggle_farm",
        "мартин ферма",
        8,
        "Ок, режим работы на ферме включён.",
        "Ок, работа на ферме отменена.",
    ),
    _toggle(
        "toggle_fish",
        "мартин рыба",
        9,
        "Ок, режим рыбалки включён.",
        "Ок, рыбалка отменена.",
    ),
    _toggle(
        "toggle_cook",
        "мартин кухня",
        17,
        "Ок, режим готовки включён.",
        "Ок, готовка отменена.",
    ),
)

ALLOWED_COMMAND_IDS: frozenset[str] = frozenset(entry.command_id for entry in ENTRIES)

PHRASE_TO_COMMAND: dict[str, str] = {
    phrase: entry.command_id for entry in ENTRIES for phrase in entry.phrases
}

if len(PHRASE_TO_COMMAND) != 14:  # pragma: no cover - construction guard
    raise RuntimeError("catalog v3 must hold exactly 14 normalized phrases")

# Schema groups of earlier versions. Food/Ore became routable in v2 as the
# toggle_* work-mode commands above; the groups remain listed for history only.
PLANNED_SCHEMA_EXTENSIONS: dict[str, dict[str, object]] = {
    "food": {
        "status": "implemented",
        "routable": True,
        "note": "Food-group work modes are routable in v2 as toggle_* commands "
        "(forage/smelt/hunt/farm/fish/cook).",
    },
    "ore": {
        "status": "implemented",
        "routable": True,
        "note": "Ore is routable in v2 as toggle_gather_ore.",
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
