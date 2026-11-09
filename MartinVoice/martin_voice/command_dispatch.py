"""Командный путь MartinVoice: STT-текст → MartinAI → MartinBridge (без LLM/TTS).

Неизвестные фразы не создают игровую команду. Отправка идёт в отдельном
worker-потоке (BridgeClient синхронный), поэтому PTT/STT не блокируются.
Семантика повторяется за ReplyWorker: ограниченная очередь, отмена через
закрытие.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from martin_voice.voice_events import emit

log = logging.getLogger(__name__)

try:  # martin_ai is a separate package; absence disables the command path only.
    from martin_ai.client import BridgeClient
    from martin_ai.errors import MartinAIError
    from martin_ai.text_commands import parse_text_command

    _IMPORT_ERROR: Exception | None = None
except ImportError as exc:  # pragma: no cover - depends on deployment layout
    BridgeClient = None  # type: ignore[assignment]
    parse_text_command = None  # type: ignore[assignment]
    MartinAIError = Exception  # type: ignore[assignment]
    _IMPORT_ERROR = exc


_TERMINAL = {"completed", "refused", "aborted"}


@dataclass(frozen=True)
class CommandJob:
    phrase: str
    command: str
    utterance: str
    queued_at: float


@dataclass
class Observation:
    job: CommandJob
    client: Any
    command_id: str
    accepted_at: float
    signature: tuple = ()


class CommandDispatcher:
    """One delivery worker and one bounded observer; never wait for NPC work to send."""

    def __init__(
        self, *, port=8765, token_env="MARTINBRIDGE_TOKEN", timeout=2.0, wait_seconds=15.0
    ):
        self._port = port
        self._token_env = token_env
        self._timeout = timeout
        self._wait_seconds = wait_seconds
        self._queue: queue.Queue[CommandJob | None] = queue.Queue(maxsize=8)
        self._observations: queue.Queue[Observation] = queue.Queue(maxsize=8)
        self._thread: threading.Thread | None = None
        self._observer: threading.Thread | None = None
        self._closed = threading.Event()
        self._start_lock = threading.Lock()

    @staticmethod
    def available() -> bool:
        return parse_text_command is not None and BridgeClient is not None

    @staticmethod
    def import_error() -> str:
        return "" if _IMPORT_ERROR is None else "MartinAI import failed"

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None or self._closed.is_set() or not self.available():
                return
            self._thread = threading.Thread(target=self._run, name="martin-command", daemon=True)
            self._observer = threading.Thread(
                target=self._observe, name="martin-observe", daemon=True
            )
            self._thread.start()
            self._observer.start()

    def submit(self, text: str, *, utterance_id: str = "") -> bool:
        if self._closed.is_set() or not self.available():
            return False
        started = time.monotonic()
        utterance = utterance_id or uuid.uuid4().hex
        try:
            command = parse_text_command(text)
        except Exception:
            emit("not_sent", utterance, reason="unknown_phrase")
            return False
        emit("routed", utterance, command=command, route_ms=(time.monotonic() - started) * 1000)
        job = CommandJob(text, command, utterance, time.monotonic())
        try:
            self._queue.put_nowait(job)
            emit("queued", utterance, command=command)
            return True
        except queue.Full:
            emit("not_sent", utterance, command=command, reason="queue_full")
            return False

    def close(self, timeout: float = 2.0) -> None:
        self._closed.set()
        for thread in (self._thread, self._observer):
            if thread is not None:
                thread.join(timeout=timeout)
                if thread.is_alive():
                    log.warning("Waiting for in-flight HTTP to finish; no new commands will start")
                    thread.join()  # Preserve ownership; never claim shutdown while alive.

    def _run(self) -> None:
        while not self._closed.is_set():
            try:
                job = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if job is not None and not self._closed.is_set():
                self._dispatch(job)

    def _dispatch(self, job: CommandJob) -> None:
        if self._closed.is_set():
            return
        token = os.environ.get(self._token_env, "")
        if not token:
            emit("not_sent", job.utterance, command=job.command, reason="missing_token")
            return
        started = time.monotonic()
        emit(
            "sending", job.utterance, command=job.command, queue_ms=(started - job.queued_at) * 1000
        )
        try:
            client = BridgeClient(
                token,
                port=self._port,
                timeout=self._timeout,
                on_http=lambda method, elapsed, status: emit(
                    "http",
                    job.utterance,
                    command=job.command,
                    method=method,
                    elapsed_ms=elapsed,
                    status=status,
                ),
            )
            if self._closed.is_set():
                return
            receipt = client.command(job.command)
            accepted_at = time.monotonic()
            emit("sent", job.utterance, command=job.command)
            emit(
                "accepted",
                job.utterance,
                command=job.command,
                submit_ms=(accepted_at - started) * 1000,
            )
            self._report(job, receipt, accepted_at)
            if receipt.get("status") not in _TERMINAL:
                item = Observation(
                    job, client, receipt["command_id"], accepted_at, self._signature(receipt)
                )
                try:
                    self._observations.put_nowait(item)
                except queue.Full:
                    emit(
                        "observation_error",
                        job.utterance,
                        command=job.command,
                        reason="observation_queue_full",
                    )
        except MartinAIError as exc:
            stage = (
                "not_sent"
                if exc.code in {"invalid_configuration", "unauthorized", "no_game_session"}
                else "unknown"
            )
            emit(stage, job.utterance, command=job.command, reason=exc.code)
        except Exception:
            emit("unknown", job.utterance, command=job.command, reason="transport_error")

    def _observe(self) -> None:
        pending: list[Observation] = []
        while not self._closed.is_set():
            if not pending:
                try:
                    pending.append(self._observations.get(timeout=0.1))
                except queue.Empty:
                    continue
            while len(pending) < 8:
                try:
                    pending.append(self._observations.get_nowait())
                except queue.Empty:
                    break
            for item in pending[:]:
                if self._closed.is_set():
                    break
                if time.monotonic() - item.accepted_at >= self._wait_seconds:
                    emit("observation_timeout", item.job.utterance, command=item.job.command)
                    pending.remove(item)
                    continue
                try:
                    receipt = item.client.get_command(item.command_id)
                    signature = self._signature(receipt)
                    if signature != item.signature:
                        self._report(item.job, receipt, item.accepted_at)
                        item.signature = signature
                    if receipt.get("status") in _TERMINAL:
                        pending.remove(item)
                except Exception:
                    emit(
                        "observation_error",
                        item.job.utterance,
                        command=item.job.command,
                        reason="observation_unavailable",
                    )
                    pending.remove(item)
            if pending:
                self._closed.wait(0.1)
        for item in pending:
            emit("stopped", item.job.utterance, command=item.job.command)

    @staticmethod
    def _signature(receipt: dict) -> tuple:
        return (
            receipt.get("status"),
            (receipt.get("terminal") or {}).get("reason"),
            (receipt.get("observation") or {}).get("current"),
        )

    @staticmethod
    def _report(job: CommandJob, receipt: dict, accepted_at: float) -> None:
        reason = (receipt.get("terminal") or {}).get("reason") or ""
        observed = (receipt.get("observation") or {}).get("current") or ""
        if reason == "mode_confirmed" and job.command != "follow_player":
            emit(
                "mode_confirmed",
                job.utterance,
                command=job.command,
                confirmation_ms=(time.monotonic() - accepted_at) * 1000,
            )
        if job.command == "follow_player" and observed in {
            "follow_target_set",
            "in_range",
            "movement_observed",
            "approach_observed",
        }:
            emit(
                "target_confirmed",
                job.utterance,
                command=job.command,
                confirmation_ms=(time.monotonic() - accepted_at) * 1000,
            )
        if reason == "observation_window_expired":
            emit("observation_timeout", job.utterance, command=job.command, reason=reason)
        emit(
            "unverified",
            job.utterance,
            command=job.command,
            status=receipt.get("status"),
            reason=reason,
            observed=observed,
            execution_verified=False,
            observation_ms=(time.monotonic() - accepted_at) * 1000,
        )
