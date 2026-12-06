"""MARTIN-PERCEPTION-AUDIO-01 Stage B (B-i): perception validation, enemy
selection, species naming, deterministic warning wording and raw-level→stars
normalization. Pure decision logic — no network, speech, game or Unity I/O.

The enemy warning wording is the user-approved form «Вижу врага "<вид>"» with
NO distance (decision 2026-11-29). UNKNOWN-first: nothing fabricated.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from martin_live import perception as P

WORLD = "world-a"
EPOCH = 7
CID = "npc-1"


def now_iso(offset_s: float = 0.0) -> str:
    return (datetime.now(UTC) + timedelta(seconds=offset_s)).isoformat()


def obs(
    oid="c:1",
    species="troll",
    alive=True,
    visible=True,
    hostile=True,
    distance=12.0,
    **extra,
) -> dict:
    base = {
        "id": oid,
        "species_code": species,
        "alive": alive,
        "visible": visible,
        "hostile": hostile,
        "distance_m": distance,
        "dx": distance,
        "dz": 0.0,
    }
    base.update(extra)
    return base


def block(observations, *, status="available", truncated=False, observed=None):
    return {
        "status": status,
        "reason": None,
        "observer_companion_id": CID,
        "world_uid": WORLD,
        "session_epoch": EPOCH,
        "observed_at_utc": observed if observed is not None else now_iso(),
        "scan_radius_m": 50.0,
        "truncated": truncated,
        "method": "bounded_character_scan+los_v1",
        "observations": observations,
    }


def validate(raw):
    return P.validate_perception(
        raw, expected_world=WORLD, expected_epoch=EPOCH, expected_companion_id=CID
    )


# --- validate_perception -----------------------------------------------------


def test_valid_available_block_passes():
    out = validate(block([obs()]))
    assert out is not None and out["status"] == "available"
    assert len(out["observations"]) == 1
    assert out["observations"][0]["species_code"] == "troll"


def test_truncated_available_becomes_partial():
    out = validate(block([obs()], truncated=True))
    assert out["status"] == "partial" and out["truncated"] is True


def test_unsupported_and_unavailable_yield_empty_block():
    for status in ("unsupported", "unavailable"):
        out = validate({"status": status, "reason": "x" * 10})
        assert out is not None and out["status"] == status
        assert out["observations"] == []


def test_identity_mismatch_rejects():
    assert validate(block([obs()], status="available") | {"world_uid": "other"}) is None
    assert validate(block([obs()]) | {"session_epoch": EPOCH + 1}) is None
    assert validate(block([obs()]) | {"observer_companion_id": "npc-2"}) is None


def test_epoch_type_strict():
    assert validate(block([obs()]) | {"session_epoch": "7"}) is None


@pytest.mark.parametrize("offset", [-10.0, 10.0])
def test_stale_or_future_observed_rejects(offset):
    assert validate(block([obs()], observed=now_iso(offset))) is None


def test_naive_timestamp_rejects():
    naive = datetime.now().replace(tzinfo=None).isoformat()
    assert validate(block([obs()], observed=naive)) is None


def test_missing_or_bad_status_rejects():
    assert validate({}) is None
    assert validate(None) is None
    assert validate(block([obs()]) | {"status": "ready"}) is None


def test_over_cap_rejects_whole_block():
    many = [obs(oid=f"c:{i}") for i in range(P.MAX_PERCEPTION_OBS + 1)]
    assert validate(block(many)) is None


def test_malformed_observation_rejects_whole_block():
    assert validate(block([obs(), "not-a-dict"])) is None
    # missing required field
    bad = obs()
    del bad["distance_m"]
    assert validate(block([bad])) is None
    # wrong types on required fields
    assert validate(block([obs(alive="yes")])) is None
    assert validate(block([obs(distance=-1.0)])) is None


def test_species_shape_validation():
    assert validate(block([obs(species="Troll")])) is None  # uppercase rejected
    assert validate(block([obs(species="troll")])) is not None
    assert validate(block([obs(species="greydwarf_shaman")])) is not None
    assert validate(block([obs(species="x" * 33)])) is None  # too long


def test_nullable_hostile_visible_preserved_as_none():
    out = validate(block([obs(hostile=None, visible=None)]))
    o = out["observations"][0]
    assert o["hostile"] is None and o["visible"] is None


def test_enrichment_fields_optional_and_typed():
    out = validate(
        block([obs(raw_level=2, health=40.0, max_health=100.0, alerted=True)])
    )
    o = out["observations"][0]
    assert o["raw_level"] == 2 and o["health"] == 40.0 and o["alerted"] is True
    # non-int raw_level dropped to None; no crash when absent
    out2 = validate(block([obs(raw_level="2")]))
    assert out2["observations"][0]["raw_level"] is None
    out3 = validate(block([obs()]))
    assert out3["observations"][0]["raw_level"] is None


# --- perception_usable -------------------------------------------------------


def test_perception_usable():
    assert P.perception_usable(block([obs()]))
    assert P.perception_usable({"status": "partial", "observations": []})
    assert not P.perception_usable({"status": "unavailable", "observations": []})
    assert not P.perception_usable(None)
    assert not P.perception_usable({"status": "available"})


# --- hostile_visible_enemies -------------------------------------------------


def test_enemy_requires_strict_true_hostile_visible_alive():
    assert len(P.hostile_visible_enemies(block([obs()]))) == 1
    assert P.hostile_visible_enemies(block([obs(hostile=False)])) == []
    assert P.hostile_visible_enemies(block([obs(hostile=None)])) == []
    assert P.hostile_visible_enemies(block([obs(visible=None)])) == []
    assert P.hostile_visible_enemies(block([obs(alive=False)])) == []


def test_enemy_policy_radius_separate_from_scan():
    assert len(P.hostile_visible_enemies(block([obs(distance=25.0)]))) == 1
    assert P.hostile_visible_enemies(block([obs(distance=25.1)])) == []
    # a 40 m enemy is inside the 50 m scan but outside the 25 m policy radius
    assert P.hostile_visible_enemies(block([obs(distance=40.0)])) == []
    assert (
        len(
            P.hostile_visible_enemies(block([obs(distance=40.0)]), policy_radius_m=50.0)
        )
        == 1
    )


def test_enemy_dedupes_by_instance_id():
    dupes = [obs(oid="c:1", distance=5.0), obs(oid="c:1", distance=6.0)]
    assert len(P.hostile_visible_enemies(block(dupes))) == 1


def test_partial_block_still_yields_enemies_lower_bound():
    out = validate(block([obs()], truncated=True))
    assert out["status"] == "partial"
    assert len(P.hostile_visible_enemies(out)) == 1


def test_enemies_from_unusable_block_empty():
    assert P.hostile_visible_enemies(None) == []
    assert (
        P.hostile_visible_enemies({"status": "unavailable", "observations": []}) == []
    )


def test_validated_block_round_trips_to_enemies():
    out = validate(block([obs(species="greydwarf", distance=8.0)]))
    enemies = P.hostile_visible_enemies(out)
    assert len(enemies) == 1 and enemies[0]["species_code"] == "greydwarf"


# --- species naming + deterministic group wording (GROUPS-01, no distance) --


def test_warning_text_known_species_no_distance():
    # Task MARTIN-PERCEPTION-GROUPS-01 wording: inflected count forms.
    assert P.enemy_warning_text("troll") == "Вижу тролля."
    assert P.group_warning_text("greydwarf", 1) == "Вижу грейдворфа."
    # A15 greydwarf_elite maps to catalog greydwarf_brute
    assert P.group_warning_text("greydwarf_elite", 1) == "Вижу грейдворфа-громилу."


def test_group_warning_count_wording():
    assert P.group_warning_text("troll", 1) == "Вижу тролля."
    assert P.group_warning_text("troll", 2) == "Вижу двух троллей."
    assert P.group_warning_text("troll", 3) == "Вижу трёх троллей."
    assert P.group_warning_text("troll", 5) == "Вижу пять троллей."
    assert P.group_warning_text("troll", 12) == "Вижу двенадцать троллей."


def test_group_warning_lower_bound_wording():
    assert P.group_warning_text("troll", 1, lower_bound=True) == (
        "Вижу как минимум одного тролля."
    )
    assert P.group_warning_text("troll", 2, lower_bound=True) == (
        "Вижу как минимум двух троллей."
    )


def test_group_warning_pluralia_and_invalid_counts():
    # Pluralia tantum keeps its plural «one» form.
    assert P.group_warning_text("rancid_remains", 1) == "Вижу гнилые останки."
    assert P.group_warning_text("rancid_remains", 2) == "Вижу двух гнилых останков."
    for bad in (0, -1, 17, "2", True, None):
        assert P.group_warning_text("troll", bad) is None


def test_warning_text_unknown_species_is_none():
    assert P.enemy_warning_text("deer") is None  # not an enemy catalog entry
    assert P.enemy_warning_text("wolf") is None  # not in this catalog
    assert P.enemy_warning_text("bogus_thing") is None
    assert P.enemy_warning_text(None) is None
    assert P.group_warning_text("bogus_thing", 2) is None


def test_warning_has_no_digits():
    # The user explicitly asked NOT to speak a distance.
    for code in ("troll", "greydwarf", "boar", "skeleton"):
        text = P.enemy_warning_text(code)
        assert text is not None
        assert not any(ch.isdigit() for ch in text)
        assert P.group_warning_text(code, 3) is not None


# --- raw level → displayed stars normalization (off-by-one guard) ------------


def test_stars_from_raw_level_maps_1_2_3_to_0_1_2():
    assert P.stars_from_raw_level(1, True) == 0
    assert P.stars_from_raw_level(2, True) == 1
    assert P.stars_from_raw_level(3, True) == 2


def test_stars_from_raw_level_unknown_cases():
    assert P.stars_from_raw_level(0, True) is None
    assert P.stars_from_raw_level(-1, True) is None
    assert P.stars_from_raw_level("2", True) is None
    assert P.stars_from_raw_level(None, True) is None
    # nonstandard modded level > 3 → displayed > 2 → catalog UNKNOWN, no clamp
    assert P.stars_from_raw_level(5, True) is None


def test_stars_from_raw_level_never_starred_conflict():
    # greyling never spawns starred: a positive raw level is a data conflict
    entry = P.species_entry("greyling")
    assert entry is not None and entry.naturally_starred is False
    assert P.stars_from_raw_level(2, entry.naturally_starred) is None
    assert P.stars_from_raw_level(1, entry.naturally_starred) == 0
