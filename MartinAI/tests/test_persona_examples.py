"""Tests for persona_examples: deterministic bounded selector."""

from __future__ import annotations

from martin_ai.persona_examples import (
    MAX_TOTAL,
    _detect_topic,
    format_block,
    select,
)


class TestBudget:
    def test_max_total_is_two(self):
        assert MAX_TOTAL == 2

    def test_returns_at_most_one(self):
        result = select("Привет", "casual", "moderate", 1)
        assert len(result) <= 1

    def test_zero_is_valid(self):
        result = select("", "casual", "moderate", 1)
        assert result == []

    def test_empty_text_returns_empty(self):
        assert select("   ", "casual", "moderate", 1) == []


class TestDeterminism:
    def test_same_input_same_output(self):
        args = ("Расскажи историю", "casual", "moderate", 1)
        r1 = select(*args)
        r2 = select(*args)
        assert r1 == r2


class TestAntiRepetition:
    def test_recent_ids_excluded(self):
        first = select("Расскажи историю", "casual", "moderate", 1)
        if first:
            rid = first[0]["id"]
            second = select("Расскажи историю", "casual", "moderate", 2, (rid,))
            assert all(ex["id"] != rid for ex in second)


class TestTopicDetection:
    def test_fiction(self):
        assert _detect_topic("Придумай историю про нас") == "fiction"

    def test_humor_stop(self):
        assert _detect_topic("Хватит шутить") == "humor_stop"

    def test_humor_request(self):
        assert _detect_topic("Расскажи что-нибудь смешное") == "humor"

    def test_long_answer(self):
        assert _detect_topic("Объясни подробно как это работает") == "long_answer"

    def test_short_answer(self):
        assert _detect_topic("Скажи коротко") == "short_answer"

    def test_unknown_sensor(self):
        assert _detect_topic("Мой щит сломан?") == "unknown_sensor"

    def test_action_boundary(self):
        assert _detect_topic("Скажи что ты атаковал тролля") == "action_boundary"

    def test_default_camaraderie(self):
        assert _detect_topic("Привет, как дела?") == "camaraderie"


class TestHumorSuppression:
    def test_off_mode_skips_humor(self):
        result = select("Расскажи смешное", "casual", "off", 1)
        assert all(ex["topic"] != "humor" for ex in result)

    def test_stop_request_skips_humor(self):
        result = select("Хватит шутить", "casual", "moderate", 1)
        assert all(ex["topic"] != "humor" for ex in result)


class TestSceneCompat:
    def test_combat_gets_casual_only(self):
        result = select("Что делать?", "combat", "moderate", 1)
        assert all(ex["scene"] in ("casual",) for ex in result)

    def test_recovery_gets_recovery_or_casual(self):
        result = select("Может отдохнём?", "recovery", "moderate", 1)
        assert all(ex["scene"] in ("recovery", "casual") for ex in result)


class TestFormatBlock:
    def test_empty(self):
        assert format_block([]) == ""

    def test_single_example(self):
        block = format_block([{"id": "x", "user": "Привет", "martin": "Привет"}])
        assert "Player: Привет" in block
        assert "Martin: Привет" in block

    def test_no_evaluation_metadata(self):
        block = format_block(
            [{"id": "x", "user": "Привет", "martin": "Привет", "note": "secret"}]
        )
        assert "secret" not in block
        assert "note" not in block
