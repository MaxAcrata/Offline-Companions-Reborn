"""RU STT metrics and an opt-in noise candidate; no game or model routing."""

from __future__ import annotations

import math
import sys
import time
import wave
from array import array
from dataclasses import replace
from pathlib import Path

from .state_policy import HomeError, read_json
from .state_store import STATE_NAME, atomic_json

PROFILES = {"baseline": "Обычный RU", "noise": "Шум RU (проверка)"}
MIN_AUDIO_S = 0.30


def profile_path(project):
    return project / STATE_NAME / "stt-profile.json"


def load_profile(path):
    if not path.exists():
        return "baseline"
    data = read_json(path)
    if (
        set(data) != {"schema_version", "profile"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or not isinstance(data["profile"], str)
        or data["profile"] not in PROFILES
    ):
        raise HomeError("invalid_stt_profile")
    return data["profile"]


def save_profile(path, name):
    if not isinstance(name, str) or name not in PROFILES:
        raise HomeError("invalid_stt_profile")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"schema_version": 1, "profile": name})


def options_for(name):
    if not isinstance(name, str) or name not in PROFILES:
        raise HomeError("invalid_stt_profile")
    if name == "baseline":
        return {}
    return {
        "vad_filter": True,
        "vad_parameters": {
            "threshold": 0.6,
            "min_speech_duration_ms": 200,
            "min_silence_duration_ms": 350,
            "speech_pad_ms": 250,
        },
    }


def finite(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def segment_metrics(segments, info):
    weighted, weights, no_speech, compression = [], [], [], []
    for segment in segments:
        start, end = (
            finite(getattr(segment, "start", None)),
            finite(getattr(segment, "end", None)),
        )
        weight = (
            max(0.01, end - start) if start is not None and end is not None else 1.0
        )
        probability = finite(getattr(segment, "avg_logprob", None))
        weighted.append(None if probability is None else probability * weight)
        weights.append(weight)
        no_speech.append(finite(getattr(segment, "no_speech_prob", None)))
        compression.append(finite(getattr(segment, "compression_ratio", None)))

    def complete_max(values):
        return max(values) if values and all(v is not None for v in values) else None

    return {
        "avg_logprob": sum(weighted) / sum(weights)
        if weighted and all(v is not None for v in weighted)
        else None,
        "max_no_speech_prob": complete_max(no_speech),
        "max_compression_ratio": complete_max(compression),
        "duration_after_vad_s": finite(getattr(info, "duration_after_vad", None)),
        "segment_count": len(segments),
    }


def audio_metrics(path):
    count = clipped = square_sum = peak = 0
    with wave.open(str(path), "rb") as source:
        while data := source.readframes(4096):
            values = array("h")
            values.frombytes(data)
            if sys.byteorder != "little":
                values.byteswap()
            count += len(values)
            for value in values:
                absolute = abs(value)
                peak = max(peak, absolute)
                clipped += absolute >= 32760
                square_sum += value * value
    rms = math.sqrt(square_sum / count) if count else 0.0
    return {
        "rms_dbfs": round(20 * math.log10(rms / 32768), 2) if rms else -120.0,
        "peak_dbfs": round(20 * math.log10(peak / 32768), 2) if peak else -120.0,
        "clipping_ratio": round(clipped / count, 6) if count else 0.0,
    }


def decision(profile, duration, text, metrics):
    options_for(profile)
    if not text.strip():
        return "reject", "no_speech"
    if profile == "baseline":
        return "accept", "baseline"
    if duration < MIN_AUDIO_S:
        return "reject", "too_short"
    after = metrics.get("duration_after_vad_s")
    if after is not None and after < 0.25:
        return "reject", "no_speech"
    avg, silence, compression = (
        metrics.get(k)
        for k in ("avg_logprob", "max_no_speech_prob", "max_compression_ratio")
    )
    if any(v is None for v in (avg, silence, compression)):
        return "reject", "metrics_unavailable"
    if avg < -1.0:
        return "reject", "low_probability"
    if silence > 0.6 and avg < -0.5:
        return "reject", "speech_ambiguous"
    if compression > 2.4:
        return "reject", "repetitive"
    return "accept", "quality_passed"


class ModelTap:
    def __init__(self, model, profile):
        self.model, self.profile = model, profile
        self.metrics = {}

    def transcribe(self, audio, **kwargs):
        kwargs.update(options_for(self.profile))
        segments, info = self.model.transcribe(audio, **kwargs)
        segments = list(segments)
        self.metrics = segment_metrics(segments, info)
        return iter(segments), info


class RussianTranscriber:
    """Reuse original validation/load/transcribe and retain its result/error types."""

    def __init__(
        self,
        base_class,
        validator,
        result_type,
        profile,
        emit,
        *,
        model_factory=None,
        **kwargs,
    ):
        options_for(profile)
        self.profile, self.emit = profile, emit
        self.validator, self.result_type = validator, result_type
        self.tap = None
        self.last = {}
        self.last_text = ""

        def factory(*args, **model_kwargs):
            if model_factory is None:
                from faster_whisper import WhisperModel

                model = WhisperModel(*args, **model_kwargs)
            else:
                model = model_factory(*args, **model_kwargs)
            self.tap = ModelTap(model, profile)
            return self.tap

        kwargs.update(language="ru", local_files_only=True, model_factory=factory)
        self.inner = base_class(**kwargs)

    @property
    def is_ready(self):
        return self.inner.is_ready

    @property
    def load_seconds(self):
        return self.inner.load_seconds

    def load(self):
        self.inner.load()

    def transcribe(self, wav_path):
        if not self.is_ready:
            return self.inner.transcribe(wav_path)
        path = Path(wav_path)
        started = time.monotonic()
        duration = self.validator(path)
        acoustic = audio_metrics(path)
        self.last_text = ""
        if self.profile == "noise" and duration < MIN_AUDIO_S:
            result = self.result_type(
                path=path,
                text="",
                language="ru",
                duration_s=duration,
                processing_s=0.0,
                empty=True,
            )
            metrics = {
                "avg_logprob": None,
                "max_no_speech_prob": None,
                "max_compression_ratio": None,
                "duration_after_vad_s": 0.0,
                "segment_count": 0,
            }
            accepted, reason = "reject", "too_short"
        else:
            result = self.inner.transcribe(path)
            self.last_text = result.text
            metrics = dict(self.tap.metrics)
            accepted, reason = decision(self.profile, duration, result.text, metrics)
        self.last = dict(
            metrics,
            **acoustic,
            profile=self.profile,
            decision=accepted,
            reason=reason,
            audio_ms=round(duration * 1000, 2),
            stt_ms=round(result.processing_s * 1000, 2),
            wall_ms=round((time.monotonic() - started) * 1000, 2),
        )
        self.emit("stt_quality", path.name, **self.last)
        return result if accepted == "accept" else replace(result, text="", empty=True)
