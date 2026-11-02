"""Тесты сохранения WAV без реального микрофона (фейковый поток захвата)."""

from __future__ import annotations

import time
import wave
from pathlib import Path

import pytest

from martin_voice.audio_storage import WavRecorder, WavWriter, new_recording_path
from tests.conftest import FakeStreamFactory


def _read_wav(path: Path) -> tuple[tuple[int, int, int, int], bytes]:
    with wave.open(str(path), "rb") as wf:
        params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes())
        frames = wf.readframes(wf.getnframes())
    return params, frames


def test_wav_writer_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "take.wav"
    writer = WavWriter(path, samplerate=16000, channels=1)
    payload = b"\x01\x02\x03\x04\x10\x20\x30\x40"
    writer.feed(payload)
    assert writer.close() == 4
    (channels, sampwidth, rate, nframes), frames = _read_wav(path)
    assert (channels, sampwidth, rate, nframes) == (1, 2, 16000, 4)
    assert frames == payload


def test_wav_writer_empty_file_is_valid(tmp_path: Path) -> None:
    path = tmp_path / "empty.wav"
    writer = WavWriter(path, samplerate=16000, channels=1)
    assert writer.close() == 0
    (channels, sampwidth, rate, nframes), frames = _read_wav(path)
    assert (channels, sampwidth, rate, nframes) == (1, 2, 16000, 0)
    assert frames == b""


def test_writer_feed_does_not_block_under_load(tmp_path: Path) -> None:
    path = tmp_path / "load.wav"
    writer = WavWriter(path, samplerate=16000, channels=1, queue_max=4)
    chunk = b"\x00\x01" * 64
    for _ in range(500):
        writer.feed(chunk)
    frames = writer.close()
    assert frames >= 0
    assert frames <= 500 * 64
    assert path.exists()


def test_recorder_start_stop_creates_file(
    tmp_path: Path, stream_factory: FakeStreamFactory
) -> None:
    rec = WavRecorder(
        device=0,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=stream_factory,
    )
    rec.start()
    assert rec.is_recording
    stream = stream_factory.created[-1]
    assert stream.start_calls == 1
    stream.sink(b"\x07\x08" * 10)
    path = rec.stop()
    assert path is not None and path.exists()
    assert not rec.is_recording
    assert stream.stop_calls == 1
    (channels, sampwidth, rate, nframes), frames = _read_wav(path)
    assert (channels, sampwidth, rate, nframes) == (1, 2, 16000, 10)
    assert frames == b"\x07\x08" * 10


def test_recorder_stop_when_idle_returns_none(
    tmp_path: Path, stream_factory: FakeStreamFactory
) -> None:
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=stream_factory,
    )
    assert rec.stop() is None


def test_recorder_start_failure_cleans_up(tmp_path: Path) -> None:
    factory = FakeStreamFactory(fail_start=True)
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=factory,
    )
    with pytest.raises(RuntimeError):
        rec.start()
    assert not rec.is_recording
    assert list(tmp_path.glob("*.wav")) == []


def test_recording_paths_unique(tmp_path: Path) -> None:
    paths = {new_recording_path(tmp_path) for _ in range(50)}
    assert len(paths) == 50


def test_tail_ms_delays_stop(tmp_path: Path, stream_factory: FakeStreamFactory) -> None:
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=80,
        stream_factory=stream_factory,
    )
    rec.start()
    started = time.monotonic()
    rec.stop()
    assert time.monotonic() - started >= 0.07


def test_stream_reused_across_holds(tmp_path: Path, stream_factory: FakeStreamFactory) -> None:
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=stream_factory,
    )
    rec.prepare()
    assert len(stream_factory.created) == 1
    assert stream_factory.created[0].start_calls == 0  # устройство открыто, захват выключен
    rec.start()
    rec.stop()
    rec.start()
    rec.stop()
    assert len(stream_factory.created) == 1
    assert stream_factory.created[0].start_calls == 2
    assert stream_factory.created[0].stop_calls == 2


def test_set_device_recreates_stream(tmp_path: Path, stream_factory: FakeStreamFactory) -> None:
    rec = WavRecorder(
        device=1,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=stream_factory,
    )
    rec.prepare()
    rec.set_device(5)
    rec.start()
    rec.stop()
    assert len(stream_factory.created) == 2
    assert stream_factory.created[0].close_calls == 1


def test_close_releases_stream(tmp_path: Path, stream_factory: FakeStreamFactory) -> None:
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=stream_factory,
    )
    rec.prepare()
    rec.close()
    assert stream_factory.created[0].close_calls == 1
    rec.close()  # идемпотентно
