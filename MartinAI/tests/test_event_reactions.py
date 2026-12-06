"""TASK-2 unit tests: extended detector, event history, reaction policy."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from martin_live.event_reactions import (
    COMBAT_ENDED,
    COMBAT_STARTED,
    GATHER_STARTED,
    GATHER_STOPPED,
    HEALTH_DROP,
    EventHistory,
    ExtendedEventDetector,
    ReactionEvent,
    ReactionPolicy,
    event_summary,
    render_digest,
)

PINNED = Path("D:/Projects/Ai-character-A13-runtime-v3/MartinAI")


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, dt):
        self.now += dt


class FakeCombat:
    """Stub of the pinned EventDetector surface used by the wrapper."""

    def __init__(self):
        self.encounter_state = "INACTIVE"
        self.starts = 0

    def consume(self, view):
        if self.starts > 0:
            self.starts -= 1
            self.encounter_state = "ACTIVE"
            return [SimpleNamespace(event_type=COMBAT_STARTED)]
        return []


def view(seq, *, availability="CURRENT", identity=(3, "42", "cid")):
    return SimpleNamespace(
        availability=availability,
        snapshot=SimpleNamespace(identity=identity)
        if availability == "CURRENT"
        else None,
        sample_seq=seq,
        seq=seq,
        # AUDIT-FIX (F2): engine requests carry real-time-checked freshness;
        # the fixture emits the current UTC stamp like the live store.
        observed_at_utc=datetime.now(UTC).isoformat(),
    )


def diag(harvest=None, health=100.0, max_health=100.0, alive=True, telemetry=True):
    companion = {"alive": alive, "health": health, "max_health": max_health}
    if telemetry:
        companion["telemetry"] = {
            "activity": {
                "controllers": {"harvest": harvest},
                "harvest_state": "Chopping",
            }
        }
    return {"companion": companion}


def make_detector(clock=None, combat=None):
    return ExtendedEventDetector(
        clock=clock or FakeClock(),
        uuid_factory=lambda: "id-" + str(uuid_counter()),
        combat_detector=combat if combat is not None else FakeCombat(),
    )


_counter = iter(range(100000))


def uuid_counter():
    return next(_counter)


# --- harvest transitions -------------------------------------------------


def test_harvest_baseline_no_event():
    d = make_detector()
    assert d.consume(view(1), diag(harvest=True)) == []
    assert d.consume(view(2), diag(harvest=True)) == []


def test_harvest_stop_and_start_debounced():
    d = make_detector()
    d.consume(view(1), diag(harvest=True))
    assert d.consume(view(2), diag(harvest=False)) == []  # vote 1
    events = d.consume(view(3), diag(harvest=False))  # vote 2 -> confirmed
    assert [e.event_type for e in events] == [GATHER_STOPPED]
    assert events[0].details["harvest_state"] == "Chopping"
    assert d.consume(view(4), diag(harvest=True)) == []
    events = d.consume(view(5), diag(harvest=True))
    assert [e.event_type for e in events] == [GATHER_STARTED]


def test_harvest_single_glitch_no_event():
    d = make_detector()
    d.consume(view(1), diag(harvest=True))
    d.consume(view(2), diag(harvest=False))
    assert d.consume(view(3), diag(harvest=True)) == []
    assert d.consume(view(4), diag(harvest=True)) == []


def test_harvest_unknown_telemetry_no_events():
    d = make_detector()
    d.consume(view(1), diag(harvest=True))
    assert d.consume(view(2), diag(telemetry=False)) == []
    assert d.consume(view(3), diag(harvest=None)) == []
    # returning telemetry re-baselines silently (no stale transition claim)
    assert d.consume(view(4), diag(harvest=False)) == []


# --- health drop ----------------------------------------------------------


def test_health_drop_threshold_and_rearm():
    d = make_detector()
    d.consume(view(1), diag(health=100.0))
    assert d.consume(view(2), diag(health=90.0)) == []  # 10% < 15%
    events = d.consume(view(3), diag(health=80.0))  # 20% from baseline
    assert [e.event_type for e in events] == [HEALTH_DROP]
    assert events[0].details["health_after"] == 80.0
    assert events[0].details["health_before"] == 100.0
    assert d.consume(view(4), diag(health=75.0)) == []  # 5% from new baseline
    d.consume(view(5), diag(health=95.0))  # regen re-arms
    events = d.consume(view(6), diag(health=70.0))
    assert [e.event_type for e in events] == [HEALTH_DROP]


def test_health_invalid_no_events():
    d = make_detector()
    d.consume(view(1), diag(health=100.0))
    assert d.consume(view(2), diag(health="x")) == []
    assert d.consume(view(3), diag(health=0.0)) == []
    assert d.consume(view(4), diag(health=100.0)) == []


# --- combat start/end -----------------------------------------------------


def test_combat_start_passthrough_and_end():
    combat = FakeCombat()
    d = make_detector(combat=combat)
    combat.starts = 1
    events = d.consume(view(1), diag())
    assert [e.event_type for e in events] == [COMBAT_STARTED]
    combat.encounter_state = "END_PENDING"
    assert d.consume(view(2), diag()) == []
    combat.encounter_state = "INACTIVE"
    events = d.consume(view(3), diag())
    assert [e.event_type for e in events] == [COMBAT_ENDED]
    assert d.consume(view(4), diag()) == []  # end emitted once


def test_no_end_without_observed_encounter():
    d = make_detector()
    assert d.consume(view(1), diag()) == []
    assert d.consume(view(2), diag()) == []


# --- fences ---------------------------------------------------------------


def test_unavailable_view_no_events():
    d = make_detector()
    d.consume(view(1), diag(harvest=True))
    assert d.consume(view(2, availability="UNAVAILABLE"), diag(harvest=False)) == []


def test_identity_change_resets_baselines():
    d = make_detector()
    d.consume(view(1), diag(harvest=True, health=100.0))
    events = d.consume(
        view(2, identity=(4, "42", "cid")), diag(harvest=False, health=50.0)
    )
    assert events == []  # new identity: baselines only
    events = d.consume(
        view(3, identity=(4, "42", "cid")), diag(harvest=False, health=50.0)
    )
    assert events == []


def test_duplicate_sample_seq_ignored():
    combat = FakeCombat()
    d = make_detector(combat=combat)
    combat.starts = 1
    assert len(d.consume(view(1), diag())) == 1
    combat.starts = 1
    assert d.consume(view(1), diag()) == []


# --- history ---------------------------------------------------------------


def event(kind, eid, identity=(3, "42", "cid")):
    epoch, world, cid = identity
    return ReactionEvent(eid, kind, world, epoch, cid, 1, "2026-11-27T12:00:00+00:00")


def test_history_capacity_ttl_identity():
    clock = FakeClock()
    h = EventHistory(capacity=3, ttl_seconds=60.0, clock=clock)
    for i in range(4):
        h.append(event(GATHER_STARTED, f"e{i}"))
    assert len(h) == 3
    assert [d["type"] for d in h.digest()] == [GATHER_STARTED] * 3
    clock.advance(61)
    assert h.digest() == []
    h.append(event(HEALTH_DROP, "x", identity=(9, "42", "cid")))
    assert len(h) == 1  # identity change cleared old items


# --- policy ----------------------------------------------------------------


def test_policy_cooldowns_and_fences():
    clock = FakeClock()
    p = ReactionPolicy(clock=clock)
    e = event(HEALTH_DROP, "h1")
    assert p.decide(e, current=True)
    assert not p.decide(event(HEALTH_DROP, "h2"), current=True)  # type cooldown
    assert not p.decide(event(COMBAT_ENDED, "c1"), current=True)  # global interval
    clock.advance(13)
    assert p.decide(event(COMBAT_ENDED, "c1"), current=True)
    assert not p.decide(event(COMBAT_ENDED, "c1"), current=True)  # dedupe
    assert not p.decide(event(GATHER_STARTED, "g1"), current=False)
    assert not p.decide(event(GATHER_STARTED, "g1"), current=True, ptt_held=True)
    assert not p.decide(event(GATHER_STARTED, "g1"), current=True, memory_busy=True)
    clock.advance(31)
    assert p.decide(event(GATHER_STARTED, "g1"), current=True)
    assert not p.decide(event(COMBAT_STARTED, "s1"), current=True)  # cue owns it


def test_policy_dedupe_capacity():
    clock = FakeClock()
    p = ReactionPolicy(clock=clock, dedupe_capacity=2)
    for eid in ("a", "b", "c"):
        clock.advance(100)
        assert p.decide(event(GATHER_STARTED, eid), current=True)
    clock.advance(100)
    assert p.decide(event(GATHER_STARTED, "a"), current=True)  # evicted from dedupe


# --- real pinned detector integration (subprocess, no package mixing) ------


@pytest.mark.skipif(not PINNED.is_dir(), reason="pinned runtime not present")
def test_integration_real_pinned_detector():
    code = """
import sys, json, itertools
from datetime import UTC, datetime, timedelta
sys.path.insert(0, r"D:/Projects/Ai-character-A13-runtime-v3/MartinAI")
sys.path.insert(1, r"D:/Projects/A14-EVENT-REACTIONS-01/MartinAI")
from martin_ai.state.store import GameStateStore
from martin_live.event_reactions import ExtendedEventDetector
base = datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)
times = [base + timedelta(seconds=i) for i in range(5)]
payload_times = iter(times)
store = GameStateStore(utcnow=iter(times).__next__)
clock = itertools.count(1000.0, 2.0).__next__
d = ExtendedEventDetector(clock=clock)
def payload(in_combat):
    return {"api_version":"1","stale":False,"game_session":"active","session_epoch":3,
        "world_uid":"42","observed_at_utc":next(payload_times).isoformat(),
        "binding":{"status":"bound","companion_id":"cid"},
        "companion":{"alive":True,"health":100.0,"max_health":100.0,
            "telemetry":{"combat":{"in_combat":in_combat,"hunt_mode":False}}}}
types = []
for flag in (False, True, False, False, False):
    v = store.accept(payload(flag))
    types += [e.event_type for e in d.consume(v, store.diagnostic)]
print(json.dumps(types))
"""
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr
    import json

    types = json.loads(out.stdout.strip().splitlines()[-1])
    assert types[0] == COMBAT_STARTED
    assert COMBAT_ENDED in types  # after 3 false samples + 2s grace


# --- digest rendering ------------------------------------------------------


def test_render_digest_bounded_and_typed():
    items = [
        {"type": COMBAT_ENDED, "age_s": 3.0, "details": {}},
        {"type": "MADE_UP", "age_s": 1.0, "details": {}},
        {
            "type": HEALTH_DROP,
            "age_s": 2.0,
            "details": {"health_before": 90, "health_after": 60},
        },
    ]
    block = render_digest(items)
    assert "RECENT_EVENTS" in block
    assert COMBAT_ENDED in block and HEALTH_DROP in block
    assert "MADE_UP" not in block
    assert render_digest([]) == ""
    many = [
        {"type": GATHER_STARTED, "age_s": float(i), "details": {"x": "y" * 40}}
        for i in range(100)
    ]
    assert len(render_digest(many)) <= 1200


def test_event_summary_health_details():
    s = event_summary(HEALTH_DROP, {"health_before": 93.4, "health_after": 61.2})
    assert "93.4" in s and "61.2" in s
    assert event_summary(GATHER_STARTED) == "Мартин начал добычу ресурсов"


# --- ReactionEngine facade -------------------------------------------------


def test_engine_emits_request_with_digest_and_fences():
    from martin_live.event_reactions import ReactionEngine

    clock = FakeClock()
    engine = ReactionEngine(clock=clock, combat_detector=FakeCombat())
    engine.detector = make_detector(clock=clock)
    engine.policy = ReactionPolicy(clock=clock)
    engine.history = EventHistory(clock=clock)
    engine.detector.consume(view(1), diag(harvest=True))  # baseline
    engine.detector.consume(view(2), diag(harvest=False))
    reqs = engine.observe(view(3), diag(harvest=False))
    assert len(reqs) == 1
    assert reqs[0]["event"]["type"] == GATHER_STOPPED
    assert any(d["type"] == GATHER_STOPPED for d in reqs[0]["digest"])
    # fences suppress further reactions
    engine.detector.consume(view(4), diag(harvest=True))
    assert engine.observe(view(5), diag(harvest=True), ptt_held=True) == []
    assert engine.observe(view(6), diag(harvest=True), memory_busy=True) == []
    clock.advance(100)
    engine.detector.consume(view(7), diag(harvest=False))
    assert len(engine.observe(view(8), diag(harvest=False))) == 1
