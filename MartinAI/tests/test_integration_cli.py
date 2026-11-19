"""End-to-end CLI tests via subprocess (argv list, no shell=True)."""

from __future__ import annotations

import ast
import gc
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "martin_integration"
MARTIN_AI_ROOT = Path(__file__).resolve().parents[1]

SESSION = {
    "world_uid": "w-demo-01",
    "session_epoch": "epoch-demo-07",
    "companion_id": "npc-demo-martin",
}


def run_cli(input_text: str, *, timeout: float = 30.0):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(MARTIN_AI_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Automatic GC is paused around the child: a helper reader thread must not
    # run a collection that touches Tcl/Tk objects left by the earlier GUI
    # tests (tcl86t.dll asserts when such an object is visited outside its own
    # thread). The pause is local to the subprocess call.
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        return subprocess.run(  # noqa: S603
            [sys.executable, "-m", "martin_integration.dry_run"],
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            shell=False,
            timeout=timeout,
            env=env,
            cwd=str(MARTIN_AI_ROOT),
            check=False,
        )
    finally:
        if was_enabled:
            gc.enable()


def session_line(generation: int = 1, **overrides) -> str:
    payload = {
        "type": "session_state",
        "version": 1,
        "generation": generation,
        "session": dict(SESSION),
        "command_channel_enabled": True,
        "memory_status": "ready",
        "dry_run": True,
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def utterance_line(text: str, utterance_id: str = "u-0001", **overrides) -> str:
    payload = {
        "type": "utterance",
        "version": 1,
        "utterance_id": utterance_id,
        "origin": "stt",
        "text": text,
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def output_lines(result) -> list[dict]:
    lines = [line for line in result.stdout.splitlines() if line]
    return [json.loads(line) for line in lines]


def test_cli_routes_test_frames_one_output_per_input():
    frames = [
        session_line(),
        utterance_line("мартин за мной", "u-1"),
        utterance_line("расскажи историю", "u-2"),
    ]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[0]["type"] == "session_ack"
    assert payloads[1]["route"] == "command_candidate"
    assert payloads[1]["intent"] == "follow_player"
    assert payloads[2]["route"] == "dialogue_candidate"
    for payload in payloads[1:]:
        assert payload["dry_run"] is True
        assert payload["executed"] is False
        assert "command_id" not in payload


def test_cli_ends_cleanly_on_eof():
    result = run_cli("")
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""

    result = run_cli(session_line() + "\n")
    assert result.returncode == 0, result.stderr
    assert len(output_lines(result)) == 1


def test_cli_malformed_line_is_a_safe_error_and_stream_continues():
    frames = [
        session_line(),
        "this is not json",
        utterance_line("мартин контакт", "u-2"),
    ]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[1]["route"] == "rejected"
    assert payloads[1]["reason"] == "malformed_json"
    assert payloads[2]["route"] == "command_candidate"
    assert payloads[2]["intent"] == "set_combat_mode_melee"


def test_cli_oversized_frame_is_bounded_and_stream_continues():
    huge = json.dumps(
        {"type": "utterance", "text": "м" * 20000, "utterance_id": "u-huge"}
    )
    frames = [
        session_line(),
        huge,
        utterance_line("мартин защита", "u-3"),
    ]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[1]["route"] == "rejected"
    assert payloads[1]["reason"] == "oversize_frame"
    assert payloads[2]["route"] == "command_candidate"


def test_cli_never_echoes_input_text():
    secret = "мартин-секретная-строка-для-проверки-утечки"
    frames = [session_line(), utterance_line(secret, "u-9")]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    assert secret not in result.stdout
    assert secret not in result.stderr


def test_cli_input_without_trailing_newline_is_processed():
    result = run_cli(session_line())
    assert result.returncode == 0, result.stderr
    assert len(output_lines(result)) == 1


def test_cli_blank_lines_are_rejected_not_fatal():
    frames = [session_line(), "", utterance_line("мартин за мной", "u-1")]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[1]["reason"] == "empty_frame"


STDLIB_ALLOWLIST = {
    "__future__",
    "abc",
    "argparse",
    "collections",
    "collections.abc",
    "dataclasses",
    "enum",
    "io",
    "json",
    "martin_integration",
    "os",
    "sys",
    "typing",
}


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                found.add("__relative__")
            elif node.module:
                found.add(node.module.split(".")[0])
    return found


def test_package_imports_only_stdlib_no_bridge_llm_audio_network():
    # Static proof: no Bridge/LLM/audio/network module is even importable from
    # the dry-run package, so no real downstream call can happen.
    banned = {
        "socket",
        "http",
        "urllib",
        "requests",
        "httpx",
        "subprocess",
        "pickle",
        "shelve",
        "marshal",
        "ctypes",
        "importlib",
        "martin_ai",
        "martin_voice",
        "MartinBridge",
    }
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        imported = _imported_modules(path)
        unexpected = imported - STDLIB_ALLOWLIST
        assert not unexpected, f"{path.name} imports {sorted(unexpected)}"
        assert not (imported & banned), f"{path.name} imports banned modules"


def test_package_contains_no_dynamic_execution():
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for needle in (
            "eval(",
            "exec(",
            "pickle.loads",
            "pickle.load(",
            "shell=True",
            "__import__(",
        ):
            assert needle not in source, f"{path.name} contains {needle!r}"


@pytest.mark.parametrize(
    "frame",
    [
        json.dumps({"type": "execute_command", "command_id": "follow_player"}),
        json.dumps({"type": "utterance", "version": 1, "dry_run": False}),
        "{bad json",
    ],
)
def test_hostile_frames_exit_cleanly(frame):
    result = run_cli(frame + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 1
    assert payloads[0]["route"] == "rejected"


# ---------------------------------------------------------------------------
# Audit cycle 1 regressions (R1-R3): the CLI must survive hostile frames and
# keep processing the stream through EOF with exit 0.
# ---------------------------------------------------------------------------

# Surrogates are built via chr() at test-run time on purpose: raw lone
# surrogate strings must not exist at module import / parametrize time.
SURROGATE_CODES = (0xD800, 0xDC00)


def test_r1_cli_nested_json_safe_rejected_then_continues():
    # 8001 bytes < MAX_FRAME_BYTES; without the RecursionError guard the CLI
    # died with exit=1 and no output (R1).
    nested = "[" * 4000 + "0" + "]" * 4000
    frames = [nested, session_line(), utterance_line("мартин за мной", "u-r1")]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[0]["route"] == "rejected"
    assert payloads[0]["reason"] == "malformed_json"
    assert payloads[1]["type"] == "session_ack"
    assert payloads[1]["ok"] is True
    assert payloads[2]["route"] == "command_candidate"
    assert payloads[2]["intent"] == "follow_player"


@pytest.mark.parametrize("surrogate_code", SURROGATE_CODES)
def test_r2_cli_surrogate_utterance_id_rejected_then_continues(surrogate_code):
    # A lone surrogate in utterance_id must be a safe rejection (never echoed)
    # and the stream must keep working (R2).
    surrogate = chr(surrogate_code)
    bad = json.loads(utterance_line("мартин за мной", surrogate))
    wire_bad = json.dumps(bad)  # ensure_ascii=True -> "\ud800" escape on wire
    frames = [session_line(), wire_bad, utterance_line("мартин защита", "u-r2")]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    assert "UnicodeEncodeError" not in result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[1]["route"] == "rejected"
    assert payloads[1]["reason"] == "invalid_encoding"
    # The invalid ID must not be reflected back in the output.
    assert payloads[1]["utterance_id"] is None
    assert payloads[2]["route"] == "command_candidate"
    assert payloads[2]["intent"] == "set_combat_mode_balanced"


@pytest.mark.parametrize("surrogate_code", SURROGATE_CODES)
@pytest.mark.parametrize("field", ["world_uid", "session_epoch", "companion_id"])
def test_r2_cli_surrogate_session_field_rejected_then_continues(surrogate_code, field):
    # First a bad session_state (must not mutate state, must not crash), then
    # a correct one and a correct utterance (R2).
    surrogate = chr(surrogate_code)
    bad_session = dict(SESSION)
    bad_session[field] = surrogate
    bad = json.loads(session_line(session=bad_session))
    wire_bad = json.dumps(bad)  # ensure_ascii=True -> "\ud800" escape on wire
    frames = [wire_bad, session_line(), utterance_line("мартин дистанция", "u-r2s")]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    assert "UnicodeEncodeError" not in result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 3
    assert payloads[0]["type"] == "session_ack"
    assert payloads[0]["ok"] is False
    assert payloads[0]["reason"] == "invalid_encoding"
    assert payloads[1]["ok"] is True
    assert payloads[2]["route"] == "command_candidate"
    assert payloads[2]["intent"] == "set_combat_mode_ranged"


@pytest.mark.parametrize("bad_version", [1.0, "1", True, None])
def test_r3_cli_version_type_errors_rejected_then_continues(bad_version):
    # float 1.0 was accepted as 1 because 1.0 == 1 (R3). Every non-int version
    # must be a safe rejection on both frame types, then the stream continues.
    bad_session = json.loads(session_line())
    bad_session["version"] = bad_version
    bad_utterance = json.loads(utterance_line("мартин за мной", "u-r3"))
    bad_utterance["version"] = bad_version
    frames = [
        json.dumps(bad_session),
        json.dumps(bad_utterance),
        session_line(),
        utterance_line("мартин контакт", "u-r3b"),
    ]
    result = run_cli("\n".join(frames) + "\n")
    assert result.returncode == 0, result.stderr
    payloads = output_lines(result)
    assert len(payloads) == 4
    assert payloads[0]["type"] == "session_ack"
    assert payloads[0]["ok"] is False
    assert payloads[0]["reason"] == "invalid_schema"
    assert payloads[1]["route"] == "rejected"
    assert payloads[1]["reason"] == "invalid_schema"
    assert payloads[2]["ok"] is True
    assert payloads[3]["route"] == "command_candidate"
    assert payloads[3]["intent"] == "set_combat_mode_melee"
