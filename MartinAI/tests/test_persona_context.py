"""Tests for persona_context: pure scene builder and humor precedence."""

from __future__ import annotations

import math

from martin_ai.persona_context import (
    HUMOR_SUPPRESS_OFF,
    HUMOR_SUPPRESS_SERIOUS,
    HUMOR_SUPPRESS_SESSION,
    HUMOR_SUPPRESS_STOP_REQUEST,
    MAX_STYLE_OVERHEAD_TOKENS,
    MAX_TOTAL_TOKENS,
    OUTPUT_RESERVATION,
    SAFETY_MARGIN,
    SCENE_CASUAL,
    SCENE_COMBAT,
    SCENE_RECOVERY,
    SCENE_RESTING,
    build_context,
    health_ratio,
    humor_suppression,
    length_mode,
    scene_block,
    select_scene,
    style_blocks_fit,
    style_budget_available,
)


class TestHealthRatio:
    def test_normal(self):
        assert health_ratio(50, 100) == 0.5

    def test_full(self):
        assert health_ratio(100, 100) == 1.0

    def test_low(self):
        assert health_ratio(10, 100) == 0.1

    def test_threshold_below(self):
        assert health_ratio(29, 100) == 0.29

    def test_threshold_exact(self):
        assert health_ratio(30, 100) == 0.30

    def test_bool_health(self):
        assert health_ratio(True, 100) is None

    def test_bool_max(self):
        assert health_ratio(50, True) is None

    def test_string_health(self):
        assert health_ratio("50", 100) is None

    def test_none_health(self):
        assert health_ratio(None, 100) is None

    def test_nonfinite_health(self):
        assert health_ratio(math.inf, 100) is None
        assert health_ratio(math.nan, 100) is None

    def test_nonfinite_max(self):
        assert health_ratio(50, math.inf) is None

    def test_zero_max(self):
        assert health_ratio(0, 0) is None

    def test_negative_max(self):
        assert health_ratio(50, -100) is None

    def test_negative_health(self):
        assert health_ratio(-1, 100) is None

    def test_health_above_max(self):
        assert health_ratio(150, 100) is None

    def test_float_types(self):
        assert health_ratio(29.5, 100.0) == 0.295

    def test_zero_health_valid(self):
        assert health_ratio(0, 100) == 0.0


class TestSceneSelection:
    def test_combat_wins(self):
        assert (
            select_scene(in_combat=True, resting=True, health=5, max_health=100)
            == SCENE_COMBAT
        )

    def test_recovery_when_low(self):
        assert (
            select_scene(in_combat=False, resting=False, health=20, max_health=100)
            == SCENE_RECOVERY
        )

    def test_not_recovery_at_threshold(self):
        assert (
            select_scene(in_combat=False, resting=False, health=30, max_health=100)
            == SCENE_CASUAL
        )

    def test_resting_when_not_low(self):
        assert (
            select_scene(in_combat=False, resting=True, health=50, max_health=100)
            == SCENE_RESTING
        )

    def test_casual_default(self):
        assert (
            select_scene(in_combat=False, resting=False, health=50, max_health=100)
            == SCENE_CASUAL
        )

    def test_unknown_combat_not_specialised(self):
        assert (
            select_scene(in_combat=None, resting=None, health=50, max_health=100)
            == SCENE_CASUAL
        )

    def test_unknown_health_no_recovery(self):
        assert (
            select_scene(in_combat=False, resting=False, health=None, max_health=100)
            == SCENE_CASUAL
        )

    def test_recovery_over_resting(self):
        assert (
            select_scene(in_combat=False, resting=True, health=10, max_health=100)
            == SCENE_RECOVERY
        )

    def test_combat_unknown_health(self):
        assert (
            select_scene(in_combat=True, resting=None, health=None, max_health=None)
            == SCENE_COMBAT
        )


class TestSceneBlock:
    def test_combat_has_instruction(self):
        block = scene_block(SCENE_COMBAT)
        assert "combat" in block
        assert "No invented tactical facts" in block

    def test_recovery_has_instruction(self):
        block = scene_block(SCENE_RECOVERY)
        assert "recovery" in block
        assert "No humour" in block

    def test_resting_has_instruction(self):
        block = scene_block(SCENE_RESTING)
        assert "resting" in block
        assert "Do not infer base" in block

    def test_casual_empty(self):
        assert scene_block(SCENE_CASUAL) == ""

    def test_provenance_appended(self):
        block = scene_block(SCENE_CASUAL, provenance="fiction")
        assert "PROVENANCE: fiction" in block
        assert "conditionally" in block

    def test_provenance_does_not_replace_scene(self):
        block = scene_block(SCENE_COMBAT, provenance="hypothetical")
        assert "combat" in block
        assert "PROVENANCE" in block


class TestHumorSuppression:
    def test_invalid_session(self):
        assert (
            humor_suppression(
                session_valid=False,
                humor_mode="moderate",
                user_text="Привет",
                scene=SCENE_CASUAL,
            )
            == HUMOR_SUPPRESS_SESSION
        )

    def test_off_mode(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="off",
                user_text="Привет",
                scene=SCENE_CASUAL,
            )
            == HUMOR_SUPPRESS_OFF
        )

    def test_stop_request(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="moderate",
                user_text="Хватит шутить",
                scene=SCENE_CASUAL,
            )
            == HUMOR_SUPPRESS_STOP_REQUEST
        )

    def test_combat_suppresses(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="moderate",
                user_text="Привет",
                scene=SCENE_COMBAT,
            )
            == HUMOR_SUPPRESS_SERIOUS
        )

    def test_recovery_suppresses(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="moderate",
                user_text="Привет",
                scene=SCENE_RECOVERY,
            )
            == HUMOR_SUPPRESS_SERIOUS
        )

    def test_serious_stem_suppresses(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="moderate",
                user_text="Что с троллем?",
                scene=SCENE_CASUAL,
            )
            == HUMOR_SUPPRESS_SERIOUS
        )

    def test_ordinary_permitted(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="moderate",
                user_text="Как дела?",
                scene=SCENE_CASUAL,
            )
            is None
        )

    def test_session_beats_all(self):
        assert (
            humor_suppression(
                session_valid=False,
                humor_mode="off",
                user_text="Хватит шутить",
                scene=SCENE_COMBAT,
            )
            == HUMOR_SUPPRESS_SESSION
        )

    def test_off_beats_serious(self):
        assert (
            humor_suppression(
                session_valid=True,
                humor_mode="off",
                user_text="Что с троллем?",
                scene=SCENE_CASUAL,
            )
            == HUMOR_SUPPRESS_OFF
        )


class TestLengthMode:
    def test_default(self):
        assert length_mode("Как дела?") == "default"

    def test_long(self):
        assert length_mode("Расскажи подробно") == "long"

    def test_short(self):
        assert length_mode("Скажи коротко") == "short"

    def test_story_request(self):
        assert length_mode("Расскажи историю") == "long"

    def test_explanation_request(self):
        assert length_mode("Объясни как это работает") == "long"


class TestBuildContext:
    def test_returns_all_keys(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert set(result) == {
            "scene",
            "provenance",
            "humor_suppressed",
            "humor_reason",
            "length",
            "context_block",
        }

    def test_deterministic(self):
        kwargs = dict(
            in_combat=True,
            resting=False,
            health=10,
            max_health=100,
            humor_mode="rare",
            user_text="Что делать?",
        )
        assert build_context(**kwargs) == build_context(**kwargs)

    def test_combat_scene(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert result["scene"] == SCENE_COMBAT
        assert result["humor_suppressed"] is True

    def test_recovery_scene(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=10,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert result["scene"] == SCENE_RECOVERY
        assert result["humor_suppressed"] is True

    def test_casual_humor_permitted(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Как дела?",
        )
        assert result["scene"] == SCENE_CASUAL
        assert result["humor_suppressed"] is False
        assert result["humor_reason"] is None

    def test_provenance_preserved(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="А если бы мы были в болоте?",
            provenance="hypothetical",
        )
        assert result["provenance"] == "hypothetical"
        assert result["scene"] == SCENE_CASUAL  # not replaced

    def test_unknown_health_gives_casual(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=None,
            max_health=None,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert result["scene"] == SCENE_CASUAL


class TestTokenBudget:
    def test_full_budget(self):
        assert style_budget_available(0) == MAX_STYLE_OVERHEAD_TOKENS

    def test_consumed_budget(self):
        used = MAX_TOTAL_TOKENS - OUTPUT_RESERVATION - SAFETY_MARGIN
        assert style_budget_available(used) == 0

    def test_negative_returns_zero(self):
        assert style_budget_available(-1) == 0

    def test_non_int_returns_zero(self):
        assert style_budget_available("3000") == 0

    def test_capped_at_max_style(self):
        assert style_budget_available(0) <= MAX_STYLE_OVERHEAD_TOKENS

    def test_large_prompt_returns_zero(self):
        assert style_budget_available(10000) == 0

    def test_constants_consistent(self):
        assert MAX_TOTAL_TOKENS == 4096
        assert OUTPUT_RESERVATION == 384
        assert SAFETY_MARGIN == 64
        assert MAX_STYLE_OVERHEAD_TOKENS == 512


class TestStyleBlocksFit:
    def test_required_overflow_is_not_accepted_with_zero_optional_style(self):
        # Required input alone exceeds 4096 - 384 - 64 = 3648 tokens here.
        assert style_blocks_fit("x" * 12000, "") is False

    def test_required_capacity_boundary(self):
        # 3648 tokens (chars // 3) is the exact input capacity.
        assert style_blocks_fit("x" * (3 * 3648), "") is True
        assert style_blocks_fit("x" * (3 * 3648 + 3), "") is False

    def test_optional_style_bound_still_applies(self):
        assert style_blocks_fit("", "s" * (3 * MAX_STYLE_OVERHEAD_TOKENS)) is True
        assert style_blocks_fit("", "s" * (3 * MAX_STYLE_OVERHEAD_TOKENS + 3)) is False

    def test_style_fits_under_budget(self):
        assert style_blocks_fit("x" * 300, "s" * 300) is True
