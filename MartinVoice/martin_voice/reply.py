"""Фоновый воркер голосового ответа: LLM → TTS → воспроизведение.

Один поток на всю цепочку. submit() — неблокирующий, drop-oldest под lock [У5].
cancel_pending() — полная отмена устаревшего ответа при новом PTT [У4]:
дренаж очереди + epoch-счётчик + player.abort().
"""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from martin_voice.audio_output import AudioPlayerError, WavPlayer
from martin_voice.llm.client import ChatBackend, LlmError
from martin_voice.speech.transcriber import ShutdownReport, TranscriptionResult
from martin_voice.tts import TtsBackend, TtsError

log = logging.getLogger(__name__)

STAGE_REPLY = "reply"

QUEUE_MAX = 4
_SHUTDOWN_TIMEOUT = 10.0

_SENTINEL: object = object()


class ReplyError(Exception):
    """Ошибка цепочки ответа: reply | llm-* | tts-* | play-*."""

    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        super().__init__(f"[{stage}] {message}")


@dataclass(frozen=True)
class ReplyResult:
    """Успешный ответ: реплика пользователя → LLM → озвучено."""

    source_path: Path
    user_text: str
    language: str | None
    reply_text: str
    llm_s: float
    tts_s: float
    play_s: float


@dataclass(frozen=True)
class _Job:
    result: TranscriptionResult
    epoch: int


class ReplyWorker:
    """Очередь ответов + единственный consumer-поток (LLM+TTS+play)."""

    def __init__(
        self,
        backend: ChatBackend | None,
        tts: TtsBackend | None,
        player: WavPlayer | None,
        maxsize: int = QUEUE_MAX,
        on_result: Callable[[ReplyResult | ReplyError], None] | None = None,
    ) -> None:
        self._backend = backend
        self._tts = tts
        self._player = player
        self._on_result = on_result
        self._queue: queue.Queue[_Job | object] = queue.Queue(maxsize=maxsize)
        self._lock = threading.Lock()  # сериализует submit/cancel [У5]
        self._epoch = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="reply-worker", daemon=True)
        self._thread.start()

    def submit(self, result: TranscriptionResult) -> bool:
        """Неблокирующая постановка. Drop-oldest при Full атомарно под lock [У5]."""
        if self._thread is None or not self._thread.is_alive():
            log.warning("ReplyWorker не запущен, ответ пропущен (%s)", STAGE_REPLY)
            return False
        job = _Job(result=result, epoch=self._epoch)
        with self._lock:
            try:
                self._queue.put_nowait(job)
            except queue.Full:
                dropped: object = None
                with contextlib.suppress(queue.Empty):
                    dropped = self._queue.get_nowait()
                if isinstance(dropped, _Job):
                    log.warning(
                        "Reply-очередь полна: drop-oldest %s (%s)",
                        dropped.result.path.name,
                        STAGE_REPLY,
                    )
                try:
                    self._queue.put_nowait(job)
                except queue.Full:
                    return False
        return True

    def cancel_pending(self) -> None:
        """Полная отмена устаревшего ответа при новом PTT [У4].

        Не блокирует control-поток: только lock, дренаж, epoch++, player.abort().
        Worker сам пропускает устаревшие job по epoch.
        """
        with self._lock:
            self._epoch += 1
            drained = 0
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, _Job):
                    drained += 1
        if self._player is not None:
            self._player.abort()
        log.info("Reply отменён: epoch=%d, снято из очереди: %d", self._epoch, drained)

    def shutdown(self, timeout: float = _SHUTDOWN_TIMEOUT) -> ShutdownReport:
        """Остановка без ложного «остановлен»: thread_stopped только по join."""
        if self._thread is None:
            return ShutdownReport(
                thread_stopped=True, remaining_tasks=0, in_progress=None, timed_out=False
            )
        self._stop.set()
        with self._lock, contextlib.suppress(queue.Full):
            self._queue.put_nowait(_SENTINEL)
        self._thread.join(timeout=timeout)
        alive = self._thread.is_alive()
        remaining = self._queue.qsize()
        if alive:
            log.warning(
                "Shutdown reply: поток НЕ завершился за %.1f с, осталось заданий: %d (%s)",
                timeout,
                remaining,
                STAGE_REPLY,
            )
        else:
            log.info("Shutdown reply: поток остановлен, осталось заданий: %d", remaining)
        return ShutdownReport(
            thread_stopped=not alive,
            remaining_tasks=remaining,
            in_progress=None,
            timed_out=alive,
        )

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is _SENTINEL:
                break
            if not isinstance(item, _Job):
                continue
            if item.epoch != self._epoch:
                log.debug("Reply: устаревший job пропущен %s", item.result.path.name)
                continue
            try:
                outcome = self._process(item)
            except Exception as exc:  # worker не должен падать
                log.error("Неожиданная ошибка reply (%s): %s", STAGE_REPLY, exc)
                self._notify(ReplyError(STAGE_REPLY, str(exc)))
            else:
                if outcome is not None:
                    self._notify(outcome)

    def _process(self, item: _Job) -> ReplyResult | ReplyError | None:
        """Один ответ: LLM → TTS → play; между этапами сверка epoch [У4]."""
        result = item.result
        if self._backend is None:
            log.info("LLM отключён — ответ не формируется (%s)", result.path.name)
            return None
        try:
            reply = self._backend.complete(result.text, result.language)
        except LlmError as exc:
            log.error("LLM: %s", exc)
            return ReplyError(exc.stage, str(exc))
        if item.epoch != self._epoch:
            log.info("Reply cancel до TTS: %s", result.path.name)
            return None
        print(f"[LLM] {reply.text}")
        llm_s = reply.processing_s

        tts_started = time.monotonic()
        audio = None
        if self._tts is None or not self._tts.is_ready:
            log.info("TTS не готов — только текстовый ответ")
        else:
            try:
                audio = self._tts.synthesize(reply.text, result.language)
            except TtsError as exc:
                log.error("TTS: %s", exc)
                return ReplyError(exc.stage, str(exc))
        tts_s = time.monotonic() - tts_started
        if item.epoch != self._epoch:
            log.info("Reply cancel до play: %s", result.path.name)
            return None

        play_s = 0.0
        if audio is not None and self._player is not None:
            play_started = time.monotonic()
            try:
                self._player.play_blocking(
                    audio.pcm,
                    samplerate=audio.samplerate,  # У2: фактический rate голоса
                    channels=audio.channels,
                    sampwidth=audio.sampwidth,
                )
            except AudioPlayerError as exc:
                log.error("Play: %s", exc)
                return ReplyError(exc.stage, str(exc))
            play_s = time.monotonic() - play_started

        return ReplyResult(
            source_path=result.path,
            user_text=result.text,
            language=result.language,
            reply_text=reply.text,
            llm_s=llm_s,
            tts_s=tts_s,
            play_s=play_s,
        )

    def _notify(self, outcome: ReplyResult | ReplyError) -> None:
        if self._on_result is None:
            return
        try:
            self._on_result(outcome)
        except Exception as exc:
            log.warning("Ошибка on_result reply (%s): %s", STAGE_REPLY, exc)
