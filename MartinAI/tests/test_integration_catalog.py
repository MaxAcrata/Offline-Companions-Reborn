"""Catalog tests: the verified 14 actions / 14 phrases and their metadata."""

from __future__ import annotations

import pytest

from martin_integration import catalog

# Authoritative phrase table (verified against COMBAT reference 2b44935 for the
# A12 set and against the radial menu ActionIds for the v2 toggles).
EXPECTED_PHRASES = {
    # S2.8: one short phrase per command (the long legacy aliases were removed).
    "мартин за мной": "follow_player",
    "мартин дерево": "gather_wood",
    "мартин камень": "gather_stone",
    "мартин ремонт": "repair_restock",
    "мартин контакт": "set_combat_mode_melee",
    "мартин защита": "set_combat_mode_balanced",
    "мартин дистанция": "set_combat_mode_ranged",
    "мартин металл": "toggle_gather_ore",
    "мартин ягоды": "toggle_forage",
    "мартин плавка": "toggle_smelt",
    "мартин охота": "toggle_hunt",
    "мартин ферма": "toggle_farm",
    "мартин рыба": "toggle_fish",
    "мартин кухня": "toggle_cook",
}

EXPECTED_IDS = {
    "follow_player",
    "gather_wood",
    "gather_stone",
    "repair_restock",
    "set_combat_mode_melee",
    "set_combat_mode_balanced",
    "set_combat_mode_ranged",
    "toggle_gather_ore",
    "toggle_forage",
    "toggle_smelt",
    "toggle_hunt",
    "toggle_farm",
    "toggle_fish",
    "toggle_cook",
}


def test_catalog_version_is_pinned():
    assert catalog.CATALOG_VERSION == 3


def test_exactly_fourteen_phrases_and_fourteen_actions():
    assert len(catalog.PHRASE_TO_COMMAND) == 14
    assert catalog.ALLOWED_COMMAND_IDS == EXPECTED_IDS
    assert len(catalog.ENTRIES) == 14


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
        "follow_player": 1,
        "gather_wood": 1,
        "gather_stone": 1,
        "repair_restock": 1,
        "set_combat_mode_melee": 1,
        "set_combat_mode_balanced": 1,
        "set_combat_mode_ranged": 1,
        "toggle_gather_ore": 1,
        "toggle_forage": 1,
        "toggle_smelt": 1,
        "toggle_hunt": 1,
        "toggle_farm": 1,
        "toggle_fish": 1,
        "toggle_cook": 1,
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
        assert entry.confirmation.mode in {"none", "stance_readback", "toggle_readback"}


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


def test_confirmation_semantics_for_toggle_commands():
    # One phrase per toggle; both confirmations distinct; on read-back is the
    # mode itself, cancel read-back is always mode_0 (menu parity).
    expected = {
        "toggle_gather_ore": (
            3,
            "Ок, режим добычи металла включён.",
            "Ок, добыча металла отменена.",
        ),
        "toggle_forage": (5, "Ок, режим сбора ягод включён.", "Ок, сбор ягод отменён."),
        "toggle_smelt": (6, "Ок, режим плавки включён.", "Ок, плавка отменена."),
        "toggle_hunt": (7, "Ок, режим охоты включён.", "Ок, охота отменена."),
        "toggle_farm": (
            8,
            "Ок, режим работы на ферме включён.",
            "Ок, работа на ферме отменена.",
        ),
        "toggle_fish": (9, "Ок, режим рыбалки включён.", "Ок, рыбалка отменена."),
        "toggle_cook": (17, "Ок, режим готовки включён.", "Ок, готовка отменена."),
    }
    for command_id, (mode, on_phrase, off_phrase) in expected.items():
        entry = catalog.get_entry(command_id)
        assert entry is not None
        assert entry.confirmation.mode == "toggle_readback"
        assert entry.confirmation.expected_observation == f"mode_{mode}"
        assert entry.confirmation.cancel_observation == "mode_0"
        assert entry.confirmation.phrase == on_phrase
        assert entry.confirmation.cancel_phrase == off_phrase
        assert entry.confirmation.phrase != entry.confirmation.cancel_phrase
        assert "execution_verified" in entry.confirmation.note
        assert len(entry.phrases) == 1  # the same phrase cancels; no alias list


def test_legacy_actions_are_toggles_with_confirmations():
    # S2.8: the four legacy commands joined the toggle family — each has an
    # on/off confirmation and a read-back (follow uses the follow flag).
    expectations = {
        "follow_player": ("follow_on", "Ок, я рядом.", "Ок, следование отменено."),
        "gather_wood": (
            "mode_1",
            "Ок, режим дерева включён.",
            "Ок, режим дерева отменён.",
        ),
        "gather_stone": (
            "mode_2",
            "Ок, режим камня включён.",
            "Ок, режим камня отменён.",
        ),
        "repair_restock": (
            "mode_15",
            "Ок, режим ремонта включён.",
            "Ок, режим ремонта отменён.",
        ),
    }
    for command_id, (observation, on_phrase, off_phrase) in expectations.items():
        entry = catalog.get_entry(command_id)
        assert entry is not None
        assert entry.confirmation.mode == "toggle_readback"
        assert entry.confirmation.expected_observation == observation
        assert entry.confirmation.phrase == on_phrase
        assert entry.confirmation.cancel_phrase == off_phrase
        assert entry.confirmation.cancel_observation in {"follow_off", "mode_0"}
        assert len(entry.phrases) == 1
        assert "execution_verified" in entry.confirmation.note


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


def test_food_and_ore_groups_are_realized_as_v2_toggles():
    # The former "planned" groups became routable in v2 as toggle commands;
    # loose talk about food/ore is still never a command.
    assert set(catalog.PLANNED_SCHEMA_EXTENSIONS) == {"food", "ore"}
    for name, spec in catalog.PLANNED_SCHEMA_EXTENSIONS.items():
        assert spec["routable"] is True
        assert spec["status"] == "implemented"
        assert name not in catalog.ALLOWED_COMMAND_IDS
    for phrase in (
        "мартин принеси еду",
        "мартин добывай руду",
        "мартин собирай железо",
        "мартин расскажи про рыбу",
        "мартин ты уже поел",
    ):
        assert catalog.lookup_command_id(phrase) is None


def test_normalization_is_finite_and_stable():
    assert catalog.normalize("Мартин,   ЗА  мной!") == "мартин за мной"
    assert catalog.normalize("«Мартин» — следуй... за мной?") == (
        "мартин следуй за мной"
    )
    assert catalog.normalize(123) == ""
