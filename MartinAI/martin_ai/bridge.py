"""Read-only Bridge snapshot adapter: one validated allowlisted view per call."""

from __future__ import annotations

from .bridge_snapshot import snapshot, snapshot_facts
from .client import BridgeClient
from .errors import MartinAIError
from .state_policy import HomeError


class BridgeView:
    """Wraps BridgeClient so callers see only HomeError-coded failures."""

    def __init__(self, port: int = 8765, token: str | None = None, timeout: float = 2):
        try:
            self.client = BridgeClient(token or "", port=port, timeout=timeout)
        except MartinAIError as error:
            raise HomeError(error.code) from None

    def _read(self):
        try:
            return self.client.health(), self.client.state()
        except MartinAIError as error:
            raise HomeError(error.code) from None

    def current(self):
        health, state = self._read()
        try:
            return snapshot(health, state)
        except MartinAIError as error:
            raise HomeError(error.code) from None

    def current_details(self):
        health, state = self._read()
        try:
            return snapshot_facts(health, state)
        except MartinAIError as error:
            raise HomeError(error.code) from None
