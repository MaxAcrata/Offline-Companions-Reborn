"""Verify alternate pinned runtime selection without starting models or audio."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from martin_ai import unified_process
from martin_live import voice_worker


def test_owner_passes_verified_runtime_not_inherited_value(tmp_path, monkeypatch):
    runtime = tmp_path / "reviewed-runtime"
    monkeypatch.setenv("MARTIN_VOICE_RUNTIME", str(tmp_path / "stale-runtime"))
    monkeypatch.setattr(
        unified_process, "load_settings", lambda _: {"voice_project": str(runtime)}
    )
    verify = Mock()
    monkeypatch.setattr(unified_process, "verify_combat", verify)
    monkeypatch.setattr(
        unified_process, "speech_settings", lambda _: {"output_device": None}
    )
    monkeypatch.setattr(unified_process.audio_devices, "load", lambda *a, **kw: None)
    monkeypatch.setattr(
        unified_process.speech_engine,
        "load",
        lambda _: {"mode": "piper", "profile": "neutral"},
    )
    process = Mock()
    process.stdout.readline.return_value = ""
    process.returncode = 0
    popen = Mock(return_value=process)
    monkeypatch.setattr(unified_process.subprocess, "Popen", popen)
    owner = unified_process.UnifiedProcess(Mock(), None, 8765)
    owner._run()
    verify.assert_called_once_with(unified_process.PROJECT, runtime)
    assert popen.call_args.kwargs["env"]["MARTIN_VOICE_RUNTIME"] == str(runtime)


def test_worker_import_selects_explicit_runtime_without_loading_it(tmp_path):
    env = dict(
        os.environ, MARTIN_VOICE_RUNTIME=str(tmp_path), PYTHONDONTWRITEBYTECODE="1"
    )
    code = (
        "from martin_live.voice_worker import COMBAT; "
        "import json; print(json.dumps(str(COMBAT)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[1],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )  # nosec B603: fixed local interpreter and source, no model/runtime execution
    assert json.loads(result.stdout) == str(tmp_path)


@pytest.mark.parametrize("missing", [False, True])
def test_bootstrap_rejects_relative_or_missing_runtime(tmp_path, monkeypatch, missing):
    monkeypatch.setattr(
        voice_worker, "COMBAT", tmp_path / "absent" if missing else Path("relative")
    )
    with pytest.raises(ValueError, match="invalid_voice_runtime"):
        voice_worker.bootstrap()


def test_runtime_preference_read_has_no_side_effects(tmp_path):
    from martin_ai.character_launcher import COMBAT_ROOT, selected_voice_project

    assert selected_voice_project(tmp_path) == COMBAT_ROOT
    assert list(tmp_path.iterdir()) == []
    state = tmp_path / ".chasm-memory-a7"
    state.mkdir()
    path = state / "launcher-settings.json"
    raw = json.dumps({"voice_project": str(tmp_path / "runtime")}).encode()
    path.write_bytes(raw)
    assert selected_voice_project(tmp_path) == tmp_path / "runtime"
    assert path.read_bytes() == raw
    assert list(state.iterdir()) == [path]


@pytest.mark.parametrize("probe_module", ["outputs", "inputs"])
def test_device_probes_verify_configured_runtime(tmp_path, monkeypatch, probe_module):
    from martin_ai import a13_preflight, audio_devices, character_launcher

    module = audio_devices if probe_module == "outputs" else a13_preflight
    runtime = tmp_path / "reviewed-runtime"
    state = tmp_path / ".chasm-memory-a7"
    state.mkdir()
    (state / "launcher-settings.json").write_text(
        json.dumps({"voice_project": str(runtime)}), encoding="utf-8"
    )
    monkeypatch.setattr(module, "PROJECT", tmp_path)
    verify = Mock()
    if probe_module == "outputs":
        monkeypatch.setattr(character_launcher, "verify_combat", verify)
    else:
        monkeypatch.setattr(module, "verify_combat", verify)
    monkeypatch.setattr(module.subprocess, "run", Mock(return_value=Mock(stdout="[]")))
    result = (
        module.probe_outputs() if probe_module == "outputs" else module.probe_devices()
    )
    assert result == []
    verify.assert_called_once_with(tmp_path, runtime)
