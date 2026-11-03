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


def test_tail_ms_captures_audio_during_tail(
    tmp_path: Path, stream_factory: FakeStreamFactory
) -> None:
    """Хвост tail_ms пишется в WAV: данные, поданные во время ожидания, сохраняются."""
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=100,
        stream_factory=stream_factory,
    )
    rec.start()
    stream = stream_factory.created[-1]
    stream.sink(b"\x01\x02" * 10)  # данные до хвоста
    original_sleep = time.sleep

    def sleep_with_audio(sec: float) -> None:
        stream.sink(b"\x03\x04" * 10)  # данные во время хвоста
        original_sleep(sec)

    import unittest.mock

    with unittest.mock.patch.object(time, "sleep", side_effect=sleep_with_audio):
        path = rec.stop()
    assert path is not None
    _, _, _, nframes = _read_wav(path)[0]
    assert nframes == 20  # 10 до хвоста + 10 во время хвоста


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


# --- D1: жёсткий лимит кадров ---


def test_wav_writer_max_frames_truncates(tmp_path: Path) -> None:
    """WavWriter не пишет больше max_frames кадров."""
    path = tmp_path / "limited.wav"
    writer = WavWriter(path, samplerate=16000, channels=1, max_frames=100)
    chunk = b"\x00\x01" * 64  # 64 кадра на чанк
    for _ in range(10):  # 640 кадров > 100
        writer.feed(chunk)
    frames = writer.close()
    assert frames <= 100
    (channels, sampwidth, rate, nframes), _ = _read_wav(path)
    assert nframes <= 100


def test_recorder_max_duration_limits_frames(
    tmp_path: Path, stream_factory: FakeStreamFactory
) -> None:
    """WavRecorder с max_duration_s не пишет больше лимита кадров."""
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        max_duration_s=0.01,  # 160 кадров
        stream_factory=stream_factory,
    )
    rec.start()
    stream = stream_factory.created[-1]
    chunk = b"\x00\x01" * 64
    for _ in range(20):  # 1280 кадров > 160
        stream.sink(chunk)
    path = rec.stop()
    assert path is not None
    _, _, _, nframes = _read_wav(path)[0]
    assert nframes <= 160


def test_recorder_stop_max_duration_skips_tail(
    tmp_path: Path, stream_factory: FakeStreamFactory
) -> None:
    """При reason='max_duration' хвост не пишется (нет задержки)."""
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=200,
        stream_factory=stream_factory,
    )
    rec.start()
    started = time.monotonic()
    rec.stop(reason="max_duration")
    elapsed = time.monotonic() - started
    assert elapsed < 0.15  # без хвоста 200 мс


# --- D4: ошибка stream.stop() ---


def test_recorder_stop_closes_stream_on_stop_error(tmp_path: Path) -> None:
    """Если stream.stop() бросает исключение, поток закрывается, ошибка пробрасывается."""
    factory = FakeStreamFactory(fail_stop=True)
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=factory,
    )
    rec.start()
    stream = factory.created[-1]
    with pytest.raises(RuntimeError, match="Ошибка освобождения микрофона"):
        rec.stop()
    assert stream.stop_calls == 1
    assert stream.close_calls == 1  # принудительное закрытие после ошибки stop


# --- D5: ошибки writer ---


def test_wav_writer_error_propagates_from_close(tmp_path: Path, monkeypatch) -> None:
    """Если writeframes бросает исключение, close() бросает RuntimeError."""
    path = tmp_path / "err.wav"
    writer = WavWriter(path, samplerate=16000, channels=1)

    def broken_writeframes(data):
        raise OSError("disk full")

    monkeypatch.setattr(writer._wave, "writeframes", broken_writeframes)
    writer.feed(b"\x00\x01" * 10)
    # Дать writer-thread обработать чанк
    import time as time_mod

    time_mod.sleep(0.1)
    with pytest.raises(RuntimeError, match="Ошибка записи WAV"):
        writer.close()


def test_wav_writer_dropped_frames_do_not_consume_limit(tmp_path: Path) -> None:
    """Потерянные при переполнении очереди кадры не расходуют лимит max_frames."""
    path = tmp_path / "drop_limit.wav"
    writer = WavWriter(path, samplerate=16000, channels=1, queue_max=2, max_frames=1000)
    chunk = b"\x00\x01" * 32  # 32 кадра
    for _ in range(20):  # 640 кадров, но очередь маленькая — много дропов
        writer.feed(chunk)
    # После серии дропов лимит не должен быть исчерпан
    assert writer._fed_frames < 1000
    writer.feed(chunk)  # последний чанк должен поместиться
    frames = writer.close()
    assert frames <= 1000


# --- D5: ошибка _wave.close() ---


def test_wav_writer_close_error_propagates(tmp_path: Path, monkeypatch) -> None:
    """Если _wave.close() бросает исключение, close() бросает RuntimeError."""
    path = tmp_path / "close_err.wav"
    writer = WavWriter(path, samplerate=16000, channels=1)

    def broken_wave_close():
        raise OSError("finalize failed")

    monkeypatch.setattr(writer._wave, "close", broken_wave_close)
    writer.feed(b"\x00\x01" * 10)
    import time as time_mod

    time_mod.sleep(0.1)
    with pytest.raises(RuntimeError, match="Ошибка"):
        writer.close()


# --- D1/D5: feed после вытеснения ---


def test_feed_after_eviction_keeps_full_chunk(tmp_path: Path) -> None:
    """После вытеснения старого блока новый блок не обрезается избыточно."""
    import threading
    from queue import Queue

    w = object.__new__(WavWriter)
    w._channels = 1
    w._max_frames = 10
    w._fed_frames = 9
    w._feed_lock = threading.Lock()
    w._data_cond = threading.Condition(w._feed_lock)
    w._queue = Queue(maxsize=1)
    w._queue.put(b"\xaa" * 18)  # 9 кадров (18 байт при 2 байта/кадр)
    w._dropped = 0
    w.feed(b"\xbb" * 8)  # 4 кадра (8 байт)
    out = w._queue.get_nowait()
    # После вытеснения 9 старых кадров возвращены, 4 новых должны поместиться
    assert len(out) // 2 == 4  # 4 кадра, не 1
    assert w._fed_frames == 4
    assert w._dropped == 1


# --- D4: сохранение ссылки на поток ---


def test_stop_keeps_stream_on_double_error(tmp_path: Path) -> None:
    """Если и stop(), и close() потока падают, ссылка на поток сохраняется."""
    from unittest.mock import MagicMock

    rec = WavRecorder(device=None, samplerate=16000, channels=1, out_dir=tmp_path, tail_ms=0)
    stream = MagicMock()
    stream.stop.side_effect = RuntimeError("stop failed")
    stream.close.side_effect = RuntimeError("close failed")
    rec._stream = stream
    rec._writer = MagicMock()
    rec._writer.close.return_value = 0
    rec._writer.path = tmp_path / "fake.wav"
    with pytest.raises(RuntimeError, match="Ошибка освобождения микрофона"):
        rec.stop()
    assert rec._stream is not None  # ссылка сохранена


def test_close_stream_keeps_reference_on_error(tmp_path: Path) -> None:
    """Если _stream.close() падает, _close_stream() не обнуляет self._stream."""
    from unittest.mock import MagicMock

    rec = WavRecorder(device=None, samplerate=16000, channels=1, out_dir=tmp_path, tail_ms=0)
    stream = MagicMock()
    stream.close.side_effect = RuntimeError("close failed")
    rec._stream = stream
    rec._close_stream()
    assert rec._stream is not None  # ссылка сохранена для повторной попытки


# --- R2: очистка при неудачном старте ---


def test_start_cleanup_survives_unlink_error(tmp_path: Path, monkeypatch) -> None:
    """Если unlink временного WAV падает, _close_stream() всё равно вызывается."""
    factory = FakeStreamFactory(fail_start=True)
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=factory,
    )

    def broken_unlink(*a, **k):
        raise OSError("unlink failed")

    monkeypatch.setattr(Path, "unlink", broken_unlink)
    with pytest.raises(RuntimeError):
        rec.start()
    stream = factory.created[-1]
    assert stream.close_calls >= 1  # _close_stream() вызван несмотря на ошибку unlink


# --- Проблема 1: set_device прерывает переключение при ошибке закрытия ---


def test_set_device_aborts_on_close_error(tmp_path: Path) -> None:
    """Если _close_stream() не смог закрыть поток, set_device() не меняет индекс."""
    from unittest.mock import MagicMock

    rec = WavRecorder(device=1, samplerate=16000, channels=1, out_dir=tmp_path, tail_ms=0)
    stream = MagicMock()
    stream.close.side_effect = RuntimeError("close failed")
    rec._stream = stream
    with pytest.raises(RuntimeError, match="не удалось закрыть"):
        rec.set_device(5)
    assert rec._device == 1  # индекс не изменён
    assert rec._stream is stream  # старый поток сохранён


def test_set_device_succeeds_when_close_works(tmp_path: Path) -> None:
    """Если close() успешен, set_device() меняет индекс."""
    from unittest.mock import MagicMock

    rec = WavRecorder(device=1, samplerate=16000, channels=1, out_dir=tmp_path, tail_ms=0)
    stream = MagicMock()
    rec._stream = stream
    rec.set_device(5)
    assert rec._device == 5
    assert rec._stream is None  # поток закрыт и обнулён
    stream.close.assert_called_once()


# --- Проблема 3: ошибка writer.close() при очистке логируется ---


def test_start_cleanup_logs_writer_close_error(tmp_path: Path, monkeypatch, caplog) -> None:
    """Если writer.close() падает при очистке, ошибка логируется, исходная — сохраняется."""
    from unittest.mock import MagicMock

    factory = FakeStreamFactory(fail_start=True)
    rec = WavRecorder(
        device=None,
        samplerate=16000,
        channels=1,
        out_dir=tmp_path,
        tail_ms=0,
        stream_factory=factory,
    )

    fake_writer = MagicMock()
    fake_writer.close.side_effect = RuntimeError("writer close failed")

    monkeypatch.setattr("martin_voice.audio_storage.WavWriter", lambda *a, **k: fake_writer)
    monkeypatch.setattr(Path, "unlink", lambda *a, **k: None)

    import logging

    with (
        caplog.at_level(logging.WARNING, logger="martin_voice.audio_storage"),
        pytest.raises(RuntimeError) as exc_info,
    ):
        rec.start()

    # Проверяем, что ошибка writer.close() записана в лог
    assert any(
        "Ошибка при очистке writer" in msg and "writer close failed" in msg
        for msg in caplog.messages
    )
    # Исходная ошибка старта сохранена как основное исключение
    assert "start failed" in str(exc_info.value) or "нет микрофона" in str(exc_info.value)


# --- Проблема 4: граница лимита при переполнении очереди ---


def test_feed_at_limit_boundary_increments_dropped(tmp_path: Path) -> None:
    """На границе max_frames при неполной очереди отброшенный блок считается в _dropped."""
    path = tmp_path / "boundary.wav"
    writer = WavWriter(path, samplerate=16000, channels=1, max_frames=10)
    chunk = b"\x00\x01" * 5  # 5 кадров
    writer.feed(chunk)  # 5 кадров
    writer.feed(chunk)  # 10 кадров — лимит достигнут
    assert writer._fed_frames == 10
    writer.feed(chunk)  # на границе — дроп (очередь не полна)
    assert writer._dropped >= 1
    assert writer._fed_frames == 10  # лимит не превышен
    writer.close()


def test_feed_at_limit_boundary_full_queue_evicts_old(tmp_path: Path) -> None:
    """При полной очереди и лимите старый блок вытесняется, новый принимается."""
    import threading
    from queue import Queue

    w = object.__new__(WavWriter)
    w._channels = 1
    w._max_frames = 10
    w._fed_frames = 10  # лимит достигнут
    w._feed_lock = threading.Lock()
    w._data_cond = threading.Condition(w._feed_lock)
    w._queue = Queue(maxsize=1)
    w._queue.put(b"\xaa" * 20)  # 10 кадров (20 байт при 2 байта/кадр)
    w._dropped = 0
    w.feed(b"\xbb" * 8)  # 4 кадра (8 байт)
    # Вытеснение старого блока (10 кадров) освобождает лимит,
    # новый блок (4 кадра) помещается без превышения лимита
    out = w._queue.get_nowait()
    assert len(out) // 2 == 4  # 4 кадра — новый блок принят
    assert w._fed_frames == 4  # лимит соблюдён
    assert w._dropped == 1  # старый блок вытеснен


# --- D1: гонка producer/writer ---


def test_feed_race_condition_at_limit(tmp_path: Path) -> None:
    """Гонка full() → put_nowait(): writer извлекает блок между проверкой и добавлением.

    После фикса лимит не превышается при любом interleaving.
    """
    import threading
    from queue import Queue

    class DequeueAfterFull(Queue):
        """Извлекает элемент при вызове full() — имитирует writer между полными вызовами."""

        def full(self):
            was_full = super().full()
            if was_full:
                self.consumed = self.get_nowait()
            return was_full

    w = object.__new__(WavWriter)
    w._channels = 1
    w._max_frames = 10
    w._fed_frames = 10  # лимит достигнут
    w._feed_lock = threading.Lock()
    w._data_cond = threading.Condition(w._feed_lock)
    w._queue = DequeueAfterFull(maxsize=1)
    w._queue.put_nowait(b"\xaa" * 20)  # 10 кадров
    w._dropped = 0
    w.feed(b"\xbb" * 8)  # 4 кадра
    # Даже если writer извлёк старый блок между full() и put_nowait(),
    # лимит не превышается
    assert w._fed_frames <= 10


def test_feed_concurrent_producers_respect_limit(tmp_path: Path) -> None:
    """Два конкурентных producer не превышают лимит кадров."""
    import threading as th

    path = tmp_path / "concurrent.wav"
    writer = WavWriter(path, samplerate=16000, channels=1, max_frames=2, queue_max=100)
    barrier = th.Barrier(2)
    chunk = b"\x00\x01"  # 1 кадр (2 байта)

    def producer():
        barrier.wait()
        for _ in range(4):
            writer.feed(chunk)

    t1 = th.Thread(target=producer)
    t2 = th.Thread(target=producer)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert writer._fed_frames <= 2  # лимит соблюдён
    writer.close()


# --- D2: MicStream stop/close ---


def test_mic_stream_stop_error_propagates(tmp_path: Path) -> None:
    """Ошибка stream.stop(ignore_errors=False) пробрасывается."""
    from unittest.mock import MagicMock

    from martin_voice.audio_input import MicStream

    stream = MagicMock()
    stream.stop.side_effect = RuntimeError("stop failed")
    ms = object.__new__(MicStream)
    ms._stream = stream
    with pytest.raises(RuntimeError, match="stop failed"):
        ms.stop()
    stream.stop.assert_called_once_with(ignore_errors=False)


def test_mic_stream_close_error_propagates_and_clears_stream(tmp_path: Path) -> None:
    """Ошибка stream.close(ignore_errors=False) пробрасывается, _stream обнулён."""
    from unittest.mock import MagicMock

    from martin_voice.audio_input import MicStream

    stream = MagicMock()
    stream.close.side_effect = RuntimeError("close failed")
    ms = object.__new__(MicStream)
    ms._stream = stream
    with pytest.raises(RuntimeError, match="close failed"):
        ms.close()
    assert ms._stream is None  # обнулён ДО вызова — безопасно для повторного close


def test_mic_stream_close_success_clears_stream(tmp_path: Path) -> None:
    """Успешное close() обнуляет _stream."""
    from unittest.mock import MagicMock

    from martin_voice.audio_input import MicStream

    stream = MagicMock()
    ms = object.__new__(MicStream)
    ms._stream = stream
    ms.close()
    assert ms._stream is None
    stream.close.assert_called_once_with(ignore_errors=False)


def test_mic_stream_close_after_stop_error(tmp_path: Path) -> None:
    """После ошибки stop() close() вызывается и _stream обнулён."""
    from unittest.mock import MagicMock

    from martin_voice.audio_input import MicStream

    stream = MagicMock()
    stream.stop.side_effect = RuntimeError("stop failed")
    ms = object.__new__(MicStream)
    ms._stream = stream
    with pytest.raises(RuntimeError):
        ms.stop()
    ms.close()  # не должен упасть
    assert ms._stream is None
    stream.close.assert_called_once_with(ignore_errors=False)
