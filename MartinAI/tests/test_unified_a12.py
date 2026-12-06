"""A12 live policy and owned transport regression tests without game/audio/network."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import remote_speech, unified_gui
from martin_ai.unified_process import UnifiedProcess
from martin_integration.catalog import ENTRIES
from martin_live.live_policy import LivePolicy
from martin_live.voice_worker import Backend, Worker, identity

SESSION = {"world_uid": "test-world", "session_epoch": "12", "companion_id": "test-npc"}


def policy():
    p = LivePolicy()
    p.bind(SESSION)
    p.commands = True
    p.memory = "ready"
    return p


def result(text, uid="u-test"):
    return SimpleNamespace(text=text, path=Path(uid), language="ru")


@pytest.mark.parametrize("entry", ENTRIES)
def test_all_seven_commands_ignore_busy_memory(entry):
    p = policy()
    p.memory = "busy"
    captured = p.begin()
    out = p.route(result(entry.phrases[0]), captured)
    assert out["route"] == "command_candidate"
    assert out["intent"] == entry.command_id
    assert p.turn is None


def test_disabled_command_never_dialogue():
    p = policy()
    p.commands = False
    out = p.route(result("мартин за мной"), p.begin())
    assert out["route"] == "blocked"
    assert out["reason"] == "command_channel_disabled"


def test_dialogue_recorded_while_busy_never_sent_later():
    p = policy()
    p.memory = "busy"
    captured = p.begin()
    p.memory = "ready"
    assert (
        p.route(result("Мартин расскажи о лесе"), captured)["reason"] == "memory_busy"
    )
    assert p.turn is None


def test_ptt_invalidates_old_model_speech_and_old_stt():
    p = policy()
    captured = p.begin()
    assert (
        p.route(result("Мартин расскажи о лесе"), captured)["route"]
        == "dialogue_candidate"
    )
    assert p.speech_valid("u-test", SESSION)
    p.begin()
    assert not p.speech_valid("u-test", SESSION)
    assert (
        p.route(result("мартин за мной", "u-late"), captured)["reason"]
        == "stale_generation"
    )


def test_new_binding_disables_commands_and_rejects_old_recording():
    p = policy()
    captured = p.begin()
    p.bind(dict(SESSION, companion_id="other-npc"))
    assert not p.commands
    assert not p.command_valid(captured[0], SESSION)
    assert p.route(result("мартин за мной"), captured)["reason"] == "session_mismatch"


def test_router_replay_does_not_allow_a_second_dispatch():
    p = policy()
    captured = p.begin()
    assert p.route(result("мартин за мной"), captured)["route"] == "command_candidate"
    assert p.route(result("мартин за мной"), captured)["reason"] == "duplicate"


@pytest.mark.parametrize("language", ["de", "en", None])
def test_non_ru_cannot_dispatch(language):
    p = policy()
    r = result("мартин за мной")
    r.language = language
    assert p.route(r, p.begin())["route"] == "rejected"


def client():
    health = {
        "transport": "ready",
        "game_session": "active",
        "world_uid": "test-world",
        "session_epoch": 12,
    }
    state = dict(
        health,
        stale=False,
        binding={"status": "bound", "companion_id": "test-npc"},
        companion={"alive": True},
        observed_at_utc=datetime.now(UTC).isoformat(),
    )
    return Mock(health=Mock(return_value=health), state=Mock(return_value=state))


def test_fresh_guard_includes_world_epoch_and_npc():
    assert identity(client()) == SESSION


@pytest.mark.parametrize(
    "change", ["stale", "world", "epoch", "dead", "unbound", "missing_npc", "expired"]
)
def test_fresh_guard_fails_closed(change):
    c = client()
    state = c.state.return_value
    if change == "stale":
        state["stale"] = True
    elif change == "world":
        state["world_uid"] = "other-world"
    elif change == "epoch":
        state["session_epoch"] = 13
    elif change == "dead":
        state["companion"]["alive"] = False
    elif change == "unbound":
        state["binding"]["status"] = "none"
    elif change == "missing_npc":
        state["binding"].pop("companion_id")
    else:
        state["observed_at_utc"] = (
            datetime.now(UTC) - timedelta(seconds=10)
        ).isoformat()
    with pytest.raises((ValueError, KeyError)):
        identity(c)


def test_backend_has_one_lazy_load_for_both_confirmation_and_dialogue():
    synth = Mock()
    backend = Backend(synth)
    backend.load()
    backend.synthesize("ответ", "ru")
    backend.synthesize("подтверждение", "ru")
    assert synth.load.call_count == 1
    assert synth.synthesize.call_count == 2


def test_off_is_cooperative_and_does_not_close_audio_owner():
    owner = UnifiedProcess(Mock(), "test-token", 8765)
    assert owner.start({"name": "test", "hostapi": "test", "channels": 1})
    assert not owner.start({"name": "test", "hostapi": "test", "channels": 1})
    owner.stop()
    assert not owner.closed.is_set()
    assert owner.stopping.is_set()
    assert [owner.controls.get_nowait()["type"] for _ in range(2)] == [
        "mic_on",
        "mic_off",
    ]
    owner.shutdown()
    assert not owner.start({"name": "test", "hostapi": "test", "channels": 1})


def test_worker_controls_never_dispatch_model_text():
    worker = Worker.__new__(Worker)
    worker.policy = policy()
    worker.player = Mock()
    with pytest.raises(ValueError, match="unknown_control"):
        worker.control({"type": "command", "text": "мартин за мной"})


def test_proxy_uses_verified_binding_and_never_creates_a_player(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_speech, "state_root", lambda project: tmp_path)
    d = Mock()
    d.identity = SimpleNamespace(world_uid="test-world", companion_id="test-npc")
    d.load.return_value = {"epoch": 12}
    d.bridge.current.return_value = (("test-world", 12, "test-npc"), "")
    events = Mock()
    speaker = remote_speech.RemoteSpeech(tmp_path, d, events)
    speaker.speak("Привет, путник")
    events.assert_any_call("speech_binding", SESSION)
    events.assert_any_call(
        "speech_request", {"text": "Привет, путник", "session": SESSION}
    )
    speaker.command("/speech off")
    events.reset_mock()
    speaker.speak("Нет звука")
    # Speech intentionally off: an explicit outcome is reported (the GUI can
    # resolve the reaction), but nothing is ever sent to the speech pipeline.
    events.assert_called_once_with(
        "speech_outcome", {"correlation": None, "result": "disabled"}
    )
    assert not [c for c in events.call_args_list if c.args[0] == "speech_request"]
    speaker.enabled = True
    d.bridge.current.return_value = (("test-world", 13, "test-npc"), "")
    events.reset_mock()
    speaker.speak("Устаревший ответ")
    events.assert_called_once_with(
        "speech_outcome", {"correlation": None, "result": "stale_session"}
    )
    assert not [c for c in events.call_args_list if c.args[0] == "speech_request"]


def test_gui_memory_factory_enables_only_remote_speech():
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    memory = panel.process_factory("memory", Mock())
    assert memory.environment == {
        "MARTIN_A12_REMOTE_SPEECH": "1",
        "MARTIN_PERSONA_PROFILE": "persona",
    }


def test_text_turn_never_uses_command_submit(monkeypatch):
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.closing = panel.restarting = False
    panel.mode = "dialogue"
    panel.admitted = None
    panel.audio = Mock()
    panel.sync_audio = Mock()
    monkeypatch.setattr(unified_gui.dialogue_gui.Panel, "send", lambda self, text: True)
    assert panel.send("мартин за мной")
    frame = panel.audio.control.call_args.args[0]
    assert frame["type"] == "turn"
    assert "text" not in frame and "command" not in frame


def test_enabling_commands_after_capture_does_not_reauthorize_old_audio():
    p = policy()
    p.commands = False
    captured = p.begin()
    p.commands = True
    out = p.route(result("мартин за мной"), captured)
    assert out["route"] == "blocked"
    assert out["reason"] == "command_channel_disabled"


def test_owned_dispatch_has_an_additional_gate_before_post(monkeypatch):
    import sys
    import threading
    import types

    calls = []

    class RawClient:
        def __init__(self, *args, **kwargs):
            pass

        def _request(self, method, path, **kwargs):
            calls.append((method, path))
            return {"ok": True}

    class NativeDispatcher:
        def _dispatch(self, job):
            calls.append(job.utterance)

    package = types.ModuleType("martin_voice")
    arbiter = types.ModuleType("martin_voice.playback_arbiter")
    package.playback_arbiter = arbiter
    monkeypatch.setitem(sys.modules, "martin_voice", package)
    monkeypatch.setitem(sys.modules, "martin_voice.playback_arbiter", arbiter)
    w = Worker.__new__(Worker)
    w.runtime = SimpleNamespace(PttController=Mock(), WavRecorder=Mock())
    w.dispatch = SimpleNamespace(
        BridgeClient=RawClient,
        CommandDispatcher=NativeDispatcher,
        MartinAIError=RuntimeError,
    )
    w.player = Mock()
    w.backend = Mock()
    w.context = threading.local()
    w.policy = policy()
    w.pending_commands = {}
    w.context.generation = w.policy.generation
    w.context.expected = dict(SESSION)
    w.fresh = Mock(return_value=True)
    w.install()
    client = w.dispatch.BridgeClient()
    assert client._request("POST", "/v1/commands") == {"ok": True}
    assert calls == [("POST", "/v1/commands")]
    w.policy.commands = False
    with pytest.raises(RuntimeError):
        client._request("POST", "/v1/commands")
    assert len(calls) == 1
    w.policy.commands = True
    w.fresh.return_value = False
    with pytest.raises(RuntimeError):
        client._request("POST", "/v1/commands")
    assert len(calls) == 1
    w.fresh.return_value = True
    w.policy.invalidate()
    with pytest.raises(RuntimeError):
        client._request("POST", "/v1/commands")
    assert len(calls) == 1


def test_mic_start_failure_always_reports_released_state():
    w = Worker.__new__(Worker)
    w.mic = Mock(side_effect=ValueError("missing_microphone"))
    w.emit = Mock()
    w.mic_run({}, "baseline")
    assert [call.args[0] for call in w.emit.call_args_list] == [
        "recording_error",
        "mic_off",
    ]


def test_failed_tts_load_is_not_retried_on_helper_threads():
    synth = Mock()
    synth.load.side_effect = RuntimeError("model_unavailable")
    backend = Backend(synth)
    with pytest.raises(RuntimeError):
        backend.load()
    with pytest.raises(RuntimeError):
        backend.load()
    assert synth.load.call_count == 1
