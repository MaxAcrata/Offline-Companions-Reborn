"""Catalog tests: the verified 7 actions / 14 phrases and their metadata."""

from __future__ import annotations

import pytest

from martin_integration import catalog

# Authoritative A12 phrase table (verified against COMBAT reference 2b44935).
EXPECTED_PHRASES = {
    "мартин за мной": "follow_player",
    "мартин следуй за мной": "follow_player",
    "мартин иди за мной": "follow_player",
    "мартин собирай дерево": "gather_wood",
    "мартин руби дерево": "gather_wood",
    "мартин руби деревья": "gather_wood",
    "мартин добывай камень": "gather_stone",
    "мартин добывай камни": "gather_stone",
    "мартин займись ремонтом": "repair_restock",
    "мартин ремонтируй": "repair_restock",
    "мартин ремонтируй и пополняй": "repair_restock",
    "мартин контакт": "set_combat_mode_melee",
    "мартин защита": "set_combat_mode_balanced",
    "мартин дистанция": "set_combat_mode_ranged",
}

EXPECTED_IDS = {
    "follow_player",
    "gather_wood",
    "gather_stone",
    "repair_restock",
    "set_combat_mode_melee",
    "set_combat_mode_balanced",
    "set_combat_mode_ranged",
}


def test_catalog_version_is_pinned():
    assert catalog.CATALOG_VERSION == 1


def test_exactly_fourteen_phrases_and_seven_actions():
    assert len(catalog.PHRASE_TO_COMMAND) == 14
    assert catalog.ALLOWED_COMMAND_IDS == EXPECTED_IDS
    assert len(catalog.ENTRIES) == 7


@pytest.mark.parametrize(("phrase", "command"), sorted(EXPECTED_PHRASES.items()))
def test_phrase_maps_to_command(phrase, command):
    assert catalog.lookup_command_id(phrase) == command


@pytest.mark.parametrize("phrase", sorted(EXPECTED_PHRASES))
def test_reference_phrase_forms_also_match(phrase):
    # Upstream accepts outer punctuation and mixed case; normalization is
    # casefold + punctuation -> spaces + split.
    decorated = f"  «{phrase.upper()}!»  "
    assert catalog.lookup_command_id(decorated) == EXPECTED_PHRASES[phrase]


def test_counts_per_action_match_reference():
    per_id: dict[str, int] = {}
    for command in catalog.PHRASE_TO_COMMAND.values():
        per_id[command] = per_id.get(command, 0) + 1
    assert per_id == {
        "follow_player": 3,
        "gather_wood": 3,
        "gather_stone": 2,
        "repair_restock": 3,
        "set_combat_mode_melee": 1,
        "set_combat_mode_balanced": 1,
        "set_combat_mode_ranged": 1,
    }


@pytest.mark.parametrize(
    "text",
    [
        "не мартин за мной",
        "мартин за мнойся",
        "мартин за мной и ещё немного",
        "он сказал «мартин за мной», но никто не пошёл",
        "мартин, следуй за мной, пожалуйста, прямо сейчас",
        "мартин руби",
        "мартин собирай",
        "атакуй тролля",
        "пойдём бить",
        "да",
        "ok attack",
        "martin follow me",
        "",
        "   ",
    ],
)
def test_no_command_for_non_matching_text(text):
    assert catalog.lookup_command_id(text) is None


def test_negation_breaks_every_phrase():
    for phrase in EXPECTED_PHRASES:
        assert catalog.lookup_command_id(f"не {phrase}") is None


def test_extra_words_break_every_phrase():
    for phrase in EXPECTED_PHRASES:
        assert catalog.lookup_command_id(f"{phrase} пожалуйста") is None
        assert catalog.lookup_command_id(f"ну {phrase}") is None


def test_long_quote_with_extra_words_never_matches():
    story = (
        "Вчера Марта шепнула «мартин дистанция», а потом добавила "
        "что-то ещё длинное и лишнее."
    )
    assert catalog.lookup_command_id(story) is None


def test_entry_metadata_is_complete():
    for entry in catalog.iter_entries():
        assert entry.command_id in EXPECTED_IDS
        assert entry.ru_label
        assert entry.menu_category
        assert entry.required_capability.startswith("bridge.command.")
        assert entry.confirmation.mode in {"none", "stance_readback"}


def test_confirmation_semantics_for_stance_commands():
    expected = {
        "set_combat_mode_melee": ("stance_3", "Ок, атака."),
        "set_combat_mode_balanced": ("stance_0", "Ок, защита."),
        "set_combat_mode_ranged": ("stance_2", "Ок, дистанция."),
    }
    for command_id, (observation, phrase) in expected.items():
        entry = catalog.get_entry(command_id)
        assert entry is not None
        assert entry.confirmation.mode == "stance_readback"
        assert entry.confirmation.expected_observation == observation
        assert entry.confirmation.phrase == phrase
        assert "execution_verified" in entry.confirmation.note


def test_four_legacy_actions_have_no_confirmation():
    for command_id in (
        "follow_player",
        "gather_wood",
        "gather_stone",
        "repair_restock",
    ):
        entry = catalog.get_entry(command_id)
        assert entry is not None
        assert entry.confirmation.mode == "none"
        assert entry.confirmation.expected_observation is None
        assert entry.confirmation.phrase is None


def test_stance_is_mode_not_attack_proof():
    # "Ок, атака." confirms the melee MODE only; the catalog carries no
    # target/attack semantics and no Passive/new command exists.
    entry = catalog.get_entry("set_combat_mode_melee")
    assert entry is not None
    assert entry.menu_category == "combat_mode"
    assert "attack" not in entry.command_id


def test_unknown_catalog_id_is_not_resolvable():
    assert catalog.get_entry("attack_troll") is None
    assert catalog.get_entry("") is None
    assert catalog.get_entry("passive") is None
    assert catalog.get_entry("gather_food") is None


def test_food_and_ore_are_schema_extensions_not_commands():
    assert set(catalog.PLANNED_SCHEMA_EXTENSIONS) == {"food", "ore"}
    for name, spec in catalog.PLANNED_SCHEMA_EXTENSIONS.items():
        assert spec["routable"] is False
        assert name not in catalog.ALLOWED_COMMAND_IDS
    for phrase in (
        "мартин принеси еду",
        "мартин добывай руду",
        "мартин собирай железо",
    ):
        assert catalog.lookup_command_id(phrase) is None


def test_normalization_is_finite_and_stable():
    assert catalog.normalize("Мартин,   ЗА  мной!") == "мартин за мной"
    assert catalog.normalize("«Мартин» — следуй... за мной?") == (
        "мартин следуй за мной"
    )
    assert catalog.normalize(123) == ""
