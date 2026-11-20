"""Audio routing/lifecycle regressions use fake devices and streams only."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import audio_devices, unified_gui
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.unified_process import UnifiedProcess
from martin_live.audio_identity import (
    ObservedStream,
    opened_microphone,
    verified_player,
)

SAVED = {"name": "Test speakers", "hostapi": "DirectSound", "channels": 2}
MIC = {"name": "USB microphone", "hostapi": "MME", "channels": 1}


def device(index=3, name="Test speakers", api="DirectSound"):
    return {
        "name": name,
        "hostapi": api,
        "max_output_channels": 2,
        "index": index,
        "piper": True,
        "silero": True,
    }


def test_output_roundtrip_and_reindex_does_not_change_input(tmp_path):
    home = tmp_path / ".chasm-memory-a7"
    home.mkdir()
    mic = home / "voice-dialogue-settings.json"
    mic.write_text(json.dumps(MIC), encoding="utf-8")
    before = mic.read_bytes()
    audio_devices.save(tmp_path, SAVED)
    selected = audio_devices.resolve(audio_devices.load(tmp_path), [device(index=42)])
    assert selected["index"] == 42
    assert mic.read_bytes() == before
    assert "index" not in audio_devices.path_for(tmp_path).read_text(encoding="utf-8")
    assert not audio_devices.path_for(tmp_path).read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(
    "devices", [[], [device(api="WASAPI")], [device(), device(index=7)]]
)
def test_missing_changed_or_ambiguous_output_never_falls_back(devices):
    with pytest.raises(HomeError, match="output_device_unavailable"):
        audio_devices.resolve(SAVED, devices)


def test_system_default_is_an_explicit_persisted_choice(tmp_path):
    (tmp_path / ".chasm-memory-a7").mkdir()
    audio_devices.save(tmp_path, None)
    assert audio_devices.load(tmp_path) is None
    assert audio_devices.resolve(None, []) is None


def test_legacy_index_is_not_silently_mapped_to_another_device(tmp_path):
    with pytest.raises(HomeError, match="output_selection_required"):
        audio_devices.load(tmp_path, legacy_device=7)


@pytest.mark.parametrize(
    "value",
    [{}, dict(SAVED, channels=True), dict(SAVED, token="fake"), dict(SAVED, index=3)],
)
def test_invalid_output_selection_is_not_saved(tmp_path, value):
    with pytest.raises(HomeError):
        audio_devices.save(tmp_path, value)
    assert not audio_devices.path_for(tmp_path).exists()


@pytest.mark.parametrize(
    "kind,value",
    [
        ("stopped", 0),
        ("stt_ready", None),
        ("warning", "worker_unavailable"),
        ("voice", {"stage": "dialogue", "text": "should not send"}),
    ],
)
def test_old_audio_instance_cannot_mutate_new_panel(kind, value):
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.audio_generation = 2
    panel.stt_state = "ready"
    panel.show_error = Mock()
    panel.send = Mock()
    panel.handle(("audio", 1), kind, value)
    assert panel.stt_state == "ready"
    panel.show_error.assert_not_called()
    panel.send.assert_not_called()


def test_current_unexpected_worker_exit_is_reported():
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.audio_generation = 2
    panel.closing = panel.restart_audio = False
    panel.show_error = Mock()
    panel.handle(("audio", 2), "stopped", 1)
    panel.show_error.assert_called_once_with("audio_worker_failed")


def test_callback_captures_original_instance_generation():
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.audio_generation = 0
    panel.audio_port = 8765
    panel.emit = Mock()
    old = panel.create_audio(None)
    new = panel.create_audio(None)
    old.emit("stopped", 0)
    new.emit("stt_ready", None)
    assert panel.emit.call_args_list[0].args[0] == ("audio", 1)
    assert panel.emit.call_args_list[1].args[0] == ("audio", 2)


def test_mic_requests_have_distinct_ids_and_copy_selection():
    owner = UnifiedProcess(Mock(), None, 8765)
    original = dict(MIC)
    assert owner.start(original)
    first = owner.controls.get_nowait()
    original["name"] = "mutated"
    assert first["microphone"] == MIC
    owner.requested = False
    assert owner.start(MIC)
    second = owner.controls.get_nowait()
    assert (
        len(first["request_id"]) == 32 and first["request_id"] != second["request_id"]
    )


def fake_queries(name="Test speakers"):
    query = Mock(
        return_value={
            "name": name,
            "hostapi": 4,
            "max_output_channels": 2,
            "max_input_channels": 1,
        }
    )
    host = Mock(return_value={"name": "DirectSound"})
    return query, host


def test_opened_input_identity_comes_from_native_stream():
    recorder = SimpleNamespace(
        _stream=SimpleNamespace(_stream=SimpleNamespace(device=8))
    )
    query, host = fake_queries("USB microphone")
    result = opened_microphone(recorder, query, host)
    assert result == dict(MIC, hostapi="DirectSound")
    query.assert_called_once_with(8)


def test_verified_output_rejects_reused_index_before_open():
    base = Mock()
    query, host = fake_queries("Other speakers")

    class FakePlayer:
        _device = 3
        _open_stream = base

    cls = verified_player(FakePlayer, SAVED, query, host, Mock())
    with pytest.raises(ValueError, match="output_device_changed"):
        cls()._open_stream(48000, 1)
    base.assert_not_called()


def test_post_open_mismatch_closes_stream():
    stream = Mock(device=4)
    query, host = fake_queries()
    query.side_effect = [
        {"name": "Test speakers", "hostapi": 4, "max_output_channels": 2},
        {"name": "Other speakers", "hostapi": 4, "max_output_channels": 2},
    ]

    class FakePlayer:
        _device = 3

        def _open_stream(self, *args):
            return stream

    cls = verified_player(FakePlayer, SAVED, query, host, Mock())
    with pytest.raises(ValueError):
        cls()._open_stream(48000, 1)
    stream.close.assert_called_once()


def test_start_and_cancel_status_follow_actual_stream():
    stream = Mock()
    cancelled = threading.Event()
    started = Mock()
    closed = Mock()
    proxy = ObservedStream(stream, cancelled, started, closed)
    started.assert_not_called()
    proxy.start()
    started.assert_called_once()
    cancelled.set()
    proxy.abort()
    proxy.close()
    proxy.close()
    closed.assert_called_once_with("canceled")
    stream.close.assert_called_once()


def test_failed_start_never_claims_playing_or_completion():
    stream = Mock()
    stream.start.side_effect = RuntimeError("fake driver error")
    started = Mock()
    closed = Mock()
    proxy = ObservedStream(stream, None, started, closed)
    with pytest.raises(RuntimeError):
        proxy.start()
    proxy.close()
    started.assert_not_called()
    closed.assert_called_once_with("error")


def test_output_controls_build_in_hidden_gui_without_runtime():
    import gc
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.withdraw()
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.root = root
    row = ttk.Frame(root)
    row.pack()
    panel.on_button = ttk.Button(row)
    try:
        panel.build_output_controls()
        assert panel.output_combo.master.master == root
        assert str(panel.output_apply["text"]) == "Применить вывод"
    finally:
        root.destroy()
        del panel, row, root
        gc.collect()


def test_restart_wait_schedules_only_one_resume_and_never_double_starts(monkeypatch):
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.restart_audio = panel.restarting = True
    panel.closing = False
    panel.audio_restart_waiting = False
    panel.audio = Mock()
    panel.audio.thread.is_alive.return_value = True
    panel.root = SimpleNamespace(after=Mock())
    panel.secret = None
    panel.create_audio = Mock(return_value=Mock())
    panel.last_status = {}
    starts = []

    def start_parent(self):
        starts.append(True)
        self.restarting = False

    monkeypatch.setattr(unified_gui.dialogue_gui.Panel, "start_memory", start_parent)
    for _ in range(10):
        panel.start_memory()
    panel.root.after.assert_called_once()
    old_resume = panel.root.after.call_args.args[1]
    panel.audio.thread.is_alive.return_value = False
    panel.start_memory()
    assert len(starts) == 1
    old_resume()
    assert len(starts) == 1
    panel.create_audio.assert_called_once()


def test_output_selection_cannot_be_applied_while_mic_active(monkeypatch):
    panel = unified_gui.Panel.__new__(unified_gui.Panel)
    panel.engine_idle = Mock(return_value=False)
    save = Mock()
    monkeypatch.setattr(audio_devices, "save", save)
    panel.apply_output()
    save.assert_not_called()


def test_microphone_ack_must_match_both_request_and_opened_device():
    emit = Mock()
    owner = UnifiedProcess(emit, None, 8765)
    assert owner.start(MIC)
    request = owner.mic_request
    assert not owner.accept_microphone_event(
        {"stage": "microphone_opened", "request_id": "old", "microphone": MIC}
    )
    assert owner.opened_identity is None
    assert owner.accept_microphone_event(
        {"stage": "microphone_opened", "request_id": request, "microphone": MIC}
    )
    assert owner.opened_identity == MIC
    assert not owner.accept_microphone_event({"stage": "mic_off", "request_id": "old"})
    assert owner.active
    owner.stop()
    assert not owner.accept_microphone_event(
        {"stage": "microphone_opened", "request_id": request, "microphone": MIC}
    )
    assert owner.accept_microphone_event({"stage": "mic_off", "request_id": request})
    assert not owner.active and owner.opened_identity is None


def test_wrong_actual_microphone_requests_cooperative_stop():
    emit = Mock()
    owner = UnifiedProcess(emit, None, 8765)
    owner.start(MIC)
    owner.controls.get_nowait()
    frame = {
        "stage": "microphone_opened",
        "request_id": owner.mic_request,
        "microphone": dict(MIC, name="Other"),
    }
    assert not owner.accept_microphone_event(frame)
    assert owner.controls.get_nowait() == {"type": "mic_off"}
    assert owner.stopping.is_set()
    emit.assert_called_once_with("warning", "microphone_identity_mismatch")


def test_cleanup_failure_never_claims_microphone_is_off():
    from martin_live.voice_worker import Worker

    worker = Worker.__new__(Worker)
    worker.mic = Mock(side_effect=RuntimeError("microphone_release_failed"))
    worker.emit = Mock()
    worker.mic_run(MIC, "baseline", "fake-request")
    stages = [call.args[0] for call in worker.emit.call_args_list]
    assert "worker_error" in stages and "mic_off" not in stages


def test_nonzero_managed_runtime_result_is_not_silent_success():
    from martin_live.voice_worker import Worker

    worker = Worker.__new__(Worker)
    worker.runtime = SimpleNamespace(run_app=Mock(return_value=1))
    worker.cfg = Mock()
    with pytest.raises(RuntimeError, match="microphone_release_failed"):
        worker.run_mic_runtime()
