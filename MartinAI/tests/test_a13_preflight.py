"""Preflight fixtures do not access real profiles, microphone, models or network."""

import json
from unittest.mock import Mock

import pytest

from martin_ai import a13_preflight as preflight


@pytest.fixture
def reference(tmp_path):
    home = tmp_path / ".chasm-memory-a7"
    home.mkdir()
    payloads = {
        "voice-dialogue-settings.json": {
            "schema_version": 1,
            "microphone": {
                "name": "Test mic",
                "hostapi": "Windows DirectSound",
                "channels": 1,
            },
        },
        "speech-engine-settings.json": {"schema_version": 1, "mode": "silero_xenia"},
        "engine-settings.json": {
            "schema_version": 1,
            "mode": "local",
            "model": "test-model",
            "cloud_consent": False,
        },
    }
    for name, data in payloads.items():
        (home / name).write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def device(name="Test mic", api="Windows DirectSound", index=4):
    return {"name": name, "hostapi": api, "max_input_channels": 1, "index": index}


def test_unique_identity_ignores_numeric_index_and_order(reference):
    checks = preflight.inspect_reference(reference, [device("Other"), device(index=99)])
    assert checks["device_identity"]["status"] == "PASS"


@pytest.mark.parametrize(
    "devices", [[], [device(api="Windows WDM-KS")], [device(), device(index=55)]]
)
def test_missing_wrong_api_or_duplicate_is_not_a_match(reference, devices):
    assert (
        preflight.inspect_reference(reference, devices)["device_identity"]["status"]
        == "FAIL"
    )


def test_no_device_probe_by_default(reference, monkeypatch):
    probe = Mock(side_effect=AssertionError("capture/probe forbidden"))
    monkeypatch.setattr(preflight, "probe_devices", probe)
    checks = preflight.inspect_reference(reference)
    assert checks["device_identity"]["status"] == "NOT TESTED"
    probe.assert_not_called()


def test_settings_and_history_unchanged_no_secrets_in_report(reference):
    home = reference / ".chasm-memory-a7"
    (home / "history.json").write_text(
        '{"private":"PRIVATE-HISTORY"}', encoding="utf-8"
    )
    before = {p.name: p.read_bytes() for p in home.iterdir()}
    output = json.dumps(preflight.inspect_reference(reference, [device()]))
    assert "PRIVATE-HISTORY" not in output
    assert "Test mic" not in output
    assert before == {p.name: p.read_bytes() for p in home.iterdir()}


def test_invalid_preference_is_not_echoed(reference):
    p = reference / ".chasm-memory-a7/voice-dialogue-settings.json"
    p.write_text('{"token":"PRIVATE-SECRET"}', encoding="utf-8")
    output = json.dumps(preflight.inspect_reference(reference))
    assert "PRIVATE-SECRET" not in output
    assert "preferences_missing_or_invalid" in output


def test_no_silent_success_on_missing_profile(tmp_path):
    checks = preflight.inspect_reference(tmp_path)
    assert checks["saved_microphone"]["status"] == "FAIL"
    assert not (tmp_path / ".chasm-memory-a7").exists()


def test_manual_tests_stay_not_tested(reference, monkeypatch):
    monkeypatch.setattr(preflight, "inspect_silero", lambda _: {"status": "PASS"})
    result = preflight.collect(reference, reference, [device()])
    assert not result["capture_started"]
    assert not result["generation_sent"]
    assert not result["game_command_sent"]
    assert result["checks"]["gui_restart_restore"]["status"] == "NOT TESTED"
    assert result["checks"]["real_combat_cue"]["status"] == "NOT TESTED"


@pytest.mark.parametrize("mode", ["unknown", None, 1, []])
def test_invalid_engine_setting_gives_partial_safe_report(reference, mode):
    path = reference / ".chasm-memory-a7/engine-settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["mode"] = mode
    path.write_text(json.dumps(data), encoding="utf-8")
    checks = preflight.inspect_reference(reference, [device()])
    assert checks["dialogue_engine"]["status"] == "FAIL"
    assert checks["device_identity"]["status"] == "PASS"


def test_oversize_config_is_safely_rejected(reference):
    path = reference / ".chasm-memory-a7/speech-engine-settings.json"
    path.write_bytes(b" " * 17000)
    assert preflight.inspect_reference(reference)["speech_engine"]["status"] == "FAIL"


def test_expected_audio_replacement_stop_is_not_a_stt_error():
    from martin_ai.unified_gui import Panel

    panel = Panel.__new__(Panel)
    panel.closing = False
    panel.audio_generation = 1
    panel.restart_audio = True
    panel.show_error = Mock()
    Panel.handle(panel, ("audio", 1), "stopped", 0)
    panel.show_error.assert_not_called()


def test_dedicated_probe_uses_safe_env_and_does_not_create_profile(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(preflight, "PROJECT", tmp_path)
    monkeypatch.setattr(preflight, "verify_combat", Mock())
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "fixture-private-token")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-private-key")
    run = Mock(
        return_value=Mock(
            stdout=json.dumps([dict(device(), supports_target_format=True)])
        )
    )
    monkeypatch.setattr(preflight.subprocess, "run", run)
    assert len(preflight.probe_devices()) == 1
    args, kwargs = run.call_args
    assert args[0][1].endswith("a13_device_probe.py")
    assert "MARTINBRIDGE_TOKEN" not in kwargs["env"]
    assert "OPENAI_API_KEY" not in kwargs["env"]
    assert kwargs.get("shell", False) is False
    assert not list(tmp_path.iterdir())


def test_model_hash_mismatch_is_failure_without_execution(tmp_path, monkeypatch):
    exe = tmp_path / "python.exe"
    exe.write_bytes(b"fixture")
    model = tmp_path / "model.pt"
    model.write_bytes(b"not-approved-model")
    monkeypatch.setattr(
        preflight.speech_engine, "runtime_paths", lambda _: (exe, model)
    )
    assert preflight.inspect_silero(tmp_path) == {
        "status": "FAIL",
        "reason": "model_changed",
    }
