"""Real sockets and subprocess CLI against a fake Stage A server, never Valheim."""

import copy
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from martin_ai import BridgeClient


@pytest.fixture
def server(token, health, record):
    stats = SimpleNamespace(posts=[], commands={}, accepted=0, drop_first=False)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log requests or credentials.

        def send_json(self, status, value):
            body = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def authorized(self):
            if self.headers.get("Authorization") != "Bearer " + token:
                self.send_json(
                    401, {"api_version": "1", "error": {"code": "unauthorized"}}
                )
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path == "/v1/health":
                self.send_json(200, health)
            elif self.path == "/v1/state":
                self.send_json(200, health | {"stale": False, "companion": None})
            else:
                found = next(
                    (
                        value
                        for value in stats.commands.values()
                        if self.path == "/v1/commands/" + value["command_id"]
                    ),
                    None,
                )
                if found is None:
                    self.send_json(
                        404,
                        {"api_version": "1", "error": {"code": "command_not_found"}},
                    )
                else:
                    self.send_json(
                        200,
                        found
                        | {
                            "status": "completed",
                            "invocation": "called",
                            "terminal": {
                                "verdict": "not_confirmed",
                                "reason": "observation_window_expired",
                            },
                        },
                    )

        def do_POST(self):
            if not self.authorized():
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(min(length, 4096))
            stats.posts.append((self.path, dict(self.headers), body))
            payload = json.loads(body)
            request_id = payload["client_request_id"]
            if request_id not in stats.commands:
                stats.accepted += 1
                stats.commands[request_id] = copy.deepcopy(
                    record | {"command_id": f"abc123-{stats.accepted}"}
                )
            if stats.drop_first and len(stats.posts) == 1:
                # Accepted, but client cannot know: retry must use the original UUID.
                self.close_connection = True
                return
            self.send_json(202, stats.commands[request_id])

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield httpd.server_port, stats
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def test_real_http_framing_all_routes(token, server, health):
    port, stats = server
    client = BridgeClient(token, port=port)
    assert client.health() == health
    assert client.state()["stale"] is False
    accepted = client.follow()
    final = client.wait_for_command(accepted["command_id"])
    assert final["status"] == "completed" and final["execution_verified"] is False
    assert stats.accepted == 1
    path, headers, body = stats.posts[0]
    assert path == "/v1/commands"
    assert headers["Host"] == f"127.0.0.1:{port}"
    assert headers["Authorization"] == "Bearer " + token
    assert int(headers["Content-Length"]) == len(body)
    assert headers["Content-Type"] == "application/json; charset=utf-8"
    assert json.loads(body)["command"] == "follow_player"


def test_real_lost_post_reply_is_not_reposted(token, server):
    # S2.8: an ambiguous loss (reply dropped after the server accepted the POST)
    # must not re-POST a protected command — one attempt only. The server-side
    # request-id dedup stays covered by the store-level tests.
    from martin_ai.errors import RequestTimeout, ServerUnavailable

    port, stats = server
    stats.drop_first = True
    with pytest.raises((RequestTimeout, ServerUnavailable)):
        BridgeClient(token, port=port).follow()
    assert len(stats.posts) == 1 and stats.accepted == 1


@pytest.mark.parametrize(
    "command,phrase",
    [
        ("health", None),
        ("state", None),
        ("follow", None),
        ("text", "Мартин, за мной"),
        ("text", "Мартин, дерево"),
        ("text", "Мартин, камень"),
        ("text", "Мартин, ремонт"),
    ],
)
def test_cli_subprocess_outside_project(token, server, tmp_path, command, phrase):
    port, stats = server
    module_root = Path(__file__).resolve().parents[1]
    env = os.environ | {
        "MARTINBRIDGE_TOKEN": token,
        "PYTHONPATH": str(module_root),
        "HTTP_PROXY": "http://127.0.0.1:1",
    }
    result = subprocess.run(
        [sys.executable, "-m", "martin_ai", "--port", str(port), command]
        + ([] if phrase is None else [phrase]),
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert token not in result.stdout
    payload = json.loads(result.stdout)
    assert payload["api_version"] == "1"
    if command in {"follow", "text"}:
        assert (
            payload["status"] == "completed" and payload["execution_verified"] is False
        )
        assert stats.accepted == 1
    else:
        assert not stats.posts
