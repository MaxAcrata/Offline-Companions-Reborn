"""Deterministic router for the A12 offline dry-run (I1).

Stages are strictly separated:

1. **classification** (``classify``) - exact catalog match of the normalized
   text. No fuzzy matching, no LLM, no I/O.
2. **route resolution** (``resolve``) - session/generation gate, then exactly
   ONE terminal route: ``command_candidate`` / ``dialogue_candidate`` /
   ``blocked`` / ``rejected``. A known command is resolved BEFORE the memory
   busy check and never falls back to dialogue when the command channel is
   off.
3. **execution** (``execute``) - a documented no-op seam in this version:
   always ``dry_run=true``, ``executed=false``, zero downstream calls. A future
   I3 worker may replace ONLY this stage after separate acceptance.

This module performs no I/O and imports no game/audio/LLM/bridge code.
"""

from __future__ import annotations

from collections import OrderedDict

from martin_integration import catalog, protocol
from martin_integration.protocol import (
    ProtocolError,
    SessionIdentity,
    SessionStateFrame,
    UtteranceFrame,
)

# Terminal routes.
ROUTE_COMMAND = "command_candidate"
ROUTE_DIALOGUE = "dialogue_candidate"
ROUTE_BLOCKED = "blocked"
ROUTE_REJECTED = "rejected"
TERMINAL_ROUTES = frozenset(
    {ROUTE_COMMAND, ROUTE_DIALOGUE, ROUTE_BLOCKED, ROUTE_REJECTED}
)

# Router-level reasons (semantic; structural ones live in protocol).
REASON_DUPLICATE = "duplicate"
REASON_CAPACITY_OVERFLOW = "capacity_overflow"
REASON_UNSUPPORTED_LANGUAGE = "unsupported_language"
REASON_QUALITY_REJECTED = "quality_rejected"
REASON_EMPTY_TEXT = "empty_text"
REASON_ORIGIN_NOT_ADMISSIBLE = "origin_not_admissible"
REASON_UNKNOWN_CATALOG_ID = "unknown_catalog_id"
REASON_INTENT_MISMATCH = "intent_mismatch"
REASON_SESSION_UNKNOWN = "session_unknown"
REASON_SESSION_MISMATCH = "session_mismatch"
REASON_STALE_GENERATION = "stale_generation"
REASON_COMMAND_CHANNEL_DISABLED = "command_channel_disabled"
REASON_EXACT_CATALOG_MATCH = "exact_catalog_match"
REASON_UNADDRESSED = "unaddressed"
REASON_ADDRESSED_DIALOGUE = "addressed_dialogue"
REASON_MEMORY_BUSY = "memory_busy"
REASON_MEMORY_UNAVAILABLE = "memory_unavailable"

DEFAULT_DEDUPE_CAPACITY = 256
SUPPORTED_LANGUAGE = "ru"
ACCEPTED_QUALITY = "accepted"


class Classification:
    """Result of stage 1: exact catalog match (or the lack of one)."""

    __slots__ = ("intent", "text")

    def __init__(self, text: str, intent: str | None) -> None:
        self.text = text
        self.intent = intent


class RouteDecision:
    """Result of stage 2: exactly one terminal route + reason."""

    __slots__ = ("intent", "reason", "route")

    def __init__(self, route: str, intent: str | None, reason: str) -> None:
        if route not in TERMINAL_ROUTES:
            raise ValueError(f"non-terminal route: {route}")
        self.route = route
        self.intent = intent
        self.reason = reason


class ExecutionRecord:
    """Result of stage 3: dry-run data only, never a game/HTTP call."""

    __slots__ = ("downstream_calls", "dry_run", "executed")

    def __init__(self) -> None:
        self.dry_run = True
        self.executed = False
        self.downstream_calls: tuple[str, ...] = ()


def classify(text: str) -> Classification:
    """Stage 1: exact catalog lookup. Deterministic, no I/O."""
    intent = catalog.lookup_command_id(text)
    return Classification(text=text, intent=intent)


def resolve(
    classification: Classification,
    frame: UtteranceFrame,
    *,
    command_channel_enabled: bool,
    memory_status: str,
    generation_current: int | None,
    session_current: SessionIdentity | None,
    allow_unaddressed_dialogue: bool = False,
) -> RouteDecision:
    """Stage 2: decide exactly one terminal route for one utterance.

    ``intent`` is the classification metadata (catalog id at an exact match)
    and is preserved on blocked routes; it never means "executed".
    """
    intent = classification.intent
    if session_current is None or generation_current is None:
        return RouteDecision(ROUTE_BLOCKED, intent, REASON_SESSION_UNKNOWN)
    if frame.session != session_current:
        return RouteDecision(ROUTE_BLOCKED, intent, REASON_SESSION_MISMATCH)
    if frame.generation != generation_current:
        # Late previous-generation results never restore readiness; a frame
        # from an unknown (other) generation is NOT treated as safe.
        return RouteDecision(ROUTE_BLOCKED, intent, REASON_STALE_GENERATION)

    if intent is not None:
        # Exact catalog match is resolved BEFORE the memory busy check and
        # never falls back to dialogue/LLM when commands are disabled.
        if not command_channel_enabled:
            return RouteDecision(ROUTE_BLOCKED, intent, REASON_COMMAND_CHANNEL_DISABLED)
        return RouteDecision(ROUTE_COMMAND, intent, REASON_EXACT_CATALOG_MATCH)

    if not frame.addressed and not allow_unaddressed_dialogue:
        return RouteDecision(ROUTE_REJECTED, intent, REASON_UNADDRESSED)
    if memory_status == protocol.MEMORY_READY:
        return RouteDecision(
            ROUTE_DIALOGUE,
            intent,
            REASON_ADDRESSED_DIALOGUE if frame.addressed else "unaddressed_dialogue",
        )
    if memory_status == "busy":
        # The question is NOT buffered and NOT sent later automatically.
        return RouteDecision(ROUTE_BLOCKED, intent, REASON_MEMORY_BUSY)
    return RouteDecision(ROUTE_BLOCKED, intent, REASON_MEMORY_UNAVAILABLE)


def execute(decision: RouteDecision) -> ExecutionRecord:
    """Stage 3: dry-run seam. Records data only; performs zero calls."""
    return ExecutionRecord()


class Router:
    """Stateful dry-run router: bounded dedupe + coordinator session model.

    State kept: current generation, current session identity, command channel
    switch, memory readiness and a bounded utterance-id registry. No queue of
    deferred work exists: a blocked question is never buffered.
    """

    def __init__(
        self,
        *,
        dedupe_capacity: int = DEFAULT_DEDUPE_CAPACITY,
        allow_unaddressed_dialogue: bool = False,
    ) -> None:
        if dedupe_capacity < 1:
            raise ValueError("dedupe_capacity must be positive")
        if type(allow_unaddressed_dialogue) is not bool:
            raise ValueError("invalid_dialogue_mode")
        self._allow_unaddressed_dialogue = allow_unaddressed_dialogue
        self._capacity = dedupe_capacity
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._generation: int | None = None
        self._session: SessionIdentity | None = None
        self._command_channel_enabled = False
        self._memory_status = "unavailable"

    @property
    def generation(self) -> int | None:
        return self._generation

    @property
    def session(self) -> SessionIdentity | None:
        return self._session

    @property
    def command_channel_enabled(self) -> bool:
        return self._command_channel_enabled

    @property
    def memory_status(self) -> str:
        return self._memory_status

    def pending_count(self) -> int:
        """No deferred work is ever stored; kept for invariant checks."""
        return 0

    def handle_line(self, line: str) -> dict[str, object]:
        """Parse and route one input line; return exactly one output frame."""
        try:
            frame = protocol.parse_line(line)
        except ProtocolError as exc:
            return self._reject_protocol_error(exc)
        if isinstance(frame, SessionStateFrame):
            return self._handle_session_state(frame)
        return self._handle_utterance(frame)

    def _reject_protocol_error(self, exc: ProtocolError) -> dict[str, object]:
        if exc.peeked_type == "session_state":
            return protocol.session_ack(
                ok=False,
                reason=exc.reason,
                generation=self._generation,
                session=self._session,
            )
        return protocol.route_result(
            utterance_id=exc.utterance_id,
            route=ROUTE_REJECTED,
            intent=None,
            reason=exc.reason,
            generation=self._generation,
            session=self._session,
            catalog_version=catalog.CATALOG_VERSION,
        )

    def _handle_session_state(self, frame: SessionStateFrame) -> dict[str, object]:
        # Generation is monotonic: a late frame of a previous generation never
        # restores readiness or re-admits old input.
        if self._generation is not None and frame.generation < self._generation:
            return protocol.session_ack(
                ok=False,
                reason=REASON_STALE_GENERATION,
                generation=self._generation,
                session=self._session,
            )
        if (
            self._generation is not None
            and frame.generation == self._generation
            and self._session is not None
            and frame.session != self._session
        ):
            # An identity change requires a new generation.
            return protocol.session_ack(
                ok=False,
                reason=REASON_SESSION_MISMATCH,
                generation=self._generation,
                session=self._session,
            )
        self._generation = frame.generation
        self._session = frame.session
        self._command_channel_enabled = frame.command_channel_enabled
        self._memory_status = frame.memory_status
        return protocol.session_ack(
            ok=True,
            reason=None,
            generation=self._generation,
            session=self._session,
        )

    def _handle_utterance(self, frame: UtteranceFrame) -> dict[str, object]:
        decision = self._route_utterance(frame)
        execute(decision)  # stage 3: dry-run no-op seam (executed=false)
        return protocol.route_result(
            utterance_id=frame.utterance_id,
            route=decision.route,
            intent=decision.intent,
            reason=decision.reason,
            generation=frame.generation,
            session=frame.session,
            catalog_version=catalog.CATALOG_VERSION,
        )

    def _route_utterance(self, frame: UtteranceFrame) -> RouteDecision:
        # Stage 1 first (pure lookup): "intent при известной команде" is filled
        # for ANY terminal route; it is classification metadata, never a
        # dispatch decision.
        classification = classify(frame.text)
        intent = classification.intent

        # Bounded dedupe: one utterance never yields two downstream routes and
        # a generation change never re-admits old input. Registry entries are
        # added before policy routing so a re-sent frame is always duplicate.
        if frame.utterance_id in self._seen:
            return RouteDecision(ROUTE_REJECTED, intent, REASON_DUPLICATE)
        if len(self._seen) >= self._capacity:
            return RouteDecision(ROUTE_REJECTED, intent, REASON_CAPACITY_OVERFLOW)
        self._seen[frame.utterance_id] = None

        if frame.language != SUPPORTED_LANGUAGE:
            return RouteDecision(ROUTE_REJECTED, intent, REASON_UNSUPPORTED_LANGUAGE)
        if frame.quality != ACCEPTED_QUALITY:
            return RouteDecision(ROUTE_REJECTED, intent, REASON_QUALITY_REJECTED)
        if not frame.text.strip():
            return RouteDecision(ROUTE_REJECTED, intent, REASON_EMPTY_TEXT)
        if frame.origin not in protocol.ADMITTED_ORIGINS:
            # model/assistant/llm/tool/unknown origin is never admitted to the
            # command route even for an exactly matching phrase.
            return RouteDecision(ROUTE_REJECTED, intent, REASON_ORIGIN_NOT_ADMISSIBLE)
        if frame.catalog_id is not None and (
            catalog.get_entry(frame.catalog_id) is None
        ):
            # The catalog grants no right to execute an arbitrary id.
            return RouteDecision(ROUTE_REJECTED, intent, REASON_UNKNOWN_CATALOG_ID)
        if frame.catalog_id is not None and frame.catalog_id != intent:
            return RouteDecision(ROUTE_REJECTED, intent, REASON_INTENT_MISMATCH)

        return resolve(
            classification,
            frame,
            command_channel_enabled=self._command_channel_enabled,
            memory_status=self._memory_status,
            generation_current=self._generation,
            session_current=self._session,
            allow_unaddressed_dialogue=self._allow_unaddressed_dialogue,
        )
