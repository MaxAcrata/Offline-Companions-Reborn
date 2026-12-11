"""A failed engine switch must restore the previous working engine."""

import json
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_gui, engine_settings, unified_gui


def panel(tmp_path, monkeypatch, *, mode="local"):
    monkeypatch.setattr(dialogue_gui, "PROJECT", tmp_path)
    engine_settings.save(
        tmp_path, dict(engine_settings.defaults(), mode=mode, cloud_consent=False)
    )
    p = object.__new__(unified_gui.Panel)
    p.root = Mock()
    p.closing = p.restarting = p.starting = False
    p.engine_testing = False
    p.engine_rollback = None
    p.engine_restore_pending = False
    p.engine_settings = engine_settings.load(tmp_path)
    p.mode = "dialogue"
    p.voice = Mock(active=False)
    p.say = Mock()
    p.write = Mock()
    p.show_error = Mock()
    p.reconnect = Mock()
    p.restore_engine_combo = Mock()
    p.engine_combo = Mock()
    p.admission = Mock(ready=False)
    p.invalidate_game_context = Mock()
    return p


def test_successful_preflight_saves_the_profile_and_arms_the_rollback(
    tmp_path, monkeypatch
):
    p = panel(tmp_path, monkeypatch)
    payload = {"ok": True, "adapter": {"peft_type": "LORA", "rank": 8, "alpha": 16}}

    assert p.lora_preflight_result("ok", payload) is True
    assert engine_settings.load(tmp_path)["mode"] == "lora"
    assert p.engine_rollback == {
        "previous": dict(engine_settings.defaults()),
        "mode": "lora",
    }
    assert p.engine_restore_pending is False
    p.reconnect.assert_called_once_with()


def test_refused_preflight_keeps_the_previous_engine(tmp_path, monkeypatch):
    p = panel(tmp_path, monkeypatch, mode="local")
    before = (tmp_path / ".martin-state/engine-settings.json").read_bytes()

    assert (
        p.lora_preflight_result("error", {"code": "lora_adapter_not_applied"}) is False
    )
    assert p.engine_rollback is None
    assert (tmp_path / ".martin-state/engine-settings.json").read_bytes() == before
    p.reconnect.assert_not_called()


@pytest.mark.parametrize(
    "code",
    [
        "lora_runtime_missing",
        "backend_start_timeout",
        "backend_exited_see_private_logs",
    ],
)
def test_startup_failure_puts_the_previous_engine_back(tmp_path, monkeypatch, code):
    p = panel(tmp_path, monkeypatch)
    previous = dict(p.engine_settings)
    p.lora_preflight_result("ok", {"ok": True, "adapter": {}})
    p.reconnect.reset_mock()

    dialogue_gui.Panel.handle(p, "memory", "engine_start_error", code)
    assert engine_settings.load(tmp_path) == previous
    assert p.engine_settings == previous
    assert p.engine_rollback is None
    assert p.engine_restore_pending is True
    p.restore_engine_combo.assert_called_once_with()
    p.reconnect.assert_called_once_with()


@pytest.mark.parametrize(
    "code", ["state_unavailable", "turn_in_progress", "chat_unavailable"]
)
def test_unrelated_errors_never_roll_back(tmp_path, monkeypatch, code):
    p = panel(tmp_path, monkeypatch)
    p.lora_preflight_result("ok", {"ok": True, "adapter": {}})

    dialogue_gui.Panel.handle(p, "memory", "error", code)
    assert engine_settings.load(tmp_path)["mode"] == "lora"
    p.reconnect.assert_called_once_with()  # only the switch itself


def test_successful_start_clears_the_pending_restore(tmp_path, monkeypatch):
    p = panel(tmp_path, monkeypatch)
    p.lora_preflight_result("ok", {"ok": True, "adapter": {}})
    dialogue_gui.Panel.handle(
        p, "memory", "engine_start_error", "backend_start_timeout"
    )
    dialogue_gui.Panel.handle(p, "memory", "prompt", "dialogue")
    assert p.admission.ready is True
    assert p.engine_restore_pending is True
    dialogue_gui.Panel.handle(p, "memory", "engine_ready", "local")

    assert p.engine_restore_pending is False
    assert p.engine_rollback is None


@pytest.mark.parametrize(
    ("before", "after", "failure"),
    [
        ("lora", "local", "backend_asset_missing"),
        ("local", "magnitude", "magnitude_unavailable"),
        ("local", "openai", "credential_store_unavailable"),
    ],
)
def test_other_engine_switches_roll_back(tmp_path, monkeypatch, before, after, failure):
    p = panel(tmp_path, monkeypatch, mode=before)
    monkeypatch.setattr(engine_settings, "get_key", Mock(return_value="test"))
    monkeypatch.setattr(dialogue_gui.messagebox, "askyesno", Mock(return_value=True))
    p.engine_combo.current.return_value = list(engine_settings.MODES).index(after)

    p.apply_engine()
    dialogue_gui.Panel.handle(p, "memory", "prompt", "dialogue")
    assert engine_settings.load(tmp_path)["mode"] == after
    dialogue_gui.Panel.handle(p, "memory", "engine_start_error", failure)

    assert engine_settings.load(tmp_path)["mode"] == before
    assert p.engine_settings["mode"] == before
    assert p.engine_rollback is None
    assert p.reconnect.call_count == 2


def test_engine_choice_is_persisted_without_a_secret(tmp_path, monkeypatch):
    p = panel(tmp_path, monkeypatch)
    p.lora_preflight_result("ok", {"ok": True, "adapter": {}})
    data = json.loads(
        (tmp_path / ".martin-state/engine-settings.json").read_text("utf-8")
    )
    assert "key" not in data and "api_key" not in data
