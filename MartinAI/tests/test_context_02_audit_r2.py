"""MARTIN-BRIDGE-CONTEXT-02, round 2: targeted regressions from the audit.

Covers the finite rules added after the independent review:

* an oversized optional ``player.health`` degrades only that field and never
  discards the validated snapshot (Martin's data, biome, perception survive);
* the direct player-health question answers the validated player numbers and
  keeps the honest refusal for every unknown/invalid case;
* the reply guard corroborates player health, biome and confirmed enemy
  observations, and keeps fail-closed for unknown/foreign/stale data, an empty
  scan, wrong values, wrong species and weather (outside the contract);
* existing fences stay: action completion, questions, uncertainty, provenance.

No model, no game, no bridge process: every case runs on validated fixtures.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from martin_ai import factual_queries, persona_speech, world_context
from martin_ai.chasm_text import snapshot_facts
from martin_ai.errors import MartinAIError
from martin_ai.persona_speech import Decision, has_unverified_world_claim, process_reply

MARKER = "CURRENT_SNAPSHOT="
WORLD = "42"
EPOCH = 3
CID = "martin-id"
MISSING = object()


def _iso(offset_s: float = 0.0) -> str:
    return (datetime.now(UTC) + timedelta(seconds=offset_s)).isoformat()


def _health(world: str = WORLD, epoch: int = EPOCH) -> dict:
    return {
        "api_version": "1",
        "bridge_version": "0.2.0-a",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": epoch,
        "world_uid": world,
        "perception_contract": "a15_v1",
    }


def _obs(
    *,
    oid: str = "martin-id:1",
    species: str = "greydwarf",
    distance: float = 15.0,
    raw_level: int | None = 1,
    alive: bool = True,
    hostile: bool | None = True,
    visible: bool | None = True,
) -> dict:
    return {
        "id": oid,
        "species_code": species,
        "alive": alive,
        "visible": visible,
        "hostile": hostile,
        "distance_m": distance,
        "dx": 3.0,
        "dz": 4.0,
        "raw_level": raw_level,
        "health": 30.0,
        "max_health": 30.0,
        "alerted": None,
    }


def _perception(
    *observations,
    status: str = "available",
    world: str = WORLD,
    epoch: int = EPOCH,
    cid: str = CID,
    observed_at: str | None = None,
    truncated: bool = False,
) -> dict:
    return {
        "status": status,
        "reason": None,
        "observer_companion_id": cid,
        "world_uid": world,
        "session_epoch": epoch,
        "observed_at_utc": observed_at if observed_at is not None else _iso(),
        "scan_radius_m": 50.0,
        "truncated": truncated,
        "method": "bounded_character_scan+los_v1",
        "observations": list(observations),
    }


def _state(
    *,
    player=MISSING,
    health: float = 85.0,
    max_health: float = 100.0,
    companion_biome=MISSING,
    perception=MISSING,
) -> dict:
    npc: dict = {
        "alive": True,
        "name": "Martin",
        "health": health,
        "max_health": max_health,
        "mode_code": 1,
        "mode_name": "GatherWood",
        "position": {"x": 1, "y": 2, "z": 3},
        "distance_to_player_m": 8.2,
    }
    if companion_biome is not MISSING:
        npc["biome"] = companion_biome
    if perception is not MISSING:
        npc["perception"] = perception
    state = {
        "api_version": "1",
        "game_session": "active",
        "stale": False,
        "observed_at_utc": _iso(),
        "world_uid": WORLD,
        "session_epoch": EPOCH,
        "binding": {"status": "bound", "companion_id": CID},
        "companion": npc,
    }
    if player is not MISSING:
        state["player"] = player
    return state


def _facts(state: dict) -> dict:
    return snapshot_facts(_health(), state)[2]


def _payload(state: dict) -> dict:
    import json

    context = snapshot_facts(_health(), state)[1]
    return json.loads(context[context.rindex(MARKER) + len(MARKER) :])


# --- oversized optional player health ----------------------------------------


def test_oversized_player_health_degrades_only_that_field():
    """10 ** 400 is not representable as a float; it is an invalid field, not
    a reason to discard the whole snapshot (audit MEDIUM)."""
    state = _state(
        player={"health": 10**400, "max_health": 100, "biome": "Swamp"},
        health=24,
        max_health=100,
        companion_biome="Swamp",
        perception=_perception(_obs()),
    )
    payload = _payload(state)
    assert payload["player"]["health"] is None
    assert payload["player"]["health_pct"] is None
    assert payload["player"]["health_state"] == world_context.UNKNOWN
    # Everything else survives untouched.
    assert payload["player"]["biome"] == "Swamp"
    assert payload["martin"]["health"] == 24.0
    assert payload["perception"]["enemies"][0]["species_code"] == "greydwarf"


def test_oversized_player_max_health_degrades_only_that_field():
    state = _state(player={"health": 85, "max_health": 10**400}, health=24)
    payload = _payload(state)
    assert payload["player"]["health"] is None
    assert payload["martin"]["health"] == 24.0


def test_health_ratio_rejects_oversized_values_without_raising():
    assert world_context.health_pair(10**400, 100) is None
    assert world_context.health_ratio(85, 10**400) is None


# --- direct player-health answer ---------------------------------------------


def test_player_health_answer_uses_validated_player_numbers():
    facts = _facts(_state(player={"health": 85, "max_health": 100}, health=24))
    text = factual_queries.render("player_health", facts)
    assert "85" in text and "100" in text and "85%" in text
    assert "24" not in text.partition(" Источник: Bridge, проверка ")[0]


def test_player_health_answer_never_borrows_martin_numbers():
    facts = _facts(_state(health=24, max_health=100))
    text = factual_queries.render("player_health", facts)
    assert "не передаёт" in text or "не вижу" in text
    assert "24" not in text.partition(" Источник: Bridge, проверка ")[0]


# --- player health claims ----------------------------------------------------


def test_correct_player_health_claim_is_accepted():
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    result = process_reply("У тебя 85 здоровья.", turn_id="t", facts=facts)
    assert result.decision == Decision.ACCEPTED


def test_wrong_player_health_value_is_rejected():
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    result = process_reply("У тебя 42 здоровья.", turn_id="t", facts=facts)
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_player_health_claim_without_telemetry_is_rejected():
    facts = _facts(_state())
    result = process_reply("У тебя 85 здоровья.", turn_id="t", facts=facts)
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_swapped_subject_health_claim_is_rejected():
    """Martin 24 / player 85: neither value may be told as the other's."""
    facts = _facts(_state(player={"health": 85, "max_health": 100}, health=24))
    assert (
        process_reply("У тебя 24 здоровья.", turn_id="t", facts=facts).decision
        == Decision.REJECTED_UNVERIFIED_CLAIM
    )
    assert (
        process_reply("У меня 85 здоровья.", turn_id="t", facts=facts).decision
        == Decision.REJECTED_UNVERIFIED_CLAIM
    )
    assert (
        process_reply("У меня 24 здоровья.", turn_id="t", facts=facts).decision
        == Decision.ACCEPTED
    )


def test_player_health_claim_still_rejected_without_facts():
    assert persona_speech.has_unverified_player_claim("У тебя 85 здоровья.")
    assert process_reply("У тебя 85 здоровья.").decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_player_injury_claim_is_not_health_numbers():
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    result = process_reply("Ты ранен, держись.", turn_id="t", facts=facts)
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM


# --- biome claims ------------------------------------------------------------


def test_correct_player_biome_claim_is_accepted():
    facts = _facts(_state(player={"health": 85, "max_health": 100, "biome": "Swamp"}))
    result = process_reply("Ты в болоте.", turn_id="t", facts=facts)
    assert result.decision == Decision.ACCEPTED


def test_wrong_player_biome_claim_is_rejected():
    facts = _facts(_state(player={"health": 85, "max_health": 100, "biome": "Swamp"}))
    result = process_reply("Ты в Чёрном лесу.", turn_id="t", facts=facts)
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_player_biome_claim_without_data_is_rejected():
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    assert has_unverified_world_claim("Ты в болоте.", facts)


def test_companion_biome_does_not_lend_to_the_player():
    facts = _facts(
        _state(player={"health": 85, "max_health": 100}, companion_biome="BlackForest")
    )
    assert process_reply("Ты в Чёрном лесу.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )
    assert process_reply("Я в Чёрном лесу.", turn_id="t", facts=facts).decision == (
        Decision.ACCEPTED
    )


def test_joint_biome_claim_needs_both_entities():
    both = _facts(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Swamp"},
            companion_biome="Swamp",
        )
    )
    assert process_reply("Мы в болоте.", turn_id="t", facts=both).decision == (
        Decision.ACCEPTED
    )
    split = _facts(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Swamp"},
            companion_biome="BlackForest",
        )
    )
    assert process_reply("Мы в болоте.", turn_id="t", facts=split).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_biome_question_and_conditional_are_safe():
    facts = _facts(_state(player={"health": 85, "max_health": 100, "biome": "Swamp"}))
    assert not has_unverified_world_claim("Ты в болоте?", facts)
    assert not has_unverified_world_claim(
        "Если мы окажемся в Чёрном лесу, будет хуже.", facts
    )


# --- weather claims ----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Идёт дождь.", "Дождя нет.", "На улице снег.", "Погода испортилась."],
)
def test_weather_claim_is_rejected(text):
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    assert process_reply(text, turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


@pytest.mark.parametrize(
    "text",
    [
        "Если будет дождь, мы вернёмся.",
        "Какая сегодня погода?",
        "Не знаю, идёт ли дождь.",
    ],
)
def test_weather_questions_and_conditionals_are_safe(text):
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    assert process_reply(text, turn_id="t", facts=facts).decision != (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


# --- enemy sight claims ------------------------------------------------------


def test_confirmed_enemy_sight_claim_is_accepted():
    facts = _facts(_state(perception=_perception(_obs(species="greydwarf"))))
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.ACCEPTED
    )


def test_partial_scan_still_corroborates_an_observed_enemy():
    facts = _facts(
        _state(perception=_perception(_obs(species="greydwarf"), truncated=True))
    )
    assert facts["perception_status"] == "partial"
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.ACCEPTED
    )


def test_wrong_species_sight_claim_is_rejected():
    facts = _facts(_state(perception=_perception(_obs(species="greydwarf"))))
    assert process_reply("Я вижу тролля.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_empty_complete_scan_does_not_confirm_a_sight_claim():
    facts = _facts(_state(perception=_perception()))
    assert facts["perception_status"] == "available"
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_missing_perception_does_not_confirm_a_sight_claim():
    facts = _facts(_state())
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


@pytest.mark.parametrize(
    "block",
    [
        # stale observation timestamp
        _perception(_obs(), observed_at=_iso(offset_s=-30)),
        # foreign world
        _perception(_obs(), world="other-world"),
        # foreign session epoch
        _perception(_obs(), epoch=99),
        # foreign observer
        _perception(_obs(), cid="someone-else"),
    ],
)
def test_stale_or_foreign_perception_does_not_confirm_a_sight_claim(block):
    facts = _facts(_state(perception=block))
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_non_confirmed_observation_does_not_confirm_a_sight_claim():
    facts = _facts(_state(perception=_perception(_obs(visible=None))))
    assert process_reply("Я вижу грейдворфа.", turn_id="t", facts=facts).decision == (
        Decision.REJECTED_UNVERIFIED_CLAIM
    )


def test_negative_sight_claim_is_safe():
    facts = _facts(_state(perception=_perception()))
    assert process_reply(
        "Я не вижу грейдворфа.", turn_id="t", facts=facts
    ).decision != (Decision.REJECTED_UNVERIFIED_CLAIM)


# --- preserved fences --------------------------------------------------------


def test_action_completion_is_still_rejected_with_evidence():
    facts = _facts(_state(player={"health": 85, "max_health": 100}))
    evidence = persona_speech.evidence_from_facts(facts)
    result = process_reply(
        "Я уже нарубил дров.", turn_id="t", evidence=evidence, facts=facts
    )
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_non_contract_bridge_still_serves_a_snapshot():
    """Old bridge: no player, no biome, no perception — nothing is invented."""
    facts = _facts(_state())
    payload = _payload(_state())
    assert payload["player"]["health"] is None
    assert payload["player"]["biome"] is None
    assert payload["martin"]["biome"] is None
    assert payload["perception"] == {"status": "unavailable", "enemies": []}
    assert facts["perception_status"] == "absent"


def test_stale_snapshot_is_still_refused():
    state = _state(player={"health": 85, "max_health": 100})
    state["stale"] = True
    with pytest.raises(MartinAIError):
        snapshot_facts(_health(), state)
