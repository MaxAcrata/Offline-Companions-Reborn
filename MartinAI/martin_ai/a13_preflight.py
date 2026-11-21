"""Read-only A13 control checks: no mic capture, models, network or writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess  # nosec B404
from pathlib import Path

from . import speech_engine
from .character_launcher import selected_voice_project, verify_combat
from .chasm_memory_policy import HomeError
from .engine_settings import validate as validate_engine
from .voice_dialogue import child_environment, resolve_index, runtime_python

REFERENCE = Path("D:/Projects/Ai-character-A12/MartinAI")
PROJECT = Path(__file__).resolve().parents[1]


def probe_devices():
    # Avoid the normal GUI probe: it creates launcher defaults on first use.
    verify_combat(PROJECT, selected_voice_project(PROJECT))
    result = subprocess.run(  # nosec B603
        [runtime_python(), str(PROJECT / "martin_ai/a13_device_probe.py")],
        cwd=PROJECT,
        env=child_environment(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="strict",
        timeout=25,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if len(result.stdout.encode("utf-8")) > 262144:
        raise ValueError("oversize_devices")
    devices = json.loads(result.stdout)
    if not isinstance(devices, list):
        raise ValueError("invalid_devices")
    return [
        d
        for d in devices
        if isinstance(d, dict) and d.get("supports_target_format") is True
    ]


def read_settings(path):
    with path.open("rb") as source:
        data = source.read(16385)
    if len(data) > 16384 or data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("invalid_settings")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("invalid_settings")
    return result


def inspect_reference(reference, devices=None):
    """Read only whitelisted preferences. Never load vault/history/Bridge.cfg."""
    home = Path(reference) / ".chasm-memory-a7"
    checks = {}
    try:
        prefs = read_settings(home / "voice-dialogue-settings.json")
        mic = prefs.get("microphone")
        if (
            set(prefs) != {"schema_version", "microphone"}
            or type(prefs["schema_version"]) is not int
            or prefs["schema_version"] != 1
            or not isinstance(mic, dict)
            or set(mic) != {"name", "hostapi", "channels"}
            or not isinstance(mic["name"], str)
            or not 1 <= len(mic["name"]) <= 512
            or not isinstance(mic["hostapi"], str)
            or not 1 <= len(mic["hostapi"]) <= 80
            or type(mic["channels"]) is not int
            or not 1 <= mic["channels"] <= 64
        ):
            raise ValueError("invalid_microphone")
        checks["saved_microphone"] = {"status": "PASS", "hostapi": mic["hostapi"]}
        if devices is None:
            checks["device_identity"] = {
                "status": "NOT TESTED",
                "reason": "probe_not_requested",
            }
        else:
            index = resolve_index(mic, devices)
            checks["device_identity"] = {
                "status": "PASS" if index is not None else "FAIL",
                "reason": "unique_match"
                if index is not None
                else "missing_or_ambiguous",
            }
    except (OSError, ValueError, TypeError, KeyError, RecursionError, HomeError):
        checks["saved_microphone"] = {
            "status": "FAIL",
            "reason": "preferences_missing_or_invalid",
        }
        checks["device_identity"] = {
            "status": "NOT TESTED",
            "reason": "no_valid_preference",
        }
    for label, filename, validator, field in (
        ("dialogue_engine", "engine-settings.json", validate_engine, "mode"),
        ("speech_engine", "speech-engine-settings.json", None, "mode"),
    ):
        try:
            data = read_settings(home / filename)
            if validator:
                validator(data)
            elif (
                set(data) != {"schema_version", "mode"}
                or type(data["schema_version"]) is not int
                or data["schema_version"] != 1
                or not isinstance(data["mode"], str)
                or data["mode"] not in speech_engine.MODES
            ):
                raise ValueError("invalid_voice")
            checks[label] = {"status": "PASS", "mode": data[field]}
        except (OSError, ValueError, TypeError, KeyError, RecursionError, HomeError):
            checks[label] = {
                "status": "FAIL",
                "reason": "preferences_missing_or_invalid",
            }
    return checks


def inspect_silero(project):
    python, model = speech_engine.runtime_paths(project)
    if not python.is_file() or not model.is_file():
        return {"status": "FAIL", "reason": "existing_runtime_missing"}
    # Hash bytes only. Never execute the trusted model or interpreter here.
    with model.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "status": "PASS" if digest == speech_engine.MODEL_SHA256 else "FAIL",
        "reason": "pinned_model"
        if digest == speech_engine.MODEL_SHA256
        else "model_changed",
    }


def collect(project=PROJECT, reference=REFERENCE, devices=None):
    checks = inspect_reference(reference, devices)
    checks["silero_assets"] = inspect_silero(project)
    for name in (
        "gui_restart_restore",
        "command_during_llm_compute",
        "local_openai_switch",
        "world_reconnect",
        "real_combat_cue",
    ):
        checks[name] = {"status": "NOT TESTED", "reason": "manual_evidence_required"}
    return {
        "schema_version": 1,
        "task": "A13.0",
        "checks": checks,
        "capture_started": False,
        "generation_sent": False,
        "game_command_sent": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--devices",
        action="store_true",
        help="Enumerate supported inputs only; never capture",
    )
    args = parser.parse_args(argv)
    try:
        report = collect(devices=probe_devices() if args.devices else None)
    except Exception:
        print('{"error":"preflight_failed"}')
        return 1
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return int(any(check["status"] == "FAIL" for check in report["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
