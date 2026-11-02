"""Сохранение аудио в WAV (PCM 16-bit): потоковая запись через writer-thread."""

from __future__ import annotations

import contextlib
import itertools
import logging
import queue
import threading
import time
import wave
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from martin_voice.audio_input import AudioStream, MicStream

log = logging.getLogger(__name__)

SAMPWIDTH_BYTES = 2  # PCM 16-bit
SECONDS_TO_MS = 1000.0

_path_counter = itertools.count(1)


class Recorder(Protocol):
    """Интерфейс записи для PTT-контроллера."""

    def start(self) -> None: ...

    def stop(self) -> Path | None: ...


def new_recording_path(out_dir: Path) -> Path:
    """Уникальное имя файла: метка времени начала + счётчик (часы Windows грубые)."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    counter = next(_path_counter)
    candidate = out_dir / f"rec_{stamp}_{counter:04d}.wav"
    while candidate.exists():
        counter = next(_path_counter)
        candidate = out_dir / f"rec_{stamp}_{counter:04d}.wav"
    return candidate


class WavWriter:
    """Принимает PCM-куски (не блокируя аудио-callback) и пишет WAV из отдельного потока."""

    def __init__(
        self,
        path: Path,
        samplerate: int,
        channels: int,
        queue_max: int = 200,
    ) -> None:
        self.path = path
        self._channels = channels
        self._queue: queue.Queue[bytes | None] = queue.Queue(maxsize=queue_max)
        self._dropped = 0
        self._frames = 0
        # Файл живёт между feed() и close() — контекстный менеджер здесь не подходит.
        self._wave = wave.open(str(path), "wb")  # noqa: SIM115
        self._wave.setnchannels(channels)
        self._wave.setsampwidth(SAMPWIDTH_BYTES)
        self._wave.setframerate(samplerate)
        self._thread = threading.Thread(target=self._run, name="wav-writer", daemon=True)
        self._thread.start()

    def feed(self, chunk: bytes) -> None:
        """Неблокирующая передача куска PCM. При переполнении дропается самый старый кусок."""
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            with contextlib.suppress(queue.Empty):
                self._queue.get_nowait()
            self._dropped += 1
            try:
                self._queue.put_nowait(chunk)
            except queue.Full:
                self._dropped += 1

    def _run(self) -> None:
        while True:
            chunk = self._queue.get()
            if chunk is None:
                break
            self._wave.writeframes(chunk)
            self._frames += len(chunk) // (SAMPWIDTH_BYTES * self._channels)

    def close(self) -> int:
        """Финализирует WAV; возвращает число записанных кадров."""
        try:
            self._queue.put(None, timeout=2.0)
        except queue.Full:
            log.warning("Очередь аудио переполнена, финализируем файл без сигнала остановки")
        self._thread.join(timeout=2.0)
        if self._thread.is_alive():
            log.warning("Writer-thread не завершился за 2 с")
        self._wave.close()
        if self._dropped:
            log.warning("Потеряно аудио-блоков (переполнение очереди): %d", self._dropped)
        return self._frames


class WavRecorder:
    """Одно удержание PTT = один WAV. Захват микрофона включён только между start() и stop().

    Устройство удерживается открытым между записями (старт захвата — миллисекунды,
    без потери начала фразы). Полное освобождение — close().
    """

    def __init__(
        self,
        device: int | None,
        samplerate: int,
        channels: int,
        out_dir: Path,
        tail_ms: int = 120,
        queue_max: int = 200,
        stream_factory: Callable[..., AudioStream] | None = None,
    ) -> None:
        self._device = device
        self._samplerate = samplerate
        self._channels = channels
        self._out_dir = out_dir
        self._tail_ms = tail_ms
        self._queue_max = queue_max
        self._stream_factory = stream_factory or MicStream
        self._writer: WavWriter | None = None
        self._stream: AudioStream | None = None

    @property
    def is_recording(self) -> bool:
        return self._writer is not None

    def prepare(self) -> None:
        """Открывает устройство заранее, чтобы первое удержание не теряло начало фразы."""
        self._ensure_stream()

    def set_device(self, device: int | None) -> None:
        """Смена микрофона между записями (команда `use N`)."""
        if self._writer is not None:
            raise RuntimeError("нельзя менять устройство во время записи")
        self._close_stream()
        self._device = device

    def _ensure_stream(self) -> AudioStream:
        if self._stream is None:
            self._stream = self._stream_factory(
                device=self._device,
                samplerate=self._samplerate,
                channels=self._channels,
                sink=self._on_chunk,
            )
        return self._stream

    def _close_stream(self) -> None:
        if self._stream is None:
            return
        try:
            self._stream.close()
        except Exception as exc:
            log.warning("Ошибка закрытия потока микрофона: %s", exc)
        self._stream = None

    def _on_chunk(self, chunk: bytes) -> None:
        writer = self._writer
        if writer is not None:
            writer.feed(chunk)

    def start(self) -> None:
        if self._writer is not None:
            raise RuntimeError("запись уже идёт")
        self._out_dir.mkdir(parents=True, exist_ok=True)
        path = new_recording_path(self._out_dir)
        writer = WavWriter(path, self._samplerate, self._channels, self._queue_max)
        self._writer = writer
        try:
            self._ensure_stream().start()
        except Exception:
            self._writer = None
            writer.close()
            path.unlink(missing_ok=True)
            self._close_stream()  # сломанный поток пересоздадим на следующем удержании
            raise
        log.info("Запись начата: %s", path)

    def stop(self) -> Path | None:
        if self._writer is None:
            return None
        if self._tail_ms > 0:
            time.sleep(self._tail_ms / SECONDS_TO_MS)
        try:
            if self._stream is not None:
                self._stream.stop()
        except Exception as exc:
            log.warning("Ошибка остановки потока микрофона: %s", exc)
        frames = self._writer.close()
        path = self._writer.path
        self._writer = None
        duration = frames / self._samplerate
        log.info("Запись завершена: %s (%.2f с, %d кадров)", path, duration, frames)
        return path

    def close(self) -> None:
        """Аварийное/штатное завершение: дозаписать активную запись и освободить устройство."""
        if self._writer is not None:
            self.stop()
        self._close_stream()
