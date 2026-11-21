"""Live routing fences independent of models and transports."""

import json
import re
import threading

from martin_integration.router import Router


class LivePolicy:
    def __init__(self):
        self.lock = threading.RLock()
        self.router = Router(dedupe_capacity=65536, allow_unaddressed_dialogue=True)
        self.generation = 0
        self.session = None
        self.commands = False
        self.memory = "unavailable"
        self.turn = None
        self.recordings = {}

    def bind(self, session):
        # Validate using the strict offline contract, not raw GUI dictionaries.
        with self.lock:
            frame = {
                "type": "session_state",
                "version": 1,
                "generation": self.generation + 1,
                "session": session,
                "command_channel_enabled": False,
                "memory_status": "unavailable",
                "dry_run": True,
            }
            ack = self.router.handle_line(json.dumps(frame))
            if not ack.get("ok"):
                raise ValueError("invalid_binding")
            self.generation += 1
            self.session = dict(session)
            self.commands = False
            self.memory = "unavailable"
            self.turn = None

    def invalidate(self):
        with self.lock:
            self.generation += 1
            self.turn = None

    def begin(self):
        with self.lock:
            self.invalidate()
            return (
                self.generation,
                dict(self.session) if self.session else None,
                self.memory,
                self.commands,
            )

    def route(self, result, captured):
        with self.lock:
            generation, session, memory_at_capture, commands_at_capture = captured
            if self.session is None or session is None:
                return {"route": "blocked", "reason": "session_unknown", "intent": None}
            self.router.handle_line(
                json.dumps(
                    {
                        "type": "session_state",
                        "version": 1,
                        "generation": self.generation,
                        "session": self.session,
                        "command_channel_enabled": self.commands,
                        "memory_status": self.memory,
                        "dry_run": True,
                    }
                )
            )
            text = result.text
            if "/" in text:
                return {
                    "route": "rejected",
                    "reason": "voice_control_denied",
                    "intent": None,
                }
            frame = {
                "type": "utterance",
                "version": 1,
                "utterance_id": result.path.name,
                "origin": "stt",
                "text": text,
                "language": result.language or "unknown",
                "quality": "accepted",
                "generation": generation,
                "session": session,
                "addressed": bool(re.match(r"^мартин(?:\s|[,!:?.—–-])", text, re.I))
                and "/" not in text,
                "dry_run": True,
            }
            out = self.router.handle_line(json.dumps(frame))
            if out["intent"] is not None and not commands_at_capture:
                out.update(route="blocked", reason="command_channel_disabled")
            if out["route"] == "dialogue_candidate" and memory_at_capture != "ready":
                out.update(route="blocked", reason="memory_busy")
            if out["route"] == "dialogue_candidate":
                self.turn = result.path.name
                self.memory = "busy"
            return out

    def command_valid(self, generation, session):
        with self.lock:
            return (
                self.commands
                and self.generation == generation
                and self.session == session
            )

    def speech_valid(self, turn, session):
        with self.lock:
            return (
                isinstance(turn, str) and self.turn == turn and self.session == session
            )
