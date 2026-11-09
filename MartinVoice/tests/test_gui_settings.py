"""Preference migration, opt-out persistence and Windows theme detection."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from martin_voice.gui_process import load_selection, save_selection
from martin_voice.gui_settings import GuiPreferences, load_preferences, save_preferences
from martin_voice.gui_theme import effective_theme, system_theme

MIC = {"name": "Микрофон MAJOR III", "hostapi": "MME", "channels": 1}


def test_legacy_settings_migrate_without_losing_microphone(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"microphone": MIC}), encoding="utf-8")
    prefs = load_preferences(path)
    assert prefs == GuiPreferences(MIC, True, "system")
    prefs.theme = "dark"
    save_preferences(prefs, path)
    assert load_preferences(path) == prefs
    assert load_selection(path) == MIC
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_disabling_remember_removes_microphone_from_disk(tmp_path):
    path = tmp_path / "settings.json"
    save_preferences(GuiPreferences(MIC, False, "light"), path)
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "microphone": None,
        "remember_microphone": False,
        "theme": "light",
    }
    assert load_preferences(path) == GuiPreferences(None, False, "light")
    # Legacy clients must also honor the opt-out and preserve the chosen theme.
    save_selection(MIC, path)
    assert load_preferences(path) == GuiPreferences(None, False, "light")


def test_enabling_remember_again_saves_selection(tmp_path):
    path = tmp_path / "settings.json"
    prefs = GuiPreferences(MIC, False, "dark")
    save_preferences(prefs, path)
    prefs.remember_microphone = True
    save_preferences(prefs, path)
    assert load_selection(path) == MIC


@pytest.mark.parametrize("theme", ["system", "light", "dark"])
def test_theme_without_microphone_round_trips(tmp_path, theme):
    path = tmp_path / "settings.json"
    save_preferences(GuiPreferences(theme=theme), path)
    assert load_preferences(path).theme == theme
    assert load_selection(path) is None


@pytest.mark.parametrize(
    "raw",
    [
        {"microphone": None, "theme": "unknown"},
        {"microphone": None, "remember_microphone": "yes"},
        {"microphone": {"name": "x", "hostapi": "MME", "channels": False}},
    ],
)
def test_bad_preferences_rejected(tmp_path, raw):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_preferences(path)


def test_fixed_theme_ignores_system_and_system_tracks_changes():
    with patch("martin_voice.gui_theme.system_theme", return_value="dark"):
        assert effective_theme("system") == "dark"
        assert effective_theme("light") == "light"
    with patch("martin_voice.gui_theme.system_theme", return_value="light"):
        assert effective_theme("system") == "light"
        assert effective_theme("dark") == "dark"


@pytest.mark.parametrize("registry_value, expected", [(0, "dark"), (1, "light")])
def test_windows_theme_uses_apps_preference(registry_value, expected):
    registry = MagicMock()
    registry.QueryValueEx.return_value = (registry_value, 4)
    with (
        patch("martin_voice.gui_theme.sys.platform", "win32"),
        patch.dict("sys.modules", {"winreg": registry}),
    ):
        assert system_theme() == expected
    registry.QueryValueEx.assert_called_once()


def test_windows_theme_missing_registry_defaults_to_light():
    registry = MagicMock()
    registry.OpenKey.side_effect = OSError("key absent")
    with (
        patch("martin_voice.gui_theme.sys.platform", "win32"),
        patch.dict("sys.modules", {"winreg": registry}),
    ):
        assert system_theme() == "light"
