"""P4 routing/transport tests: zero game requests, generation bypass, isolation.

These tests verify that conversational paths make zero game POSTs and that
canonical command/factual routes bypass generation.
"""

from __future__ import annotations

from martin_ai.persona_context import build_context
from martin_ai.persona_speech import Decision, process_reply
from martin_integration.catalog import iter_entries, lookup_command_id


class TestRoutingSeparation:
    """Commands and factual routes must not enter conversation generation."""

    def test_all_command_ids_recognized(self):
        entries = list(iter_entries())
        assert len(entries) == 14  # established 14-action catalog
        for entry in entries:
            assert entry.command_id, f"missing id for {entry}"

    def test_commands_not_conversation(self):
        for entry in iter_entries():
            phrase = entry.phrases[0] if entry.phrases else entry.command_id
            # Command phrase should be recognized as a command.
            assert lookup_command_id(phrase) is not None

    def test_conversation_not_command(self):
        conversational = (
            "Как дела?",
            "Расскажи историю",
            "Привет, Мартин",
            "Что думаешь о погоде?",
            "Спасибо за помощь",
        )
        for text in conversational:
            assert lookup_command_id(text) is None

    def test_no_game_post_in_generation_request(self):
        """Generation request must not contain game action fields."""
        from martin_ai.persona_eval import EvalCase, build_generation_request

        case = EvalCase(
            id="EVAL-X",
            category="casual_chat",
            context={},
            user_input="Привет",
            pass_criteria="ok",
            fail_criteria="bad",
        )
        req = build_generation_request(case)
        assert req["actionBookScopes"] == []
        assert "command" not in req
        assert "action" not in req
        assert "game" not in req


class TestConversationZeroGameRequests:
    """Conversational evaluation cases expect zero game posts."""

    def test_eval_expectation(self):
        from pathlib import Path

        from martin_ai.persona_eval import load_cases

        eval_path = Path("D:/Projects/AI-Audits/martin_persona_eval_100.json")
        if not eval_path.exists():
            import pytest

            pytest.skip("eval file not available")
        cases = load_cases(eval_path)
        for case in cases:
            expected = case.evaluation.get("expected_game_posts", 0)
            assert expected == 0, f"{case.id}: expected_game_posts != 0"
            route = case.evaluation.get("expected_route")
            assert route == "dialogue_candidate", f"{case.id}: wrong route"


class TestSpeechDecisionPipeline:
    """Speech/guard tests: raw → decision → display/spoken separation."""

    def test_accepted_display_preserved(self):
        r = process_reply("Пауза — тоже часть похода.")
        assert r.decision == Decision.ACCEPTED
        assert r.display == "Пауза — тоже часть похода."

    def test_sensitive_never_displayed(self):
        r = process_reply("api_key=sk-abc123def456ghi789jkl012mno345pqr678stu")
        assert r.decision == Decision.REJECTED_SENSITIVE
        assert "sk-" not in r.display

    def test_claim_never_displayed(self):
        r = process_reply("Я атаковал тролля")
        assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
        assert "атаковал" not in r.display

    def test_speech_skip_keeps_display(self):
        r = process_reply("```code```")
        assert r.decision == Decision.SPEECH_SKIPPED
        assert r.display == "```code```"
        assert r.spoken is None

    def test_cancelled_no_answer(self):
        r = process_reply("Привет", cancelled=True)
        assert r.decision == Decision.CANCELLED_STALE
        assert r.display == ""
        assert r.spoken is None


class TestSceneBuildContext:
    """Scene builder produces bounded context for extraContext."""

    def test_combat_context_bounded(self):
        result = build_context(
            in_combat=True,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        assert len(result["context_block"]) <= 12000

    def test_casual_context_empty(self):
        result = build_context(
            in_combat=False,
            resting=False,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Как дела?",
        )
        assert result["context_block"] == ""

    def test_no_macro_expansion(self):
        """No macro expansion API assumed: context is plain bounded text."""
        result = build_context(
            in_combat=False,
            resting=True,
            health=50,
            max_health=100,
            humor_mode="moderate",
            user_text="Привет",
        )
        block = result["context_block"]
        assert "{{" not in block
        assert "${" not in block
