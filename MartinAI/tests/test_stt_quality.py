import json
import wave
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import stt_quality as q
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.chasm_memory_store import atomic_json


def segment(**kwargs):
    fields = dict(
        text="Мартин, привет",
        start=0.0,
        end=1.0,
        avg_logprob=-0.2,
        no_speech_prob=0.05,
        compression_ratio=1.1,
    )
    fields.update(kwargs)
    return SimpleNamespace(**fields)


def wav(path, duration=1.0, value=0):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(
            int(value).to_bytes(2, "little", signed=True) * int(16000 * duration)
        )
    return path


def test_noise_vad_is_opt_in_and_default_profile_is_unchanged(tmp_path):
    path = tmp_path / "profile.json"
    assert q.load_profile(path) == "baseline"
    assert not path.exists()
    assert q.options_for("baseline") == {}
    q.save_profile(path, "noise")
    assert q.load_profile(path) == "noise"
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")
    options = q.options_for("noise")
    assert options["vad_filter"] is True
    options["vad_parameters"]["threshold"] = 99
    assert q.options_for("noise")["vad_parameters"]["threshold"] == 0.6


@pytest.mark.parametrize("value", [True, "de", {}, None])
def test_invalid_profiles_never_reset_config(tmp_path, value):
    path = tmp_path / "profile.json"
    atomic_json(path, {"schema_version": 1, "profile": value})
    before = path.read_bytes()
    with pytest.raises(HomeError):
        q.load_profile(path)
    assert path.read_bytes() == before


def test_model_tap_retains_exact_baseline_decode_arguments_and_collects_metrics():
    segments = [segment(), segment(start=1, end=3, avg_logprob=-0.5)]
    model = Mock()
    model.transcribe.return_value = (
        iter(segments),
        SimpleNamespace(duration_after_vad=3.0),
    )
    tap = q.ModelTap(model, "baseline")
    result, info = tap.transcribe(
        "file.wav", language="ru", temperature=0, condition_on_previous_text=False
    )
    model.transcribe.assert_called_once_with(
        "file.wav", language="ru", temperature=0, condition_on_previous_text=False
    )
    assert list(result) == segments
    assert tap.metrics["avg_logprob"] == pytest.approx(-0.4)
    assert tap.metrics["segment_count"] == 2
    assert tap.metrics["duration_after_vad_s"] == 3.0


def test_noise_profile_injects_vad_without_language_prompt_or_model_change():
    model = Mock()
    model.transcribe.return_value = (iter([]), SimpleNamespace(duration_after_vad=0))
    q.ModelTap(model, "noise").transcribe("x.wav", language="ru", temperature=0)
    options = model.transcribe.call_args.kwargs
    assert options["language"] == "ru" and options["temperature"] == 0
    assert options["vad_filter"]
    assert "initial_prompt" not in options


@pytest.mark.parametrize(
    "fields,reason",
    [
        ({"avg_logprob": -1.2}, "low_probability"),
        ({"avg_logprob": -0.7, "max_no_speech_prob": 0.9}, "speech_ambiguous"),
        ({"max_compression_ratio": 3.0}, "repetitive"),
        ({"avg_logprob": None}, "metrics_unavailable"),
        ({"duration_after_vad_s": 0.1}, "no_speech"),
    ],
)
def test_noise_decisions_use_raw_segment_metrics_not_language_probability(
    fields, reason
):
    metrics = dict(
        avg_logprob=-0.2,
        max_no_speech_prob=0.1,
        max_compression_ratio=1.1,
        duration_after_vad_s=1.0,
    )
    metrics.update(fields)
    assert q.decision("noise", 1, "Мартин, привет", metrics) == ("reject", reason)
    assert q.decision("baseline", 1, "Мартин, привет", metrics)[0] == "accept"


def test_non_finite_metrics_do_not_emit_nan_json():
    metrics = q.segment_metrics(
        [segment(avg_logprob=float("nan"), no_speech_prob=float("inf"))], None
    )
    assert metrics["avg_logprob"] is None
    assert metrics["max_no_speech_prob"] is None
    json.dumps(metrics, allow_nan=False)
    assert q.finite(True) is None


def test_audio_silence_and_clipping_are_metrics_not_fixed_loudness_gate(tmp_path):
    silent = q.audio_metrics(wav(tmp_path / "silence.wav"))
    clipped = q.audio_metrics(wav(tmp_path / "clipped.wav", value=32767))
    assert silent["rms_dbfs"] == -120.0
    assert clipped["clipping_ratio"] == 1.0
    metrics = dict(
        avg_logprob=-0.2,
        max_no_speech_prob=0.1,
        max_compression_ratio=1,
        duration_after_vad_s=1.0,
        **silent,
    )
    assert q.decision("noise", 1, "Мартин, привет", metrics)[0] == "accept"


@dataclass
class Result:
    path: Path
    text: str
    language: str
    duration_s: float
    processing_s: float
    empty: bool


class Base:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.is_ready = False
        self.load_seconds = 0.01

    def load(self):
        self.model = self.kwargs["model_factory"](
            "small", device="cpu", compute_type="int8", local_files_only=True
        )
        self.is_ready = True

    def transcribe(self, path):
        segments, info = self.model.transcribe(
            str(path), language="ru", temperature=0, condition_on_previous_text=False
        )
        text = "".join(s.text for s in segments)
        return Result(path, text, info.language, 1.0, 0.01, not text)


def wrapped(profile, model, emit, validator=lambda _: 1.0):
    return q.RussianTranscriber(
        Base, validator, Result, profile, emit, model_factory=lambda *a, **k: model
    )


def test_wrapper_preserves_baseline_result_and_loads_one_model(tmp_path):
    model = Mock()
    model.transcribe.return_value = (
        [segment()],
        SimpleNamespace(language="ru", duration_after_vad=1),
    )
    events = Mock()
    transcriber = wrapped("baseline", model, events)
    transcriber.load()
    result = transcriber.transcribe(wav(tmp_path / "x.wav"))
    assert result.text == "Мартин, привет" and not result.empty
    assert transcriber.inner.kwargs["local_files_only"] is True
    assert transcriber.inner.kwargs["language"] == "ru"
    event = events.call_args
    assert event.args == ("stt_quality", "x.wav")
    assert event.kwargs["decision"] == "accept"
    assert "text" not in event.kwargs


def test_noise_rejection_prevents_recognized_text_from_being_forwarded(tmp_path):
    model = Mock()
    model.transcribe.return_value = (
        [segment(avg_logprob=-1.3)],
        SimpleNamespace(language="ru", duration_after_vad=1),
    )
    transcriber = wrapped("noise", model, Mock())
    transcriber.load()
    result = transcriber.transcribe(wav(tmp_path / "x.wav"))
    assert result.empty and result.text == ""
    assert transcriber.last_text == "Мартин, привет"
    assert transcriber.last["reason"] == "low_probability"


def test_short_noise_capture_does_not_call_model(tmp_path):
    model = Mock()
    transcriber = wrapped("noise", model, Mock(), validator=lambda _: 0.1)
    transcriber.load()
    result = transcriber.transcribe(wav(tmp_path / "tap.wav", duration=0.1))
    assert result.empty
    assert transcriber.last["reason"] == "too_short"
    model.transcribe.assert_not_called()


def test_original_wav_validation_runs_before_decoder(tmp_path):
    model = Mock()
    validator = Mock(side_effect=ValueError("invalid PCM"))
    transcriber = wrapped("noise", model, Mock(), validator)
    transcriber.load()
    with pytest.raises(ValueError):
        transcriber.transcribe(tmp_path / "invalid.wav")
    model.transcribe.assert_not_called()


def test_gui_profile_change_requires_off_and_does_not_restart_worker(
    tmp_path, monkeypatch
):
    from test_voice_dialogue import panel_without_tk

    from martin_ai import dialogue_gui

    monkeypatch.setattr(dialogue_gui, "PROJECT", tmp_path)
    (tmp_path / ".chasm-memory-a7").mkdir()
    panel = panel_without_tk()
    panel.quality_combo.current.return_value = 1
    panel.set_quality()
    assert q.load_profile(q.profile_path(tmp_path)) == "noise"
    panel.voice.active = True
    panel.quality_combo.current.return_value = 0
    panel.set_quality()
    assert q.load_profile(q.profile_path(tmp_path)) == "noise"
    panel.voice.stop.assert_not_called()


def test_gui_rejected_quality_does_not_send_or_duplicate_empty_notice():
    from test_voice_dialogue import panel_without_tk

    panel = panel_without_tk()
    panel.handle(
        1,
        "voice",
        {
            "stage": "stt_quality",
            "utterance": "noise.wav",
            "profile": "noise",
            "decision": "reject",
            "reason": "low_probability",
        },
    )
    panel.handle(1, "voice", {"stage": "recognition_empty", "utterance": "noise.wav"})
    panel.memory.send.assert_not_called()
    assert panel.stt_state == "ready"
    assert panel.say.call_count == 1
