"""MARTIN-CREATURE-IDENTIFICATION-01 Stage A: audit fixes F1–F6 regressions.

Behavioral coverage only: real pipeline entry points (process_reply,
ReactionEngine.observe, Panel.handle/forward_game_event,
PersistentDialogue.react) driven with fake transports — never constant-list
checks or "covered elsewhere" comments.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_gui, unified_gui
from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_memory_policy import HomeError, Identity
from martin_ai.chasm_memory_store import MemoryHomes
from martin_ai.persona_speech import (
    Decision,
    evidence_from_facts,
    has_unverified_action_claim,
    has_unverified_player_claim,
    has_unverified_state_claim,
    process_reply,
)
from martin_live.event_reactions import (
    COMBAT_ENDED,
    GATHER_STOPPED,
    ReactionEngine,
)

SESSION = {"world_uid": "test-world", "session_epoch": "12", "companion_id": "test-npc"}

COMBAT_FACTS = {
    "health": 40.0,
    "max_health": 100.0,
    "telemetry": {
        "combat": {
            "in_combat": True,
            "has_target": True,
            "target_name": "Тролль",
        }
    },
}
COMBAT_EVIDENCE = frozenset({"combat"})


def now_utc(**delta) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


# --- F1: current activity does not prove a completed action -----------------


@pytest.mark.parametrize(
    "text",
    ["Я убил врага.", "Я сразил врага.", "Я взял меч.", "Я переключил режим."],
)
def test_f1_completed_claims_not_accepted_with_combat_evidence(text):
    r = process_reply(text, turn_id="t", evidence=COMBAT_EVIDENCE, facts=COMBAT_FACTS)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None
    assert has_unverified_action_claim(text, COMBAT_EVIDENCE)


def test_f1_corroborated_ongoing_gather_keeps_working_responses():
    harvest = {
        "health": 90.0,
        "max_health": 100.0,
        "telemetry": {
            "activity": {"controllers": {"harvest": True}},
            "combat": {"in_combat": False},
        },
    }
    evidence = evidence_from_facts(harvest)
    for text in ["Я добываю руду.", "Я начал рубить дерево."]:
        r = process_reply(text, turn_id="t", evidence=evidence, facts=harvest)
        assert r.decision == Decision.ACCEPTED
        assert r.spoken  # a proper spoken form is still produced


def test_f1_completion_never_spoken_even_with_topic_evidence():
    assert has_unverified_action_claim("Я закончил добычу.", frozenset({"gather"}))
    assert has_unverified_action_claim("Я добыл руду.", frozenset({"gather"}))


# --- F2: event identity and freshness end to end ----------------------------


def test_f2_engine_request_carries_full_identity_and_valid_timestamp():
    class FakeCombat:
        encounter_state = "INACTIVE"

        def consume(self, view):
            return []

    engine = ReactionEngine(combat_detector=FakeCombat())

    def view(seq, observed):
        return SimpleNamespace(
            availability="CURRENT",
            snapshot=SimpleNamespace(identity=(12, "test-world", "test-npc")),
            sample_seq=seq,
            seq=seq,
            observed_at_utc=observed,
        )

    # HEALTH_DROP transition in one observation pair -> one dated request.
    engine.observe(
        view(1, now_utc()),
        {
            "companion": {
                "alive": True,
                "health": 100.0,
                "max_health": 100.0,
                "telemetry": {},
            }
        },
    )
    reqs = engine.observe(
        view(2, now_utc()),
        {
            "companion": {
                "alive": True,
                "health": 60.0,
                "max_health": 100.0,
                "telemetry": {},
            }
        },
    )
    assert len(reqs) == 1
    event = reqs[0]["event"]
    assert event["world_uid"] == "test-world"
    assert event["session_epoch"] == 12
    assert event["companion_id"] == "test-npc"
    assert event["event_id"]
    assert event["observed_at_utc"]

    # An unparseable origin timestamp never produces a request.
    stale_engine = ReactionEngine(combat_detector=FakeCombat())
    stale_engine.detector._health_baseline = 100.0
    stale_engine.detector._identity = (12, "test-world", "test-npc")
    reqs = stale_engine.observe(
        view(9, "not-a-timestamp"),
        {
            "companion": {
                "alive": True,
                "health": 40.0,
                "max_health": 100.0,
                "telemetry": {},
            }
        },
    )
    assert reqs == []


def panel(tmp_path=None):
    p = unified_gui.Panel.__new__(unified_gui.Panel)
    p.closing = p.restarting = False
    p.mode = "dialogue"
    p.admitted = None
    p.turn = None
    p.audio = Mock()
    p.sync_audio = Mock()
    p.binding = dict(SESSION)
    p.pending_turn = False
    p.react_turn = None
    p.voice_hold = False
    p.voice_hold_at = 0.0
    p.memory_generation = 1
    p.audio_generation = 1
    p.writes = []
    p.said = []
    p.sent = []
    p.write = p.writes.append
    p.say = lambda who, msg: p.said.append((who, msg))
    # Minimal surface for the inherited dialogue_gui branches.
    p.admission = Mock()
    p.game_context_status = Mock()
    p.voice = Mock()
    p.start_ticket = 0
    p.error_code = ""
    p.stt_state = "off"
    p.cancel_reason = ""
    p.restarting = False
    p.generation = 0
    p.phase_history = []
    p.history_text = Mock()
    p.stage = Mock()
    return p


@pytest.fixture
def send_ok(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        self.turn = f"turn-{len(self.sent)}"
        self.mode = "command" if text.startswith("/") else "busy"
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    return None


def game_frame(capture_generation=0, captured_at=None, **event_over):
    event = {
        "event_id": "e-1",
        "type": "HEALTH_DROP",
        "details": {},
        "observed_at_utc": now_utc(),
        "world_uid": "test-world",
        "session_epoch": 12,
        "companion_id": "test-npc",
    }
    event.update(event_over)
    # AUDIT-REREMEDIATION (R2): the real worker always attaches capture
    # provenance to the request frame; fixtures must mirror that contract.
    return {
        "stage": "game_event",
        "event": event,
        "digest": [],
        "capture_generation": capture_generation,
        "captured_at_utc": captured_at or now_utc(),
    }


def test_f2_valid_event_forwards_identity_into_react_payload(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame())
    sent = p.sent[0]
    assert sent.startswith("/react ")
    payload = json.loads(sent[len("/react ") :])
    assert payload["event_id"] == "e-1"
    assert payload["world_uid"] == "test-world"
    assert payload["session_epoch"] == 12
    assert payload["companion_id"] == "test-npc"
    assert payload["observed_at_utc"]
    # AUDIT-REREMEDIATION (R2/R3): provenance and correlation ride along.
    assert payload["capture_generation"] == 0
    assert payload["captured_at_utc"]
    assert payload["correlation"] == "e-1"
    assert p.pending_turn is True  # generation armed until terminal events


@pytest.mark.parametrize(
    "over, reason",
    [
        ({"observed_at_utc": now_utc(days=1)}, "expired"),
        ({"observed_at_utc": "мусор"}, "invalid_timestamp"),
        ({"observed_at_utc": "2026-11-28T10:00:00"}, "invalid_timestamp"),  # naive
        ({"world_uid": "other-world"}, "identity_mismatch"),
        ({"session_epoch": 13}, "identity_mismatch"),
        ({"companion_id": "other-npc"}, "identity_mismatch"),
        ({"event_id": ""}, "invalid_identity"),
    ],
)
def test_f2_admission_rejects_invalid_origin(over, reason):
    p = panel()
    ok, got = p.game_event_decision(game_frame(**over))
    assert ok is False and got == reason


@pytest.mark.parametrize("field", ["world_uid", "session_epoch", "companion_id"])
def test_f2_incomplete_identity_rejected(field):
    frame = game_frame()
    frame["event"].pop(field)
    ok, reason = panel().game_event_decision(frame)
    assert ok is False and reason in {"invalid_identity", "identity_mismatch"}


def test_f2_event_queued_before_ptt_never_produces_reply_or_speech(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame())
    assert p.react_turn == "turn-1"
    # A second reaction queued right before PTT starts (mode returned to
    # dialogue by an earlier prompt, admission still empty).
    p.mode = "dialogue"
    p.turn = None
    p.react_turn = None
    p.pending_turn = False
    # PTT starts while the queued frame is still pending in the UI queue.
    p.handle(("audio", 1), "voice", {"stage": "recording_started"})
    assert p.turn is None
    ok, reason = p.game_event_decision(game_frame(event_id="e-2"))
    assert ok is False and reason == "ptt_active"
    # The in-flight react answer arrives after PTT superseded the turn: it
    # must not be shown as a reply and must not reach speech.
    p.react_turn = "turn-1"
    p.pending_turn = True
    p.handle(("memory", 1), "answer", "Уже хуже, но держусь.")
    assert ("Мартин", "Уже хуже, но держусь.") not in p.said
    assert p.pending_turn is False


def test_f2_ptt_hold_recovers_after_terminal_stages(send_ok):
    p = panel()
    p.handle(("audio", 1), "voice", {"stage": "recording_started"})
    assert p.game_event_decision(game_frame())[0] is False
    p.handle(
        ("audio", 1),
        "voice",
        {"stage": "route", "route": "blocked", "reason": "x", "intent": None},
    )
    assert p.voice_hold is False
    assert p.game_event_decision(game_frame())[0] is True


def test_f2_new_binding_invalidates_old_events(send_ok):
    p = panel()
    # Rebind (same audio worker, new memory generation context).
    p.memory_generation = 2
    p.handle(
        ("memory", 2),
        "speech_binding",
        {"world_uid": "new-world", "session_epoch": "1", "companion_id": "new-npc"},
    )
    ok, reason = p.game_event_decision(game_frame())
    assert ok is False and reason == "identity_mismatch"
    assert not p.sent


# --- F2 child side: react validates origin before/after generation ----------


def react_dialogue(tmp_path, monkeypatch, stamps):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc-id")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current_details.side_effect = [(stamp, "ctx", {}, False) for stamp in stamps]
    d = PersistentDialogue(homes, identity, bridge, None)
    calls = []

    def fake_ask(self, text, *, event_digest=None):
        calls.append(text)
        return "Ответ"

    monkeypatch.setattr(PersistentDialogue, "ask", fake_ask)
    return d, calls


def test_f2_child_rejects_previous_day_event(tmp_path, monkeypatch):
    d, calls = react_dialogue(tmp_path, monkeypatch, [("world", 7, "npc-id")])
    with pytest.raises(HomeError, match="event_expired"):
        d.react(
            COMBAT_ENDED,
            digest=[],
            event={
                "event_id": "e",
                "observed_at_utc": now_utc(days=1),
                "world_uid": "world",
                "session_epoch": 7,
                "companion_id": "npc-id",
            },
        )
    assert calls == []  # no generation was started


def test_f2_child_rejects_foreign_world_epoch_companion(tmp_path, monkeypatch):
    d, calls = react_dialogue(tmp_path, monkeypatch, [("world", 7, "npc-id")] * 3)
    for over in (
        {"world_uid": "other"},
        {"session_epoch": 8},
        {"companion_id": "other"},
    ):
        event = {
            "event_id": "e",
            "observed_at_utc": now_utc(),
            "world_uid": "world",
            "session_epoch": 7,
            "companion_id": "npc-id",
        }
        event.update(over)
        with pytest.raises(HomeError, match="event_identity_mismatch"):
            d.react(COMBAT_ENDED, digest=[], event=event)
    assert calls == []


def test_f2_child_revalidates_after_session_change_during_generation(
    tmp_path, monkeypatch
):
    d, calls = react_dialogue(
        tmp_path,
        monkeypatch,
        [("world", 7, "npc-id"), ("world", 8, "npc-id")],
    )
    with pytest.raises(HomeError, match="event_identity_mismatch"):
        d.react(
            COMBAT_ENDED,
            digest=[],
            event={
                "event_id": "e",
                "observed_at_utc": now_utc(),
                "world_uid": "world",
                "session_epoch": 7,
                "companion_id": "npc-id",
            },
        )
    assert len(calls) == 1  # generation happened but its answer was discarded


def test_f2_child_accepts_current_matching_event(tmp_path, monkeypatch):
    d, calls = react_dialogue(tmp_path, monkeypatch, [("world", 7, "npc-id")] * 2)
    answer = d.react(
        COMBAT_ENDED,
        digest=[],
        event={
            "event_id": "e",
            "observed_at_utc": now_utc(),
            "world_uid": "world",
            "session_epoch": 7,
            "companion_id": "npc-id",
        },
    )
    assert answer == "Ответ"
    assert calls and calls[0].startswith("[Событие]")


# --- F3: every asserted health value must match its semantic field ----------


@pytest.mark.parametrize(
    "text",
    [
        "У меня 100 здоровья.",  # max_health is not current health
        "У меня 40 здоровья из 999.",  # second number unbound
        "У меня 50% здоровья.",  # wrong percentage for 40/100
        "У меня 40 100 здоровья.",  # ambiguous multiple numbers
        "У меня 120% здоровья.",  # impossible percentage
        "У меня столько же здоровья, сколько было.",  # no verifiable value
    ],
)
def test_f3_rejects_mismatched_or_ambiguous_health_claims(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)


@pytest.mark.parametrize("text", ["У меня 40 из 100 здоровья.", "У меня 40% здоровья."])
def test_f3_accepts_fully_validated_health_claims(text):
    assert not has_unverified_state_claim(text, COMBAT_FACTS)


def test_f3_accepts_rounded_and_decimal_forms():
    assert not has_unverified_state_claim("У меня 39,5 здоровья.", COMBAT_FACTS)
    assert not has_unverified_state_claim("У меня 40.5 здоровья.", COMBAT_FACTS)
    assert has_unverified_state_claim("У меня 41 здоровья.", COMBAT_FACTS)


def test_f3_no_data_is_unknown_not_corroborated():
    empty = {"telemetry": {"combat": {}}}
    assert has_unverified_state_claim("У меня 40 здоровья.", empty)
    assert has_unverified_state_claim("У меня 40 здоровья.", None)


def test_f3_process_reply_matrix():
    r = process_reply(
        "У меня 100 здоровья.",
        turn_id="t",
        facts=COMBAT_FACTS,
        evidence=COMBAT_EVIDENCE,
    )
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None
    r = process_reply(
        "У меня 40 из 100 здоровья.",
        turn_id="t",
        facts=COMBAT_FACTS,
        evidence=COMBAT_EVIDENCE,
    )
    assert r.decision == Decision.ACCEPTED


# --- F4: uncertainty/questions scope only their own clause -------------------


@pytest.mark.parametrize(
    "text",
    [
        "Не знаю, где враг, но ты ранен.",
        "Ты ранен, нужна помощь?",
        "Ты не ранен.",
        "Похоже, у тебя мало здоровья. Держись!",
    ],
)
def test_f4_rejects_independent_player_assertions(text):
    assert has_unverified_player_claim(text)


@pytest.mark.parametrize(
    "text",
    [
        "Ты ранен?",
        "Не знаю, ранен ли ты.",
        "Я не вижу твоё состояние.",
        "Скажи сам, сколько у тебя здоровья.",
        "Не в курсе, как твое здоровье.",
    ],
)
def test_f4_preserves_questions_and_uncertainty(text):
    assert not has_unverified_player_claim(text)


def test_f4_second_sentence_still_guarded():
    assert has_unverified_player_claim("Как дела? Ты ранен.")
    assert not has_unverified_player_claim("Как дела? Ты цел?")


# --- F5: pending_turn lifecycle ---------------------------------------------


def test_f5_local_commands_never_block_reactions(monkeypatch, send_ok):
    p = panel()

    def fake_send(self, text):
        p.sent.append(text)
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    assert p.send("/speech off")
    assert p.send("/facts")
    assert p.pending_turn is False  # AUDIT-FIX (F5): no generation started
    ok, _ = p.game_event_decision(game_frame())
    assert ok is True


def test_f5_error_stopped_and_prompt_release_the_fence(send_ok):
    p = panel()
    p.forward_game_event(game_frame())
    p.handle(("memory", 1), "phase", "thinking")
    assert p.pending_turn is True
    p.handle(("memory", 1), "error", "generation_failed")
    assert p.pending_turn is False
    p.handle(("memory", 1), "phase", "thinking")
    p.handle(("memory", 1), "stopped", 1)
    assert p.pending_turn is False
    p.handle(("memory", 1), "phase", "thinking")
    p.handle(("memory", 1), "prompt", None)
    assert p.pending_turn is False


def test_f5_recovery_after_local_command_next_valid_event_admitted(monkeypatch):
    p = panel()
    monkeypatch.setattr(dialogue_gui.Panel, "send", lambda self, text: True)
    p.send("/speech off")
    ok, reason = p.game_event_decision(game_frame())
    assert ok is True, reason
    # The next memory turn genuinely in progress must not be preempted.
    p.handle(("memory", 1), "phase", "thinking")
    p.mode = "busy"
    assert p.game_event_decision(game_frame())[0] is False


def test_f5_reconnect_clears_stale_fences(monkeypatch):
    p = panel()
    p.pending_turn = True
    p.react_turn = "turn-1"
    p.voice_hold = True
    p.audio.closed.is_set.return_value = False
    p.speech_state = "idle"
    monkeypatch.setattr(dialogue_gui.Panel, "reconnect", lambda self: None)
    p.reconnect()
    assert (p.pending_turn, p.react_turn, p.voice_hold) == (False, None, False)


# --- F6: target/combat flags do not prove perception ------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Я вижу врага за горой.",
        "В бою я вижу деревню.",
        "Я вижу врага.",
        "Вижу тролля у реки.",
    ],
)
def test_f6_visual_claims_not_corroborated_by_combat_flags(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_f6_verifiable_target_wording_preserved():
    assert not has_unverified_state_claim("Моя текущая цель — тролль.", COMBAT_FACTS)
    assert not has_unverified_state_claim("У меня цель — тролль.", COMBAT_FACTS)
    # A named target must be the telemetry target: no data mixing.
    assert has_unverified_state_claim("У меня цель — дракон.", COMBAT_FACTS)


def test_f6_negated_target_still_matches_has_target_false():
    facts = {
        "telemetry": {"combat": {"in_combat": False, "has_target": False}},
        "health": 90.0,
        "max_health": 100.0,
    }
    assert not has_unverified_state_claim("У меня нет цели.", facts)
    assert has_unverified_state_claim(
        "У меня есть цель.", {"telemetry": {"combat": {"has_target": False}}}
    )


# --- digest cannot substitute origin verification (F2 extra) -----------------


def test_digest_age_does_not_validate_origin():
    # EventHistory digest entries keep only type/age/details; identity lives
    # on the event itself and must be verified separately.
    from martin_live.event_reactions import render_digest

    block = render_digest(
        [
            {
                "type": GATHER_STOPPED,
                "age_s": 1.0,
                "observed_at_utc": now_utc(days=2),
                "details": {},
            }
        ]
    )
    assert "RECENT_EVENTS" in block  # digest renders regardless...
    # ...but the admission decision is timestamp/identity based, not digest-based.
    p = panel()
    ok, reason = p.game_event_decision(
        {
            "stage": "game_event",
            "event": {
                "event_id": "e",
                "type": GATHER_STOPPED,
                "details": {},
                "observed_at_utc": now_utc(days=2),
                "world_uid": "test-world",
                "session_epoch": 12,
                "companion_id": "test-npc",
            },
            "digest": [{"type": GATHER_STOPPED, "age_s": 0.5}],
            "capture_generation": 0,
            "captured_at_utc": now_utc(days=2),
        }
    )
    assert ok is False and reason == "expired"
