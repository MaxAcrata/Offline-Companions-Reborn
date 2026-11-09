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
from martin_voice.voice_events import emit

log = logging.getLogger(__name__)

SAMPWIDTH_BYTES = 2  # PCM 16-bit
SECONDS_TO_MS = 1000.0

_SENTINEL = object()  # маркер остановки writer-thread (отличается от bytes)

_path_counter = itertools.count(1)


class Recorder(Protocol):
    """Интерфейс записи для PTT-контроллера."""

    def start(self) -> None: ...

    def stop(self, reason: str = "released") -> Path | None: ...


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
    """Принимает PCM-куски (не блокируя аудио-callback) и пишет WAV из отдельного потока.

    Файл закрывается в самом writer-thread (finally), чтобы не закрывать wave
    при живом потоке. close() только сигнализирует остановку и ждёт завершения.
    """

    def __init__(
        self,
        path: Path,
        samplerate: int,
        channels: int,
        queue_max: int = 200,
        max_frames: int | None = None,
    ) -> None:
        self.path = path
        self._channels = channels
        self._max_frames = max_frames
        self._fed_frames = 0
        self._queue: queue.Queue[bytes | object] = queue.Queue(maxsize=queue_max)
        self._feed_lock = threading.Lock()
        self._data_cond = threading.Condition(self._feed_lock)
        self._stop_event = threading.Event()
        self._dropped = 0
        self._frames = 0
        self._error: Exception | None = None
        # Файл живёт между feed() и close() — контекстный менеджер здесь не подходит.
        self._wave = wave.open(str(path), "wb")  # noqa: SIM115
        self._wave.setnchannels(channels)
        self._wave.setsampwidth(SAMPWIDTH_BYTES)
        self._wave.setframerate(samplerate)
        self._thread = threading.Thread(target=self._run, name="wav-writer", daemon=True)
        self._thread.start()

    def feed(self, chunk: bytes) -> None:
        """Неблокирующая передача куска PCM. При переполнении дропается самый старый кусок.

        При достижении max_frames старый блок вытесняется и новый блок принимается
        если не превышает лимит после возврата кадров. Вся операция атомарна.
        """
        with self._feed_lock:
            frame_bytes = SAMPWIDTH_BYTES * self._channels
            original_chunk = chunk
            if self._max_frames is not None:
                remaining = self._max_frames - self._fed_frames
                if remaining <= 0:
                    # Лимит достигнут: вытесняем старый блок для освобождения бюджета
                    with contextlib.suppress(queue.Empty):
                        dropped = self._queue.get_nowait()
                        if dropped is not None:
                            self._fed_frames -= len(dropped) // frame_bytes
                    self._dropped += 1
                    remaining = self._max_frames - self._fed_frames
                    if remaining <= 0:
                        return
                max_bytes = remaining * frame_bytes
                if len(chunk) > max_bytes:
                    chunk = chunk[:max_bytes]
            try:
                self._queue.put_nowait(chunk)
                self._fed_frames += len(chunk) // frame_bytes
            except queue.Full:
                with contextlib.suppress(queue.Empty):
                    dropped = self._queue.get_nowait()
                    if dropped is not None:
                        self._fed_frames -= len(dropped) // frame_bytes
                self._dropped += 1
                # Переобрезка ПОСЛЕ вытеснения — возврат кадров освободил лимит
                if self._max_frames is not None:
                    remaining = self._max_frames - self._fed_frames
                    if remaining <= 0:
                        return
                    max_bytes = remaining * frame_bytes
                    chunk = original_chunk[:max_bytes]
                else:
                    chunk = original_chunk
                try:
                    self._queue.put_nowait(chunk)
                    self._fed_frames += len(chunk) // frame_bytes
                except queue.Full:
                    self._dropped += 1
            self._data_cond.notify()

    def _run(self) -> None:
        try:
            while True:
                with self._feed_lock:
                    try:
                        chunk = self._queue.get_nowait()
                    except queue.Empty:
                        chunk = None
                if chunk is None:
                    if self._stop_event.is_set():
                        break
                    with self._data_cond:
                        self._data_cond.wait(timeout=0.1)
                    continue
                if chunk is _SENTINEL:
                    break
                self._wave.writeframes(chunk)  # вне лока — не блокирует feed()
                self._frames += len(chunk) // (SAMPWIDTH_BYTES * self._channels)
        except Exception as exc:
            self._error = exc
            log.error("Ошибка записи WAV %s: %s", self.path, exc)
        finally:
            try:
                self._wave.close()
            except Exception as exc:
                if self._error is None:
                    self._error = exc
                log.error("Ошибка закрытия WAV %s: %s", self.path, exc)

    def close(self) -> int:
        """Сигнализирует остановку writer-thread и ждёт завершения.

        Raises RuntimeError: если writer-thread не завершился за отведённое время.
        """
        self._stop_event.set()
        with self._feed_lock:
            with contextlib.suppress(queue.Full):
                self._queue.put_nowait(_SENTINEL)  # быстрый выход
            self._data_cond.notify()
        self._thread.join(timeout=5.0)
        if self._thread.is_alive():
            raise RuntimeError("Writer-thread не завершился за 5 с; файл может быть неполным")
        if self._error is not None:
            raise RuntimeError(f"Ошибка записи WAV: {self._error}") from self._error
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
        max_duration_s: float | None = None,
        stream_factory: Callable[..., AudioStream] | None = None,
    ) -> None:
        self._device = device
        self._samplerate = samplerate
        self._channels = channels
        self._out_dir = out_dir
        self._tail_ms = tail_ms
        self._queue_max = queue_max
        self._max_frames = int(max_duration_s * samplerate) if max_duration_s is not None else None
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
        """Смена микрофона между записями (команда `use N`).

        Raises RuntimeError: если текущий поток не удалось закрыть.
        """
        if self._writer is not None:
            raise RuntimeError("нельзя менять устройство во время записи")
        self._close_stream()
        if self._stream is not None:
            raise RuntimeError("не удалось закрыть текущий аудиопоток; смена устройства отменена")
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
            # self._stream сохраняется для повторной попытки;
            # close() аудиопотока sounddevice идемпотентен.
            return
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
        writer = WavWriter(
            path, self._samplerate, self._channels, self._queue_max, self._max_frames
        )
        self._writer = writer
        try:
            self._ensure_stream().start()
        except Exception:
            self._writer = None
            try:
                writer.close()
            except Exception as close_exc:
                log.warning("Ошибка при очистке writer после неудачного старта: %s", close_exc)
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)  # временный WAV — безопасно пропустить
            self._close_stream()  # логирует ошибку, сохраняет ссылку при неудаче
            raise
        log.info("Запись начата: %s", path)

    def stop(self, reason: str = "released") -> Path | None:
        started = time.monotonic()
        writer = self._writer
        if writer is None:
            return None
        # Не обнуляем _writer до конца хвоста, чтобы аудиоданные попадали в WAV.
        if self._tail_ms > 0 and reason != "max_duration":
            time.sleep(self._tail_ms / SECONDS_TO_MS)
        stream_error: Exception | None = None
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception as exc:
                log.warning("Ошибка остановки потока микрофона: %s", exc)
                stream_error = exc
                try:
                    self._stream.close()
                    self._stream = None
                except Exception as close_exc:
                    log.error("Не удалось закрыть поток микрофона: %s", close_exc)
                    stream_error = close_exc
                    # self._stream сохраняется для повторной попытки через close()
        self._writer = None  # отключить подачу данных из callback после остановки потока
        frames = writer.close()
        path = writer.path
        duration = frames / self._samplerate
        log.info("Запись завершена: %s (%.2f с, %d кадров)", path, duration, frames)
        emit(
            "recorded",
            path.name,
            finalize_ms=(time.monotonic() - started) * 1000,
            audio_ms=duration * 1000,
            reason=reason,
        )
        if stream_error is not None:
            raise RuntimeError(f"Ошибка освобождения микрофона: {stream_error}") from stream_error
        return path

    def close(self) -> None:
        """Аварийное/штатное завершение: дозаписать активную запись и освободить устройство."""
        if self._writer is not None:
            try:
                self.stop()
            except Exception as exc:
                log.error("Ошибка при аварийной остановке записи: %s", exc)
        self._close_stream()
