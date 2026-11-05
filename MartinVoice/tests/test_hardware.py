"""Тесты с реальным микрофоном. Запуск вручную: pytest -m hardware."""

from __future__ import annotations

import time
import wave
from pathlib import Path

import pytest

from martin_voice.audio_input import list_input_devices
from martin_voice.audio_storage import WavRecorder

pytestmark = pytest.mark.hardware


def test_real_input_devices_listed() -> None:
    devices = list_input_devices()
    assert len(devices) >= 1
    assert all(d.max_input_channels > 0 for d in devices)


def test_real_two_second_recording(tmp_path: Path) -> None:
    recorder = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
    )
    recorder.start()
    time.sleep(2.0)
    path = recorder.stop()
    assert path is not None and path.exists()
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnchannels() == 1
        assert wf.getnframes() > 1000  # ~2 с при 16 кГц


def test_real_piper_synthesize_russian() -> None:
    """Реальный голос Piper: синтез «Проверка» + фактические параметры WAV (У1/У2)."""
    from martin_voice.tts.piper_synth import PiperSynthesizer

    model_dir = Path(__file__).resolve().parent.parent / "models" / "piper"
    synth = PiperSynthesizer(
        model_dir=model_dir,
        voice="ru_RU-irina-medium",
        voice_en="en_US-lessac-medium",
        speed=1.0,
    )
    synth.load()
    assert synth.is_ready
    audio = synth.synthesize("Проверка.", "ru")
    assert audio.samplerate > 0  # фактический rate голоса, не хардкод
    assert audio.channels == 1
    assert audio.sampwidth == 2
    assert audio.seconds > 0.1
