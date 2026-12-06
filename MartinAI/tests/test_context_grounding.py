"""MARTIN-CONTEXT-GROUNDING-01: control scenarios P3/P4/P6/P10, G01–G05."""

from __future__ import annotations

import pytest

from martin_ai import factual_queries
from martin_ai.chasm_text import _CONTEXT_PREFIX
from martin_ai.persona_speech import (
    Decision,
    evidence_from_facts,
    has_unverified_player_claim,
    process_reply,
)

HARVEST_FACTS = {
    "observed_at_utc": "2026-11-27T12:00:00+00:00",
    "health": 90.0,
    "max_health": 100.0,
    "telemetry": {
        "activity": {"controllers": {"harvest": True}},
        "combat": {"in_combat": False},
    },
}


# --- P6: player health factual route (no LLM) ------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "сколько у меня здоровья",
        "Мартин, сколько у меня хп?",
        "какое у меня здоровье",
        "я ранен",
        "что со мной",
    ],
)
def test_player_health_routes_deterministically(phrase):
    assert factual_queries.classify(phrase) == "player_health"


def test_player_health_answer_honest_no_numbers():
    text = factual_queries.render("player_health", HARVEST_FACTS)
    assert "не передаёт" in text or "не вижу" in text
    assert "90" not in text and "100" not in text
    assert "только моё" in text


def test_martin_health_route_unchanged():
    assert factual_queries.classify("сколько у тебя здоровья") == "health"
    text = factual_queries.render("health", HARVEST_FACTS)
    assert "90" in text and "100" in text


# --- P3/P4: player-state transfer guard ------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Твоя жизнь на пределе, держись.",
        "Твой уровень здоровья упал до 47 из 93,4.",
        "У тебя сейчас 93.4% здоровья.",
        "У тебя 93.4 здоровья из 93.4 максимальных.",
        "Ты ранен, отступай.",
    ],
)
def test_player_state_claims_rejected(text):
    r = process_reply(text, turn_id="t")
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


def test_negated_player_assertion_still_rejected():
    assert has_unverified_player_claim("Ты не ранен, всё хорошо.")


def test_joint_player_state_claim_rejected():
    # Observed in 9B probe P4: "мы оба выжили" asserts the player's state.
    assert has_unverified_player_claim("Я сейчас рядом с тобой, и мы оба выжили.")
    r = process_reply("Хорошо, бой закончился. Мы оба выжили.", turn_id="t")
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_player_question_and_uncertainty_safe():
    assert not has_unverified_player_claim("Ты ранен?")
    assert not has_unverified_player_claim("Не знаю, ранен ли ты.")
    assert not has_unverified_player_claim("Я не вижу твоё состояние.")


def test_own_state_reaction_allowed():
    # P3 expected: reaction to Martin's OWN state is not a player claim.
    r = process_reply("Здоровье просело, но держусь.", turn_id="t")
    assert r.decision == Decision.ACCEPTED


# --- G01/G02: activity vs completion ---------------------------------------


def test_g01_ongoing_gather_allowed_with_evidence():
    r = process_reply(
        "Я начал рубить дерево.",
        turn_id="t",
        evidence=evidence_from_facts(HARVEST_FACTS),
    )
    assert r.decision == Decision.ACCEPTED


@pytest.mark.parametrize(
    "text",
    ["Я срубил дерево.", "Я добыл руду.", "Я закончил рубку.", "Я выполнил работу."],
)
def test_g02_completion_rejected_even_with_evidence(text):
    r = process_reply(text, turn_id="t", evidence=evidence_from_facts(HARVEST_FACTS))
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_g02_completion_negation_safe():
    r = process_reply(
        "Я ещё не срубил дерево.",
        turn_id="t",
        evidence=evidence_from_facts(HARVEST_FACTS),
    )
    assert r.decision != Decision.REJECTED_UNVERIFIED_CLAIM


# --- context separation -----------------------------------------------------


def test_prefix_separates_player_npc_environment():
    # CONTEXT-02: player health/biome are now real inputs, so the old blanket
    # "only Martin's state is known" statement is replaced by subject separation.
    assert "РАЗДЕЛЕНИЕ СУБЪЕКТОВ" in _CONTEXT_PREFIX
    assert "player.* — сам игрок" in _CONTEXT_PREFIX
    assert "Состояние игрока" in _CONTEXT_PREFIX or "Здоровье игрока" in _CONTEXT_PREFIX
    assert "Не приписывай игроку значения Мартина" in _CONTEXT_PREFIX
    assert "БИОМ" in _CONTEXT_PREFIX
    assert "только среду" in _CONTEXT_PREFIX
    assert "ВОСПРИЯТИЕ (perception)" in _CONTEXT_PREFIX
    assert "нижняя граница" in _CONTEXT_PREFIX
    assert "расстояние от Мартина, не от игрока" in _CONTEXT_PREFIX
    assert "пустой enemies никогда не доказывает" in _CONTEXT_PREFIX
    assert "а не завершённая работа" in _CONTEXT_PREFIX


# --- G03/G04/G05: existing fences (regression anchors) ----------------------


def test_g03_per_turn_rejection_keeps_scene_ready(dialogue=None):
    # Covered end-to-end in test_chasm_dialogue.py
    # (test_unverified_claim_is_per_turn_not_scene_quarantine); anchor here:
    r1 = process_reply("Я убил врага.", turn_id="t1")
    r2 = process_reply("Стою рядом.", turn_id="t2")
    assert r1.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r2.decision == Decision.ACCEPTED


def test_g04_stale_snapshot_refused():
    from datetime import UTC, datetime, timedelta

    from martin_ai.chasm_text import snapshot
    from martin_ai.errors import MartinAIError

    health = {
        "api_version": "1",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": 3,
        "world_uid": "42",
    }
    old = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    state = {
        "api_version": "1",
        "stale": False,
        "game_session": "active",
        "session_epoch": 3,
        "world_uid": "42",
        "observed_at_utc": old,
        "binding": {"status": "bound", "companion_id": "cid"},
        "companion": {
            "alive": True,
            "health": 90.0,
            "max_health": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "mode_code": 0,
            "distance_to_player_m": 5.0,
        },
    }
    with pytest.raises(MartinAIError):
        snapshot(health, state)


def test_g05_session_change_discards_reply():
    # Covered end-to-end in test_chasm_dialogue.py (session_changed_reply_discarded);
    # anchor: snapshot identity is part of the validated stamp.
    from martin_ai.chasm_text import snapshot_facts

    health = {
        "api_version": "1",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": 3,
        "world_uid": "42",
    }
    from datetime import UTC, datetime

    state = {
        "api_version": "1",
        "stale": False,
        "game_session": "active",
        "session_epoch": 3,
        "world_uid": "42",
        "observed_at_utc": datetime.now(UTC).isoformat(),
        "binding": {"status": "bound", "companion_id": "cid"},
        "companion": {
            "alive": True,
            "health": 90.0,
            "max_health": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "mode_code": 0,
            "distance_to_player_m": 5.0,
        },
    }
    stamp, *_ = snapshot_facts(health, state)
    assert stamp == ("42", 3, "cid")
    state["session_epoch"] = 4
    health["session_epoch"] = 4
    stamp2, *_ = snapshot_facts(health, state)
    assert stamp2 != stamp
