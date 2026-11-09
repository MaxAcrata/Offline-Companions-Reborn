"""Synchronous stdlib HTTP client, fixed loopback destination and bounded retries."""

import copy
import http.client
import json
import math
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .errors import (
    AuthenticationError,
    CommandNotFound,
    ConfigurationError,
    HttpError,
    MartinAIError,
    ProtocolError,
    RequestTimeout,
    ServerUnavailable,
)

JsonObject = dict[str, Any]
RETRY_WINDOW_SECONDS = 10.0  # Conservative: strictly less than the server's 60s TTL.
MAX_RESPONSE_BYTES = 1024 * 1024
_COMMAND_ID = re.compile(r"[a-z0-9-]{1,128}")
_TERMINAL = {"completed", "refused", "aborted"}
_COMMANDS = {"follow_player", "gather_wood", "gather_stone", "repair_restock"}
_HTTP_CODES = {
    "queue_full",
    "history_full",
    "transport_unavailable",
    "idempotency_conflict",
    "invalid_command",
    "invalid_json",
    "body_too_large",
    "unsupported_media_type",
    "method_not_allowed",
    "route_not_found",
}


def _duration(value: float, low: float, high: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and low <= value <= high
    )


def _strict_object(pairs: list[tuple[str, Any]]) -> JsonObject:
    result: JsonObject = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Nonfinite JSON")


@dataclass
class FollowRequest:
    """One intention, owned by its client; retain this object after an ambiguous error.

    Use BridgeClient.new_follow() instead of constructing requests. Private fields
    must not be changed. No token, disk persistence or global request cache.
    """

    _client: "BridgeClient" = field(repr=False)
    _session: tuple[int, str] = field(repr=False)
    _created: float = field(repr=False)
    _command: str = field(default="follow_player", repr=False)
    _uuid: uuid.UUID = field(default_factory=uuid.uuid4, repr=False)
    _receipt: JsonObject | None = field(default=None, repr=False)

    @property
    def client_request_id(self) -> str:
        return str(self._uuid)


class BridgeClient:
    """No redirects, proxy environment, credentials in URLs or token logging.

    Methods are synchronous. Use one client/request from one control thread.
    """

    def __init__(
        self,
        token: str,
        *,
        port: int = 8765,
        timeout: float = 2.0,
        on_http: Callable[[str, float, int | None], None] | None = None,
    ) -> None:
        if (
            not isinstance(token, str)
            or re.fullmatch(r"[0-9a-fA-F]{64}", token) is None
            or type(port) is not int
            or not 1024 <= port <= 65535
            or not _duration(timeout, 0.1, 10)
        ):
            raise ConfigurationError()
        self._token = token
        self.port = port
        self.timeout = timeout
        self._on_http = on_http

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: JsonObject | None = None,
        timeout: float | None = None,
    ) -> JsonObject:
        payload = None if body is None else json.dumps(body).encode("utf-8")
        headers = {
            "Authorization": "Bearer " + self._token,
            "Accept": "application/json",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        # HTTPConnection sends the literal Host 127.0.0.1:port required by Stage A.
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=self.timeout if timeout is None else timeout
        )
        started = time.monotonic()
        status = None
        try:
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            status = response.status
            if status in (401, 403):
                raise AuthenticationError(status)
            if status == 404 and path.startswith("/v1/commands/"):
                raise CommandNotFound()
            data = response.read(MAX_RESPONSE_BYTES + 1)
            if status != (202 if method == "POST" else 200):
                code = "http_error"
                # Never expose arbitrary server messages, headers or response bodies.
                try:
                    error = json.loads(data).get("error", {}).get("code")
                    if error in _HTTP_CODES:
                        code = error
                except (ValueError, AttributeError, TypeError, RecursionError):
                    pass
                raise HttpError(status, code)
            if (
                len(data) > MAX_RESPONSE_BYTES
                or response.getheader("Content-Type", "").split(";")[0].strip().lower()
                != "application/json"
            ):
                raise ProtocolError()
            try:
                text = data.decode("utf-8")
                # Reject accidental secret reflection before returning anything to CLI.
                if self._token in text:
                    raise ProtocolError()
                result = json.loads(
                    text,
                    object_pairs_hook=_strict_object,
                    parse_constant=_reject_constant,
                )
                # Also detect escaped reflections and numeric overflow (e.g. 1e400).
                if self._token in json.dumps(result, allow_nan=False):
                    raise ProtocolError()
            except (ValueError, RecursionError):
                raise ProtocolError() from None
            if not isinstance(result, dict) or result.get("api_version") != "1":
                raise ProtocolError()
            return result
        except TimeoutError:
            raise RequestTimeout() from None
        except (OSError, http.client.HTTPException):
            raise ServerUnavailable() from None
        finally:
            connection.close()
            if self._on_http is not None:
                try:
                    self._on_http(method, (time.monotonic() - started) * 1000, status)
                except Exception:
                    # Disable broken metrics without changing the transport result.
                    self._on_http = None

    @staticmethod
    def _session(snapshot: JsonObject) -> tuple[int, str] | None:
        if snapshot.get("game_session") == "none":
            return None
        epoch, world = snapshot.get("session_epoch"), snapshot.get("world_uid")
        if (
            snapshot.get("game_session") != "active"
            or type(epoch) is not int
            or not isinstance(world, str)
            or not world
        ):
            raise ProtocolError()
        return epoch, world

    def health(self) -> JsonObject:
        return self._health(self.timeout)

    def _health(self, timeout: float) -> JsonObject:
        result = self._request("GET", "/v1/health", timeout=timeout)
        self._session(result)
        if result.get("transport") not in ("ready", "stopped"):
            raise ProtocolError()
        return result

    def state(self) -> JsonObject:
        result = self._request("GET", "/v1/state")
        self._session(result)
        if type(result.get("stale")) is not bool:
            raise ProtocolError()
        return result  # Stale data is historical; never used to authorize a command.

    @staticmethod
    def _command(result: JsonObject, expected_id: str | None = None) -> JsonObject:
        command_id = result.get("command_id")
        status = result.get("status")
        terminal = result.get("terminal")
        if (
            not isinstance(command_id, str)
            or _COMMAND_ID.fullmatch(command_id) is None
            or (expected_id is not None and command_id != expected_id)
            or result.get("command") not in _COMMANDS
            or not isinstance(status, str)
            or status not in {"queued", "observing", *_TERMINAL}
            or result.get("invocation") not in ("called", "not_called")
            or result.get("execution_verified") is not False
            or type(result.get("session_epoch")) is not int
        ):
            raise ProtocolError()
        if status in _TERMINAL:
            verdict = "not_confirmed" if status == "completed" else status
            if not isinstance(terminal, dict) or terminal.get("verdict") != verdict:
                raise ProtocolError()
        elif terminal is not None:
            raise ProtocolError()
        return result  # completed/not_confirmed is never proof of Follow execution.

    def get_command(self, command_id: str) -> JsonObject:
        return self._get_command(command_id, self.timeout)

    def _get_command(self, command_id: str, timeout: float) -> JsonObject:
        if not isinstance(command_id, str) or _COMMAND_ID.fullmatch(command_id) is None:
            raise MartinAIError("invalid_command_id", "Invalid command identifier.")
        return self._command(
            self._request("GET", "/v1/commands/" + command_id, timeout=timeout),
            command_id,
        )

    def new_follow(self) -> FollowRequest:
        health = self.health()
        session = self._session(health)
        if session is None:
            raise MartinAIError(
                "no_game_session", "No active game session; no POST sent."
            )
        if health["transport"] != "ready":
            raise ServerUnavailable()
        return FollowRequest(self, session, time.monotonic())

    @staticmethod
    def _remaining(request: FollowRequest) -> float:
        remaining = RETRY_WINDOW_SECONDS - (time.monotonic() - request._created)
        if remaining <= 0:
            raise MartinAIError(
                "retry_window_expired",
                "Retry window expired; outcome may be unknown. "
                "Do not repeat this intention.",
            )
        return remaining

    def submit_follow(self, request: FollowRequest) -> JsonObject:
        """At most two attempts per call, same UUID, <=10s from new_follow().

        After a known acceptance, return the cached receipt without another POST.
        Read current state using get_command()/wait_for_command().
        """
        if not isinstance(request, FollowRequest) or request._client is not self:
            raise MartinAIError(
                "invalid_request", "Use a request created by this client."
            )
        if request._receipt is not None:
            return copy.deepcopy(request._receipt)
        for attempt in range(2):
            try:
                health = self._health(min(self.timeout, self._remaining(request)))
                if self._session(health) != request._session:
                    raise MartinAIError(
                        "session_changed",
                        "Game session changed; request will not be resent.",
                    )
                if health["transport"] != "ready":
                    raise ServerUnavailable()
                result = self._command(
                    self._request(
                        "POST",
                        "/v1/commands",
                        body={
                            "command": request._command,
                            "client_request_id": request.client_request_id,
                        },
                        timeout=min(self.timeout, self._remaining(request)),
                    )
                )
                if result["session_epoch"] != request._session[0]:
                    raise MartinAIError(
                        "session_changed",
                        "Session changed during POST; inspect outcome.",
                    )
                request._receipt = copy.deepcopy(result)
                return result
            except (ServerUnavailable, RequestTimeout, HttpError) as error:
                if attempt == 1 or (
                    isinstance(error, HttpError) and error.http_status != 503
                ):
                    raise
                time.sleep(min(0.2, self._remaining(request)))
        raise AssertionError("unreachable")

    def follow(self) -> JsonObject:
        return self.submit_follow(self.new_follow())

    def new_command(self, command: str) -> FollowRequest:
        if command not in _COMMANDS:
            raise MartinAIError("invalid_command", "Unknown command name.")
        health = self.health()
        session = self._session(health)
        if session is None:
            raise MartinAIError(
                "no_game_session", "No active game session; no POST sent."
            )
        if health["transport"] != "ready":
            raise ServerUnavailable()
        return FollowRequest(self, session, time.monotonic(), command)

    def command(self, command: str) -> JsonObject:
        return self.submit_follow(self.new_command(command))

    def wait_for_command(
        self, command_id: str, *, timeout: float = 15.0, poll_interval: float = 0.25
    ) -> JsonObject:
        if not _duration(timeout, 0.1, 30) or not _duration(poll_interval, 0.05, 5):
            raise MartinAIError(
                "invalid_wait", "Wait must be 0.1..30s; interval 0.05..5s."
            )
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MartinAIError(
                    "poll_timeout",
                    "Observation wait timed out; "
                    "the command was not cancelled or resubmitted.",
                )
            result = self._get_command(command_id, min(self.timeout, remaining))
            if result["status"] in _TERMINAL:
                return result
            time.sleep(min(poll_interval, max(0, deadline - time.monotonic())))
