"""Protocol tests: JSON Lines schema, limits and safe rejection reasons."""

from __future__ import annotations

import json

import pytest

from martin_integration import protocol
from martin_integration.protocol import ProtocolError

SESSION = {
    "world_uid": "w-demo-01",
    "session_epoch": "epoch-demo-07",
    "companion_id": "npc-demo-martin",
}


def utterance_payload(**overrides) -> dict:
    payload = {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-0001",
        "origin": "stt",
        "text": "мартин за мной",
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    }
    payload.update(overrides)
    return payload


def session_payload(**overrides) -> dict:
    payload = {
        "type": "session_state",
        "version": 1,
        "generation": 1,
        "session": dict(SESSION),
        "command_channel_enabled": True,
        "memory_status": "ready",
        "dry_run": True,
    }
    payload.update(overrides)
    return payload


def line(payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def test_valid_utterance_parses():
    frame = protocol.parse_line(line(utterance_payload()))
    assert isinstance(frame, protocol.UtteranceFrame)
    assert frame.utterance_id == "u-0001"
    assert frame.origin == "stt"
    assert frame.generation == 1
    assert frame.session.world_uid == SESSION["world_uid"]
    assert frame.addressed is True
    assert frame.dry_run is True
    assert frame.catalog_id is None


def test_valid_session_state_parses():
    frame = protocol.parse_line(line(session_payload()))
    assert isinstance(frame, protocol.SessionStateFrame)
    assert frame.command_channel_enabled is True
    assert frame.memory_status == "ready"
    assert frame.generation == 1


def test_optional_catalog_id_parses():
    frame = protocol.parse_line(line(utterance_payload(catalog_id="follow_player")))
    assert isinstance(frame, protocol.UtteranceFrame)
    assert frame.catalog_id == "follow_player"


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("", protocol.REASON_EMPTY_FRAME),
        ("   ", protocol.REASON_EMPTY_FRAME),
        ("not json", protocol.REASON_MALFORMED_JSON),
        ("{", protocol.REASON_MALFORMED_JSON),
        ("[1, 2]", protocol.REASON_INVALID_SCHEMA),
        ('"строка"', protocol.REASON_INVALID_SCHEMA),
        ("5", protocol.REASON_INVALID_SCHEMA),
        ("null", protocol.REASON_INVALID_SCHEMA),
    ],
)
def test_malformed_lines_are_rejected_safely(raw, reason):
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(raw)
    assert excinfo.value.reason == reason


def test_duplicate_json_keys_rejected():
    raw = (
        '{"type": "utterance", "version": 1, "utterance_id": "a", "utterance_id": "b"}'
    )
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(raw)
    assert excinfo.value.reason == protocol.REASON_DUPLICATE_JSON_KEY


def test_missing_required_fields_rejected():
    payload = utterance_payload()
    del payload["text"]
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA


def test_unknown_type_rejected():
    payload = utterance_payload(type="execute_command")
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_UNSUPPORTED_TYPE
    assert excinfo.value.peeked_type == "execute_command"


def test_unsupported_version_rejected():
    payload = utterance_payload(version=2)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_UNSUPPORTED_VERSION


def test_bool_as_number_rejected():
    payload = utterance_payload(generation=True)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA

    payload = session_payload(generation=False)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA


@pytest.mark.parametrize(
    "overrides",
    [
        {"text": 123},
        {"text": ["мартин"]},
        {"utterance_id": 5},
        {"utterance_id": ""},
        {"addressed": "yes"},
        {"addressed": 1},
        {"dry_run": 1},
        {"dry_run": "true"},
        {"dry_run": None},
        {"generation": "1"},
        {"generation": -1},
        {"language": 3},
        {"origin": None},
        {"session": "w-demo-01"},
        {"session": {"world_uid": "w-demo-01"}},
        {"catalog_id": 7},
        {"catalog_id": ""},
    ],
)
def test_invalid_field_types_rejected(overrides):
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(utterance_payload(**overrides)))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA


def test_dry_run_false_is_forbidden():
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(utterance_payload(dry_run=False)))
    assert excinfo.value.reason == protocol.REASON_DRY_RUN_FORBIDDEN


def test_oversized_text_rejected():
    payload = utterance_payload(text="м" * (protocol.MAX_TEXT_CHARS + 1))
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_TEXT_TOO_LONG


def test_frame_size_cap():
    assert protocol.frame_bytes_too_large("x" * (protocol.MAX_FRAME_BYTES + 1)) is True
    assert protocol.frame_bytes_too_large("x" * protocol.MAX_FRAME_BYTES) is False
    big = json.dumps(utterance_payload(text="м" * protocol.MAX_TEXT_CHARS))
    assert protocol.frame_bytes_too_large(big) is False
    raw = '{"type": "utterance", "text": "' + "м" * protocol.MAX_FRAME_BYTES + '"}'
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(raw)
    assert excinfo.value.reason == protocol.REASON_OVERSIZE_FRAME


def test_unknown_memory_status_rejected():
    payload = session_payload(memory_status="maybe")
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(line(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA


def test_results_never_echo_text_and_carry_no_receipt():
    result = protocol.route_result(
        utterance_id="u-1",
        route="command_candidate",
        intent="follow_player",
        reason="exact_catalog_match",
        generation=1,
        session=protocol.SessionIdentity(**SESSION),
        catalog_version=3,
    )
    serialized = protocol.to_json_line(result)
    assert "мартин" not in serialized
    assert "command_id" not in result
    assert "receipt" not in result
    assert result["dry_run"] is True
    assert result["executed"] is False

    ack = protocol.session_ack(ok=True, reason=None, generation=1, session=None)
    assert ack["type"] == "session_ack"
    assert "command_id" not in ack


def test_serialization_is_deterministic():
    result = protocol.route_result(
        utterance_id="u-1",
        route="rejected",
        intent=None,
        reason="unaddressed",
        generation=1,
        session=None,
        catalog_version=3,
    )
    assert protocol.to_json_line(result) == protocol.to_json_line(result)


# ---------------------------------------------------------------------------
# Audit cycle 1 findings (R1-R3): hardening of the input boundary.
# ---------------------------------------------------------------------------

# Surrogates are built via chr() at test-run time on purpose: raw lone
# surrogate strings must not exist at module import / parametrize time.
SURROGATE_CODES = (0xD800, 0xDC00)


def wire(payload) -> str:
    """Serialize to the wire form the CLI would receive (escape-based)."""
    return json.dumps(payload, ensure_ascii=True)


def test_r1_deeply_nested_json_is_safe_rejected():
    # 8001 bytes < MAX_FRAME_BYTES; json.loads raises RecursionError without
    # the fix. Must become a protocol rejection, not a crash (R1).
    deep = "[" * 4000 + "0" + "]" * 4000
    assert len(deep.encode("utf-8")) < protocol.MAX_FRAME_BYTES
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(deep)
    assert excinfo.value.reason == protocol.REASON_MALFORMED_JSON


def test_r1_nested_json_does_not_touch_recursion_limit():
    import sys

    limit_before = sys.getrecursionlimit()
    with pytest.raises(ProtocolError):
        protocol.parse_line("[" * 4000 + "0" + "]" * 4000)
    assert sys.getrecursionlimit() == limit_before


@pytest.mark.parametrize("surrogate_code", SURROGATE_CODES)
def test_r2_surrogate_in_utterance_id_rejected(surrogate_code):
    surrogate = chr(surrogate_code)
    payload = utterance_payload(utterance_id="u-ok")
    payload["utterance_id"] = surrogate
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_ENCODING
    # The invalid ID must never be reflected through ProtocolError/_peek.
    assert excinfo.value.utterance_id is None


@pytest.mark.parametrize("surrogate_code", SURROGATE_CODES)
@pytest.mark.parametrize("field", ["world_uid", "session_epoch", "companion_id"])
def test_r2_surrogate_in_session_fields_rejected(surrogate_code, field):
    surrogate = chr(surrogate_code)
    session = dict(SESSION)
    session[field] = surrogate
    payload = utterance_payload(session=session)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_ENCODING

    session_state = session_payload(session=session)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(session_state))
    assert excinfo.value.reason == protocol.REASON_INVALID_ENCODING


@pytest.mark.parametrize("surrogate_code", SURROGATE_CODES)
@pytest.mark.parametrize(
    "field", ["text", "origin", "language", "quality", "catalog_id"]
)
def test_r2_surrogate_in_other_string_fields_rejected(surrogate_code, field):
    surrogate = chr(surrogate_code)
    payload = utterance_payload(catalog_id="follow_player")
    if field == "text":
        payload["text"] = surrogate
    elif field == "catalog_id":
        payload["catalog_id"] = surrogate
    else:
        payload[field] = surrogate
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(payload))
    assert excinfo.value.reason in {
        protocol.REASON_INVALID_ENCODING,
        protocol.REASON_INVALID_SCHEMA,
    }


def test_r2_to_json_line_always_encodable():
    # Belt and braces: even a raw surrogate payload must serialize to a
    # UTF-8-encodable line (fallback to ensure_ascii escaping).
    raw = {"type": "route_result", "utterance_id": chr(0xD800)}
    line = protocol.to_json_line(raw)
    line.encode("utf-8", "strict")  # must not raise


@pytest.mark.parametrize("version", [1.0, True, False, "1", None])
@pytest.mark.parametrize("frame_kind", ["session_state", "utterance"])
def test_r3_version_must_be_exact_int(version, frame_kind):
    if frame_kind == "session_state":
        payload = session_payload(version=version)
    else:
        payload = utterance_payload(version=version)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(payload))
    assert excinfo.value.reason == protocol.REASON_INVALID_SCHEMA


@pytest.mark.parametrize("frame_kind", ["session_state", "utterance"])
def test_r3_wrong_integer_version_is_unsupported(frame_kind):
    if frame_kind == "session_state":
        payload = session_payload(version=2)
    else:
        payload = utterance_payload(version=2)
    with pytest.raises(ProtocolError) as excinfo:
        protocol.parse_line(wire(payload))
    assert excinfo.value.reason == protocol.REASON_UNSUPPORTED_VERSION


@pytest.mark.parametrize("frame_kind", ["session_state", "utterance"])
def test_r3_correct_version_1_accepted(frame_kind):
    if frame_kind == "session_state":
        frame = protocol.parse_line(wire(session_payload(version=1)))
    else:
        frame = protocol.parse_line(wire(utterance_payload(version=1)))
    assert frame.version == 1
