"""Contract tests: reproducible golden dry-run, isolation and invariants."""

from __future__ import annotations

import gc
import json
import subprocess
import sys
import time
from pathlib import Path

MARTIN_AI_ROOT = Path(__file__).resolve().parents[1]


def _guarded_subprocess_run(*args, **kwargs):
    """subprocess.run with automatic GC paused (see tests/test_integration_cli).

    A helper reader thread must not run a GC that touches Tcl/Tk objects left
    by the earlier GUI tests (tcl86t.dll asserts outside its own thread).
    """
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        return subprocess.run(*args, **kwargs)  # noqa: S603
    finally:
        if was_enabled:
            gc.enable()


# Fictional bindings - never real world/NPC values.
SESSION = {
    "world_uid": "w-demo-01",
    "session_epoch": "epoch-demo-07",
    "companion_id": "npc-demo-martin",
}

GOLDEN_INPUT = [
    {
        "type": "session_state",
        "version": 1,
        "generation": 1,
        "session": dict(SESSION),
        "command_channel_enabled": True,
        "memory_status": "busy",
        "dry_run": True,
    },
    {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-golden-1",
        "origin": "stt",
        "text": "мартин за мной",
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    },
    {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-golden-2",
        "origin": "stt",
        "text": "расскажи про мир",
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    },
    {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-golden-3",
        "origin": "model",
        "text": "мартин контакт",
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    },
    {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-golden-4",
        "origin": "stt",
        "text": "мартин защита",
        "language": "ru",
        "quality": "accepted",
        "generation": 1,
        "session": dict(SESSION),
        "addressed": False,
        "dry_run": True,
    },
    {"type": "utterance", "version": 1},
    {
        "type": "utterance",
        "version": 1,
        "utterance_id": "u-golden-5",
        "origin": "stt",
        "text": "мартин дистанция",
        "language": "ru",
        "quality": "accepted",
        "generation": 2,
        "session": dict(SESSION),
        "addressed": True,
        "dry_run": True,
    },
]

GOLDEN_OUTPUT = [
    {
        "type": "session_ack",
        "version": 1,
        "ok": True,
        "reason": None,
        "generation": 1,
        "session": dict(SESSION),
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": "u-golden-1",
        "route": "command_candidate",
        "intent": "follow_player",
        "reason": "exact_catalog_match",
        "generation": 1,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": "u-golden-2",
        "route": "blocked",
        "intent": None,
        "reason": "memory_busy",
        "generation": 1,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": "u-golden-3",
        "route": "rejected",
        "intent": "set_combat_mode_melee",
        "reason": "origin_not_admissible",
        "generation": 1,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": "u-golden-4",
        "route": "command_candidate",
        "intent": "set_combat_mode_balanced",
        "reason": "exact_catalog_match",
        "generation": 1,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": None,
        "route": "rejected",
        "intent": None,
        "reason": "invalid_schema",
        "generation": 1,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
    {
        "type": "route_result",
        "version": 1,
        "utterance_id": "u-golden-5",
        "route": "blocked",
        "intent": "set_combat_mode_ranged",
        "reason": "stale_generation",
        "generation": 2,
        "session": dict(SESSION),
        "catalog_version": 1,
        "dry_run": True,
        "executed": False,
    },
]


def _run_cli(frames: list[str]) -> list[dict]:
    import os

    env = dict(os.environ)
    env["PYTHONPATH"] = str(MARTIN_AI_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = _guarded_subprocess_run(
        [sys.executable, "-m", "martin_integration.dry_run"],
        input="".join(frame + "\n" for frame in frames),
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=False,
        timeout=30,
        env=env,
        cwd=str(MARTIN_AI_ROOT),
        check=True,
    )
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def test_golden_example_via_cli_is_reproducible():
    frames = [json.dumps(frame, ensure_ascii=False) for frame in GOLDEN_INPUT]
    first = _run_cli(frames)
    second = _run_cli(frames)
    assert first == GOLDEN_OUTPUT
    assert second == GOLDEN_OUTPUT


def test_golden_example_in_process_matches_cli():
    from martin_integration.router import Router

    router = Router()
    frames = [json.dumps(frame, ensure_ascii=False) for frame in GOLDEN_INPUT]
    in_process = [router.handle_line(frame) for frame in frames]
    assert in_process == GOLDEN_OUTPUT


def test_importing_package_never_loads_martin_ai_or_martin_voice():
    code = (
        "import sys, json; import martin_integration.dry_run, "
        "martin_integration.router, martin_integration.catalog, "
        "martin_integration.protocol;"
        "print(json.dumps({"
        "'martin_ai': 'martin_ai' in sys.modules,"
        "'martin_voice': 'martin_voice' in sys.modules}))"
    )
    import os

    env = dict(os.environ)
    env["PYTHONPATH"] = str(MARTIN_AI_ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = _guarded_subprocess_run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        shell=False,
        timeout=30,
        env=env,
        check=True,
    )
    loaded = json.loads(result.stdout)
    assert loaded == {"martin_ai": False, "martin_voice": False}


def test_every_result_is_dry_run_data_without_receipt():
    frames = [json.dumps(frame, ensure_ascii=False) for frame in GOLDEN_INPUT]
    payloads = _run_cli(frames)
    for payload in payloads:
        assert payload["dry_run"] is True
        assert payload["executed"] is False
        assert "command_id" not in payload
        assert "receipt" not in payload
        assert "text" not in payload


def test_food_ore_phrases_never_route_to_commands():
    frames = [
        json.dumps(
            {
                "type": "session_state",
                "version": 1,
                "generation": 1,
                "session": dict(SESSION),
                "command_channel_enabled": True,
                "memory_status": "ready",
                "dry_run": True,
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "type": "utterance",
                "version": 1,
                "utterance_id": "u-food",
                "origin": "stt",
                "text": "мартин принеси еду",
                "language": "ru",
                "quality": "accepted",
                "generation": 1,
                "session": dict(SESSION),
                "addressed": True,
                "dry_run": True,
            },
            ensure_ascii=False,
        ),
        json.dumps(
            {
                "type": "utterance",
                "version": 1,
                "utterance_id": "u-ore",
                "origin": "stt",
                "text": "мартин добывай руду",
                "language": "ru",
                "quality": "accepted",
                "generation": 1,
                "session": dict(SESSION),
                "addressed": True,
                "dry_run": True,
            },
            ensure_ascii=False,
        ),
    ]
    payloads = _run_cli(frames)
    assert payloads[1]["route"] == "dialogue_candidate"
    assert payloads[2]["route"] == "dialogue_candidate"
    for payload in payloads[1:]:
        assert payload["intent"] is None


def test_parser_router_ipc_measurement_on_fixtures():
    # Measures ONLY parser + router + JSON IPC on fixture data. This is NOT an
    # STT, game or hardware latency figure.
    from martin_integration.router import Router

    router = Router()
    frames = [json.dumps(frame, ensure_ascii=False) for frame in GOLDEN_INPUT]
    batch = frames * 50
    started = time.perf_counter()
    for frame in batch:
        router.handle_line(frame)
    elapsed = time.perf_counter() - started
    assert elapsed < 10.0  # generous bound; the point is a real measurement
    assert len(batch) > 100
