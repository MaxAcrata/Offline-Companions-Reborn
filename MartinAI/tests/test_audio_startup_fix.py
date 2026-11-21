"""Regression across actual chosen worker script and first-voice protocol."""

import contextlib
import hashlib
import io
import queue
import runpy
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_panel_a132 import panel
from test_unified_a12 import SESSION, result

from martin_ai import speech_styles, unified_gui
from martin_ai.voice_dialogue import VoiceAdmission, accept_memory_event
from martin_live import silero
from martin_live.live_policy import LivePolicy
from martin_live.voice_worker import Worker


@pytest.mark.parametrize("profile", speech_styles.PROFILES)
def test_actual_live_adapter_script_accepts_its_generated_payload(
    tmp_path, monkeypatch, profile
):
    python, model_path = silero.runtime_paths(tmp_path)
    python.parent.mkdir(parents=True)
    python.touch()
    model_path.write_bytes(b"test-model-not-executed")
    sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    monkeypatch.setattr(silero, "MODEL_SHA256", sha)
    process = Mock()
    process.stdout = io.StringIO('{"ready":true}\n')
    process.stdin = io.StringIO()
    process.poll.return_value = None
    popen = Mock(return_value=process)
    monkeypatch.setattr(silero.subprocess, "Popen", popen)
    adapter = silero.SileroSynthesizer(tmp_path, speaker="xenia", profile=profile)
    adapter.load()
    try:
        adapter._receive = Mock(return_value={"pcm": "AAA=", "samplerate": 48000})
        adapter.synthesize("Привет & мир", "ru")
        payload = process.stdin.getvalue()
        script = popen.call_args.args[0][3]
    finally:
        adapter.close()

    # Execute the actual script selected by the native adapter, with a fake
    # tensor/model. The stale text-only script rejects styled payloads here.
    class Tensor:
        def detach(self):
            return self

        def cpu(self):
            return self

        def flatten(self):
            return self

        def numel(self):
            return 1

        def clamp(self, *args):
            return self

        def __mul__(self, other):
            return self

        def to(self, *args):
            return self

        def numpy(self):
            return self

        def astype(self, *args):
            return self

        def tobytes(self):
            return b"\x00\x00"

    model = Mock()
    model.apply_tts.return_value = Tensor()
    importer = Mock()
    importer.load_pickle.return_value = model
    torch = SimpleNamespace(
        set_num_threads=Mock(),
        package=SimpleNamespace(PackageImporter=Mock(return_value=importer)),
        device=lambda _: "cpu",
        int16=object(),
        inference_mode=contextlib.nullcontext,
        isfinite=lambda _: SimpleNamespace(all=lambda: True),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    functions = runpy.run_path(script)
    events = []
    functions["run"].__globals__["emit"] = events.append
    functions["run"](model_path, sha, "xenia")
    assert events[0] == {"ready": True}
    assert "pcm" in events[-1] and "error" not in events[-1]
    key = "text" if profile == "neutral" else "ssml_text"
    assert key in model.apply_tts.call_args.kwargs


@pytest.mark.parametrize("worker_ready_first", [True, False])
def test_first_voice_turn_needs_no_typed_priming(monkeypatch, worker_ready_first):
    p = panel()
    p.mode = "starting"
    p.generation = 1
    p.binding = p.turn = p.admitted = None
    p.last_status = None
    p.quality_profile = "baseline"
    p.error_code = ""
    p.admission = VoiceAdmission()
    p.phase_history = []
    p.history_text = Mock()
    p.memory = Mock()
    p.memory.send.return_value = True
    p.audio.stopping = threading.Event()
    p.voice = p.audio
    worker = Worker.__new__(Worker)
    worker.policy = LivePolicy()
    worker.player = Mock()
    worker.speech_enabled = True
    worker.speech_queue = queue.Queue(maxsize=1)
    p.audio.control.side_effect = lambda frame: (worker.control(frame), True)[1]

    def ready():
        p.handle(("audio", 1), "voice", {"stage": "worker_ready"})

    if worker_ready_first:
        ready()
    p.handle(("memory", 1), "speech_binding", SESSION)
    p.handle(("memory", 1), "prompt", "dialogue")
    if not worker_ready_first:
        ready()
    assert p.mode == "dialogue"
    # Fault injection: cached GUI status is ready, but startup consumer lost it.
    worker.policy.memory = "unavailable"
    monkeypatch.setattr(unified_gui.dialogue_gui.Panel, "on", lambda self: None)
    p.on()
    assert worker.policy.memory == "ready"
    p.handle(("audio", 1), "stt_ready", None)
    captured = worker.policy.begin()
    p.handle(("audio", 1), "voice", {"stage": "recording_started"})
    p.handle(("audio", 1), "voice", {"stage": "recorded", "utterance": "first-voice"})
    decision = worker.policy.route(result("Привет как дела", "first-voice"), captured)
    assert decision["route"] == "dialogue_candidate"
    p.handle(
        ("audio", 1),
        "voice",
        {"stage": "dialogue", "text": "Привет как дела", "utterance": "first-voice"},
    )
    p.memory.send.assert_called_once_with("Привет как дела")
    p.handle(
        ("memory", 1), "speech_request", {"text": "Привет, путник", "session": SESSION}
    )
    text, turn, session = worker.speech_queue.get_nowait()
    assert (text, turn, session) == ("Привет, путник", "first-voice", SESSION)


@pytest.mark.parametrize("source,generation_ms", [("model", 30.0), ("bridge", None)])
def test_timing_frames_cross_memory_transport(source, generation_ms):
    assert accept_memory_event(
        {
            "kind": "turn_metrics",
            "value": {
                "source": source,
                "total_ms": 55.0,
                "generation_ms": generation_ms,
            },
        }
    )


@pytest.mark.parametrize("bad", [True, float("nan"), -1, "fake-secret", {}])
def test_malformed_timing_frames_are_rejected(bad):
    assert not accept_memory_event(
        {
            "kind": "turn_metrics",
            "value": {
                "source": "model",
                "total_ms": bad,
                "generation_ms": 3,
            },
        }
    )


def test_reconnect_replaces_failed_audio_owner(monkeypatch):
    p = panel()
    p.speech_state = "error"
    p.restart_audio = False
    monkeypatch.setattr(unified_gui.dialogue_gui.Panel, "reconnect", lambda self: None)
    p.reconnect()
    assert p.restart_audio
    p.audio.shutdown.assert_called_once_with(expected=True)


@pytest.mark.parametrize("source", [[], {}, None, "secret text"])
def test_invalid_metric_source_is_not_forwarded(source):
    assert not accept_memory_event(
        {
            "kind": "turn_metrics",
            "value": {
                "source": source,
                "total_ms": 3.0,
                "generation_ms": None,
            },
        }
    )
