"""Minimal, local MartinBridge Stage A client. No AI models or game access."""

from .client import BridgeClient, FollowRequest
from .errors import MartinAIError

__all__ = ["BridgeClient", "FollowRequest", "MartinAIError"]
