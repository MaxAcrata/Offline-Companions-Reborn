"""A14/Persona integration: isolated state and GUI lifecycle, no hardware/model."""

import subprocess  # nosec B404
import sys
from unittest.mock import Mock

import pytest
import test_factual_a133 as factual_fixtures

from martin_ai import persona_examples, persona_profile, unified_gui
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.chasm_memory_store import atomic_json

verified_session = factual_fixtures.session


def test_new_gui_defaults_to_persona_without_creating_preferences(tmp_path):
    assert persona_profile.load(tmp_path)["mode"] == "persona"
    assert not persona_profile.path_for(tmp_path).exists()


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"schema_version": True, "mode": "persona"},
        {"schema_version": 2, "mode": "persona"},
        {"schema_version": 1, "mode": "other"},
        {"schema_version": 1, "mode": "persona", "token": "synthetic"},
    ],
)
def test_invalid_preferences_refused_without_reset(tmp_path, data):
    path = persona_profile.path_for(tmp_path)
    path.parent.mkdir()
    atomic_json(path, data)
    before = path.read_bytes()
    with pytest.raises(HomeError, match="invalid_persona_profile_settings"):
        persona_profile.load(tmp_path)
    assert path.read_bytes() == before


def test_selection_persists_utf8_without_bom(tmp_path):
    persona_profile.save(tmp_path, "legacy")
    assert persona_profile.load(tmp_path)["mode"] == "legacy"
    assert (
        not persona_profile.path_for(tmp_path).read_bytes().startswith(b"\xef\xbb\xbf")
    )


def test_frozen_child_mode_wins_over_later_gui_preference(tmp_path, monkeypatch):
    from martin_ai.dialogue import card_mode

    persona_profile.save(tmp_path, "legacy")
    assert card_mode(tmp_path) == "legacy"
    monkeypatch.setenv(persona_profile.ENVIRONMENT_KEY, "persona")
    assert card_mode(tmp_path) == "persona"
    monkeypatch.setenv(persona_profile.ENVIRONMENT_KEY, "unknown")
    with pytest.raises(HomeError, match="invalid_persona_profile_settings"):
        card_mode(tmp_path)


def panel():
    p = object.__new__(unified_gui.Panel)
    p.persona_mode = "persona"
    p.engine_idle = Mock(return_value=True)
    p.sound_test_pending = False
    p.mode = "dialogue"
    p.speech_state = "idle"
    p.persona_combo = Mock()
    p.persona_combo.current.return_value = 1
    p.root = Mock()
    p.say = Mock()
    p.reconnect = Mock()
    p.show_error = Mock()
    return p


def test_gui_freezes_profile_in_each_new_memory_child():
    p = panel()
    first = p.process_factory("memory", Mock())
    p.persona_mode = "legacy"
    second = p.process_factory("memory", Mock())
    assert first.environment[persona_profile.ENVIRONMENT_KEY] == "persona"
    assert second.environment[persona_profile.ENVIRONMENT_KEY] == "legacy"
    assert first.thread is None and second.thread is None
    assert first.environment["MARTIN_A12_REMOTE_SPEECH"] == "1"


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "busy"),
        ("mode", "starting"),
        ("mode", "choice"),
        ("speech_state", "speaking"),
        ("speech_state", "synthesizing"),
        ("speech_state", "loading"),
        ("sound_test_pending", True),
    ],
)
def test_gui_cannot_switch_during_work(field, value):
    p = panel()
    setattr(p, field, value)
    assert not p.apply_persona()
    p.reconnect.assert_not_called()


def test_gui_cannot_switch_while_microphone_or_restart_active():
    p = panel()
    p.engine_idle.return_value = False
    assert not p.apply_persona()
    p.reconnect.assert_not_called()


def test_confirmed_switch_persists_and_uses_existing_reconnect(monkeypatch, tmp_path):
    p = panel()
    monkeypatch.setattr(unified_gui.dialogue_gui, "PROJECT", tmp_path)
    monkeypatch.setattr(unified_gui.messagebox, "askyesno", lambda *a, **k: True)
    assert p.apply_persona()
    assert p.persona_mode == "legacy"
    assert persona_profile.load(tmp_path)["mode"] == "legacy"
    p.reconnect.assert_called_once_with()


def test_cancelled_switch_leaves_state_and_memory_untouched(monkeypatch, tmp_path):
    p = panel()
    monkeypatch.setattr(unified_gui.dialogue_gui, "PROJECT", tmp_path)
    monkeypatch.setattr(unified_gui.messagebox, "askyesno", lambda *a, **k: False)
    assert not p.apply_persona()
    assert p.persona_mode == "persona"
    assert not persona_profile.path_for(tmp_path).exists()
    p.reconnect.assert_not_called()


def test_failed_save_does_not_change_selected_profile(monkeypatch):
    p = panel()
    monkeypatch.setattr(unified_gui.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(persona_profile, "save", Mock(side_effect=OSError()))
    assert not p.apply_persona()
    assert p.persona_mode == "persona"
    p.reconnect.assert_not_called()


def _dialogue(tmp_path, mode):
    from martin_ai.dialogue import Dialogue
    from martin_ai.state_policy import Identity
    from martin_ai.state_store import StateRoot

    ident = Identity("synthetic-world", "synthetic-npc")
    state = StateRoot(tmp_path)
    state.initialize(ident)
    engine = Mock(context_size=4096, answer_reserve=448, count_tokens=lambda m: 1)
    return Dialogue(state, ident, Mock(), engine, tmp_path), ident


def test_each_card_keeps_its_own_history_file(tmp_path):
    from martin_ai.dialogue_store import HistoryStore
    from martin_ai.state_store import StateRoot

    _, ident = _dialogue(tmp_path, "persona")
    state = StateRoot(tmp_path)
    persona_file = HistoryStore(state.home(ident), "persona")
    legacy_file = HistoryStore(state.home(ident), "legacy")
    assert persona_file.path != legacy_file.path
    persona_file.append("вопрос", "ответ карточки persona")
    assert legacy_file.load() == []
    assert persona_file.load()[-1] == {
        "role": "assistant",
        "content": "ответ карточки persona",
    }


def test_legacy_card_never_receives_persona_selector_examples(tmp_path, monkeypatch):
    monkeypatch.setenv("MARTIN_PERSONA_PROFILE", "legacy")
    d, _ = _dialogue(tmp_path, "legacy")
    selector = Mock(side_effect=AssertionError("persona selector must be opt-in"))
    monkeypatch.setattr(persona_examples, "select", selector)
    text = d._style("Расскажи шутку", {}, "moderate", "CURRENT_SNAPSHOT={}\n")
    assert "player_example" in text
    selector.assert_not_called()


def test_persona_card_uses_own_selector(tmp_path, monkeypatch):
    monkeypatch.setenv("MARTIN_PERSONA_PROFILE", "persona")
    d, _ = _dialogue(tmp_path, "persona")
    selector = Mock(return_value=[])
    monkeypatch.setattr(persona_examples, "select", selector)
    d._style("Расскажи шутку", {}, "moderate", "CURRENT_SNAPSHOT={}\n")
    selector.assert_called_once()


@pytest.mark.parametrize(
    "phrase",
    [
        "что у тебя с здоровьем?",
        "что у тебя со здоровьем?",
        "какой уровень здоровья?",
        "какой уровень здороья?",
    ],
)
def test_reported_health_wording_uses_snapshot_without_generation(
    phrase, verified_session
):
    # Existing verified Bridge fixture; no real HTTP or model.
    d, _ = verified_session
    assert d.ask(phrase) == "Здоровье 38 из 100"
    assert not any(c[1].endswith("/generate") for c in d.chasm.calls)


def check_hidden_gui(monkeypatch, tmp_path):
    import tkinter as tk

    from martin_ai import dialogue_gui
    from martin_ai.unified_process import UnifiedProcess

    monkeypatch.setattr(unified_gui, "bridge_credentials", Mock(side_effect=ValueError))
    monkeypatch.setattr(dialogue_gui, "PROJECT", tmp_path)
    monkeypatch.setattr(
        dialogue_gui,
        "bridge_credentials",
        Mock(side_effect=HomeError("invalid_bridge_cfg")),
    )
    monkeypatch.setattr(unified_gui.Panel, "refresh", lambda self: None)
    monkeypatch.setattr(unified_gui.Panel, "start_memory", lambda self: None)
    monkeypatch.setattr(UnifiedProcess, "launch", lambda self: None)
    root = tk.Tk()
    root.withdraw()
    try:
        p = unified_gui.Panel(root)
        assert p.persona_combo.current() == 0
        assert p.persona_mode == "persona"
        assert p.audio.thread is None
        assert p.memory.thread is None
        assert len(p.persona_combo["values"]) == 2
    finally:
        root.destroy()


def test_hidden_gui_builds_profile_controls_without_starting_workers(tmp_path):
    # Keep Tcl interpreter lifetime isolated, as in the existing A13 tests.
    code = (
        "import runpy,sys,pytest; from pathlib import Path; "
        "sys.path.insert(0, 'tests'); "
        "runpy.run_path('tests/test_persona_a14_integration.py')"
        "['check_hidden_gui'](pytest.MonkeyPatch(),Path(sys.argv[1]))"
    )
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", code, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
