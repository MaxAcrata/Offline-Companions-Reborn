"""MARTIN-BRIDGE-CONTEXT-02: player health, biome and perception in the LLM context.

Covers the requirements of sections 11.1-11.4:

* player vs companion health ownership,
* player vs companion biome (including unknown/unsupported/transition),
* validated perception delivery and every documented rejection filter,
* the ACTUAL serialized context string that becomes the LLM ``extraContext``.

No model is downloaded or run: every case works on validated fixtures.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from martin_ai import factual_queries, persona_context, world_context
from martin_ai.chasm_text import MAX_CONTEXT_CHARS, snapshot_facts
from martin_ai.errors import MartinAIError

MARKER = "CURRENT_SNAPSHOT="
WORLD = "42"
EPOCH = 3
CID = "martin-id"
MISSING = object()


# --- fixtures ----------------------------------------------------------------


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


def _state(
    *,
    player=MISSING,
    health: float = 85.0,
    max_health: float = 100.0,
    companion_biome=MISSING,
    perception=MISSING,
    world: str = WORLD,
    epoch: int = EPOCH,
    cid: str = CID,
    alive: bool = True,
) -> dict:
    npc: dict = {
        "alive": alive,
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
        "world_uid": world,
        "session_epoch": epoch,
        "binding": {"status": "bound", "companion_id": cid},
        "companion": npc,
    }
    if player is not MISSING:
        state["player"] = player
    return state


def _obs(
    *,
    oid: str = "martin-id:1",
    species: str = "greyling",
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
    radius: float = 50.0,
) -> dict:
    return {
        "status": status,
        "reason": None,
        "observer_companion_id": cid,
        "world_uid": world,
        "session_epoch": epoch,
        "observed_at_utc": observed_at if observed_at is not None else _iso(),
        "scan_radius_m": radius,
        "truncated": truncated,
        "method": "bounded_character_scan+los_v1",
        "observations": list(observations),
    }


def _facts(state: dict, health: dict | None = None) -> dict:
    header = health or _health(state["world_uid"], state["session_epoch"])
    return snapshot_facts(header, state)[2]


def _context(state: dict, health: dict | None = None) -> str:
    header = health or _health(state["world_uid"], state["session_epoch"])
    return snapshot_facts(header, state)[1]


def _snapshot(state: dict, health: dict | None = None) -> dict:
    """Parse the exact JSON that is embedded in the LLM context."""
    context = _context(state, health)
    return json.loads(context[context.rindex(MARKER) + len(MARKER) :])


# --- 11.1 player health ------------------------------------------------------


def test_player_healthy_companion_injured():
    data = _snapshot(
        _state(player={"health": 85, "max_health": 100}, health=24, max_health=100)
    )
    assert data["player"]["health"] == 85.0
    assert data["player"]["max_health"] == 100.0
    assert data["player"]["health_pct"] == 85
    assert data["player"]["health_state"] == world_context.HEALTHY
    assert data["martin"]["health"] == 24.0
    assert data["martin"]["health_pct"] == 24
    assert data["martin"]["health_state"] == world_context.LOW


def test_player_injured_companion_healthy():
    data = _snapshot(
        _state(player={"health": 24, "max_health": 100}, health=100, max_health=100)
    )
    assert data["player"]["health_state"] == world_context.LOW
    assert data["martin"]["health_state"] == world_context.HEALTHY


def test_both_injured_keeps_states_independent():
    data = _snapshot(
        _state(player={"health": 40, "max_health": 100}, health=10, max_health=100)
    )
    assert data["player"]["health_state"] == world_context.WOUNDED
    assert data["martin"]["health_state"] == world_context.CRITICAL


def test_different_max_health_values_use_own_ratio():
    data = _snapshot(
        _state(player={"health": 50, "max_health": 200}, health=90, max_health=100)
    )
    assert data["player"]["health_pct"] == 25
    assert data["player"]["health_state"] == world_context.LOW
    assert data["martin"]["health_pct"] == 90
    assert data["martin"]["health_state"] == world_context.HEALTHY


def test_missing_player_block_is_unknown():
    data = _snapshot(_state(health=85, max_health=100))
    assert data["player"] == {
        "health": None,
        "max_health": None,
        "health_pct": None,
        "health_state": world_context.UNKNOWN,
        "biome": None,
    }
    # The companion block is untouched by the missing player telemetry.
    assert data["martin"]["health"] == 85.0


def test_missing_player_max_health_is_unknown_not_zero():
    data = _snapshot(_state(player={"health": 50}))
    assert data["player"]["health"] is None
    assert data["player"]["max_health"] is None
    assert data["player"]["health_pct"] is None
    assert data["player"]["health_state"] == world_context.UNKNOWN


@pytest.mark.parametrize(
    "player",
    [
        {"health": float("nan"), "max_health": 100},
        {"health": float("inf"), "max_health": 100},
        {"health": -5, "max_health": 100},
        {"health": 150, "max_health": 100},
        {"health": 85, "max_health": 0},
        {"health": 85, "max_health": -100},
        {"health": True, "max_health": 100},
        {"health": "85", "max_health": 100},
        {"health": None, "max_health": 100},
        "not-a-block",
        [],
    ],
)
def test_invalid_player_health_is_unknown_never_zero(player):
    data = _snapshot(_state(player=player))
    assert data["player"]["health"] is None
    assert data["player"]["health_pct"] is None
    assert data["player"]["health_state"] == world_context.UNKNOWN


def test_stale_snapshot_rejected_with_player_data():
    state = _state(player={"health": 85, "max_health": 100})
    state["stale"] = True
    with pytest.raises(MartinAIError, match="Нет свежего"):
        _context(state)


def test_multiplayer_ownership_separation():
    """Only state['player'] feeds player.*; the companion never leaks into it."""
    data = _snapshot(
        _state(player={"health": 11, "max_health": 22}, health=77, max_health=100)
    )
    assert (data["player"]["health"], data["player"]["max_health"]) == (11.0, 22.0)
    assert (data["martin"]["health"], data["martin"]["max_health"]) == (77.0, 100.0)


# --- 11.2 biome --------------------------------------------------------------


def test_player_and_companion_same_biome():
    data = _snapshot(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Swamp"},
            companion_biome="Swamp",
        )
    )
    assert data["player"]["biome"] == "Swamp"
    assert data["martin"]["biome"] == "Swamp"


def test_player_and_companion_different_biomes():
    data = _snapshot(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Swamp"},
            companion_biome="BlackForest",
        )
    )
    assert data["player"]["biome"] == "Swamp"
    assert data["martin"]["biome"] == "BlackForest"


def test_biome_transition_updates_both_entities():
    first = _snapshot(_state(player={"biome": "Meadows"}, companion_biome="Meadows"))
    second = _snapshot(
        _state(player={"biome": "BlackForest"}, companion_biome="BlackForest")
    )
    assert first["player"]["biome"] == "Meadows"
    assert second["player"]["biome"] == "BlackForest"
    assert second["martin"]["biome"] == "BlackForest"


@pytest.mark.parametrize(
    "value",
    [None, "", "None", "garbage", 42, True, ["Meadows"], "All", "Meadows, BlackForest"],
)
def test_unknown_or_unsupported_biome_is_null(value):
    data = _snapshot(_state(player={"biome": value}, companion_biome=value))
    assert data["player"]["biome"] is None
    assert data["martin"]["biome"] is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Meadows", "Meadows"),
        ("BlackForest", "BlackForest"),
        ("black forest", "BlackForest"),
        ("Black_Forest", "BlackForest"),
        ("AshLands", "Ashlands"),
        ("ashlands", "Ashlands"),
        ("DeepNorth", "DeepNorth"),
        ("Ocean", "Ocean"),
        ("Mistlands", "Mistlands"),
        ("Mountain", "Mountain"),
        ("Plains", "Plains"),
        ("Swamp", "Swamp"),
    ],
)
def test_biome_identifier_normalization(raw, expected):
    assert world_context.normalize_biome(raw) == expected


def test_missing_player_entity_keeps_companion_biome():
    data = _snapshot(_state(companion_biome="Plains"))
    assert data["player"]["biome"] is None
    assert data["martin"]["biome"] == "Plains"


def test_missing_companion_entity_is_rejected():
    state = _state(player={"health": 85, "max_health": 100})
    state["companion"] = None
    with pytest.raises(MartinAIError):
        _context(state)


def test_inactive_session_is_rejected():
    state = _state(player={"health": 85, "max_health": 100})
    state["game_session"] = "none"
    with pytest.raises(MartinAIError):
        _context(state)


def test_missing_biome_keys_are_null():
    data = _snapshot(_state(player={"health": 85, "max_health": 100}))
    assert data["player"]["biome"] is None
    assert data["martin"]["biome"] is None


# --- 11.3 perception ---------------------------------------------------------


def test_available_perception_with_confirmed_enemy():
    data = _snapshot(
        _state(
            perception=_perception(
                _obs(species="greydwarf", raw_level=2, distance=15.0)
            )
        )
    )
    assert data["perception"]["status"] == "available"
    assert data["perception"]["enemies"] == [
        {"species_code": "greydwarf", "distance_m": 15.0, "stars": 1}
    ]


def test_never_starred_species_refuses_impossible_star_level():
    """A greyling can never spawn starred: raw level 2 stays UNKNOWN, not 1."""
    data = _snapshot(
        _state(perception=_perception(_obs(species="greyling", raw_level=2)))
    )
    assert data["perception"]["enemies"][0]["stars"] is None


def test_available_perception_with_empty_list():
    data = _snapshot(_state(perception=_perception()))
    assert data["perception"] == {"status": "available", "enemies": []}


def test_partial_perception_keeps_observations_and_lower_bound_status():
    data = _snapshot(_state(perception=_perception(_obs(), truncated=True)))
    assert data["perception"]["status"] == "partial"
    assert len(data["perception"]["enemies"]) == 1


def test_unavailable_perception_is_empty():
    data = _snapshot(_state(perception=_perception(status="unavailable")))
    assert data["perception"] == {"status": "unavailable", "enemies": []}


def test_unsupported_perception_is_empty():
    data = _snapshot(_state(perception=_perception(status="unsupported")))
    assert data["perception"] == {"status": "unsupported", "enemies": []}


def test_stale_perception_maps_to_existing_status():
    data = _snapshot(
        _state(perception=_perception(_obs(), observed_at=_iso(offset_s=-10)))
    )
    assert data["perception"]["status"] == "stale_or_mismatched"
    assert data["perception"]["enemies"] == []


def test_duplicate_enemy_ids_are_counted_once():
    data = _snapshot(_state(perception=_perception(_obs(oid="dup"), _obs(oid="dup"))))
    assert len(data["perception"]["enemies"]) == 1


@pytest.mark.parametrize(
    "observation",
    [
        _obs(hostile=False),
        _obs(hostile=None),
        _obs(alive=False),
        _obs(visible=False),
        _obs(visible=None),
    ],
)
def test_non_confirmed_enemies_are_excluded(observation):
    data = _snapshot(_state(perception=_perception(observation)))
    assert data["perception"]["enemies"] == []
    # The block stays available: emptiness is not a safety statement.
    assert data["perception"]["status"] == "available"


def test_enemy_outside_configured_distance_limit_is_excluded():
    data = _snapshot(
        _state(
            perception=_perception(_obs(distance=40.0), _obs(oid="near", distance=15.0))
        )
    )
    assert data["perception"]["enemies"] == [
        {"species_code": "greyling", "distance_m": 15.0, "stars": 0}
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("world_uid", "other-world"),
        ("session_epoch", 99),
        ("observer_companion_id", "x"),
    ],
)
def test_perception_identity_mismatch_is_not_evidence(field, value):
    block = _perception(_obs())
    block[field] = value
    data = _snapshot(_state(perception=block))
    assert data["perception"]["enemies"] == []
    assert data["perception"]["status"] == "stale_or_mismatched"


@pytest.mark.parametrize("raw_level", [0, -1, 9])
def test_unknown_star_level_stays_null(raw_level):
    data = _snapshot(_state(perception=_perception(_obs(raw_level=raw_level))))
    assert data["perception"]["enemies"][0]["stars"] is None


def test_malformed_perception_block_is_not_evidence():
    block = _perception()
    block["observations"] = [{"id": "x", "species_code": "greyling"}]  # missing fields
    data = _snapshot(_state(perception=block))
    assert data["perception"]["enemies"] == []
    assert data["perception"]["status"] == "stale_or_mismatched"


# --- 11.4 context integration ------------------------------------------------


def test_player_health_is_not_assigned_to_martin():
    data = _snapshot(
        _state(player={"health": 12, "max_health": 100}, health=88, max_health=100)
    )
    assert data["player"]["health"] == 12.0
    assert data["martin"]["health"] == 88.0
    assert data["health"] == 88.0  # legacy flat alias stays Martin's


def test_companion_health_is_not_assigned_to_player():
    data = _snapshot(_state(player=None, health=88, max_health=100))
    assert data["player"]["health"] is None
    assert data["martin"]["health"] == 88.0


def test_biomes_remain_distinct_in_context():
    context = _context(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Swamp"},
            companion_biome="BlackForest",
        )
    )
    data = json.loads(context[context.rindex(MARKER) + len(MARKER) :])
    assert data["player"]["biome"] != data["martin"]["biome"]


def test_validated_perception_reaches_the_llm_context_string():
    context = _context(
        _state(perception=_perception(_obs(species="greydwarf", distance=15.0)))
    )
    payload = context[context.rindex(MARKER) + len(MARKER) :]
    assert '"perception"' in payload
    assert '"species_code": "greydwarf"' in payload
    assert '"enemies"' in payload


def test_llm_perception_drops_provenance_and_enemy_health():
    context = _context(_state(perception=_perception(_obs(oid="martin-id:7"))))
    payload = context[context.rindex(MARKER) + len(MARKER) :]
    assert "martin-id:7" not in context
    rows = json.loads(payload)["perception"]["enemies"]
    assert set(rows[0]) == {"species_code", "distance_m", "stars"}


def test_invalid_perception_is_not_passed_as_confirmed_evidence():
    block = _perception(_obs())
    block["observed_at_utc"] = _iso(offset_s=-30)
    context = _context(_state(perception=block))
    payload = json.loads(context[context.rindex(MARKER) + len(MARKER) :])
    assert payload["perception"]["enemies"] == []
    assert "greyling" not in json.dumps(payload["perception"])


def test_missing_data_is_not_fabricated():
    context = _context(_state())
    payload = json.loads(context[context.rindex(MARKER) + len(MARKER) :])
    assert payload["player"]["health"] is None
    assert payload["player"]["biome"] is None
    assert payload["martin"]["biome"] is None
    assert payload["perception"] == {"status": "unavailable", "enemies": []}
    for invented in ("Meadows", "BlackForest", "greyling", "greydwarf"):
        assert invented not in payload["perception"]["enemies"]


def test_existing_context_fields_are_preserved():
    payload = _snapshot(_state(player={"health": 85, "max_health": 100}))
    for key in (
        "observed_at_utc",
        "health",
        "max_health",
        "mode_code",
        "selected_mode",
        "position_m",
        "distance_to_player_m",
        "telemetry",
    ):
        assert key in payload
    assert payload["selected_mode"].startswith("GatherWood")
    assert payload["telemetry"]["combat"]["in_combat"] is None


def test_backward_compatible_with_bridge_without_new_fields():
    """Old bridge: no player, no biome, no perception, no contract key."""
    state = _state()
    header = _health()
    header.pop("perception_contract")
    identity, context, facts, telemetry = snapshot_facts(header, state)
    payload = json.loads(context[context.rindex(MARKER) + len(MARKER) :])
    assert identity == (WORLD, EPOCH, CID)
    assert payload["player"]["health_state"] == world_context.UNKNOWN
    assert payload["martin"]["biome"] is None
    assert payload["perception"]["enemies"] == []
    # Routing keeps its own vocabulary ("absent" = no block at all); the LLM
    # view reports the same condition as "unavailable".
    assert facts["perception_status"] == "absent"
    assert payload["perception"]["status"] == "unavailable"
    assert telemetry is False


def test_factual_routing_still_deterministic_and_unchanged():
    facts = _facts(_state(player={"health": 85, "max_health": 100}, health=24))
    assert factual_queries.classify("сколько у тебя здоровья") == "health"
    assert factual_queries.render("health", facts).startswith("Здоровье 24 из 100")
    # CONTEXT-02: with validated player.health the direct question answers the
    # PLAYER's numbers; Martin's own 24 stays a separate subject.
    text = factual_queries.render("player_health", facts)
    assert "85" in text and "100" in text
    assert "24" not in text.partition(" Источник: Bridge, проверка ")[0]


def test_player_health_question_still_refuses_without_player_telemetry():
    """The old fail-closed answer survives for a Bridge without player.*."""
    facts = _facts(_state(health=24, max_health=100))
    text = factual_queries.render("player_health", facts)
    assert "не передаёт" in text or "не вижу" in text
    assert "24" not in text.partition(" Источник: Bridge, проверка ")[0]


@pytest.mark.parametrize(
    "player",
    [
        None,
        {"health": None, "max_health": 100},
        {"health": 150, "max_health": 100},
        {"health": -1, "max_health": 100},
        {"health": 85, "max_health": 0},
        {"health": "85", "max_health": 100},
        {"health": 10**400, "max_health": 100},
        "not-a-block",
    ],
)
def test_player_health_question_refuses_invalid_player_health(player):
    facts = _facts(_state(player=player, health=24, max_health=100))
    text = factual_queries.render("player_health", facts)
    assert "не передаёт" in text or "не вижу" in text
    answer = text.partition(" Источник: Bridge, проверка ")[0]
    assert "24" not in answer and "85" not in answer


def test_factual_enemy_answer_uses_same_validated_perception():
    facts = _facts(_state(perception=_perception(_obs())))
    assert facts["perception_status"] == "available"
    text = factual_queries.render("enemies", facts)
    assert isinstance(text, str) and text


def test_context_stays_within_configured_budget():
    worst = _context(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Mistlands"},
            companion_biome="Ashlands",
            perception=_perception(*[_obs(oid=f"id-{i}") for i in range(16)]),
        )
    )
    # Existing cap is untouched: the worst case still fits MAX_CONTEXT_CHARS.
    assert len(worst) <= MAX_CONTEXT_CHARS
    assert len(worst) < 5400

    typical = _context(
        _state(
            player={"health": 85, "max_health": 100, "biome": "Plains"},
            companion_biome="Plains",
            perception=_perception(_obs(species="greydwarf", raw_level=2)),
        )
    )
    assert len(typical) < 4500
    payload = json.loads(typical[typical.rindex(MARKER) + len(MARKER) :])
    added = json.dumps(
        {key: payload[key] for key in ("player", "martin", "perception")},
        ensure_ascii=False,
    )
    # Representative cost of the three new blocks: well under 400 characters.
    assert len(added) < 400


# --- central health thresholds ----------------------------------------------


@pytest.mark.parametrize(
    "health,expected",
    [
        (100, world_context.HEALTHY),
        (75, world_context.HEALTHY),
        (74.9, world_context.LIGHTLY_WOUNDED),
        (50, world_context.LIGHTLY_WOUNDED),
        (49.9, world_context.WOUNDED),
        (30, world_context.WOUNDED),
        (29.9, world_context.LOW),
        (15, world_context.LOW),
        (14.9, world_context.CRITICAL),
        (0, world_context.CRITICAL),
        (None, world_context.UNKNOWN),
    ],
)
def test_health_state_thresholds_are_central(health, expected):
    assert world_context.classify(health, 100) == expected


@pytest.mark.parametrize("health", [100, 75, 50, 30, 29.9, 15, 1, 0])
def test_recovery_scene_matches_the_low_critical_states_only(health):
    """No conflicting thresholds: the existing recovery scene (ratio < 0.30)
    fires exactly for the two most severe descriptive states, and the documented
    ``== 0.30`` boundary does not select recovery."""
    assert world_context.WOUNDED_MIN == persona_context.RECOVERY_THRESHOLD
    scene = persona_context.select_scene(
        in_combat=False, resting=False, health=health, max_health=100
    )
    severe = world_context.classify(health, 100) in (
        world_context.LOW,
        world_context.CRITICAL,
    )
    assert (scene == persona_context.SCENE_RECOVERY) == severe
