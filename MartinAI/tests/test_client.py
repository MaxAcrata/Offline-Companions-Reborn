import http.client
import json
import math
import uuid

import pytest

from martin_ai import BridgeClient
from martin_ai.client import MAX_RESPONSE_BYTES
from martin_ai.errors import (
    AuthenticationError,
    CommandNotFound,
    ConfigurationError,
    HttpError,
    MartinAIError,
    ProtocolError,
    RequestTimeout,
    ServerUnavailable,
)


def test_health_authorized_fixed_loopback(token, wire, health):
    wire.add(health)
    client = BridgeClient(token, port=9000, timeout=1.25)
    assert client.health() == health
    call = wire.requests()[0]
    assert call.args == ("GET", "/v1/health")
    assert call.kwargs["headers"]["Authorization"] == "Bearer " + token
    assert call.kwargs["body"] is None
    assert wire.addresses == [(("127.0.0.1", 9000), {"timeout": 1.25})]
    wire.connections[0].close.assert_called_once()
    assert token not in repr(client)


@pytest.mark.parametrize(
    "overrides",
    [
        {"token": ""},
        {"token": "bad"},
        {"token": None},
        {"token": "g" * 64},
        {"port": 1023},
        {"port": 65536},
        {"port": True},
        {"port": "8765"},
        {"timeout": 0},
        {"timeout": 11},
        {"timeout": math.nan},
        {"timeout": math.inf},
        {"timeout": "2"},
        {"timeout": True},
    ],
)
def test_invalid_configuration(token, overrides):
    with pytest.raises(ConfigurationError):
        BridgeClient(**({"token": token} | overrides))


@pytest.mark.parametrize("active,stale", [(False, True), (True, True), (True, False)])
def test_state_is_historical_not_authorization(token, wire, health, active, stale):
    state = health | {
        "game_session": "active" if active else "none",
        "stale": stale,
        "companion": None,
        "observed_at_utc": None,
    }
    wire.add(state)
    assert BridgeClient(token).state() == state
    assert wire.requests()[0].args == ("GET", "/v1/state")


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_no_secret(token, wire, status):
    wire.add({}, status=status, raw=token.encode())
    with pytest.raises(AuthenticationError) as caught:
        BridgeClient(token).health()
    assert token not in str(caught.value)
    assert token not in repr(caught.value)
    wire.connections[0].close.assert_called_once()


@pytest.mark.parametrize(
    "status,code",
    [
        (400, "invalid_json"),
        (405, "method_not_allowed"),
        (409, "idempotency_conflict"),
        (413, "body_too_large"),
        (415, "unsupported_media_type"),
        (429, "http_error"),
        (500, "http_error"),
        (503, "queue_full"),
    ],
)
def test_http_errors_sanitized(token, wire, status, code):
    wire.add({"error": {"code": code, "message": token}}, status=status)
    with pytest.raises(HttpError) as caught:
        BridgeClient(token).health()
    assert caught.value.http_status == status and caught.value.code == code
    assert token not in str(caught.value)


@pytest.mark.parametrize(
    "error,expected",
    [
        (TimeoutError("private socket detail"), RequestTimeout),
        (ConnectionRefusedError("private socket detail"), ServerUnavailable),
        (ConnectionResetError("private socket detail"), ServerUnavailable),
        (http.client.RemoteDisconnected("private socket detail"), ServerUnavailable),
    ],
)
def test_transport_failures_safe_and_close(token, wire, error, expected):
    wire.fail(error)
    with pytest.raises(expected) as caught:
        BridgeClient(token).health()
    assert "private" not in str(caught.value)
    wire.connections[0].close.assert_called_once()


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"[]",
        b"null",
        b"{}",
        b"{",
        b"\xff",
        b'{"api_version":"2"}',
        b'{"api_version":"1","api_version":"1"}',
        b'{"api_version":"1","x":NaN}',
    ],
)
def test_invalid_json(token, wire, raw):
    wire.add({}, raw=raw)
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_oversized_body_and_content_type(token, wire, health):
    wire.add({}, raw=b"x" * (MAX_RESPONSE_BYTES + 1))
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()
    wire.add(health, content_type="text/html")
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_no_redirect_following_or_token_forwarding(token, wire):
    wire.add({}, status=302, raw=b"")
    with pytest.raises(HttpError):
        BridgeClient(token).health()
    assert len(wire.requests()) == 1


def test_reflected_secret_rejected(token, wire, health):
    wire.add(health | {"unexpected": token})
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_no_session_no_post(token, wire, health):
    wire.add(health | {"game_session": "none", "world_uid": None})
    with pytest.raises(MartinAIError, match="No active") as caught:
        BridgeClient(token).follow()
    assert caught.value.code == "no_game_session" and not wire.requests("POST")


def test_new_intentions_have_new_uuids(token, wire, health, record):
    client = BridgeClient(token)
    for number in (1, 2):
        wire.add(health)
        wire.add(health)
        wire.add(record | {"command_id": f"abc123-{number}"}, status=202)
        client.follow()
    bodies = [json.loads(call.kwargs["body"]) for call in wire.requests("POST")]
    assert all(body["command"] == "follow_player" for body in bodies)
    assert all(uuid.UUID(body["client_request_id"]).version == 4 for body in bodies)
    assert bodies[0]["client_request_id"] != bodies[1]["client_request_id"]
    assert (
        wire.requests("POST")[0].kwargs["headers"]["Content-Type"]
        == "application/json; charset=utf-8"
    )


@pytest.mark.parametrize("failure", ["timeout", "disconnect", "capacity"])
def test_retry_preserves_exact_body_uuid(token, wire, health, record, failure):
    wire.add(health)
    wire.add(health)
    if failure == "capacity":
        wire.add({"error": {"code": "queue_full"}}, status=503)
    else:
        wire.fail(TimeoutError() if failure == "timeout" else ConnectionResetError())
    wire.add(health)
    wire.add(record, status=202)
    client = BridgeClient(token)
    request = client.new_follow()
    assert client.submit_follow(request) == record
    posts = wire.requests("POST")
    assert len(posts) == 2 and posts[0].kwargs["body"] == posts[1].kwargs["body"]
    assert (
        json.loads(posts[0].kwargs["body"])["client_request_id"]
        == request.client_request_id
    )
    assert client.submit_follow(request) == record  # Known acceptance: no more network.
    assert len(wire.requests("POST")) == 2


def test_manual_retry_keeps_uuid_and_cache_isolation(token, wire, health, record):
    client = BridgeClient(token)
    wire.add(health)
    request = client.new_follow()
    for _ in range(2):
        wire.add(health)
        wire.fail(TimeoutError())
    with pytest.raises(RequestTimeout):
        client.submit_follow(request)
    wire.add(health)
    wire.add(record, status=202)
    result = client.submit_follow(request)
    result["status"] = "tampered"
    assert client.submit_follow(request)["status"] == "queued"
    assert len({call.kwargs["body"] for call in wire.requests("POST")}) == 1


def test_expired_retry_window_prevents_network(token, wire, health, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("martin_ai.client.time.monotonic", lambda: clock[0])
    wire.add(health)
    client = BridgeClient(token)
    request = client.new_follow()
    clock[0] = 10.0
    with pytest.raises(MartinAIError) as caught:
        client.submit_follow(request)
    assert caught.value.code == "retry_window_expired" and not wire.requests("POST")


@pytest.mark.parametrize(
    "change", [{"session_epoch": 4}, {"world_uid": "99"}, {"game_session": "none"}]
)
def test_session_change_blocks_retry(token, wire, health, change):
    wire.add(health)
    wire.add(health)
    wire.fail(TimeoutError())
    wire.add(health | change)
    client = BridgeClient(token)
    with pytest.raises(MartinAIError) as caught:
        client.submit_follow(client.new_follow())
    assert caught.value.code == "session_changed" and len(wire.requests("POST")) == 1


def test_session_change_in_receipt_rejected(token, wire, health, record):
    wire.add(health)
    wire.add(health)
    wire.add(record | {"session_epoch": 4}, status=202)
    with pytest.raises(MartinAIError) as caught:
        BridgeClient(token).follow()
    assert caught.value.code == "session_changed" and len(wire.requests("POST")) == 1


@pytest.mark.parametrize("status", [401, 409, 429, 500])
def test_nonretryable_post_not_retried(token, wire, health, status):
    wire.add(health)
    wire.add(health)
    wire.add({}, status=status)
    with pytest.raises(MartinAIError):
        BridgeClient(token).follow()
    assert len(wire.requests("POST")) == 1


def test_request_owned_by_client(token, wire, health):
    wire.add(health)
    request = BridgeClient(token).new_follow()
    with pytest.raises(MartinAIError) as caught:
        BridgeClient(token).submit_follow(request)
    assert caught.value.code == "invalid_request" and not wire.requests("POST")


@pytest.mark.parametrize(
    "status,verdict",
    [("completed", "not_confirmed"), ("refused", "refused"), ("aborted", "aborted")],
)
def test_terminal_observation_never_verified(token, wire, record, status, verdict):
    value = record | {
        "status": status,
        "terminal": {"verdict": verdict, "reason": "test"},
    }
    wire.add(value)
    result = BridgeClient(token).get_command(record["command_id"])
    assert (
        result == value
        and result["execution_verified"] is False
        and "success" not in result
    )
    assert wire.requests()[0].args == ("GET", "/v1/commands/" + record["command_id"])


@pytest.mark.parametrize(
    "change",
    [
        {"execution_verified": True},
        {"execution_verified": 0},
        {"execution_verified": None},
        {"status": "succeeded"},
        {"command": "attack"},
        {"session_epoch": True},
        {"command_id": "other-2"},
        {"command_id": "../state"},
        {"status": "completed", "terminal": {"verdict": "confirmed"}},
        {"status": "completed", "terminal": None},
    ],
)
def test_invalid_command_contract_rejected(token, wire, record, change):
    wire.add(record | change)
    with pytest.raises(ProtocolError):
        BridgeClient(token).get_command(record["command_id"])


def test_history_404_never_reposts(token, wire, record):
    wire.add({}, status=404)
    with pytest.raises(CommandNotFound) as caught:
        BridgeClient(token).wait_for_command(record["command_id"])
    assert "60s" in str(caught.value) and "128" in str(caught.value)
    assert not wire.requests("POST")


@pytest.mark.parametrize(
    "command_id", ["", "../health", "x?token=hidden", "x/y", "A", "a" * 129, None]
)
def test_bad_command_id_never_sends(token, wire, command_id):
    with pytest.raises(MartinAIError):
        BridgeClient(token).get_command(command_id)
    assert not wire.connections


def test_poll_lifecycle_uses_only_get(token, wire, record):
    wire.add(record)
    wire.add(record | {"status": "observing", "invocation": "called"})
    final = record | {
        "status": "completed",
        "invocation": "called",
        "terminal": {
            "verdict": "not_confirmed",
            "reason": "observation_window_expired",
        },
    }
    wire.add(final)
    assert BridgeClient(token).wait_for_command(record["command_id"]) == final
    assert len(wire.requests("GET")) == 3 and not wire.requests("POST")


def test_poll_deadline_does_not_cancel_or_post(token, wire, record, monkeypatch):
    now = [0.0]
    monkeypatch.setattr("martin_ai.client.time.monotonic", lambda: now[0])
    monkeypatch.setattr(
        "martin_ai.client.time.sleep",
        lambda duration: now.__setitem__(0, now[0] + duration),
    )
    wire.add(record)
    wire.add(record)
    with pytest.raises(MartinAIError) as caught:
        BridgeClient(token).wait_for_command(
            record["command_id"], timeout=0.5, poll_interval=0.25
        )
    assert caught.value.code == "poll_timeout" and not wire.requests("POST")


@pytest.mark.parametrize(
    "change",
    [
        {"status": []},
        {"status": {}},
        {"invocation": []},
        {"invocation": {}},
    ],
)
def test_wrong_command_types_are_safe_errors(token, wire, record, change):
    wire.add(record | change)
    with pytest.raises(ProtocolError):
        BridgeClient(token).get_command(record["command_id"])


@pytest.mark.parametrize(
    "change",
    [
        {"transport": []},
        {"game_session": {}},
        {"session_epoch": True},
        {"world_uid": None},
    ],
)
def test_wrong_health_types_are_safe_errors(token, wire, health, change):
    wire.add(health | change)
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_numeric_overflow_rejected(token, wire):
    wire.add({}, raw=b'{"api_version":"1","value":1e400}')
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_escaped_secret_reflection_rejected(token, wire, health):
    encoded = "".join(f"\\u{ord(char):04x}" for char in token)
    raw = (
        json.dumps(health)
        .replace('"api_version": "1"', '"api_version": "1", "echo": "' + encoded + '"')
        .encode()
    )
    wire.add({}, raw=raw)
    with pytest.raises(ProtocolError):
        BridgeClient(token).health()


def test_retry_deadline_checked_again_after_health(token, wire, health, monkeypatch):
    wire.add(health)
    clock = [0.0]
    monkeypatch.setattr("martin_ai.client.time.monotonic", lambda: clock[0])
    client = BridgeClient(token)
    request = client.new_follow()
    response = wire.add(health)

    def slow_health(_):
        clock[0] = 10.0
        return json.dumps(health).encode()

    response.read.side_effect = slow_health
    with pytest.raises(MartinAIError) as caught:
        client.submit_follow(request)
    assert caught.value.code == "retry_window_expired" and not wire.requests("POST")


@pytest.mark.parametrize(
    "timeout,interval", [(0, 0.25), (31, 0.25), (math.nan, 0.25), (1, 0), (1, math.inf)]
)
def test_invalid_poll_options_do_not_send(token, wire, timeout, interval):
    with pytest.raises(MartinAIError) as caught:
        BridgeClient(token).wait_for_command(
            "abc-1", timeout=timeout, poll_interval=interval
        )
    assert caught.value.code == "invalid_wait" and not wire.connections


@pytest.mark.parametrize(
    "code", ["queue_full", "history_full", "transport_unavailable"]
)
def test_capacity_errors_remain_bounded_same_request(token, wire, health, code):
    wire.add(health)
    for _ in range(2):
        wire.add(health)
        wire.add({"error": {"code": code}}, status=503)
    with pytest.raises(HttpError) as caught:
        BridgeClient(token).follow()
    assert caught.value.code == code and caught.value.http_status == 503
    posts = wire.requests("POST")
    assert len(posts) == 2 and posts[0].kwargs["body"] == posts[1].kwargs["body"]


def test_known_receipt_is_never_reposted_after_history_expiry(
    token, wire, health, record, monkeypatch
):
    clock = [0.0]
    monkeypatch.setattr("martin_ai.client.time.monotonic", lambda: clock[0])
    wire.add(health)
    wire.add(health)
    wire.add(record, status=202)
    client = BridgeClient(token)
    request = client.new_follow()
    assert client.submit_follow(request) == record
    clock[0] = 61.0
    wire.add({}, status=404)
    with pytest.raises(CommandNotFound):
        client.get_command(record["command_id"])
    assert client.submit_follow(request) == record  # Historical receipt only.
    assert len(wire.requests("POST")) == 1
