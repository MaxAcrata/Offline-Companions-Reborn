"""Воспроизведение PCM через sounddevice (RawOutputStream, без numpy).

У2: частота дискретизации — аргумент вызова (фактический параметр голоса),
не константа. У4: abort() прерывает воспроизведение между блоками записи.
"""

from __future__ import annotations

import contextlib
import logging
import threading

log = logging.getLogger(__name__)

STAGE_OPEN = "play-open"
STAGE_WRITE = "play-write"

DEFAULT_BLOCK_FRAMES = 4096


class AudioPlayerError(Exception):
    """Ошибка воспроизведения с этапом: play-open | play-write."""

    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        super().__init__(f"[{stage}] {message}")


class WavPlayer:
    """Блокирующее воспроизведение PCM int16 в потоке reply-worker."""

    def __init__(self, device: int | None = None, stream_factory=None) -> None:
        self._device = device
        self._stream_factory = stream_factory
        self._abort = threading.Event()

    @property
    def is_aborted(self) -> bool:
        return self._abort.is_set()

    def abort(self) -> None:
        """Остановить текущее воспроизведение (вызывается из control-потока, не блокирует)."""
        self._abort.set()

    def _open_stream(self, samplerate: int, channels: int):
        if self._stream_factory is not None:
            return self._stream_factory(
                samplerate=samplerate, channels=channels, dtype="int16", device=self._device
            )
        import sounddevice as sd

        return sd.RawOutputStream(
            samplerate=samplerate, channels=channels, dtype="int16", device=self._device
        )

    def play_blocking(
        self,
        pcm: bytes,
        samplerate: int,
        channels: int,
        sampwidth: int = 2,
        block_frames: int = DEFAULT_BLOCK_FRAMES,
    ) -> None:
        """Проигрывает PCM; частота/каналы — из аргументов (У2).

        Между блоками проверяется abort (У4). Устаревшее аудио не доигрывается.
        """
        if not pcm:
            raise AudioPlayerError(STAGE_WRITE, "пустой PCM")
        if samplerate <= 0 or channels <= 0:
            raise AudioPlayerError(
                STAGE_OPEN, f"некорректный формат: {samplerate} Гц, {channels} кан."
            )
        self._abort.clear()
        frame_bytes = channels * sampwidth
        block_bytes = block_frames * frame_bytes
        try:
            stream = self._open_stream(samplerate, channels)
        except Exception as exc:
            log.error("Не удалось открыть вывод звука (%s): %s", STAGE_OPEN, exc)
            raise AudioPlayerError(STAGE_OPEN, f"открытие потока: {exc}") from exc
        try:
            stream.start()
        except Exception as exc:
            with contextlib.suppress(Exception):
                _close_stream(stream)
            raise AudioPlayerError(STAGE_OPEN, f"старт потока: {exc}") from exc

        aborted = False
        try:
            offset = 0
            total = len(pcm)
            while offset < total:
                if self._abort.is_set():
                    aborted = True
                    break
                chunk = pcm[offset : offset + block_bytes]
                offset += len(chunk)
                try:
                    stream.write(chunk)
                except Exception as exc:
                    log.error("Ошибка записи в вывод звука (%s): %s", STAGE_WRITE, exc)
                    raise AudioPlayerError(STAGE_WRITE, f"write: {exc}") from exc
        finally:
            with contextlib.suppress(Exception):
                stream.stop()
            with contextlib.suppress(Exception):
                _close_stream(stream)
        if aborted:
            log.info("Воспроизведение прервано (cancel)")
        else:
            log.info("Воспроизведение завершено (%.1f Гц, %d байт)", samplerate, len(pcm))

    def stop(self) -> None:
        """Совместимость: остановка через abort()."""
        self.abort()


def _close_stream(stream) -> None:
    close = getattr(stream, "close", None)
    if callable(close):
        close()
