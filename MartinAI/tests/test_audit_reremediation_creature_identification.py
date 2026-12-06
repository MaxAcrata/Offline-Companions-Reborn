"""MARTIN-CREATURE-IDENTIFICATION-01 re-remediation: R1–R7 regressions.

One behavioral test per independent-audit finding
(.ai-workflow/AUDIT_CODEX_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md),
reproducing the audit scenario itself: the real fresh-process import layout
(R1), completed-PTT and same-binding epoch invalidation (R2), suppressed
answer / speech_request interleavings checked on OUTGOING speak frames (R3),
the complete process_reply pipeline for the residual health/player/perception
shapes (R4/R5/R6) and the child-side deterministic warning path (R7).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_gui, remote_speech, unified_gui
from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_memory_policy import HomeError, Identity
from martin_ai.chasm_memory_store import MemoryHomes
from martin_ai.persona_speech import (
    Decision,
    has_unverified_player_claim,
    has_unverified_state_claim,
    process_reply,
)
from martin_live.live_policy import LivePolicy
from martin_live.voice_worker import Worker

PROJECT = Path(__file__).resolve().parents[1]
SESSION = {"world_uid": "test-world", "session_epoch": "12", "companion_id": "test-npc"}

COMBAT_FACTS = {
    "health": 40.0,
    "max_health": 100.0,
    "telemetry": {
        "combat": {"in_combat": True, "has_target": True, "target_name": "Тролль"}
    },
}
COMBAT_EVIDENCE = frozenset({"combat"})


def now_utc(**delta) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


# --- shared panel fixtures (mirrors the implementation's headless style) ----


def panel():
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
    return {
        "stage": "game_event",
        "event": event,
        "digest": [],
        "capture_generation": capture_generation,
        "captured_at_utc": captured_at or now_utc(),
    }


# --- R1: the catalog works in the REAL pinned-worker import layout ----------

_RUNTIME_CANDIDATES = (
    os.environ.get("MARTIN_VOICE_RUNTIME"),
    "D:/Projects/Ai-character-A13-runtime-v3",
    "D:/Projects/Offline-Companions-Reborn/COMBAT-VOICE-01",
)


def _pinned_runtime():
    for raw in _RUNTIME_CANDIDATES:
        if not raw:
            continue
        root = Path(raw)
        if (
            (root / "MartinAI" / "martin_ai" / "__init__.py").is_file()
            and (root / "MartinVoice").is_dir()
            and not (root / "MartinAI" / "martin_ai" / "creatures.py").exists()
        ):
            return root
    return None


_CHILD_SCRIPT = """
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path({project!r}) / "martin_live"))
import voice_worker

voice_worker.COMBAT = Path({runtime!r})
voice_worker.bootstrap()
import martin_ai

result = {{"pinned": True, "creatures_absent": False, "events": [], "rendered": []}}
result["pinned"] = str(martin_ai.__file__).startswith({runtime!r})
try:
    import martin_ai.creatures  # noqa: F401

    result["creatures_absent"] = True  # pinned isolation BROKEN
except ModuleNotFoundError:
    result["creatures_absent"] = False  # expected: still absent from pinned

from martin_live.event_reactions import ExtendedEventDetector, ReactionEngine


class FakeCombat:
    encounter_state = "INACTIVE"

    def consume(self, view):
        return []


def view(seq):
    return SimpleNamespace(
        availability="CURRENT",
        snapshot=SimpleNamespace(identity=(12, "w", "c")),
        sample_seq=seq,
        seq=seq,
        observed_at_utc=datetime.now(UTC).isoformat(),
    )


def diag(combat):
    return {{
        "companion": {{
            "alive": True,
            "health": 100.0,
            "max_health": 100.0,
            "telemetry": {{"combat": combat, "activity": {{}}}},
        }}
    }}


detector = ExtendedEventDetector(combat_detector=FakeCombat())
detector.consume(view(1), diag({{"has_target": False}}))
events = detector.consume(
    view(2), diag({{"has_target": True, "target_name": "Тролль"}})
)
result["events"] = [[e.event_type, e.details] for e in events]

engine = ReactionEngine(combat_detector=FakeCombat())
engine.detector = ExtendedEventDetector(combat_detector=FakeCombat())
engine.observe(view(1), diag({{"has_target": False}}))
reqs = engine.observe(view(2), diag({{"has_target": True, "target_name": "Neck"}}))
result["rendered"] = [r.get("rendered") for r in reqs]
print(json.dumps(result, ensure_ascii=False))
"""


def test_r1_catalog_usable_in_fresh_pinned_worker_process():
    runtime = _pinned_runtime()
    if runtime is None:
        pytest.skip("no pinned voice runtime present on this machine")
    script = _CHILD_SCRIPT.format(project=str(PROJECT), runtime=str(runtime))
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        capture_output=True,
        text=True,
        # Harness encoding fix (PERCEPTION-AUDIO-01 verification): the child
        # prints UTF-8 JSON (ensure_ascii=False). Without an explicit codec
        # the parent decoded with the locale code page (cp1251) and valid
        # output became mojibake ("Тролль" -> "РўСЂРѕР»Р»СЊ", observed
        # 2026-11-29). That was a HARNESS decode artifact, not a runtime
        # failure; PYTHONIOENCODING is pinned so the child side is explicit
        # too, independent of the caller's environment.
        encoding="utf-8",
        timeout=120,
        env={
            **os.environ,
            "MARTIN_VOICE_RUNTIME": str(runtime),
            "PYTHONIOENCODING": "utf-8",
        },
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    # The pinned package stays untouched and still has no catalog module.
    assert payload["pinned"] is True
    assert payload["creatures_absent"] is False
    # The target transition and the deterministic render both succeed.
    assert payload["events"] == [
        ["TARGET_ACQUIRED", {"target_name": "Тролль", "species_id": "troll"}]
    ]
    assert payload["rendered"] == ["Моя цель — никс. Количество звёзд мне не передано."]


def test_r1_reaction_failures_surface_bounded_diagnostics(monkeypatch):
    emitted = []
    monkeypatch.setattr(
        Worker,
        "emit",
        lambda self, stage, **fields: emitted.append((stage, fields)),
    )
    worker = Worker.__new__(Worker)
    worker.note_reaction_failure(ModuleNotFoundError("x"))
    worker.note_reaction_failure(ModuleNotFoundError("x"))  # same reason: throttled
    worker.note_reaction_failure(RuntimeError("y"))  # new reason: surfaces again
    assert [stage for stage, _ in emitted] == ["reaction_error", "reaction_error"]
    assert emitted[0][1] == {"reason": "ModuleNotFoundError"}
    assert emitted[1][1] == {"reason": "RuntimeError"}


def test_r1_event_reactions_never_import_the_pinned_package_catalog():
    # R1's regression in-process twin: every catalog access in the module
    # goes through _creatures(), so the audio layout can resolve it even
    # when martin_ai points at the pinned runtime.
    source = (PROJECT / "martin_live" / "event_reactions.py").read_text(
        encoding="utf-8"
    )
    body = source.split("_creatures()", 1)[-1]
    assert "from martin_ai.creatures import" not in body
    assert "from martin_ai import creatures" in source  # only inside the loader


# --- R2: capture_generation is produced AND enforced ------------------------


def test_r2_stale_event_rejected_permanently_after_ptt_completes(send_ok):
    p = panel()
    old_frame = game_frame(event_id="e-old")
    # PTT starts at worker epoch 7 and completes through a terminal route.
    p.handle(
        ("audio", 1),
        "voice",
        {"stage": "recording_started", "capture_generation": 7},
    )
    p.handle(
        ("audio", 1),
        "voice",
        {"stage": "route", "route": "blocked", "reason": "x", "intent": None},
    )
    assert p.voice_hold is False  # the temporary busy state has cleared
    ok, reason = p.game_event_decision(old_frame)
    assert ok is False and reason == "stale_capture"
    # A legitimately newer capture at the current epoch is admitted again.
    ok, reason = p.game_event_decision(
        {**old_frame, "event_id": "e-new", "capture_generation": 7}
    )
    assert ok is True, reason


def test_r2_missing_or_invalid_provenance_fails_closed(send_ok):
    p = panel()
    for frame, reason in (
        ({**game_frame(), "capture_generation": -100}, "invalid_capture_generation"),
        ({**game_frame(), "capture_generation": "5"}, "invalid_capture_generation"),
        ({**game_frame(), "capture_generation": True}, "invalid_capture_generation"),
        ({**game_frame(), "captured_at_utc": "не-дата"}, "invalid_capture_stamp"),
        (
            {**game_frame(), "captured_at_utc": "2026-11-28T10:00:00"},
            "invalid_capture_stamp",
        ),
    ):
        ok, got = p.game_event_decision(frame)
        assert ok is False and got == reason, (got, reason)
    frame = game_frame()
    frame.pop("capture_generation")
    ok, got = p.game_event_decision(frame)
    assert ok is False and got == "invalid_capture_generation"


def test_r2_same_binding_reconnect_epoch_invalidates_old_captures(send_ok):
    p = panel()
    p.handle(("audio", 1), "voice", {"stage": "capture_epoch", "capture_generation": 5})
    # Reconnect to the SAME world/epoch/companion: identity checks alone
    # cannot distinguish it — the epoch does.
    ok, reason = p.game_event_decision(game_frame(capture_generation=4))
    assert ok is False and reason == "stale_capture"
    ok, reason = p.game_event_decision(game_frame(capture_generation=5))
    assert ok is True, reason


def test_r2_capture_paths_notify_the_panel_of_new_epochs():
    emitted = []

    def fake_emit(self, stage, **fields):
        emitted.append((stage, fields))

    original_emit = Worker.emit
    Worker.emit = fake_emit
    try:
        worker = Worker.__new__(Worker)
        worker.policy = LivePolicy()
        worker.player = Mock()
        worker.control({"type": "cancel"})
        worker.control({"type": "turn", "turn": "t-1"})
        worker.control(
            {
                "type": "bind",
                "session": dict(SESSION),
            }
        )
    finally:
        Worker.emit = original_emit
    generations = [fields["capture_generation"] for stage, fields in emitted]
    assert generations == [1, 2, 3]
    assert all(stage == "capture_epoch" for stage, _ in emitted)


def test_r2_worker_ptt_frame_carries_the_epoch():
    source = (PROJECT / "martin_live" / "voice_worker.py").read_text(encoding="utf-8")
    assert 'worker.emit(\n                        "recording_started",\n' in source


def test_r2_child_enforces_provenance_epoch_per_identity(tmp_path, monkeypatch):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current_details.side_effect = [(("world", 7, "npc"), "ctx", {}, False)] * 8
    dialogue = PersistentDialogue(homes, identity, bridge, None)
    base = {
        "event_id": "e1",
        "observed_at_utc": now_utc(),
        "world_uid": "world",
        "session_epoch": 7,
        "companion_id": "npc",
    }
    dialogue.validate_event(dict(base, capture_generation=5, captured_at_utc=now_utc()))
    with pytest.raises(HomeError, match="stale_capture"):
        dialogue.validate_event(
            dict(base, event_id="e0", capture_generation=3, captured_at_utc=now_utc())
        )
    with pytest.raises(HomeError, match="invalid_capture_generation"):
        dialogue.validate_event(dict(base, event_id="e2", captured_at_utc=now_utc()))
    with pytest.raises(HomeError, match="invalid_capture_stamp"):
        dialogue.validate_event(
            dict(base, event_id="e3", capture_generation=6, captured_at_utc="мусор")
        )


# --- R3: a suppressed reaction cannot be spoken as the new turn -------------


def spoken_calls(p):
    return [
        call.args[0]
        for call in p.audio.control.call_args_list
        if call.args and call.args[0].get("type") == "speak"
    ]


def test_r3_suppressed_answer_speech_is_not_forwarded(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame(event_id="r-old"))
    assert p.react_turn == "turn-1"
    # The PTT turn supersedes the reaction while it generates.
    p.turn = "ptt-new"
    p.handle(("memory", 1), "answer", "Старый текст реакции.")
    assert ("Мартин", "Старый текст реакции.") not in p.said
    p.audio.control.reset_mock()
    # The separate speech_request frame for the SAME suppressed generation:
    # correlated and uncorrelated variants must both die.
    p.handle(
        ("memory", 1),
        "speech_request",
        {
            "text": "Старый текст реакции.",
            "session": dict(SESSION),
            "correlation": "r-old",
        },
    )
    p.handle(
        ("memory", 1),
        "speech_request",
        {"text": "Старый текст реакции.", "session": dict(SESSION)},
    )
    assert spoken_calls(p) == []


def test_r3_accepted_speech_keeps_the_originating_turn_id(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame(event_id="r-1"))
    p.handle(("memory", 1), "answer", "Моя цель — тролль.")
    # A newer player input steals the mutable current turn afterwards.
    p.turn = "ptt-new"
    p.audio.control.reset_mock()
    p.handle(
        ("memory", 1),
        "speech_request",
        {"text": "Моя цель — тролль.", "session": dict(SESSION), "correlation": "r-1"},
    )
    assert spoken_calls(p) == [
        {
            "type": "speak",
            "text": "Моя цель — тролль.",
            "turn": "turn-1",  # the ORIGINATING turn, never "ptt-new"
            "session": dict(SESSION),
        }
    ]


def test_r3_foreign_correlation_token_is_dropped(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame(event_id="r-1"))
    p.handle(("memory", 1), "answer", "Текст.")
    p.audio.control.reset_mock()
    p.handle(
        ("memory", 1),
        "speech_request",
        {"text": "Текст.", "session": dict(SESSION), "correlation": "другой-токен"},
    )
    assert spoken_calls(p) == []


def test_r3_terminal_events_kill_pending_speech(send_ok):
    p = panel()
    assert p.forward_game_event(game_frame(event_id="r-1"))
    p.handle(("memory", 1), "error", "generation_failed")
    p.audio.control.reset_mock()
    p.handle(
        ("memory", 1),
        "speech_request",
        {"text": "Текст.", "session": dict(SESSION), "correlation": "r-1"},
    )
    assert spoken_calls(p) == []


def test_r3_legacy_uncorrelated_producer_still_works(send_ok):
    # Non-react speech requests (no token, no suppressed answer) keep the
    # current-turn behaviour so the existing audio startup path is unchanged.
    p = panel()
    p.turn = "voice-utterance"
    p.audio.control.reset_mock()
    p.handle(
        ("memory", 1),
        "speech_request",
        {"text": "Привет, путник", "session": dict(SESSION)},
    )
    assert spoken_calls(p)[0]["turn"] == "voice-utterance"


def test_r3_child_echoes_the_correlation_token(tmp_path, monkeypatch):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current_details.side_effect = [(("world", 7, "npc"), "ctx", {}, False)] * 6
    dialogue = PersistentDialogue(homes, identity, bridge, None)

    monkeypatch.setattr(
        PersistentDialogue,
        "_ask",
        lambda self, text, event_digest=None: "Ответ",
    )
    dialogue.react(
        "COMBAT_ENDED",
        digest=[],
        event={
            "event_id": "e-1",
            "observed_at_utc": now_utc(),
            "world_uid": "world",
            "session_epoch": 7,
            "companion_id": "npc",
        },
        correlation="e-1",
    )
    assert dialogue.last_speech_correlation == "e-1"
    # A normal player turn clears the boundary token at the input boundary.
    dialogue.ask("обычный вопрос")
    assert dialogue.last_speech_correlation is None


# --- R4: health numbers WITH assertion semantics -----------------------------


@pytest.mark.parametrize(
    "text",
    [
        "У меня не 40 здоровья.",
        "У меня больше 40 здоровья.",
        "У меня меньше 40 здоровья.",
        "У меня 40 здоровья и 999 максимального здоровья.",
    ],
)
def test_r4_residual_health_assertions_reject(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


@pytest.mark.parametrize(
    "text",
    ["У меня 40 здоровья.", "У меня 40 из 100 здоровья.", "У меня 40% здоровья."],
)
def test_r4_fully_supported_health_claims_still_accept(text):
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.ACCEPTED
    assert r.spoken


def test_r4_connected_correct_values_accept():
    text = "У меня 40 здоровья и 100 максимального здоровья."
    assert not has_unverified_state_claim(text, COMBAT_FACTS)


# --- R5: uncertainty scope across "и" ----------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Ты ранен и я не могу помочь.",
        "Сейчас ты ранен и мне неизвестно, где враг.",
        "Не знаю где враг и ты ранен.",
    ],
)
def test_r5_coordinated_player_assertions_reject(text):
    assert has_unverified_player_claim(text)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


@pytest.mark.parametrize(
    "text",
    [
        "Скажи, где враг и сколько у него звёзд?",
        "Не знаю, ранен ли ты и цел ли я.",
    ],
)
def test_r5_genuine_embedded_questions_preserved(text):
    assert not has_unverified_player_claim(text)


# --- R6: no positive-perception whitelist ------------------------------------


def test_r6_restrictive_positive_perception_is_still_a_claim():
    text = "Я вижу только врага за горой."
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_r6_mixed_perception_clauses_reject():
    text = "Не вижу игрока, но вижу только тролля."
    assert has_unverified_state_claim(text, COMBAT_FACTS)


# --- R7: a lost/replaced target invalidates the queued warning ---------------


def rendered_dialogue(tmp_path, combats):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current_details.side_effect = [
        (
            ("world", 7, "npc"),
            "ctx",
            {"telemetry": {"combat": combat}},
            True,
        )
        for combat in combats
    ]
    return PersistentDialogue(homes, identity, bridge, None)


def target_event(**over):
    event = {
        "event_id": "e-troll",
        "observed_at_utc": now_utc(),
        "world_uid": "world",
        "session_epoch": 7,
        "companion_id": "npc",
        "capture_generation": 1,
        "captured_at_utc": now_utc(),
    }
    event.update(over)
    return event


TROLL_DETAILS = {"target_name": "Тролль", "species_id": "troll"}


def test_r7_target_loss_invalidates_queued_warning(tmp_path):
    d = rendered_dialogue(tmp_path, [{"has_target": False}] * 3)
    with pytest.raises(HomeError, match="event_target_lost"):
        d.react_rendered(target_event(), dict(TROLL_DETAILS))
    assert d.target_warning_guard is None


def test_r7_replaced_target_invalidates_queued_warning(tmp_path):
    d = rendered_dialogue(tmp_path, [{"has_target": True, "target_name": "Никс"}] * 3)
    with pytest.raises(HomeError, match="event_target_mismatch"):
        d.react_rendered(target_event(), dict(TROLL_DETAILS))
    # A species swap that keeps a known name is still caught by species id.
    d2 = rendered_dialogue(
        tmp_path, [{"has_target": True, "target_name": "Грейлинг"}] * 3
    )
    with pytest.raises(HomeError, match="event_target_mismatch"):
        d2.react_rendered(target_event(), dict(TROLL_DETAILS))


def test_r7_line_is_regenerated_from_fresh_state(tmp_path):
    d = rendered_dialogue(tmp_path, [{"has_target": True, "target_name": "Тролль"}] * 3)
    answer = d.react_rendered(
        target_event(), dict(TROLL_DETAILS), correlation="e-troll"
    )
    assert answer == "Моя цель — тролль. Количество звёзд мне не передано."
    assert d.target_warning_guard == "тролль"
    assert d.last_speech_correlation == "e-troll"


def test_r7_producer_text_is_never_echoed(tmp_path):
    # Even a fresh snapshot with a DIFFERENT catalog species must not speak
    # the producer's Troll claim; it regenerates the current-state line.
    d2 = rendered_dialogue(tmp_path, [{"has_target": True, "target_name": "Neck"}] * 3)
    answer = d2.react_rendered(
        target_event(),
        {"target_name": "Neck", "species_id": "neck"},
        correlation="e-t",
    )
    assert "тролль" not in answer
    assert answer == "Моя цель — никс. Количество звёзд мне не передано."


def test_r7_speech_proxy_rechecks_the_target_before_speaking(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    d.last_speech_result = None
    events = []

    def sink(name, payload):
        events.append((name, payload))

    speaker = remote_speech.RemoteSpeech(tmp_path, d, sink)
    speaker.enabled = True
    # Target replaced between child validation and the speech boundary.
    d.target_warning_guard = "тролль"
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {"telemetry": {"combat": {"has_target": True, "target_name": "Никс"}}},
        True,
    )
    events.clear()
    speaker.speak("Моя цель — тролль. Количество звёзд мне не передано.", "e-t")
    # The line never reaches speech; the explicit negative outcome lets the
    # GUI resolve the reaction as NOT delivered (AUDIT-CODEX F1).
    assert [name for name, _ in events] == ["speech_outcome"]
    assert events[0][1]["result"] == "revalidated"
    assert d.target_warning_guard is None
    # The same line with the target still matching is spoken with its token.
    d.target_warning_guard = "тролль"
    d.bridge.current_details.return_value = (
        ("test-world", 12, "test-npc"),
        "",
        {"telemetry": {"combat": {"has_target": True, "target_name": "Тролль"}}},
        True,
    )
    events.clear()
    speaker.speak("Моя цель — тролль. Количество звёзд мне не передано.", "e-t")
    requests = [v for name, v in events if name == "speech_request"]
    assert requests and requests[0]["correlation"] == "e-t"
