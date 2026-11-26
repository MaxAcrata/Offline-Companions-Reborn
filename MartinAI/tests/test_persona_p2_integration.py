"""Integration tests: persona_context wired into chasm_dialogue._ask."""

from __future__ import annotations

from martin_ai.persona_context import (
    SCENE_CASUAL,
    SCENE_COMBAT,
    build_context,
)


class TestBuildContextWiring:
    """Verify build_context produces blocks suitable for extraContext."""

    def test_combat_scene_produces_instruction(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert "combat" in result["context_block"]
        assert result["humor_suppressed"] is True

    def test_recovery_scene_produces_instruction(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=10,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert "recovery" in result["context_block"]
        assert result["humor_suppressed"] is True

    def test_casual_scene_no_instruction(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Как дела?",
        )
        assert result["context_block"] == ""
        assert result["humor_suppressed"] is False

    def test_humor_off_suppresses(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="off",
            user_text="Как дела?",
        )
        assert result["humor_suppressed"] is True
        assert result["humor_reason"] == "humor_off"

    def test_length_long(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Расскажи подробно",
        )
        assert result["length"] == "long"

    def test_length_short(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Скажи коротко",
        )
        assert result["length"] == "short"


class TestHumorPrecedenceIntegration:
    """Verify humour precedence order is respected in build_context."""

    def test_session_invalid_beats_everything(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=10,
            max_health=100,
            humor_mode="off",
            user_text="Хватит шутить",
            session_valid=False,
        )
        assert result["humor_reason"] == "session_invalid"

    def test_off_beats_serious(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="off",
            user_text="Что с троллем?",
        )
        assert result["humor_reason"] == "humor_off"

    def test_stop_beats_casual(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Хватит шутить",
        )
        assert result["humor_reason"] == "stop_request"

    def test_combat_beats_casual(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Как дела?",
        )
        assert result["humor_reason"] == "serious_context"

    def test_serious_stem_beats_casual(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Опасно ли здесь?",
        )
        assert result["humor_reason"] == "serious_context"


class TestProvenancePreserved:
    """Provenance flags annotate the scene without replacing it."""

    def test_hypothetical_combat(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="А если бы нас атаковали?",
            provenance="hypothetical",
        )
        assert result["scene"] == SCENE_COMBAT
        assert result["provenance"] == "hypothetical"

    def test_fiction_casual(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Придумай историю",
            provenance="fiction",
        )
        assert result["scene"] == SCENE_CASUAL
        assert result["provenance"] == "fiction"
