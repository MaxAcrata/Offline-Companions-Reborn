"""JSON Lines contract for the A12 offline dry-run (I0).

One UTF-8 JSON object per line on stdin/stdout. Fixed whitelisted types, a hard
frame-size cap and a text-length cap. No pickle/exec/import-path/HTTP-route
payloads exist in this contract. The original utterance text is never echoed or
logged: results carry ids and codes only.

Hardening of the input boundary (audit cycle 1, R1-R3):

- Deeply nested frames raise ``RecursionError`` inside ``json.loads``; this is
  converted into a safe ``malformed_json`` rejection and never aborts the
  stream. The global recursion limit is deliberately not raised.
- Every string field must be a valid Unicode scalar sequence (strict UTF-8);
  escaped lone surrogates (``\\ud800``) are rejected with ``invalid_encoding``
  BEFORE any state change and are never reflected through ``_peek`` /
  ``ProtocolError``. ``to_json_line`` additionally guarantees an encodable
  UTF-8 result.
- ``version`` must be an exact ``int`` (bool and float such as ``1.0`` are
  ``invalid_schema``); a different integer number is ``unsupported_version``.

Input frames (``type``):

- ``session_state`` - coordinator context: generation, session identity
  (world_uid / session_epoch / companion_id), command channel switch and
  memory readiness.
- ``utterance`` - one logical STT result. ``origin`` is the *claimed* trust
  origin of the fixture; a ``source=stt``-style string is NOT proof of real STT
  origin. Production origin must ride a separate owned IPC channel - this
  contract is not production authentication.

Output frames (``type``):

- ``route_result`` - exactly one per ``utterance`` (or per structurally invalid
  line): route in ``command_candidate | dialogue_candidate | blocked | rejected``
  with ``intent`` (catalog id when known) and a machine-readable ``reason``.
- ``session_ack`` - exactly one per ``session_state``.

Every output is ``dry_run=true`` / ``executed=false`` data. This protocol never
carries a Bridge/HTTP ``command_id`` receipt and never dispatches anything.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 8192
MAX_TEXT_CHARS = 512
MAX_ID_CHARS = 128

# Only the logical STT producer is admitted. model/assistant/llm/tool/unknown
# origins are rejected even for an exactly matching phrase.
ADMITTED_ORIGINS = frozenset({"stt"})
DOCUMENTED_UNTRUSTED_ORIGINS = frozenset(
    {"model", "assistant", "llm", "tool", "unknown"}
)

MEMORY_READY = "ready"
MEMORY_STATUSES = frozenset({"ready", "busy", "unavailable", "error"})

# Protocol-level rejection reasons (structural / contract violations).
REASON_EMPTY_FRAME = "empty_frame"
REASON_MALFORMED_JSON = "malformed_json"
REASON_INVALID_ENCODING = "invalid_encoding"
REASON_DUPLICATE_JSON_KEY = "duplicate_json_key"
REASON_INVALID_SCHEMA = "invalid_schema"
REASON_UNSUPPORTED_TYPE = "unknown_type"
REASON_UNSUPPORTED_VERSION = "unsupported_version"
REASON_OVERSIZE_FRAME = "oversize_frame"
REASON_TEXT_TOO_LONG = "text_too_long"
REASON_DRY_RUN_FORBIDDEN = "dry_run_forbidden"


class ProtocolError(Exception):
    """Structural contract violation; carries a machine-readable reason."""

    def __init__(
        self,
        reason: str,
        *,
        peeked_type: str | None = None,
        utterance_id: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.peeked_type = peeked_type
        self.utterance_id = utterance_id


@dataclass(frozen=True)
class SessionIdentity:
    """Fictional session binding used by fixtures (never a real game binding)."""

    world_uid: str
    session_epoch: str
    companion_id: str

    def to_dict(self) -> dict[str, str]:
        return {
            "world_uid": self.world_uid,
            "session_epoch": self.session_epoch,
            "companion_id": self.companion_id,
        }


@dataclass(frozen=True)
class SessionStateFrame:
    generation: int
    session: SessionIdentity
    command_channel_enabled: bool
    memory_status: str
    dry_run: bool = True
    version: int = PROTOCOL_VERSION
    type: str = "session_state"


@dataclass(frozen=True)
class UtteranceFrame:
    utterance_id: str
    origin: str
    text: str
    language: str
    quality: str
    generation: int
    session: SessionIdentity
    addressed: bool
    dry_run: bool = True
    catalog_id: str | None = None
    version: int = PROTOCOL_VERSION
    type: str = "utterance"


def _is_scalar_string(value: str) -> bool:
    """True when the string is a valid Unicode scalar sequence (strict UTF-8).

    ``json.loads`` happily reconstructs escaped lone surrogates such as
    ``\\ud800``; such strings cannot be written to a strict UTF-8 stream and
    would crash the CLI output. They are rejected at validation time, before
    any state change, and are never reflected through ``_peek``.
    """
    try:
        value.encode("utf-8", "strict")
    except UnicodeEncodeError:
        return False
    return True


def frame_bytes_too_large(line: str | bytes) -> bool:
    """True when the frame exceeds MAX_FRAME_BYTES (line ending excluded)."""
    if isinstance(line, bytes):
        raw = line.rstrip(b"\r\n")
        return len(raw) > MAX_FRAME_BYTES
    # surrogatepass: a non-scalar string must never crash the size check; such
    # frames are rejected later by field validation anyway.
    return len(line.rstrip("\r\n").encode("utf-8", "surrogatepass")) > MAX_FRAME_BYTES


def _pairs_no_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
    seen: dict[str, object] = {}
    for key, value in pairs:
        if key in seen:
            raise ProtocolError(REASON_DUPLICATE_JSON_KEY)
        seen[key] = value
    return seen


def _parse_json(line: str) -> dict[str, object]:
    try:
        value = json.loads(line, object_pairs_hook=_pairs_no_duplicates)
    except ProtocolError:
        raise
    # Deeply nested frames (e.g. '['*4000 + '0' + ']'*4000) can raise
    # RecursionError inside json.loads. Convert it into a safe protocol
    # rejection; the global recursion limit is deliberately not raised.
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ProtocolError(REASON_MALFORMED_JSON) from exc
    if not isinstance(value, dict):
        raise ProtocolError(REASON_INVALID_SCHEMA)
    return value


def _peek(frame: dict[str, object]) -> tuple[str | None, str | None]:
    # Never reflect a non-scalar string: an invalid ID echoed back through
    # ProtocolError would crash UTF-8 output (R2).
    raw_type = frame.get("type")
    peeked_type = (
        raw_type if isinstance(raw_type, str) and _is_scalar_string(raw_type) else None
    )
    raw_id = frame.get("utterance_id")
    utterance_id = (
        raw_id
        if isinstance(raw_id, str) and raw_id and _is_scalar_string(raw_id)
        else None
    )
    return peeked_type, utterance_id


def _require_str(
    frame: dict[str, object], key: str, source: dict[str, object] | None = None
) -> str:
    origin = source if source is not None else frame
    value = origin.get(key)
    if not isinstance(value, str):
        raise _error(frame, REASON_INVALID_SCHEMA)
    if not _is_scalar_string(value):
        raise _error(frame, REASON_INVALID_ENCODING)
    return value


def _require_nonempty_str(
    frame: dict[str, object],
    key: str,
    limit: int,
    source: dict[str, object] | None = None,
) -> str:
    value = _require_str(frame, key, source)
    if not value or len(value) > limit:
        raise _error(frame, REASON_INVALID_SCHEMA)
    return value


def _require_bool(frame: dict[str, object], key: str) -> bool:
    value = frame.get(key)
    if not isinstance(value, bool):
        raise _error(frame, REASON_INVALID_SCHEMA)
    return value


def _require_generation(frame: dict[str, object]) -> int:
    value = frame.get("generation")
    # bool is an int subclass in Python; reject it explicitly (bool-as-number).
    if isinstance(value, bool) or not isinstance(value, int):
        raise _error(frame, REASON_INVALID_SCHEMA)
    if value < 0:
        raise _error(frame, REASON_INVALID_SCHEMA)
    return value


def _error(frame: dict[str, object], reason: str) -> ProtocolError:
    peeked_type, utterance_id = _peek(frame)
    return ProtocolError(reason, peeked_type=peeked_type, utterance_id=utterance_id)


def _parse_session(frame: dict[str, object]) -> SessionIdentity:
    raw = frame.get("session")
    if not isinstance(raw, dict):
        raise _error(frame, REASON_INVALID_SCHEMA)
    return SessionIdentity(
        world_uid=_require_nonempty_str(frame, "world_uid", MAX_ID_CHARS, raw),
        session_epoch=_require_nonempty_str(frame, "session_epoch", MAX_ID_CHARS, raw),
        companion_id=_require_nonempty_str(frame, "companion_id", MAX_ID_CHARS, raw),
    )


def parse_line(line: str) -> SessionStateFrame | UtteranceFrame:
    """Parse one JSON Lines frame or raise ProtocolError with a reason code."""
    if not line.strip():
        raise ProtocolError(REASON_EMPTY_FRAME)
    if frame_bytes_too_large(line):
        raise ProtocolError(REASON_OVERSIZE_FRAME)
    try:
        text = line if isinstance(line, str) else line.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(REASON_INVALID_ENCODING) from exc
    frame = _parse_json(text)
    peeked_type, utterance_id = _peek(frame)
    # Strict type schema: version must be an exact int (bool is a subclass of
    # int in Python; 1.0 == 1 would otherwise silently pass). Type errors are
    # invalid_schema; an int of a different number is unsupported_version.
    version = frame.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ProtocolError(
            REASON_INVALID_SCHEMA,
            peeked_type=peeked_type,
            utterance_id=utterance_id,
        )
    if version != PROTOCOL_VERSION:
        raise ProtocolError(
            REASON_UNSUPPORTED_VERSION,
            peeked_type=peeked_type,
            utterance_id=utterance_id,
        )
    raw_type = frame.get("type")
    if raw_type == "session_state":
        return _parse_session_state(frame)
    if raw_type == "utterance":
        return _parse_utterance(frame)
    raise ProtocolError(
        REASON_UNSUPPORTED_TYPE,
        peeked_type=peeked_type,
        utterance_id=utterance_id,
    )


def _require_dry_run(frame: dict[str, object]) -> None:
    value = frame.get("dry_run")
    if not isinstance(value, bool):
        raise _error(frame, REASON_INVALID_SCHEMA)
    if value is not True:
        raise _error(frame, REASON_DRY_RUN_FORBIDDEN)


def _parse_session_state(frame: dict[str, object]) -> SessionStateFrame:
    _require_dry_run(frame)
    memory_status = _require_str(frame, "memory_status")
    if memory_status not in MEMORY_STATUSES:
        raise _error(frame, REASON_INVALID_SCHEMA)
    return SessionStateFrame(
        generation=_require_generation(frame),
        session=_parse_session(frame),
        command_channel_enabled=_require_bool(frame, "command_channel_enabled"),
        memory_status=memory_status,
    )


def _parse_utterance(frame: dict[str, object]) -> UtteranceFrame:
    _require_dry_run(frame)
    utterance_id = _require_nonempty_str(frame, "utterance_id", MAX_ID_CHARS)
    # text must be a string; emptiness and language/quality/origin VALUES are
    # policy gates of the router, not schema violations.
    text = _require_str(frame, "text")
    if len(text) > MAX_TEXT_CHARS:
        raise _error(frame, REASON_TEXT_TOO_LONG)
    raw_catalog_id = frame.get("catalog_id")
    if raw_catalog_id is not None:
        if not isinstance(raw_catalog_id, str) or not raw_catalog_id:
            raise _error(frame, REASON_INVALID_SCHEMA)
        if not _is_scalar_string(raw_catalog_id):
            raise _error(frame, REASON_INVALID_ENCODING)
    return UtteranceFrame(
        utterance_id=utterance_id,
        origin=_require_str(frame, "origin"),
        text=text,
        language=_require_str(frame, "language"),
        quality=_require_str(frame, "quality"),
        generation=_require_generation(frame),
        session=_parse_session(frame),
        addressed=_require_bool(frame, "addressed"),
        catalog_id=raw_catalog_id,
    )


def route_result(
    *,
    utterance_id: str | None,
    route: str,
    intent: str | None,
    reason: str,
    generation: int | None,
    session: SessionIdentity | None,
    catalog_version: int,
) -> dict[str, object]:
    """Build the single terminal route result of one utterance (data only)."""
    return {
        "type": "route_result",
        "version": PROTOCOL_VERSION,
        "utterance_id": utterance_id,
        "route": route,
        "intent": intent,
        "reason": reason,
        "generation": generation,
        "session": session.to_dict() if session is not None else None,
        "catalog_version": catalog_version,
        "dry_run": True,
        "executed": False,
    }


def session_ack(
    *,
    ok: bool,
    reason: str | None,
    generation: int | None,
    session: SessionIdentity | None,
) -> dict[str, object]:
    """Build the single acknowledgement of one session_state frame."""
    return {
        "type": "session_ack",
        "version": PROTOCOL_VERSION,
        "ok": ok,
        "reason": reason,
        "generation": generation,
        "session": session.to_dict() if session is not None else None,
        "dry_run": True,
        "executed": False,
    }


def to_json_line(payload: dict[str, object]) -> str:
    """Deterministic JSON Lines serialization (no text field is ever added).

    The returned string is guaranteed to encode in strict UTF-8: if a payload
    somehow still carries a non-scalar code point, it is re-serialized with
    ``ensure_ascii=True`` so the writer can never raise UnicodeEncodeError.
    """
    line = json.dumps(payload, ensure_ascii=False)
    try:
        line.encode("utf-8", "strict")
    except UnicodeEncodeError:
        line = json.dumps(payload, ensure_ascii=True)
    return line
