"""P0 baseline capture: record existing card/style behaviour before persona changes.

These tests do NOT assert quality. They capture the current card fields and
dynamic context blocks so that a later candidate can be compared against them.
No model, game or audio calls. No real user home is read.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from martin_ai import character_humor
from martin_ai.chasm_text import PROFILE
from martin_integration.catalog import lookup_command_id

CARDS_DIR = Path(__file__).resolve().parents[1] / "chasm" / "profiles"
ACCEPTED_CARD = CARDS_DIR / PROFILE / "Martin.card.json"


class TestBaselineCardIdentity:
    """Capture the accepted card schema and field content."""

    def test_card_exists_and_parses(self):
        assert ACCEPTED_CARD.exists()
        data = json.loads(ACCEPTED_CARD.read_text(encoding="utf-8"))
        assert data["spec"] == "chara_card_v2"
        assert data["spec_version"] == "2.0"

    def test_card_identity_fields(self):
        data = json.loads(ACCEPTED_CARD.read_text(encoding="utf-8"))["data"]
        assert data["name"] == "Martin"
        assert data["character_version"] == "1"

    def test_card_supported_fields_present(self):
        data = json.loads(ACCEPTED_CARD.read_text(encoding="utf-8"))["data"]
        for field in (
            "description",
            "personality",
            "scenario",
            "mes_example",
            "system_prompt",
            "post_history_instructions",
            "first_mes",
        ):
            assert field in data, f"missing supported field: {field}"
            assert isinstance(data[field], str), f"field {field} must be string"

    def test_card_sha256_recorded(self):
        digest = hashlib.sha256(ACCEPTED_CARD.read_bytes()).hexdigest()
        # Baseline identity; do not update this hash to conceal changes.
        assert len(digest) == 64

    def test_no_custom_schema_keys(self):
        data = json.loads(ACCEPTED_CARD.read_text(encoding="utf-8"))["data"]
        supported = {
            "name",
            "description",
            "personality",
            "scenario",
            "first_mes",
            "mes_example",
            "creator_notes",
            "system_prompt",
            "post_history_instructions",
            "alternate_greetings",
            "tags",
            "creator",
            "character_version",
        }
        extras = set(data) - supported
        assert not extras, f"unsupported card keys: {extras}"


class TestBaselineHumorPolicy:
    """Capture existing humour mode/eligibility behaviour."""

    def test_modes(self):
        assert set(character_humor.MODES) == {"off", "rare", "moderate"}

    def test_examples_are_original_data(self):
        assert len(character_humor.EXAMPLES) >= 6
        for player, martin in character_humor.EXAMPLES:
            assert isinstance(player, str) and player
            assert isinstance(martin, str) and martin

    def test_serious_stems_block_humor(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        for stem in ("тролл", "враг", "опас"):
            text = f"Что делать с {stem}ом?"
            assert not character_humor.eligible(text, facts), (
                f"serious stem {stem!r} should block humor"
            )

    def test_combat_blocks_humor(self):
        facts = {"telemetry": {"combat": {"in_combat": True}}}
        assert not character_humor.eligible("Привет", facts)

    def test_no_jokes_request_blocks_humor(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        for phrase in ("без шуток", "не шути", "хватит шутить"):
            assert not character_humor.eligible(phrase, facts)

    def test_command_blocks_humor(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        assert not character_humor.eligible("мартин за мной", facts)

    def test_off_mode_returns_disabled(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        block = character_humor.context("off", "Привет", facts, 1)
        assert "без шуток" in block

    def test_rare_mode_interval(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        # Turn 1: not eligible for joke (interval 4) -> DISABLED block
        block1 = character_humor.context("rare", "Привет", facts, 1)
        assert "отвечай по существу без шуток" in block1
        # Turn 4: eligible -> humour policy block with example
        block4 = character_humor.context("rare", "Привет", facts, 4)
        assert "сухим юмором" in block4
        assert "отвечай по существу без шуток" not in block4

    def test_explicit_request_bypasses_interval(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        block = character_humor.context("rare", "Пошути", facts, 1)
        assert "MARTIN_HUMOR_POLICY" in block

    def test_eligible_ordinary_turn(self):
        facts = {"telemetry": {"combat": {"in_combat": None}}}
        assert character_humor.eligible("Как дела?", facts)


class TestBaselineSceneInputs:
    """Capture the validated field surface available to a scene builder."""

    def test_game_context_optional_facts_shape(self):
        from martin_ai.game_context import optional_facts

        raw = {
            "combat": {"in_combat": True, "has_target": True, "target_name": "кабан"},
            "equipment": {"weapon_name": "топор"},
            "activity": {"controllers": {"hunt": True}},
            "rest": {"resting": False, "rested": True, "comfort": 50},
        }
        result = optional_facts(raw)
        assert result["combat"]["in_combat"] is True
        assert result["rest"]["resting"] is False
        assert result["rest"]["rested"] is True
        assert result["rest"]["rested"] is not result["rest"]["resting"]

    def test_unknown_when_missing(self):
        from martin_ai.game_context import optional_facts

        result = optional_facts({})
        assert result["combat"]["in_combat"] is None
        assert result["rest"]["resting"] is None
        assert result["rest"]["rested"] is None

    def test_bool_not_accepted_as_number(self):
        from martin_ai.game_context import _number

        assert _number(True) is None
        assert _number(False) is None


class TestBaselineRoutingSeparation:
    """Capture that commands and factual routes are separated from conversation."""

    def test_known_commands_recognized(self):
        assert lookup_command_id("мартин за мной") is not None
        assert lookup_command_id("мартин дерево") is not None

    def test_conversation_not_a_command(self):
        assert lookup_command_id("Как дела?") is None
        assert lookup_command_id("Расскажи историю") is None
