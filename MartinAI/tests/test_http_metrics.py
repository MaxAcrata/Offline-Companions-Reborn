"""Metrics cannot change transport semantics or expose credentials."""

import pytest

from martin_ai.client import BridgeClient
from martin_ai.errors import ServerUnavailable


def test_http_metrics_report_only_method_elapsed_and_status(wire, health, token):
    wire.add(health)
    events = []
    client = BridgeClient(token, on_http=lambda *args: events.append(args))
    assert client.health() == health
    assert events[0][0] == "GET" and events[0][1] >= 0 and events[0][2] == 200
    assert token not in str(events)


def test_metrics_failure_does_not_change_valid_response(wire, health, token):
    wire.add(health)

    def failing(*args):
        raise RuntimeError("metrics consumer failed")

    assert BridgeClient(token, on_http=failing).health() == health


def test_metrics_preserve_transport_failure(wire, token):
    wire.fail(OSError("private OS text"))
    events = []
    with pytest.raises(ServerUnavailable):
        BridgeClient(token, on_http=lambda *args: events.append(args)).health()
    assert events[0][2] is None
    assert token not in str(events)
