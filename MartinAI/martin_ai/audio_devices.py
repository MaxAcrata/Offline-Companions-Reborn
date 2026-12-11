"""Stable application output selection; never modifies Windows default devices."""

import json
import subprocess  # nosec B404

from martin_live.audio_identity import same_identity, valid_identity

from .state_policy import HomeError, read_json
from .state_store import STATE_NAME, atomic_json
from .voice_dialogue import PROJECT, child_environment, runtime_python


def identity(device):
    result = {
        "name": device["name"],
        "hostapi": device["hostapi"],
        "channels": device["max_output_channels"],
    }
    if not valid_identity(result):
        raise HomeError("invalid_output_selection")
    return result


def resolve(saved, devices):
    if saved is None:
        return None
    if not valid_identity(saved):
        raise HomeError("invalid_output_selection")
    matches = [d for d in devices if same_identity(saved, identity(d))]
    if len(matches) != 1:
        raise HomeError("output_device_unavailable")
    return matches[0]


def path_for(project):
    return project / STATE_NAME / "audio-output-settings.json"


def load(project, legacy_device=None):
    path = path_for(project)
    if not path.exists():
        if legacy_device is not None:
            raise HomeError("output_selection_required")
        return None
    data = read_json(path)
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "output"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or data["output"] is not None
        and not valid_identity(data["output"])
    ):
        raise HomeError("invalid_output_selection")
    return data["output"]


def save(project, selected):
    if selected is not None and not valid_identity(selected):
        raise HomeError("invalid_output_selection")
    path = path_for(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"schema_version": 1, "output": selected})


def probe_outputs():
    from .launcher import selected_voice_project, verify_combat

    verify_combat(PROJECT, selected_voice_project(PROJECT))
    result = subprocess.run(  # nosec B603
        [runtime_python(), str(PROJECT / "martin_ai/a13_device_probe.py"), "--outputs"],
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
    data = json.loads(result.stdout)
    if not isinstance(data, list) or len(data) > 512:
        raise HomeError("invalid_output_devices")
    for d in data:
        identity(d)
        if type(d.get("index")) is not int or d["index"] < 0:
            raise HomeError("invalid_output_devices")
    return data
