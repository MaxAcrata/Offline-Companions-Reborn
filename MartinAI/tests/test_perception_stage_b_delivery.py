"""MARTIN-PERCEPTION-AUDIO-01 Stage B: ENEMY_SPOTTED emission and delivery.

Covers the wiring that was open at the implementation stop point:

- the detector's instance-scoped pre-attack transition machine (confirmation,
  presence/radius hysteresis, loss/re-acquisition, severity escalation,
  the strict ``in_combat is False`` gate, baseline behavior);
- the engine's deterministic rendered line and the per-instance cooldown
  policy (a new instance / escalation is never hidden by a recent warning);
- the snapshot perception summary that grounds child-side revalidation;
- react_rendered regeneration (producer text never echoed) and the speech
  proxy's boundary recheck.

UNKNOWN-first throughout: nothing is fabricated and UNKNOWN in_combat is
never coerced to False.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import remote_speech
from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_memory_policy import HomeError, Identity
from martin_ai.chasm_memory_store import MemoryHomes
from martin_ai.chasm_text import snapshot_facts
from martin_ai.persona_speech import approved_deterministic_result
from martin_live import perception as P
from martin_live.event_reactions import (
    ENEMY_SPOTTED,
    ExtendedEventDetector,
    ReactionEngine,
    ReactionEvent,
    ReactionPolicy,
)

WORLD = "w"
EPOCH = 12
CID = "c"
IDENTITY = (EPOCH, WORLD, CID)


def now_iso(offset_s: float = 0.0) -> str:
    return (datetime.now(UTC) + timedelta(seconds=offset_s)).isoformat()


def obs(
    oid="c:1",
    species="troll",
    alive=True,
    visible=True,
    hostile=True,
    distance=15.0,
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


class FakeCombat:
    encounter_state = "INACTIVE"

    def consume(self, view):
        return []


def v(seq, identity=IDENTITY, observed=None):
    return SimpleNamespace(
        availability="CURRENT",
        snapshot=SimpleNamespace(identity=identity),
        sample_seq=seq,
        seq=seq,
        observed_at_utc=observed or now_iso(),
    )


def diag(perception=None, *, in_combat=False, has_target=False, target_name=None):
    companion = {
        "alive": True,
        "health": 100.0,
        "max_health": 100.0,
        "telemetry": {
            "combat": {
                "in_combat": in_combat,
                "has_target": has_target,
                "target_name": target_name,
            },
            "activity": {},
        },
    }
    if perception is not None:
        companion["perception"] = perception
    return {"companion": companion}


def make_detector():
    return ExtendedEventDetector(combat_detector=FakeCombat())


# --- detector: baseline and the pre-attack gate ---------------------------------


def test_enemy_spotted_confirms_on_second_sample_and_stays_silent():
    d = make_detector()
    assert d.consume(v(1), diag(block([obs()]))) == []  # first sighting: votes
    evs = d.consume(v(2), diag(block([obs()])))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]
    ev = evs[0]
    # GROUPS-01: the event carries the group count + per-instance provenance.
    assert ev.details["species_code"] == "troll"
    assert ev.details["species_id"] == "troll"
    assert ev.details["count"] == 1
    assert ev.details["instance_ids"] == ["c:1"]
    assert ev.details["members"][0]["id"] == "c:1"
    assert ev.details["members"][0]["distance_m"] == 15.0
    assert ev.details["lower_bound"] is False
    # Unchanged membership stays silent (one warning per group, never per poll).
    assert d.consume(v(3), diag(block([obs()]))) == []


def test_enemy_spotted_never_when_in_combat_true_or_unknown():
    for gate in (True, None, "bad"):
        d = make_detector()
        d.consume(v(1), diag(block([obs()]), in_combat=gate))
        assert d.consume(v(2), diag(block([obs()]), in_combat=gate)) == []
    # UNKNOWN must not be coerced to False: missing telemetry block too.
    d = make_detector()
    raw = {"companion": {"alive": True, "perception": block([obs()])}}
    d.consume(v(1), raw)
    assert d.consume(v(2), raw) == []


def test_enemy_spotted_pending_waits_for_confirmed_not_in_combat():
    d = make_detector()
    d.consume(v(1), diag(block([obs()]), in_combat=True))
    d.consume(v(2), diag(block([obs()]), in_combat=None))
    # Combat confirmed over: the pending sighting is announced, not lost.
    evs = d.consume(v(3), diag(block([obs()]), in_combat=False))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


# --- detector: UNKNOWN-first filters -----------------------------------------


def test_enemy_spotted_unknown_species_never_announces():
    for code in ("deer", "modded_beast", "unknown"):
        d = make_detector()
        d.consume(v(1), diag(block([obs(species=code)])))
        assert d.consume(v(2), diag(block([obs(species=code)]))) == []


def test_enemy_spotted_requires_strict_hostile_visible_alive():
    for change in (
        {"hostile": False},
        {"hostile": None},
        {"visible": False},
        {"visible": None},
        {"alive": False},
    ):
        d = make_detector()
        d.consume(v(1), diag(block([obs(**change)])))
        assert d.consume(v(2), diag(block([obs(**change)]))) == []


def test_enemy_spotted_absent_stale_or_unusable_block_freezes_tracking():
    d = make_detector()
    d.consume(v(1), diag(block([obs()])))  # votes = 1
    # Absent block: no claims, no state change.
    assert d.consume(v(2), diag(None)) == []
    # Stale observation stamp: rejected before the state machine.
    assert d.consume(v(3), diag(block([obs()], observed=now_iso(-30.0)))) == []
    # Unavailable block: UNKNOWN, never an announcement.
    assert d.consume(v(4), diag(block([], status="unavailable"))) == []
    # Tracking was frozen, so the confirming sample still fires once.
    evs = d.consume(v(5), diag(block([obs()])))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


def test_enemy_spotted_partial_scan_is_a_usable_lower_bound():
    d = make_detector()
    d.consume(v(1), diag(block([obs()], truncated=True)))
    evs = d.consume(v(2), diag(block([obs()], truncated=True)))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


# --- detector: radius, hysteresis, instances, loss, escalation -----------------


def test_enemy_spotted_policy_radius_separate_from_scan():
    d = make_detector()
    far = obs(distance=26.0)  # inside the 50 m scan, outside the 25 m warning radius
    d.consume(v(1), diag(block([far])))
    assert d.consume(v(2), diag(block([far]))) == []
    # It stays tracked (presence hysteresis), so entering the warning radius
    # announces without a fresh two-sample confirmation.
    near = obs(distance=20.0)
    evs = d.consume(v(3), diag(block([near])))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


def test_enemy_spotted_two_simultaneous_same_species_are_one_group():
    # GROUPS-01: two confirmed trolls -> ONE group event with count 2
    # (the user explicitly requested plural wording for same-species groups).
    d = make_detector()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    d.consume(v(1), diag(block(pack)))
    evs = d.consume(v(2), diag(block(pack)))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]
    ev = evs[0]
    assert ev.details["count"] == 2
    assert sorted(ev.details["instance_ids"]) == ["c:1", "c:2"]
    # Unchanged membership: silent, never one line per poll.
    assert d.consume(v(3), diag(block(pack))) == []
    assert d.consume(v(4), diag(block(pack))) == []


def test_enemy_spotted_second_instance_updates_the_group_once():
    # A troll is confirmed; a second troll joins later -> ONE plural update,
    # then silence again. Same-species identity never hides the new instance.
    d = make_detector()
    first = [obs(oid="c:1")]
    d.consume(v(1), diag(block(first)))
    evs = d.consume(v(2), diag(block(first)))
    assert evs[0].details["count"] == 1
    assert d.ack_event(evs[0].event_id) is True
    growing = [obs(oid="c:1"), obs(oid="c:2")]
    assert d.consume(v(3), diag(block(growing))) == []  # c:2 still voting
    update = d.consume(v(4), diag(block(growing)))
    assert [e.event_type for e in update] == [ENEMY_SPOTTED]
    assert update[0].details["count"] == 2
    assert sorted(update[0].details["instance_ids"]) == ["c:1", "c:2"]
    assert d.consume(v(5), diag(block(growing))) == []


def test_enemy_spotted_departures_stay_silent():
    d = make_detector()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    d.consume(v(1), diag(block(pack)))
    evs = d.consume(v(2), diag(block(pack)))
    assert evs[0].details["count"] == 2
    assert d.ack_event(evs[0].event_id) is True
    # One troll leaves: departures alone never create repetitive warnings.
    for seq in range(3, 6):
        assert d.consume(v(seq), diag(block([obs(oid="c:1")]))) == []


def test_enemy_spotted_loss_then_reacquisition_reannounces():
    d = make_detector()
    d.consume(v(1), diag(block([obs()])))
    evs = d.consume(v(2), diag(block([obs()])))
    assert len(evs) == 1
    for seq in range(3, 7):  # > ENEMY_FORGET_AFTER consecutive misses
        assert d.consume(v(seq), diag(block([]))) == []
    d.consume(v(7), diag(block([obs()])))
    evs = d.consume(v(8), diag(block([obs()])))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


def test_enemy_spotted_boundary_hover_does_not_retrigger():
    d = make_detector()
    d.consume(v(1), diag(block([obs()])))
    assert len(d.consume(v(2), diag(block([obs()])))) == 1
    # One miss then back: still tracked, still announced -> silent.
    assert d.consume(v(3), diag(block([]))) == []
    assert d.consume(v(4), diag(block([obs()]))) == []


def test_enemy_spotted_severity_escalation_is_announced_again():
    d = make_detector()
    plain = obs(raw_level=1)  # 1 -> displayed 0 stars
    d.consume(v(1), diag(block([plain])))
    evs = d.consume(v(2), diag(block([plain])))
    assert evs[0].details["stars"] == 0
    assert evs[0].details["escalation"] is False
    # Emission is not delivery (F1): ack moves it to delivered.
    assert d.ack_event(evs[0].event_id) is True
    assert d.ack_event(evs[0].event_id) is False  # exactly-once
    assert d.consume(v(3), diag(block([plain]))) == []
    starred = obs(raw_level=3)  # 3 -> displayed 2 stars: proven escalation
    evs = d.consume(v(4), diag(block([starred])))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]
    assert evs[0].details["stars"] == 2
    assert evs[0].details["escalation"] is True
    assert d.ack_event(evs[0].event_id) is True
    # Same tier again: silent.
    assert d.consume(v(5), diag(block([starred]))) == []


def test_enemy_spotted_identity_change_rebaselines_without_replay():
    d = make_detector()
    d.consume(v(1), diag(block([obs()])))
    d.consume(v(2), diag(block([obs()])))  # announced in world w
    other = (99, "w2", "c2")
    foreign = block([obs()])
    foreign["world_uid"] = "w2"
    foreign["session_epoch"] = 99
    foreign["observer_companion_id"] = "c2"
    # New identity: first sample is a silent baseline (no replay of old world).
    assert d.consume(v(3, identity=other), diag(foreign)) == []
    evs = d.consume(v(4, identity=other), diag(foreign))
    assert [e.event_type for e in evs] == [ENEMY_SPOTTED]


# --- engine: deterministic rendered line -------------------------------------


def test_engine_attaches_deterministic_enemy_line():
    engine = ReactionEngine(combat_detector=FakeCombat())
    engine.detector = make_detector()
    engine.policy = ReactionPolicy()
    engine.observe(v(1), diag(block([obs(species="troll")])))
    reqs = engine.observe(v(2), diag(block([obs(species="troll")])))
    assert len(reqs) == 1
    assert reqs[0]["event"]["type"] == ENEMY_SPOTTED
    # GROUPS-01 deterministic count wording.
    assert reqs[0]["rendered"] == "Вижу тролля."
    assert reqs[0]["event"]["details"]["instance_ids"] == ["c:1"]


def test_engine_never_renders_unnamed_species():
    engine = ReactionEngine(combat_detector=FakeCombat())
    engine.detector = make_detector()
    engine.policy = ReactionPolicy()
    engine.observe(v(1), diag(block([obs(species="deer")])))
    assert engine.observe(v(2), diag(block([obs(species="deer")]))) == []


# --- policy: cooldown must not hide a new instance or an escalation -----------


def _ev(event_id, *, count=1, stars=0, species="troll"):
    return ReactionEvent(
        event_id=event_id,
        event_type=ENEMY_SPOTTED,
        world_uid=WORLD,
        session_epoch=EPOCH,
        companion_id=CID,
        store_seq=1,
        observed_at_utc=now_iso(),
        details={
            "species_code": species,
            "species_id": species,
            "count": count,
            "instance_ids": [f"c:{i}" for i in range(1, count + 1)],
            "stars": stars,
        },
    )


def test_policy_group_growth_passes_within_cooldown():
    clock = {"t": 100.0}
    policy = ReactionPolicy(clock=lambda: clock["t"])
    first = _ev("e1", count=1)
    assert policy.decide(first, current=True) is True
    policy.commit_delivery(first)  # pacing commits only on ack (F1)
    clock["t"] += 2.0  # inside the per-key cooldown window
    # A GROWN group (a newly confirmed second instance) is an important
    # change: not hidden by the recent singular line.
    assert policy.decide(_ev("e2", count=2), current=True) is True
    # An unchanged group at the same tier stays suppressed.
    assert policy.decide(_ev("e3", count=1), current=True) is False


def test_policy_unacked_admission_does_not_consume_cooldown():
    clock = {"t": 100.0}
    policy = ReactionPolicy(clock=lambda: clock["t"])
    assert policy.decide(_ev("e1"), current=True) is True
    # No commit_delivery: the warning was never acknowledged, so a later
    # revalidated retry is not blocked by a cooldown it never earned.
    clock["t"] += 1.0
    assert policy.decide(_ev("e2"), current=True) is True


def test_policy_escalation_passes_within_cooldown():
    clock = {"t": 100.0}
    policy = ReactionPolicy(clock=lambda: clock["t"])
    first = _ev("e1", stars=0)
    assert policy.decide(first, current=True) is True
    policy.commit_delivery(first)
    clock["t"] += 2.0
    second = _ev("e2", stars=2)
    assert policy.decide(second, current=True) is True
    policy.commit_delivery(second)
    assert policy.decide(_ev("e3", stars=2), current=True) is False


def test_policy_reacquisition_is_paced_by_per_key_cooldown():
    clock = {"t": 100.0}
    policy = ReactionPolicy(clock=lambda: clock["t"])
    first = _ev("e1")
    assert policy.decide(first, current=True) is True
    policy.commit_delivery(first)
    clock["t"] += 3.0
    assert policy.decide(_ev("e2"), current=True) is False  # inside 8 s
    clock["t"] += 6.0
    assert policy.decide(_ev("e3"), current=True) is True


def test_policy_fences_still_apply():
    policy = ReactionPolicy(clock=lambda: 100.0)
    assert policy.decide(_ev("e1"), current=True, ptt_held=True) is False
    assert policy.decide(_ev("e1"), current=True, memory_busy=True) is False
    assert policy.decide(_ev("e1"), current=False) is False


# --- snapshot_facts: perception summary outside the LLM context ---------------


def _state(perception=None):
    state = {
        "api_version": "1",
        "game_session": "active",
        "stale": False,
        "observed_at_utc": now_iso(),
        "world_uid": WORLD,
        "session_epoch": EPOCH,
        "binding": {"status": "bound", "companion_id": CID},
        "companion": {
            "alive": True,
            "health": 37.5,
            "max_health": 100,
            "position": {"x": 1, "y": 2, "z": 3},
            "distance_to_player_m": 4,
        },
    }
    if perception is not None:
        state["companion"]["perception"] = perception
    return state


def _health():
    return {
        "api_version": "1",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": EPOCH,
        "world_uid": WORLD,
    }


def test_snapshot_facts_summary_is_grounding_only_not_llm_context():
    _i, context, facts, _t = snapshot_facts(_health(), _state(block([obs()])))
    enemies = facts["perception_enemies"]
    assert enemies == [
        {
            "id": "c:1",
            "species_code": "troll",
            "distance_m": 15.0,
            "stars": None,
        }
    ]
    # Enemy data never enters CURRENT_SNAPSHOT (generation contract intact).
    assert "perception_enemies" not in context
    assert "instance_id" not in context
    assert "Тролль" not in context


def test_snapshot_facts_summary_unknown_first():
    _i, _c, facts, _t = snapshot_facts(_health(), _state(None))
    assert facts["perception_enemies"] == []
    stale = block([obs()], observed=now_iso(-30.0))
    _i, _c, facts, _t = snapshot_facts(_health(), _state(stale))
    assert facts["perception_enemies"] == []
    # Confirmed-hostile filter applies to the summary as well.
    _i, _c, facts, _t = snapshot_facts(
        _health(), _state(block([obs(hostile=None, species="troll")]))
    )
    assert facts["perception_enemies"] == []


# --- child delivery: react_rendered regeneration ------------------------------


def enemy_event(**over):
    event = {
        "type": ENEMY_SPOTTED,
        "event_id": "e-troll",
        "observed_at_utc": now_iso(),
        "world_uid": "world",
        "session_epoch": 7,
        "companion_id": "npc",
        "capture_generation": 1,
        "captured_at_utc": now_iso(),
    }
    event.update(over)
    return event


ENEMY_DETAILS = {
    "species_code": "troll",
    "species_id": "troll",
    "count": 1,
    "instance_ids": ["c:1"],
    "members": [
        {"id": "c:1", "species_code": "troll", "distance_m": 15.0, "stars": None}
    ],
    "lower_bound": False,
    "stars": None,
}


def enemy_dialogue(tmp_path, enemies_per_call, statuses=None):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    statuses = statuses or ["available"] * len(enemies_per_call)
    bridge.current_details.side_effect = [
        (
            ("world", 7, "npc"),
            "ctx",
            {
                "telemetry": {"combat": {}},
                "perception_enemies": enemies,
                "perception_status": status,
            },
            True,
        )
        for enemies, status in zip(enemies_per_call, statuses, strict=False)
    ]
    return PersistentDialogue(homes, identity, bridge, None)


def test_enemy_line_is_regenerated_from_fresh_summary(tmp_path):
    d = enemy_dialogue(tmp_path, [[{"id": "c:1", "species_code": "troll"}]] * 3)
    answer = d.react_rendered(enemy_event(), dict(ENEMY_DETAILS), correlation="e-troll")
    assert answer == "Вижу тролля."
    assert d.enemy_warning_guard == {
        "species_id": "troll",
        "count": 1,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}],
    }
    assert d.target_warning_guard is None
    assert d.last_speech_correlation == "e-troll"


def test_enemy_group_count_shrinks_to_the_supported_smaller_group(tmp_path):
    # The event claims two trolls; only one remains confirmed at the child's
    # fresh state: regenerate the supported SMALLER group, never say two.
    claimed = dict(ENEMY_DETAILS, count=2, instance_ids=["c:1", "c:2"])
    d = enemy_dialogue(tmp_path, [[{"id": "c:1", "species_code": "troll"}]] * 3)
    answer = d.react_rendered(enemy_event(), claimed, correlation="e-troll")
    assert answer == "Вижу тролля."
    assert d.enemy_warning_guard == {
        "species_id": "troll",
        "count": 1,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}],
    }


def test_enemy_group_plural_regenerated_from_fresh_members(tmp_path):
    fresh = [
        {"id": "c:1", "species_code": "troll"},
        {"id": "c:2", "species_code": "troll"},
    ]
    d = enemy_dialogue(tmp_path, [fresh] * 3)
    answer = d.react_rendered(enemy_event(), dict(ENEMY_DETAILS), correlation="e-troll")
    assert answer == "Вижу двух троллей."
    assert d.enemy_warning_guard == {
        "species_id": "troll",
        "count": 2,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}, {"id": "c:2", "stars": None}],
    }


def test_enemy_group_lower_bound_wording_for_partial_coverage(tmp_path):
    d = enemy_dialogue(
        tmp_path,
        [[{"id": "c:1", "species_code": "troll"}]] * 3,
        statuses=["partial"] * 3,
    )
    answer = d.react_rendered(enemy_event(), dict(ENEMY_DETAILS), correlation="e-troll")
    assert answer == "Вижу как минимум одного тролля."


def test_enemy_line_dropped_when_sighting_lost(tmp_path):
    d = enemy_dialogue(tmp_path, [[]] * 3)
    with pytest.raises(HomeError, match="event_enemy_lost"):
        d.react_rendered(enemy_event(), dict(ENEMY_DETAILS))
    assert d.enemy_warning_guard is None


def test_enemy_line_dropped_on_species_mismatch(tmp_path):
    d = enemy_dialogue(tmp_path, [[{"id": "c:1", "species_code": "greydwarf"}]] * 3)
    with pytest.raises(HomeError, match="event_enemy_lost"):
        d.react_rendered(enemy_event(), dict(ENEMY_DETAILS))
    assert d.enemy_warning_guard is None


def test_enemy_line_dropped_on_species_id_disagreement(tmp_path):
    d = enemy_dialogue(tmp_path, [[{"id": "c:1", "species_code": "troll"}]] * 3)
    bad = dict(ENEMY_DETAILS, species_id="greydwarf")
    with pytest.raises(HomeError, match="event_enemy_mismatch"):
        d.react_rendered(enemy_event(), bad)


def test_enemy_producer_text_is_never_echoed(tmp_path):
    d = enemy_dialogue(tmp_path, [[{"id": "c:1", "species_code": "troll"}]] * 3)
    answer = d.react_rendered(
        enemy_event(),
        dict(ENEMY_DETAILS),
        correlation="e-t",
    )
    assert answer == P.enemy_warning_text("troll")


def test_rendered_rejects_unknown_event_types(tmp_path):
    d = enemy_dialogue(tmp_path, [[]] * 3)
    with pytest.raises(HomeError, match="invalid_input"):
        d.react_rendered(enemy_event(type="GATHER_STARTED"), dict(ENEMY_DETAILS))


# --- speech proxy boundary recheck -------------------------------------------


def test_speech_proxy_rechecks_spotted_enemy_before_speaking(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = []

    def sink(name, payload):
        events.append((name, payload))

    speaker = remote_speech.RemoteSpeech(tmp_path, d, sink)
    speaker.enabled = True
    line = "Вижу тролля."
    # The real delivery contract: the child binds the APPROVED deterministic
    # outcome to the line (a generated «Вижу …» is still rejected by the
    # claim guard; only this binding makes it speakable).
    d.last_speech_result = approved_deterministic_result(line)
    # The sighting disappeared between child validation and the speech
    # boundary: the present-tense claim must never reach speech.
    d.target_warning_guard = None
    d.enemy_warning_guard = {
        "species_id": "troll",
        "count": 1,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}],
    }
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {
            "telemetry": {"combat": {}},
            "perception_enemies": [],
            "perception_status": "available",
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-t")
    # The present-tense claim never reaches speech; the explicit negative
    # outcome resolves the reaction as NOT delivered (F1).
    assert [name for name, _ in events] == ["speech_outcome"]
    assert events[0][1]["result"] == "revalidated"
    assert d.enemy_warning_guard is None
    # The same line with the sighting still confirmed is spoken with its token.
    d.enemy_warning_guard = {
        "species_id": "troll",
        "count": 1,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}],
    }
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {
            "telemetry": {"combat": {}},
            "perception_enemies": [{"id": "c:1", "species_code": "troll"}],
            "perception_status": "available",
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-t")
    assert [name for name, _ in events] == ["speech_request"]
    assert events[0][1]["correlation"] == "e-t"
    assert d.enemy_warning_guard is None


def test_free_generation_still_cannot_claim_vision():
    # The perception guard (F6) is NOT relaxed: «Вижу …» is speakable only as
    # the child's bound deterministic warning, never as generated text.
    from martin_ai.persona_speech import Decision, process_reply

    result = process_reply('Вижу врага "Тролль" рядом.')
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM
