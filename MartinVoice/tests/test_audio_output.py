"""Тесты WavPlayer: rate из аргументов [У2], abort [У4], ошибки стадий."""

from __future__ import annotations

import threading
import time

import pytest

from martin_voice.audio_output import AudioPlayerError, WavPlayer


class FakePlayerStream:
    def __init__(
        self,
        samplerate=None,
        channels=None,
        dtype=None,
        device=None,
        fail_write=False,
        fail_open=False,
        write_delay=0.0,
    ):
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.device = device
        self.fail_write = fail_write
        self.write_delay = write_delay
        self.written = []
        self.started = 0
        self.stopped = 0
        self.closed = 0
        self._fail_open = fail_open

    def start(self):
        self.started += 1
        if self._fail_open:
            raise RuntimeError("open boom")

    def write(self, chunk):
        if self.write_delay:
            time.sleep(self.write_delay)
        if self.fail_write:
            raise RuntimeError("write boom")
        self.written.append(chunk)

    def stop(self):
        self.stopped += 1

    def close(self):
        self.closed += 1


def _factory(created, **overrides):
    def make(**kwargs):
        stream = FakePlayerStream(**{**kwargs, **overrides})
        created.append(stream)
        return stream

    return make


def test_play_uses_actual_samplerate_argument() -> None:
    """[У2] RawOutputStream открывается с частотой из аргумента."""
    created: list = []
    player = WavPlayer(device=None, stream_factory=_factory(created))
    pcm = b"\x01\x00" * 8000  # 0.5 с @16000
    player.play_blocking(pcm, samplerate=16000, channels=1, sampwidth=2, block_frames=4096)
    assert created[0].samplerate == 16000
    assert created[0].device is None
    assert b"".join(created[0].written) == pcm
    assert created[0].stopped == 1
    assert created[0].closed == 1


def test_play_22050_rate() -> None:
    created: list = []
    player = WavPlayer(stream_factory=_factory(created))
    player.play_blocking(b"\x02\x00" * 22050, samplerate=22050, channels=1, sampwidth=2)
    assert created[0].samplerate == 22050


def test_output_device_passed() -> None:
    created: list = []
    player = WavPlayer(device=3, stream_factory=_factory(created))
    player.play_blocking(b"\x01\x00" * 10, samplerate=16000, channels=1, sampwidth=2)
    assert created[0].device == 3


def test_block_chunking() -> None:
    created: list = []
    player = WavPlayer(stream_factory=_factory(created))
    pcm = b"\x01\x00" * 10000  # 10000 frames mono
    player.play_blocking(pcm, samplerate=16000, channels=1, sampwidth=2, block_frames=4096)
    written = created[0].written
    assert len(written) == 3  # 4096 + 4096 + 1808
    assert len(written[0]) == 4096 * 2


def test_open_error_stage_play_open() -> None:
    created: list = []
    player = WavPlayer(stream_factory=_factory(created, fail_open=True))
    # fail_open на start
    with pytest.raises(AudioPlayerError) as exc:
        player.play_blocking(b"\x01\x00" * 10, samplerate=16000, channels=1, sampwidth=2)
    assert exc.value.stage == "play-open"


def test_write_error_stage_play_write() -> None:
    created: list = []
    player = WavPlayer(stream_factory=_factory(created, fail_write=True))
    with pytest.raises(AudioPlayerError) as exc:
        player.play_blocking(b"\x01\x00" * 100, samplerate=16000, channels=1, sampwidth=2)
    assert exc.value.stage == "play-write"
    assert created[0].closed == 1  # ресурс закрыт


def test_empty_pcm_rejected() -> None:
    player = WavPlayer(stream_factory=_factory([]))
    with pytest.raises(AudioPlayerError) as exc:
        player.play_blocking(b"", samplerate=16000, channels=1, sampwidth=2)
    assert exc.value.stage == "play-write"


def test_bad_format_rejected() -> None:
    player = WavPlayer(stream_factory=_factory([]))
    with pytest.raises(AudioPlayerError):
        player.play_blocking(b"\x01\x00", samplerate=0, channels=1, sampwidth=2)


def test_abort_stops_between_blocks() -> None:
    """[У4] abort() из другого потока прерывает write-цикл."""
    created: list = []
    # write_delay: 8 блоков * 10 мс = 80 мс — abort в 20 мс гарантированно середину
    player = WavPlayer(stream_factory=_factory(created, write_delay=0.01))
    pcm = b"\x01\x00" * (4096 * 8)  # 8 блоков

    def target():
        player.play_blocking(pcm, samplerate=16000, channels=1, sampwidth=2, block_frames=4096)

    t = threading.Thread(target=target)
    t.start()
    time.sleep(0.025)
    player.abort()
    t.join(timeout=5.0)
    assert not t.is_alive()
    written = created[0].written
    assert len(written) < 8  # прервано раньше конца
    assert created[0].closed == 1
