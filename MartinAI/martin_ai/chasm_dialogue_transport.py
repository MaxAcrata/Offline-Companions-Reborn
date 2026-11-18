"""Narrow loopback transport: no game writes, redirects, proxies or POST retries."""

from __future__ import annotations

import http.client
import json
import math
import re
from pathlib import Path

from .chasm_memory_policy import HomeError
from .chasm_text import snapshot, snapshot_facts
from .client import _reject_constant, _strict_object

CHAT = re.compile(r"a3-[0-9a-f]{64}-[0-9a-f]{32}")
BASE = "/api/headless/v1/live-chats"
MAX_BYTES = 1024 * 1024


class LocalJSON:
    def __init__(self, port: int, timeout: float = 120, token: str | None = None):
        if (
            type(port) is not int
            or not 1024 <= port <= 65535
            or type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0.1 <= timeout <= 300
        ):
            raise HomeError("invalid_transport")
        if token is not None and re.fullmatch(r"[0-9a-fA-F]{64}", token) is None:
            raise HomeError("invalid_bridge_token")
        self.port, self.timeout, self._token = port, timeout, token

    def _allowed(self, method: str, path: str, body: dict | None):
        if self._token is not None:
            return (
                method == "GET" and path in {"/v1/health", "/v1/state"} and body is None
            )
        if method == "GET":
            return body is None and (
                path == "/health"
                or (
                    path.startswith(BASE + "/")
                    and CHAT.fullmatch(path[len(BASE) + 1 :])
                )
            )
        if method != "POST" or not isinstance(body, dict):
            return False
        if path == BASE:
            return (
                set(body) == {"id", "groupId", "title"}
                and isinstance(body["id"], str)
                and CHAT.fullmatch(body["id"])
                and body["title"] == body["groupId"] == body["id"]
            )
        if not path.startswith(BASE + "/"):
            return False
        tail = path.removeprefix(BASE + "/").split("/")
        if len(tail) != 2 or not CHAT.fullmatch(tail[0]):
            return False
        if tail[1] == "presence":
            return body == presence(tail[0])
        if tail[1] == "generate":
            return (
                set(body)
                == {
                    "message",
                    "participantId",
                    "responseFormat",
                    "extraContext",
                    "forceCharacterId",
                    "forceParticipantId",
                    "actionBookScopes",
                }
                and isinstance(body["message"], str)
                and 1 <= len(body["message"].strip()) <= 4000
                and isinstance(body["extraContext"], str)
                and len(body["extraContext"]) <= 12000
                and body["participantId"] == "player"
                and body["forceParticipantId"] == "npc:martin"
                and body["forceCharacterId"] == "Martin"
                and body["responseFormat"] == "text"
                and body["actionBookScopes"] == []
            )
        return False

    def request(self, method: str, path: str, body: dict | None = None) -> dict:
        if not self._allowed(method, path, body):
            raise HomeError("route_or_payload_denied")
        headers = {"Content-Type": "application/json"}
        if self._token is not None:
            headers["Authorization"] = "Bearer " + self._token
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            conn.request(
                method,
                path,
                None
                if body is None
                else json.dumps(body, allow_nan=False).encode("utf-8"),
                headers,
            )
            response = conn.getresponse()
            raw = response.read(MAX_BYTES + 1)
            if response.status != 200:
                raise HomeError("local_http_error")
            if (
                len(raw) > MAX_BYTES
                or response.getheader("Content-Type", "").split(";")[0].strip().lower()
                != "application/json"
            ):
                raise HomeError("local_protocol_error")
            result = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_strict_object,
                parse_constant=_reject_constant,
            )
            serialized = json.dumps(result, allow_nan=False)
            if not isinstance(result, dict) or (
                self._token and self._token in serialized
            ):
                raise HomeError("local_protocol_error")
            return result
        except (OSError, http.client.HTTPException):
            raise HomeError("local_unavailable_no_retry") from None
        except (ValueError, RecursionError):
            raise HomeError("local_protocol_error") from None
        finally:
            conn.close()

    def current(self):
        if self._token is None:
            raise HomeError("bridge_client_required")
        return snapshot(
            self.request("GET", "/v1/health"), self.request("GET", "/v1/state")
        )

    def current_details(self):
        """Validated snapshot plus facts/telemetry flag for diagnostics."""
        if self._token is None:
            raise HomeError("bridge_client_required")
        return snapshot_facts(
            self.request("GET", "/v1/health"), self.request("GET", "/v1/state")
        )

    def ready(self, home: Path):
        health = self.request("GET", "/health")
        if (
            health.get("ok") is not True
            or not isinstance(health.get("data_root"), str)
            or Path(health["data_root"]).resolve() != home.resolve() / "data"
        ):
            raise HomeError("wrong_chasm_home")


def presence(chat: str) -> dict:
    return {
        "replace": True,
        "participants": [
            {
                "participantId": "player",
                "type": "player",
                "name": "Игрок (текст)",
                "present": True,
                "audible": True,
            },
            {
                "participantId": "npc:martin",
                "type": "npc",
                "characterId": "Martin",
                "name": "Martin",
                "present": True,
                "audible": True,
                "metadata": {"source": "dialogue-a3", "scene": chat},
            },
        ],
    }
