"""The working dialogue path must not load any Chasm module, port or storage."""

import json
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
ACTIVE = (
    "martin_ai.dialogue_memory",
    "martin_ai.launcher",
    "martin_ai.session",
    "martin_ai.dialogue",
    "martin_ai.runtime",
    "martin_ai.chat_engine",
    "martin_ai.prompt",
    "martin_ai.persona_examples",
    "martin_ai.bridge",
    "martin_ai.bridge_snapshot",
    "martin_ai.dialogue_store",
    "martin_ai.state_store",
    "martin_ai.engine_settings",
    "martin_ai.dialogue_gui",
    "martin_ai.unified_gui",
    "martin_ai.kto_gui",
    "martin_ai.kto_bridge",
    "martin_ai.lora_engine",
)


def test_active_path_imports_no_chasm_module():
    code = (
        "import importlib, sys;"
        f"[importlib.import_module(name) for name in {ACTIVE!r}];"
        "print(sorted(n for n in sys.modules if 'chasm' in n))"
    )
    result = subprocess.run(  # nosec B603 - fixed local interpreter, no model/network
        [sys.executable, "-c", code],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_state_root_is_martin_state_and_keeps_legacy_data():
    from martin_ai import engine_settings
    from martin_ai.state_store import LEGACY_STATE_NAME, STATE_NAME

    assert STATE_NAME == ".martin-state"
    assert LEGACY_STATE_NAME == ".chasm-memory-a7"
    assert STATE_NAME in str(engine_settings.path_for(PROJECT))


def test_persona_and_voice_assets_are_available_outside_chasm():
    from martin_ai import launcher, persona_examples

    assert persona_examples._LIB_PATH.is_relative_to(PROJECT / "persona")
    assert persona_examples._load_library()
    assert launcher.COMBAT_MANIFEST == PROJECT.parent / "combat-compat.json"
    assert json.loads(launcher.COMBAT_MANIFEST.read_text(encoding="utf-8"))["sha256"]
    assert json.loads((PROJECT / "voice-assets-lock.json").read_text(encoding="utf-8"))


def test_no_active_module_reads_the_legacy_state_directory(tmp_path):
    # state_store is the documented single read-only reader of the old root.
    for name in ACTIVE:
        module = name.removeprefix("martin_ai.")
        if module == "state_store":
            continue
        path = PROJECT / "martin_ai" / f"{module}.py"
        text = path.read_text(encoding="utf-8")
        assert ".chasm-memory" not in text, name


LEGACY_LAUNCHER = {
    "schema_version": 1,
    "voice_project": "D:/Projects/Ai-character-A13-runtime-v3",
    "tools_dir": "D:/Projects/tools",
    "start_voice": True,
    "chasm_port": 7342,
    "llm_port": 5002,
    "gpu_layers": 99,
    "journaling_for_new_profiles": True,
}


def _legacy_project(tmp_path, **files):
    project = tmp_path / "MartinAI"
    legacy = project / ".chasm-memory-a7"
    legacy.mkdir(parents=True)
    for name, payload in files.items():
        (legacy / name).write_text(json.dumps(payload), encoding="utf-8")
    return project


def test_launcher_settings_drop_the_retired_chasm_keys(tmp_path):
    from martin_ai import launcher

    project = _legacy_project(tmp_path, **{"launcher-settings.json": LEGACY_LAUNCHER})
    settings = launcher.load_settings(project)
    assert settings["schema_version"] == 2
    assert "chasm_port" not in settings
    assert "journaling_for_new_profiles" not in settings
    assert settings["llm_port"] == 5002 and settings["gpu_layers"] == 99
    stored = json.loads(
        (project / ".martin-state/launcher-settings.json").read_text("utf-8")
    )
    assert stored == settings


def test_legacy_import_only_reads_and_runs_once(tmp_path):
    from martin_ai import engine_settings, launcher

    original = {
        "schema_version": 1,
        "mode": "openai",
        "model": "gpt-4.1-mini",
        "cloud_consent": True,
    }
    project = _legacy_project(
        tmp_path,
        **{
            "engine-settings.json": original,
            "launcher-settings.json": LEGACY_LAUNCHER,
        },
    )
    before = {
        item.name: item.read_bytes()
        for item in (project / ".chasm-memory-a7").iterdir()
    }
    launcher.state_root(project)
    assert engine_settings.load(project)["mode"] == "openai"
    assert {
        item.name: item.read_bytes()
        for item in (project / ".chasm-memory-a7").iterdir()
    } == before

    marker = project / ".martin-state/migration-a7-v1.json"
    recorded = json.loads(marker.read_text("utf-8"))
    assert recorded["source"] == ".chasm-memory-a7"
    assert "engine-settings.json" in recorded["copied"]

    # A newer value in the active root is never overwritten by a second run.
    engine_settings.save(
        project,
        dict(original, mode="local", cloud_consent=False),
    )
    launcher.state_root(project)
    assert engine_settings.load(project)["mode"] == "local"


def _state(observed_at, **overrides):
    payload = {
        "api_version": "1",
        "game_session": "active",
        "world_uid": "42",
        "session_epoch": 3,
        "stale": False,
        "observed_at_utc": observed_at,
        "binding": {"status": "bound", "companion_id": "npc-test"},
        "player": {"health": 80, "max_health": 100, "biome": "Black Forest"},
        "companion": {
            "alive": True,
            "health": 41,
            "max_health": 100,
            "position": {"x": 1, "y": 2, "z": 3},
            "distance_to_player_m": 4,
            "mode_code": 1,
            "biome": "black_forest",
            "telemetry": {"activity": {"controllers": {"harvest": True}}},
        },
    }
    payload.update(overrides)
    return payload


def _health():
    return {
        "api_version": "1",
        "transport": "ready",
        "game_session": "active",
        "world_uid": "42",
        "session_epoch": 3,
    }


def test_snapshot_exports_only_the_approved_fields():
    from datetime import UTC, datetime

    from martin_ai import bridge_snapshot

    observed = datetime.now(UTC).isoformat()
    identity, context, facts, telemetry = bridge_snapshot.snapshot_facts(
        _health(), _state(observed)
    )
    assert identity == ("42", 3, "npc-test")
    assert telemetry is True
    # biome / health / enemies / activity come from the bridge ...
    assert facts["player"]["biome"] == "BlackForest"
    assert facts["martin"]["biome"] == "BlackForest"
    assert facts["player"]["health"] == 80 and facts["martin"]["health"] == 41
    # A missing perception block is "cannot be confirmed", never "nothing there".
    assert facts["perception"]["status"] == "unavailable"
    assert facts["perception"]["enemies"] == []
    assert facts["telemetry"]["activity"]["controllers"]["harvest"] is True
    # ... while the unexported fields are explicitly unknown, never inferred.
    assert facts["world"] == {
        "time_of_day": None,
        "weather": None,
        "status_effects": None,
    }
    assert "CURRENT_SNAPSHOT=" in context
    assert '"weather": null' in context and '"time_of_day": null' in context


def test_stale_or_foreign_snapshot_is_refused():
    from datetime import UTC, datetime, timedelta

    from martin_ai import bridge_snapshot
    from martin_ai.errors import MartinAIError

    stale = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    with pytest.raises(MartinAIError) as too_old:
        bridge_snapshot.snapshot_facts(_health(), _state(stale))
    assert too_old.value.code == "state_unavailable"
    with pytest.raises(MartinAIError) as marked_stale:
        bridge_snapshot.snapshot_facts(
            _health(), _state(datetime.now(UTC).isoformat(), stale=True)
        )
    assert marked_stale.value.code == "state_unavailable"
