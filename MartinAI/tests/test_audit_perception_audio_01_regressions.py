"""AUDIT_CODEX_PERCEPTION_AUDIO_01 (2026-11-29) — mandated regressions.

One behavioral test per required correction:

- F1: an undelivered sighting is never consumed. PTT/memory fences at
  confirmation, GUI turn-pending, failed send, child/speech rejection and
  cancellation between admission and speech all leave the sighting pending
  for a later revalidated retry; delivery commits exactly once at the
  documented boundary (outgoing speak frame, or approved presentation-only
  outcome), correlated by event id + capture generation.
- F2: partial/truncated scans never prove absence — omitted observations do
  not accumulate misses or retrigger warnings; complete scans do.
- F3: enemy HP is validated with a health-specific bound (600/600 survives;
  bool/NaN/inf/negatives stay UNKNOWN).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

from martin_ai import dialogue_gui, remote_speech, unified_gui
from martin_ai.persona_speech import approved_deterministic_result
from martin_live.event_reactions import ENEMY_SPOTTED, ReactionEngine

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


def diag(perception=None, *, in_combat=False):
    companion = {
        "alive": True,
        "health": 100.0,
        "max_health": 100.0,
        "telemetry": {
            "combat": {
                "in_combat": in_combat,
                "has_target": False,
                "target_name": None,
            },
            "activity": {},
        },
    }
    if perception is not None:
        companion["perception"] = perception
    return {"companion": companion}


def make_engine():
    clock = {"t": 100.0}
    engine = ReactionEngine(combat_detector=FakeCombat(), clock=lambda: clock["t"])
    engine.test_clock = clock
    return engine


# --- F1: undelivered sightings are never consumed ----------------------------


def test_f1_ptt_at_confirmation_then_release_delivers_exactly_once():
    engine = make_engine()
    assert engine.observe(v(1), diag(block([obs()])), capture_generation=7) == []
    # Confirmation sample while PTT is held: admission rejected, nothing is
    # consumed — the warning must survive speaking-while-approached.
    assert (
        engine.observe(v(2), diag(block([obs()])), ptt_held=True, capture_generation=7)
        == []
    )
    reqs = engine.observe(v(3), diag(block([obs()])), capture_generation=8)
    assert [r["event"]["type"] for r in reqs] == [ENEMY_SPOTTED]
    assert reqs[0]["event"]["details"]["instance_ids"] == ["c:1"]
    # Delivery commits exactly once (double ack is a no-op).
    assert engine.ack(reqs[0]["event"]["event_id"], capture_generation=8) is True
    assert engine.ack(reqs[0]["event"]["event_id"], capture_generation=8) is False
    assert engine.observe(v(4), diag(block([obs()])), capture_generation=8) == []


def test_f1_memory_busy_at_confirmation_then_release():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    assert (
        engine.observe(
            v(2), diag(block([obs()])), memory_busy=True, capture_generation=1
        )
        == []
    )
    reqs = engine.observe(v(3), diag(block([obs()])), capture_generation=1)
    assert len(reqs) == 1
    assert engine.ack(reqs[0]["event"]["event_id"], capture_generation=1) is True


def test_f1_rejected_admission_does_not_spend_the_attempt_bound():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])))
    for seq in range(2, 8):  # many fenced admissions: still not consumed
        assert engine.observe(v(seq), diag(block([obs()])), ptt_held=True) == []
    reqs = engine.observe(v(8), diag(block([obs()])))
    assert len(reqs) == 1  # exactly one warning after the fences release


def test_f1_nack_returns_the_sighting_to_pending():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=3)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=3)
    assert len(reqs) == 1
    # Child/speech rejection (GUI nack): NOT delivered — retry revalidated.
    assert engine.nack(reqs[0]["event"]["event_id"], 3) is True
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=3)
    assert len(retry) == 1
    assert retry[0]["event"]["event_id"] != reqs[0]["event"]["event_id"]
    assert engine.ack(retry[0]["event"]["event_id"], capture_generation=3) is True


def test_f1_stale_generation_ack_never_commits():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=5)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=5)
    eid = reqs[0]["event"]["event_id"]
    assert engine.ack(eid, capture_generation=4) is False  # foreign capture
    assert engine.ack(eid, capture_generation=5) is True


def test_f1_cancellation_discards_output_and_retry_is_a_new_event():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    first = reqs[0]["event"]["event_id"]
    # Cancellation between admission and speech (PTT/turn/rebind).
    engine.discard_in_flight()
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=2)
    assert len(retry) == 1
    assert retry[0]["event"]["event_id"] != first  # NEW revalidated event
    assert engine.ack(first, 1) is False  # the obsolete event is dead
    assert engine.ack(retry[0]["event"]["event_id"], capture_generation=2) is True


def test_f1_timeout_resolves_negatively_and_the_sighting_retries():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    engine.test_clock["t"] += engine.IN_FLIGHT_TIMEOUT_S + 1.0
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=1)
    assert len(retry) == 1  # lost ack never consumes the warning
    assert retry[0]["event"]["event_id"] != reqs[0]["event"]["event_id"]


def test_f1_multiple_species_coalesce_one_line_per_poll():
    # GROUPS-01: multiple species without parallel speech owners or a flood
    # of lines: one group event per poll, each delivered exactly once.
    engine = make_engine()
    pack = [
        obs(oid="c:1", distance=10.0),
        obs(oid="c:2", species="greydwarf", distance=20.0),
    ]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    first = engine.observe(v(2), diag(block(pack)), capture_generation=1)
    assert len(first) == 1  # one line per poll
    second = engine.observe(v(3), diag(block(pack)), capture_generation=1)
    assert len(second) == 1
    species = {
        first[0]["event"]["details"]["species_id"],
        second[0]["event"]["details"]["species_id"],
    }
    assert species == {"troll", "greydwarf"}
    assert engine.ack(first[0]["event"]["event_id"], 1) is True
    assert engine.ack(second[0]["event"]["event_id"], 1) is True
    assert engine.observe(v(4), diag(block(pack)), capture_generation=1) == []


def test_f1_repeated_nacks_are_bounded_not_infinite():
    from martin_live.event_reactions import ExtendedEventDetector

    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])))
    seq = 2
    seen = []
    for _ in range(10):
        reqs = engine.observe(v(seq), diag(block([obs()])), capture_generation=1)
        seq += 1
        if reqs:
            seen.append(reqs[0]["event"]["event_id"])
            engine.nack(reqs[0]["event"]["event_id"], 1)
    # Bounded pending: exactly the attempt bound, then the sighting is quiet
    # until a proven loss/re-acquisition — never an infinite retry storm.
    assert len(seen) == ExtendedEventDetector.ENEMY_MAX_DELIVERY_ATTEMPTS
    assert engine.observe(v(seq), diag(block([obs()])), capture_generation=1) == []


# --- F1: GUI boundary (outgoing speech frame = delivery) ---------------------


def panel():
    p = unified_gui.Panel.__new__(unified_gui.Panel)
    p.closing = p.restarting = False
    p.mode = "dialogue"
    p.admitted = None
    p.turn = "turn-0"
    p.audio = Mock()
    p.sync_audio = Mock()
    p.binding = {"world_uid": "w", "session_epoch": "12", "companion_id": "c"}
    p.pending_turn = False
    p.react_turn = None
    p.voice_hold = False
    p.voice_hold_at = 0.0
    p.memory_generation = 1
    p.audio_generation = 1
    p.writes = []
    p.sent = []
    p.write = p.writes.append
    p.say = Mock()
    p.admission = Mock()
    p.game_context_status = Mock()
    p.voice = Mock()
    p.start_ticket = 0
    p.error_code = ""
    p.stt_state = "off"
    p.cancel_reason = ""
    p.generation = 0
    p.phase_history = []
    p.history_text = Mock()
    return p


def game_event_frame(**over):
    frame = {
        "stage": "game_event",
        "digest": [],
        "rendered": 'Вижу врага "Тролль"',
        "capture_generation": 2,
        "captured_at_utc": now_iso(),
        "event": {
            "event_id": "e-1",
            "type": ENEMY_SPOTTED,
            "details": {
                "instance_id": "c:1",
                "species_code": "troll",
                "species_id": "troll",
                "distance_m": 15.0,
                "stars": None,
                "escalation": False,
            },
            "observed_at_utc": now_iso(),
            "world_uid": "w",
            "session_epoch": 12,
            "companion_id": "c",
        },
    }
    frame.update(over)
    return frame


def control_kinds(p):
    return [c.args[0] for c in p.audio.control.call_args_list]


def reaction_frames(p):
    """Delivery-related control frames for focused GUI assertions.

    The turn bookkeeping frame is excluded HERE only; the full-protocol tests
    below route ALL frames (including turn) through the real Worker.control,
    which is where the R2-1 turn/ownership interaction is covered.
    """
    return [k for k in control_kinds(p) if k.get("type") != "turn"]


def test_f1_gui_turn_pending_nacks_the_request(monkeypatch):
    p = panel()
    p.pending_turn = True  # GUI busy: the request is not forwarded
    assert p.forward_game_event(game_event_frame()) is False
    kinds = control_kinds(p)
    assert [k["type"] for k in kinds] == ["game_event_nack"]
    assert kinds[0]["event_id"] == "e-1"
    assert kinds[0]["capture_generation"] == 2


def test_f1_gui_failed_send_nacks_the_request(monkeypatch):
    p = panel()
    monkeypatch.setattr(dialogue_gui.Panel, "send", lambda self, text: False)
    assert p.forward_game_event(game_event_frame()) is False
    assert [k["type"] for k in reaction_frames(p)] == ["game_event_nack"]


def test_f1_outgoing_speech_frame_acks_exactly_once(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    p = panel()
    assert p.forward_game_event(game_event_frame()) is True
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    speech = {
        "text": 'Вижу врага "Тролль"',
        "session": p.binding,
        "correlation": "e-1",
    }
    p.handle("memory", "speech_request", speech)
    frames = reaction_frames(p)
    assert [k["type"] for k in frames] == ["speak", "game_event_ack"]
    assert frames[0]["text"] == 'Вижу врага "Тролль"'
    ack = frames[1]
    assert ack["event_id"] == "e-1" and ack["capture_generation"] == 2
    # A duplicate/replayed speech frame can never produce a second ack.
    p.handle("memory", "speech_request", speech)
    frames = reaction_frames(p)
    assert [k["type"] for k in frames].count("game_event_ack") == 1
    assert [k["type"] for k in frames].count("speak") == 1


def test_f1_superseded_answer_nacks_canceled_output(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    p = panel()
    assert p.forward_game_event(game_event_frame()) is True
    p.turn = "turn-1"  # a newer turn superseded the reaction
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    assert [k["type"] for k in reaction_frames(p)] == ["game_event_nack"]


def test_f1_child_error_nacks_the_request(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    p = panel()
    assert p.forward_game_event(game_event_frame()) is True
    p.handle("memory", "error", "event_enemy_lost")
    assert [k["type"] for k in reaction_frames(p)] == ["game_event_nack", "cancel"]


def test_f1_speech_outcome_rejected_nacks_and_disabled_acks(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    p = panel()
    assert p.forward_game_event(game_event_frame()) is True
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    p.handle(
        "memory",
        "speech_outcome",
        {"correlation": "e-1", "result": "revalidated"},
    )
    assert [k["type"] for k in reaction_frames(p)] == ["game_event_nack"]
    # Presentation-only delivery (speech off) commits the reaction.
    p2 = panel()
    assert p2.forward_game_event(game_event_frame()) is True
    p2.handle("memory", "answer", 'Вижу врага "Тролль"')
    p2.handle(
        "memory",
        "speech_outcome",
        {"correlation": "e-1", "result": "disabled"},
    )
    assert [k["type"] for k in reaction_frames(p2)] == ["game_event_ack"]


# --- F2: partial scans never prove absence -----------------------------------


def test_f2_partial_omissions_never_forget_the_sighting():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    assert len(reqs) == 1
    assert engine.ack(reqs[0]["event"]["event_id"], 1) is True
    # Dense scene: the instance is omitted from truncated scans for a long
    # stretch — it must NOT be forgotten (absence is not proven).
    for seq in range(3, 12):
        assert engine.observe(v(seq), diag(block([], truncated=True))) == []
    # Reappearance in a complete scan: still the SAME delivered sighting.
    assert engine.observe(v(12), diag(block([obs()]))) == []


def test_f2_partial_reappearance_does_not_reannounce():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    engine.ack(reqs[0]["event"]["event_id"], 1)
    engine.observe(v(3), diag(block([], truncated=True)))
    engine.observe(v(4), diag(block([], truncated=True)))
    # Omitted-then-present again within partial scans: no duplicate line.
    assert engine.observe(v(5), diag(block([obs()], truncated=True))) == []
    assert engine.observe(v(6), diag(block([obs()]))) == []


def test_f2_complete_scan_loss_forgets_and_reacquisition_reannounces():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    engine.ack(reqs[0]["event"]["event_id"], 1)
    for seq in range(3, 6):  # 3 consecutive COMPLETE-scan misses
        assert engine.observe(v(seq), diag(block([]))) == []
    # A proven loss + re-acquisition re-announces after the pacing window.
    engine.test_clock["t"] += 9.0
    engine.observe(v(6), diag(block([obs()])))
    again = engine.observe(v(7), diag(block([obs()])))
    assert len(again) == 1
    assert again[0]["event"]["details"]["instance_ids"] == ["c:1"]


def test_f2_identity_change_resets_tracking():
    engine = make_engine()
    engine.observe(v(1), diag(block([obs()])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=1)
    engine.ack(reqs[0]["event"]["event_id"], 1)
    other = (99, "w2", "c2")
    foreign = block([obs()])
    foreign["world_uid"] = "w2"
    foreign["session_epoch"] = 99
    foreign["observer_companion_id"] = "c2"
    assert engine.observe(v(3, identity=other), diag(foreign)) == []
    fresh = engine.observe(v(4, identity=other), diag(foreign))
    assert len(fresh) == 1  # re-baselined in the new identity, once


# --- F3: HP enrichment is not bounded by the distance ceiling ---------------


def test_f3_high_hp_survives_validation():
    from martin_live import perception as P

    raw = block([obs(health=600.0, max_health=600.0)])
    out = P.validate_perception(
        raw, expected_world=WORLD, expected_epoch=EPOCH, expected_companion_id=CID
    )
    o = out["observations"][0]
    assert o["health"] == 600.0 and o["max_health"] == 600.0
    # Ordinary and starred low HP values are untouched too.
    raw2 = block([obs(health=40.0, max_health=100.0, raw_level=3)])
    out2 = P.validate_perception(
        raw2, expected_world=WORLD, expected_epoch=EPOCH, expected_companion_id=CID
    )
    o2 = out2["observations"][0]
    assert o2["health"] == 40.0 and o2["max_health"] == 100.0
    assert o2["raw_level"] == 3


def test_f3_invalid_health_values_are_unknown():
    from martin_live import perception as P

    for bad in (True, float("nan"), float("inf"), -5.0, "60"):
        out = P.validate_perception(
            block([obs(health=bad, max_health=bad)]),
            expected_world=WORLD,
            expected_epoch=EPOCH,
            expected_companion_id=CID,
        )
        o = out["observations"][0]
        assert o["health"] is None and o["max_health"] is None
    # Absent fields stay UNKNOWN without inventing HP.
    out = P.validate_perception(
        block([obs()]),
        expected_world=WORLD,
        expected_epoch=EPOCH,
        expected_companion_id=CID,
    )
    assert out["observations"][0]["health"] is None


# --- R2-1/R2-2/R2-3: full-protocol integration ------------------------------
# The GUI control frames (INCLUDING turn) are routed through the real
# Worker.control with a real LivePolicy and ReactionEngine. The earlier GUI
# tests mocked the worker and excluded turn frames, which hid the R2-1
# interaction; these tests close that gap.


def bare_worker():
    import queue
    import threading

    from martin_live.live_policy import LivePolicy
    from martin_live.voice_worker import Worker

    worker = Worker.__new__(Worker)
    policy = LivePolicy()
    policy.bind({"world_uid": "w", "session_epoch": "12", "companion_id": "c"})
    policy.commands = True
    policy.memory = "ready"
    worker.policy = policy
    worker.reactions = make_engine()
    worker.player = Mock()
    worker.mic_stop = threading.Event()
    worker.mic_thread = None
    worker.speech_queue = queue.Queue()
    worker.speech_enabled = True
    worker.test_turn = None
    worker.emit = Mock()
    return worker


def routed_panel(worker):
    """Panel whose audio control frames go to the REAL Worker.control."""
    frames = []

    def route(frame):
        frames.append(frame)
        worker.control(frame)

    p = panel()
    p.audio = SimpleNamespace(control=route)
    return p, frames


def frame_for(req, generation=7):
    frame = game_event_frame()
    frame["capture_generation"] = generation
    frame["captured_at_utc"] = now_iso()
    frame["event"]["event_id"] = req["event"]["event_id"]
    frame["event"]["details"] = dict(req["event"]["details"])
    frame["event"]["observed_at_utc"] = req["event"]["observed_at_utc"]
    return frame


def confirm_and_admit(worker, generation=7):
    engine = worker.reactions
    engine.observe(v(1), diag(block([obs()])), capture_generation=generation)
    reqs = engine.observe(v(2), diag(block([obs()])), capture_generation=generation)
    assert len(reqs) == 1
    return reqs[0]


def test_r2_1_reaction_survives_its_own_turn_and_commits_once(monkeypatch):
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_ok)
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    assert event_id in engine._in_flight
    p, frames = routed_panel(worker)
    assert p.forward_game_event(frame_for(req)) is True
    # The turn frame established the reaction's OWN speech turn and must not
    # discard its own in-flight admission (R2-1).
    assert [f["type"] for f in frames] == ["turn"]
    assert frames[0]["reaction_event_id"] == event_id
    assert event_id in engine._in_flight
    # Child answer + the outgoing speech frame resolve the reaction.
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    p.handle(
        "memory",
        "speech_request",
        {"text": 'Вижу врага "Тролль"', "session": p.binding, "correlation": event_id},
    )
    types = [f["type"] for f in frames]
    assert types == ["turn", "speak", "game_event_ack"]
    assert event_id not in engine._in_flight
    # Delivered with committed pacing: continuous sightings stay silent.
    assert engine.observe(v(3), diag(block([obs()])), capture_generation=7) == []
    assert engine.observe(v(4), diag(block([obs()])), capture_generation=7) == []


def test_r2_1_one_speak_job_for_one_admitted_reaction(monkeypatch):
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_ok)
    worker = bare_worker()
    req = confirm_and_admit(worker)
    p, frames = routed_panel(worker)
    assert p.forward_game_event(frame_for(req)) is True
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    p.handle(
        "memory",
        "speech_request",
        {
            "text": 'Вижу врага "Тролль"',
            "session": p.binding,
            "correlation": req["event"]["event_id"],
        },
    )
    assert worker.speech_queue.qsize() == 1  # exactly one queued speech job


def test_r2_1_unrelated_turn_still_cancels_in_flight():
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    # Unrelated player input: NO reaction_event_id ownership.
    worker.control({"type": "turn", "turn": "player-turn-1"})
    assert event_id not in engine._in_flight
    # The sighting is retryable (release, not a failed attempt).
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=7)
    assert len(retry) == 1 and retry[0]["event"]["event_id"] != event_id


def test_r2_1_rebind_and_reconnect_cancel_in_flight():
    for frame in (
        {"type": "cancel"},
        {"type": "mic_off"},
        {
            "type": "bind",
            "session": {"world_uid": "w", "session_epoch": "12", "companion_id": "c"},
        },
    ):
        worker = bare_worker()
        engine = worker.reactions
        req = confirm_and_admit(worker)
        worker.control(dict(frame))
        assert req["event"]["event_id"] not in engine._in_flight


def test_r2_1_ptt_supersession_releases_and_allows_redelivery(monkeypatch):
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_ok)
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    p, frames = routed_panel(worker)
    assert p.forward_game_event(frame_for(req)) is True
    # PTT start resolves the GUI turn; the queued answer is superseded.
    p.handle(
        ("audio", 1), "voice", {"stage": "recording_started", "capture_generation": 2}
    )
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    assert [f["type"] for f in frames[1:]] == ["game_event_nack"]
    assert frames[-1]["resolution"] == "release"
    assert event_id not in engine._in_flight
    # Release (not failed): the warning is still deliverable later.
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=7)
    assert len(retry) == 1


def test_r2_2_gui_rejections_never_exhaust_the_sighting(monkeypatch):
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_ok)
    worker = bare_worker()
    engine = worker.reactions
    engine.observe(v(1), diag(block([obs()])), capture_generation=7)
    p, frames = routed_panel(worker)
    p.pending_turn = True
    seq = 2
    for _ in range(6):  # more GUI rejections than the failure bound
        reqs = engine.observe(v(seq), diag(block([obs()])), capture_generation=7)
        seq += 1
        if reqs:
            assert p.forward_game_event(frame_for(reqs[0])) is False
    assert all(f["type"] == "game_event_nack" for f in frames)
    assert all(f["resolution"] == "release" for f in frames)
    assert engine._in_flight == {}
    # NOT exhausted: idle GUI delivers exactly once.
    p.pending_turn = False
    reqs = engine.observe(v(seq), diag(block([obs()])), capture_generation=7)
    assert len(reqs) == 1
    p.handle("memory", "answer", 'Вижу врага "Тролль"')
    p.handle(
        "memory",
        "speech_request",
        {
            "text": 'Вижу врага "Тролль"',
            "session": p.binding,
            "correlation": reqs[0]["event"]["event_id"],
        },
    )
    assert engine.observe(v(seq + 1), diag(block([obs()])), capture_generation=7) == []


def test_r2_2_failed_send_releases_without_spending_attempts(monkeypatch):
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_fail)
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    p, frames = routed_panel(worker)
    assert p.forward_game_event(frame_for(req)) is False
    assert frames[-1]["type"] == "game_event_nack"
    assert frames[-1]["resolution"] == "release"
    # Release (not failed) keeps the sighting retryable.
    retry = engine.observe(v(3), diag(block([obs()])), capture_generation=7)
    assert len(retry) == 1


def test_r2_2_genuine_failures_stay_bounded():
    worker = bare_worker()
    engine = worker.reactions
    engine.observe(v(1), diag(block([obs()])), capture_generation=7)
    seq = 2
    delivered = 0
    for _ in range(6):
        reqs = engine.observe(v(seq), diag(block([obs()])), capture_generation=7)
        seq += 1
        if reqs:
            delivered += 1
            worker.control(
                {
                    "type": "game_event_nack",
                    "event_id": reqs[0]["event"]["event_id"],
                    "capture_generation": 7,
                    "resolution": "failed",
                }
            )
    from martin_live.event_reactions import ExtendedEventDetector

    assert delivered == ExtendedEventDetector.ENEMY_MAX_DELIVERY_ATTEMPTS
    assert engine.observe(v(seq), diag(block([obs()])), capture_generation=7) == []


def test_r2_3_malformed_ack_fails_closed_and_stays_resolvable():
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    for bad in (None, True, "7", -1, 8):
        worker.control(
            {"type": "game_event_ack", "event_id": event_id, "capture_generation": bad}
        )
        assert event_id in engine._in_flight  # nothing committed
    worker.control(
        {"type": "game_event_ack", "event_id": event_id, "capture_generation": 7}
    )
    assert event_id not in engine._in_flight
    # Duplicate/unknown ack: no-op, never a second commit.
    worker.control(
        {"type": "game_event_ack", "event_id": event_id, "capture_generation": 7}
    )
    assert engine.observe(v(3), diag(block([obs()])), capture_generation=7) == []


def test_r2_3_malformed_nack_fails_closed():
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    for bad_frame in (
        {"type": "game_event_nack", "event_id": event_id, "capture_generation": 7},
        {
            "type": "game_event_nack",
            "event_id": event_id,
            "capture_generation": "7",
            "resolution": "release",
        },
        {
            "type": "game_event_nack",
            "event_id": event_id,
            "capture_generation": 7,
            "resolution": "maybe",
        },
    ):
        worker.control(dict(bad_frame))
        assert event_id in engine._in_flight  # dropped, request still resolvable
    worker.control(
        {
            "type": "game_event_nack",
            "event_id": event_id,
            "capture_generation": 7,
            "resolution": "release",
        }
    )
    assert event_id not in engine._in_flight
    assert len(engine.observe(v(3), diag(block([obs()])), capture_generation=7)) == 1


def _base_send_ok(self, text):
    self.sent.append(text)
    return True


def _base_send_fail(self, text):
    self.sent.append(text)
    return False


# --- GROUPS-01 regressions (task TASK_MIMO_PERCEPTION_GROUPS_AND_FACTUAL) ---


def test_groups_duplicate_rows_never_inflate_counts():
    engine = make_engine()
    dupes = [obs(oid="c:1"), obs(oid="c:1"), obs(oid="c:1")]
    engine.observe(v(1), diag(block(dupes)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(dupes)), capture_generation=1)
    assert len(reqs) == 1
    assert reqs[0]["event"]["details"]["count"] == 1
    assert reqs[0]["event"]["details"]["instance_ids"] == ["c:1"]


def test_groups_unchanged_membership_stays_silent_across_fresh_samples():
    engine = make_engine()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(pack)), capture_generation=1)
    assert reqs[0]["event"]["details"]["count"] == 2
    assert engine.ack(reqs[0]["event"]["event_id"], 1) is True
    for seq in range(3, 9):  # repeated fresh identical samples
        assert engine.observe(v(seq), diag(block(pack)), capture_generation=1) == []


def test_groups_sequential_addition_updates_once_not_per_poll():
    engine = make_engine()
    first = [obs(oid="c:1")]
    engine.observe(v(1), diag(block(first)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(first)), capture_generation=1)
    engine.ack(reqs[0]["event"]["event_id"], 1)
    growing = [obs(oid="c:1"), obs(oid="c:2")]
    assert engine.observe(v(3), diag(block(growing)), capture_generation=1) == []
    update = engine.observe(v(4), diag(block(growing)), capture_generation=1)
    assert len(update) == 1
    assert update[0]["event"]["details"]["count"] == 2
    engine.ack(update[0]["event"]["event_id"], 1)
    for seq in range(5, 9):
        assert engine.observe(v(seq), diag(block(growing)), capture_generation=1) == []


def test_groups_speech_boundary_shrunk_count_never_speaks(tmp_path, monkeypatch):
    # Group count shrinks between child rendering and speech: the guard must
    # kill the line so no unsupported count is dispatched.
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = []
    speaker = remote_speech.RemoteSpeech(
        tmp_path, d, lambda n, p: events.append((n, p))
    )
    speaker.enabled = True
    line = "Вижу двух троллей."
    d.last_speech_result = approved_deterministic_result(line)
    d.enemy_warning_guard = {"species_id": "troll", "count": 2}
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {
            "telemetry": {"combat": {}},
            "perception_enemies": [{"id": "c:1", "species_code": "troll"}],
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-g")
    assert [name for name, _ in events] == ["speech_outcome"]
    assert events[0][1]["result"] == "revalidated"


def test_groups_neutral_unknown_and_stale_never_group():
    from martin_live import perception as P

    # Neutral/tamed (hostile False), UNKNOWN hostility and unknown species
    # are never grounded enemy groups.
    rows = [
        {"id": "n:2", "species_code": "modded_beast", "distance_m": 5.0},
    ]
    assert P.enemy_groups(rows) == []
    assert P.enemy_groups("not-a-list") == []
    engine = make_engine()
    pack = [
        obs(oid="c:1", hostile=False),
        obs(oid="c:2", species="deer"),
        obs(oid="c:3", hostile=None),
    ]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    assert engine.observe(v(2), diag(block(pack)), capture_generation=1) == []
    # Cross-world / stale perception blocks never ground a group.
    foreign = block([obs()])
    foreign["world_uid"] = "other-world"
    engine.observe(v(3), diag(foreign), capture_generation=1)
    assert engine.observe(v(4), diag(foreign), capture_generation=1) == []


def test_groups_partial_omissions_do_not_prove_group_loss():
    engine = make_engine()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(pack)), capture_generation=1)
    assert reqs[0]["event"]["details"]["count"] == 2
    engine.ack(reqs[0]["event"]["event_id"], 1)
    # Both members omitted from truncated scans for a long stretch: the group
    # is NOT forgotten and no exact count is inferred from the omissions.
    for seq in range(3, 12):
        assert (
            engine.observe(
                v(seq), diag(block([], truncated=True)), capture_generation=1
            )
            == []
        )
    # Reappearance in a complete scan: unchanged delivered membership stays silent.
    assert engine.observe(v(12), diag(block(pack)), capture_generation=1) == []


def test_factual_enemies_answers_group_unavailable_empty_and_target():
    from martin_ai import factual_queries

    stamp = now_iso()
    base = {"observed_at_utc": stamp, "telemetry": {"combat": {"has_target": False}}}
    # Two confirmed trolls: supported plural count (usable even in combat).
    facts = {
        **base,
        "telemetry": {"combat": {"in_combat": True, "has_target": False}},
        "perception_status": "available",
        "perception_enemies": [
            {"id": "c:1", "species_code": "troll", "distance_m": 10.0},
            {"id": "c:2", "species_code": "troll", "distance_m": 12.0},
        ],
    }
    answer = factual_queries.render("enemies", facts)
    assert answer.startswith("Вижу двух троллей.")
    # Partial coverage: lower-bound wording.
    facts = {**facts, "perception_status": "partial"}
    answer = factual_queries.render("enemies", facts)
    assert answer.startswith("Вижу как минимум двух троллей.")
    # Fresh complete empty: scoped to the observation zone, no world-wide claim.
    facts = {
        **base,
        "perception_status": "available",
        "perception_enemies": [],
    }
    answer = factual_queries.render("enemies", facts)
    assert answer.startswith("В зоне наблюдения сейчас не подтверждено врагов.")
    assert "вокруг нет врагов" not in answer and "безопасно" not in answer
    # Unavailable data: missing data, never an observed empty scene.
    facts = {
        **base,
        "perception_status": "stale_or_mismatched",
        "perception_enemies": [],
    }
    answer = factual_queries.render("enemies", facts)
    assert "нет свежих данных об окружающих врагах" in answer
    # Target-only fallback: the target is not counted as an extra instance.
    facts = {
        **base,
        "telemetry": {"combat": {"has_target": True, "target_name": "Тролль"}},
        "perception_status": "unavailable",
        "perception_enemies": [],
    }
    answer = factual_queries.render("enemies", facts)
    assert "Известна только текущая цель по телеметрии: «Тролль»" in answer
    assert "не подтвержу, кто ещё рядом" in answer


def test_factual_enemy_questions_classify_to_the_grounded_route():
    from martin_ai import factual_queries

    for text in (
        "Кто рядом?",
        "Какие враги рядом?",
        "Сколько врагов рядом",
        "Мартин, кто рядом из врагов?",
    ):
        assert factual_queries.classify(text) == "enemies", text
    # Unrelated player/companion questions are not intercepted.
    for text in ("сколько у меня здоровья", "какой у тебя режим", "где ты стоишь"):
        assert factual_queries.classify(text) != "enemies", text


# --- GROUPS-01 audit G1/G2/G3 regressions -----------------------------------
# G1 requires the child result, speech/resolution frames and tracker state to
# be exercised TOGETHER (the earlier suite tested them separately).


def _child(tmp_path, enemies_per_call, statuses=None):
    from martin_ai.chasm_dialogue import PersistentDialogue
    from martin_ai.chasm_memory_policy import Identity
    from martin_ai.chasm_memory_store import MemoryHomes

    homes = MemoryHomes(tmp_path)
    identity = Identity(WORLD, CID)
    homes.initialize(identity)
    bridge = Mock()
    statuses = statuses or ["available"] * len(enemies_per_call)
    bridge.current_details.side_effect = [
        (
            (WORLD, EPOCH, CID),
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


def _child_event(req, **over):
    event = {
        "type": "ENEMY_SPOTTED",
        "event_id": req["event"]["event_id"],
        "observed_at_utc": now_iso(),
        "world_uid": WORLD,
        "session_epoch": EPOCH,
        "companion_id": CID,
        "capture_generation": 1,
        "captured_at_utc": now_iso(),
    }
    event.update(over)
    return event


def test_g1_shrunk_child_rendering_commits_only_the_spoken_members(tmp_path):
    engine = make_engine()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(pack)), capture_generation=1)
    assert reqs[0]["event"]["details"]["count"] == 2
    # The child's fresh state contains only c:1: the spoken line is the
    # SMALLER group.
    child = _child(tmp_path, [[{"id": "c:1", "species_code": "troll"}]] * 3)
    answer = child.react_rendered(
        _child_event(reqs[0]), dict(reqs[0]["event"]["details"])
    )
    assert answer == "Вижу тролля."
    delivered = child.enemy_warning_guard["members"]
    assert engine.ack(reqs[0]["event"]["event_id"], 1, delivered) is True
    tracker = engine.detector._enemies
    assert tracker["c:1"]["state"] == "delivered"
    # G1: the dropped member is NOT accounted for without its warning.
    assert tracker["c:2"]["state"] == "observed"
    # Both present again without any complete-scan misses: the group update
    # (the user's missing plural) fires.
    update = engine.observe(v(3), diag(block(pack)), capture_generation=1)
    assert len(update) == 1
    assert update[0]["event"]["details"]["count"] == 2


def test_g1_membership_replacement_leaves_unrendered_member_pending(tmp_path):
    engine = make_engine()
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    engine.observe(v(1), diag(block(pack)), capture_generation=1)
    reqs = engine.observe(v(2), diag(block(pack)), capture_generation=1)
    # The child renders the replacement pair [c:2, c:3] (same count).
    fresh = [
        {"id": "c:2", "species_code": "troll"},
        {"id": "c:3", "species_code": "troll"},
    ]
    child = _child(tmp_path, [fresh] * 3)
    answer = child.react_rendered(
        _child_event(reqs[0]), dict(reqs[0]["event"]["details"])
    )
    assert answer == "Вижу двух троллей."
    # The producer observes the same replacement while the delivery is in
    # flight (c:3 first sighting, c:1 absent this sample).
    swapped = [obs(oid="c:2"), obs(oid="c:3")]
    engine.observe(v(3), diag(block(swapped)), capture_generation=1)
    assert (
        engine.ack(
            reqs[0]["event"]["event_id"], 1, child.enemy_warning_guard["members"]
        )
        is True
    )
    tracker = engine.detector._enemies
    assert tracker["c:2"]["state"] == "delivered"
    assert tracker["c:3"]["state"] == "delivered"
    assert tracker["c:1"]["state"] == "observed"  # never spoken about
    # c:1 is still pending: the identical-count line is paced by the DELIVERED
    # key (same spoken count), then the unspoken member's update fires once.
    assert engine.observe(v(4), diag(block(pack)), capture_generation=1) == []
    engine.test_clock["t"] += 9.0
    update = engine.observe(v(5), diag(block(pack)), capture_generation=1)
    assert len(update) == 1
    assert set(update[0]["event"]["details"]["instance_ids"]) == {"c:1", "c:2"}


def test_g1_added_member_during_child_rendering_is_committed(tmp_path):
    engine = make_engine()
    engine.observe(v(1), diag(block([obs(oid="c:1")])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([obs(oid="c:1")])), capture_generation=1)
    assert reqs[0]["event"]["details"]["count"] == 1
    # c:2 is first sighted by the producer while the delivery is in flight.
    engine.observe(
        v(3), diag(block([obs(oid="c:1"), obs(oid="c:2")])), capture_generation=1
    )
    fresh = [
        {"id": "c:1", "species_code": "troll"},
        {"id": "c:2", "species_code": "troll"},
    ]
    child = _child(tmp_path, [fresh] * 3)
    answer = child.react_rendered(
        _child_event(reqs[0]), dict(reqs[0]["event"]["details"])
    )
    assert answer == "Вижу двух троллей."
    assert (
        engine.ack(
            reqs[0]["event"]["event_id"], 1, child.enemy_warning_guard["members"]
        )
        is True
    )
    tracker = engine.detector._enemies
    assert tracker["c:1"]["state"] == "delivered"
    assert tracker["c:2"]["state"] == "delivered"  # covered by the spoken line
    pack = [obs(oid="c:1"), obs(oid="c:2")]
    assert engine.observe(v(4), diag(block(pack)), capture_generation=1) == []


def test_g1_severity_increase_while_in_flight_is_not_committed_by_the_ack():
    engine = make_engine()
    plain = obs(oid="c:1", raw_level=1)  # admitted at 0 stars
    engine.observe(v(1), diag(block([plain])), capture_generation=1)
    reqs = engine.observe(v(2), diag(block([plain])), capture_generation=1)
    assert reqs[0]["event"]["details"]["stars"] == 0
    # The tier rises while the delivery is in flight.
    starred = obs(oid="c:1", raw_level=3)
    engine.observe(v(3), diag(block([starred])), capture_generation=1)
    # The ack (without a child representation) commits the ADMITTED tier.
    assert engine.ack(reqs[0]["event"]["event_id"], 1) is True
    tracker = engine.detector._enemies
    assert tracker["c:1"]["delivered_stars"] == 0  # not the later 2
    # The severity update is therefore NOT suppressed.
    update = engine.observe(v(4), diag(block([starred])), capture_generation=1)
    assert len(update) == 1
    assert update[0]["event"]["details"]["escalation"] is True
    assert update[0]["event"]["details"]["stars"] == 2


def test_g1_delivered_members_ride_the_ack_frame_end_to_end(monkeypatch):
    # Full protocol: the child-rendered representation travels through the
    # speech frames and the GUI ack frame into the worker/engine commit.
    monkeypatch.setattr(dialogue_gui.Panel, "send", _base_send_ok)
    worker = bare_worker()
    engine = worker.reactions
    req = confirm_and_admit(worker)
    event_id = req["event"]["event_id"]
    p, frames = routed_panel(worker)
    assert p.forward_game_event(frame_for(req)) is True
    p.handle("memory", "answer", "Вижу тролля.")
    p.handle(
        "memory",
        "speech_request",
        {
            "text": "Вижу тролля.",
            "session": p.binding,
            "correlation": event_id,
            "delivered": [{"id": "c:1", "stars": None}],
        },
    )
    acks = [f for f in frames if f["type"] == "game_event_ack"]
    assert len(acks) == 1
    assert acks[0]["delivered_members"] == [{"id": "c:1", "stars": None}]
    assert event_id not in engine._in_flight
    tracker = engine.detector._enemies
    assert tracker["c:1"]["state"] == "delivered"
    assert tracker["c:1"]["delivered_stars"] is None


def test_g2_unknown_only_scene_is_not_an_empty_scene(tmp_path):
    from martin_ai import factual_queries

    facts = {
        "observed_at_utc": now_iso(),
        "telemetry": {"combat": {"has_target": False}},
        "perception_status": "available",
        "perception_enemies": [
            {"id": "mod:1", "species_code": "modded_beast", "distance_m": 10.0}
        ],
    }
    answer = factual_queries.render("enemies", facts)
    assert "подтверждены враги, чей вид мне неизвестен" in answer
    assert "не подтверждено врагов" not in answer


def test_g2_mixed_known_unknown_answer_qualifies():
    from martin_ai import factual_queries

    facts = {
        "observed_at_utc": now_iso(),
        "telemetry": {"combat": {"has_target": False}},
        "perception_status": "available",
        "perception_enemies": [
            {"id": "c:1", "species_code": "troll", "distance_m": 10.0},
            {"id": "c:2", "species_code": "troll", "distance_m": 12.0},
            {"id": "mod:1", "species_code": "modded_beast", "distance_m": 8.0},
        ],
    }
    answer = factual_queries.render("enemies", facts)
    assert answer.startswith("Вижу двух троллей.")
    assert "Также подтверждены враги неизвестного вида: 1." in answer


def test_g3_exact_line_killed_when_coverage_becomes_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = []
    speaker = remote_speech.RemoteSpeech(
        tmp_path, d, lambda n, p: events.append((n, p))
    )
    speaker.enabled = True
    line = "Вижу двух троллей."
    d.last_speech_result = approved_deterministic_result(line)
    d.enemy_warning_guard = {
        "species_id": "troll",
        "count": 2,
        "lower_bound": False,
        "members": [{"id": "c:1", "stars": None}, {"id": "c:2", "stars": None}],
    }
    # Coverage turned PARTIAL with the same count: the exact-count claim is
    # obsolete and must not be dispatched (G3).
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {
            "telemetry": {"combat": {}},
            "perception_enemies": [
                {"id": "c:1", "species_code": "troll"},
                {"id": "c:2", "species_code": "troll"},
            ],
            "perception_status": "partial",
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-g")
    assert [name for name, _ in events] == ["speech_outcome"]
    assert events[0][1]["result"] == "revalidated"


def test_g3_lower_bound_line_stays_valid_under_complete_coverage(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = []
    speaker = remote_speech.RemoteSpeech(
        tmp_path, d, lambda n, p: events.append((n, p))
    )
    speaker.enabled = True
    line = "Вижу как минимум двух троллей."
    d.last_speech_result = approved_deterministic_result(line)
    d.enemy_warning_guard = {
        "species_id": "troll",
        "count": 2,
        "lower_bound": True,
        "members": [{"id": "c:1", "stars": None}, {"id": "c:2", "stars": None}],
    }
    # partial -> available (stronger coverage): the conservative lower-bound
    # wording remains true and is spoken.
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {
            "telemetry": {"combat": {}},
            "perception_enemies": [
                {"id": "c:1", "species_code": "troll"},
                {"id": "c:2", "species_code": "troll"},
            ],
            "perception_status": "available",
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-g")
    assert [name for name, _ in events] == ["speech_request"]


def test_g3_unavailable_data_kills_the_line(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = []
    speaker = remote_speech.RemoteSpeech(
        tmp_path, d, lambda n, p: events.append((n, p))
    )
    speaker.enabled = True
    line = "Вижу тролля."
    d.last_speech_result = approved_deterministic_result(line)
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
            "perception_status": "unavailable",
        },
        True,
    )
    events.clear()
    speaker.speak(line, "e-g")
    assert [name for name, _ in events] == ["speech_outcome"]
    assert events[0][1]["result"] == "revalidated"
