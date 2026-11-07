import copy
import json
import secrets
from unittest.mock import Mock

import pytest


@pytest.fixture
def token():
    return secrets.token_hex(32)


@pytest.fixture
def health():
    return {
        "api_version": "1",
        "bridge_version": "0.2.0-a",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": 3,
        "world_uid": "42",
    }


@pytest.fixture
def record():
    return {
        "api_version": "1",
        "command_id": "abc123-1",
        "command": "follow_player",
        "status": "queued",
        "session_epoch": 3,
        "session_epoch_at_enqueue": 3,
        "invocation": "not_called",
        "observation": None,
        "terminal": None,
        "execution_verified": False,
    }


@pytest.fixture
def wire(monkeypatch):
    class Wire:
        def __init__(self):
            self.pending = []
            self.connections = []
            self.addresses = []

        def add(self, value, *, status=200, content_type="application/json", raw=None):
            response = Mock()
            response.status = status
            response.getheader.return_value = content_type
            response.read.return_value = (
                json.dumps(copy.deepcopy(value)).encode() if raw is None else raw
            )
            self.pending.append(response)
            return response

        def fail(self, error):
            self.pending.append(error)

        def connect(self, *args, **kwargs):
            self.addresses.append((args, kwargs))
            connection = Mock()
            next_reply = self.pending.pop(0)
            if isinstance(next_reply, BaseException):
                connection.request.side_effect = next_reply
            else:
                connection.getresponse.return_value = next_reply
            self.connections.append(connection)
            return connection

        def requests(self, method=None):
            calls = [connection.request.call_args for connection in self.connections]
            return [call for call in calls if method is None or call.args[0] == method]

    result = Wire()
    monkeypatch.setattr("martin_ai.client.http.client.HTTPConnection", result.connect)
    monkeypatch.setattr("martin_ai.client.time.sleep", lambda _: None)
    return result
