"""Командный путь MartinVoice: STT-текст → MartinAI → MartinBridge (без LLM/TTS).

Неизвестные фразы не создают игровую команду. Отправка идёт в отдельном
worker-потоке (BridgeClient синхронный), поэтому PTT/STT не блокируются.
Семантика повторяется за ReplyWorker: ограниченная очередь, отмена через
закрытие.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import threading
from dataclasses import dataclass
from typing import Any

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


@dataclass
class CommandResult:
    """Итог отправки одной команды (для лога/печати)."""

    phrase: str
    command: str
    status: str
    detail: str = ""


class CommandDispatcher:
    """Очередь команд + один worker-поток. Не блокирует STT и PTT."""

    def __init__(
        self,
        *,
        port: int = 8765,
        token_env: str = "MARTINBRIDGE_TOKEN",
        timeout: float = 2.0,
        wait_seconds: float = 15.0,
    ) -> None:
        self._port = port
        self._token_env = token_env
        self._timeout = timeout
        self._wait_seconds = wait_seconds
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=8)
        self._thread: threading.Thread | None = None
        self._closed = threading.Event()

    @staticmethod
    def available() -> bool:
        return parse_text_command is not None and BridgeClient is not None

    @staticmethod
    def import_error() -> str:
        return "" if _IMPORT_ERROR is None else f"{_IMPORT_ERROR}"

    def start(self) -> None:
        if self._thread is not None or not self.available():
            return
        self._thread = threading.Thread(target=self._run, name="martin-command", daemon=True)
        self._thread.start()
        log.info(
            "command-dispatch: ready (port=%s, token env=%s)",
            self._port,
            self._token_env,
        )

    def submit(self, text: str) -> bool:
        """Поставить распознанный текст в очередь команд.

        Возвращает True только если фраза — известная игровая команда и она
        поставлена в очередь. Неизвестные фразы дают False (не команда).
        """
        if self._closed.is_set() or not self.available():
            return False
        try:
            parse_text_command(text)
        except MartinAIError:
            return False
        except Exception:  # noqa: BLE001 - never break the STT thread
            return False
        try:
            self._queue.put_nowait(text)
            return True
        except queue.Full:
            return False

    def close(self, timeout: float = 2.0) -> None:
        self._closed.set()
        if self._thread is not None:
            with contextlib.suppress(queue.Full):
                self._queue.put_nowait(None)
            self._thread.join(timeout=timeout)
            self._thread = None

    def _run(self) -> None:
        while not self._closed.is_set():
            try:
                text = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if text is None:
                break
            try:
                self._dispatch(text)
            except Exception:  # noqa: BLE001 - worker must survive any client error
                log.exception("command-dispatch: unexpected failure")

    def _dispatch(self, text: str) -> None:
        try:
            command = parse_text_command(text)
        except MartinAIError:
            log.info("command-dispatch: not a game command — ignoring")
            return
        token = os.environ.get(self._token_env, "")
        if not token:
            log.warning(
                "command-dispatch: %s is empty — command '%s' not sent",
                self._token_env,
                command,
            )
            return
        try:
            client = BridgeClient(token, port=self._port, timeout=self._timeout)
            receipt = client.command(command)
            command_id = receipt.get("command_id", "?")
            if receipt.get("status") not in {"completed", "refused", "aborted"}:
                receipt = client.wait_for_command(command_id, timeout=self._wait_seconds)
            self._report(command, receipt)
        except MartinAIError as exc:
            log.error("command-dispatch: %s failed: %s", command, exc)
        except Exception:  # noqa: BLE001 - network/protocol errors are expected here
            log.exception("command-dispatch: %s transport failure", command)

    @staticmethod
    def _report(command: str, receipt: dict[str, Any]) -> None:
        status = receipt.get("status", "?")
        reason = (receipt.get("terminal") or {}).get("reason") or ""
        observed = (receipt.get("observation") or {}).get("current") or ""
        invocation = receipt.get("invocation", "?")
        # completed is never proof of NPC work — log it as an observation only.
        print(
            f"[CMD] {command}: status={status} invocation={invocation} "
            f"observation={observed or '-'} reason={reason or '-'} "
            f"(execution_verified={receipt.get('execution_verified')})"
        )
