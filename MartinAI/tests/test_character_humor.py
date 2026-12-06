"""Humor policy plumbing, never a subjective claim about model joke quality."""

import json
from unittest.mock import Mock

import pytest
from test_factual_a133 import files
from test_factual_a133 import session as session
from test_panel_a132 import panel

from martin_ai import character_humor as humor
from martin_ai import unified_gui
from martin_ai.chasm_memory_policy import HomeError


def test_default_rare_does_not_create_or_modify_profile(tmp_path):
    assert humor.load(tmp_path) == {"schema_version": 1, "mode": "rare"}
    assert not humor.settings_path(tmp_path).exists()


@pytest.mark.parametrize("mode", humor.MODES)
def test_mode_roundtrip_is_utf8_and_does_not_touch_other_data(tmp_path, mode):
    other = tmp_path / "facts.json"
    other.write_bytes(b"unchanged")
    humor.save(tmp_path, mode)
    assert humor.load(tmp_path)["mode"] == mode
    raw = humor.settings_path(tmp_path).read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert other.read_bytes() == b"unchanged"
    assert not list(humor.settings_path(tmp_path).parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "data",
    [
        {"schema_version": True, "mode": "rare"},
        {"schema_version": 1, "mode": []},
        {"schema_version": 1, "mode": "wild"},
        {"schema_version": 1, "mode": "rare", "token": "fake"},
    ],
)
def test_invalid_settings_never_silently_rewritten(tmp_path, data):
    path = humor.settings_path(tmp_path)
    path.parent.mkdir()
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(HomeError):
        humor.load(tmp_path)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "mode,allowed",
    [
        ("off", []),
        ("rare", [4, 8]),
        ("moderate", [2, 4, 6, 8]),
    ],
)
def test_frequency_slots_do_not_force_jokes(mode, allowed):
    for turn in range(1, 9):
        block = humor.context(mode, "Просто поговорим", {}, turn)
        assert ("player_example" in block) is (turn in allowed)
        if turn in allowed:
            assert "не обязательна" in block


@pytest.mark.parametrize(
    "text",
    [
        "Расскажи шутку о здоровье",
        "Срочно помоги",
        "У меня ошибка",
        "Давай без шуток",
        "Мне не до шуток",
        "Не шути пожалуйста",
        "Хватит шутить",
        "Это не смешно",
        "Мартин, защита",
        "/reflect",
        "Вижу тролля",
        "Что у тебя в инвентаре",
    ],
)
def test_serious_or_command_turn_never_receives_examples(text):
    assert humor.context("moderate", text, {}, 2) == humor.DISABLED


def test_confirmed_combat_blocks_humor_even_at_explicit_request():
    facts = {"telemetry": {"combat": {"in_combat": True}}}
    assert humor.context("rare", "Расскажи шутку", facts, 4) == humor.DISABLED


def test_explicit_joke_request_does_not_need_frequency_slot():
    assert "player_example" in humor.context("rare", "Расскажи шутку", {}, 1)
    assert humor.context("off", "Расскажи шутку", {}, 1) == humor.DISABLED


def test_budget_never_truncates_facts_or_overflows_chasm_contract():
    block = humor.context("rare", "Расскажи шутку", {}, 1)
    base = "CURRENT_SNAPSHOT=" + "x" * 11950
    assert humor.append_context(base, block) == base
    base = "CURRENT_SNAPSHOT={}"
    assert humor.append_context(base, block).startswith(base)
    assert len(humor.append_context(base, block)) <= 12000


def test_examples_are_fixed_original_data_not_game_observations():
    block = humor.context("moderate", "Поговорим", {}, 2)
    assert "вымышленный" in block and "не факты текущей игры" in block
    assert "не выдумывай" in block.lower()


def test_changed_setting_is_read_on_next_turn_no_extra_generation(session):
    d, _ = session
    humor.save(d.homes.project, "off")
    before = files(d.home)
    d.ask("Расскажи шутку")
    generated = [c for c in d.chasm.calls if c[1].endswith("/generate")]
    assert len(generated) == 1
    assert humor.DISABLED in generated[-1][2]["extraContext"]
    humor.save(d.homes.project, "moderate")
    d.ask("Расскажи шутку")
    generated = [c for c in d.chasm.calls if c[1].endswith("/generate")]
    assert len(generated) == 2
    # The shared session fixture uses the A14 card: retain its original example
    # format. Persona selector isolation is checked in test_persona_a14_integration.
    assert "player_example" in generated[-1][2]["extraContext"]
    assert "martin_example" in generated[-1][2]["extraContext"]
    assert "CURRENT_SNAPSHOT" in generated[-1][2]["extraContext"]
    # Normal dialogue still writes its usual transcript, no new fact store.
    assert not any("facts" in name for name in set(files(d.home)) - set(before))


def test_factual_answers_bypass_humor_settings_and_examples(session, monkeypatch):
    d, _ = session
    load = Mock(side_effect=AssertionError("No humor in factual path"))
    monkeypatch.setattr(humor, "load", load)
    answer = d.ask("Мартин, сколько у тебя здоровья")
    assert answer == "Здоровье 38 из 100"
    load.assert_not_called()
    assert not any(c[1].endswith("/generate") for c in d.chasm.calls)


def test_gui_applies_only_settings_without_restarting_audio_or_memory(
    monkeypatch, tmp_path
):
    p = panel()
    p.engine_idle = Mock(return_value=True)
    p.humor_combo = Mock()
    p.humor_combo.current.return_value = 2
    p.reconnect = Mock()
    monkeypatch.setattr(unified_gui.dialogue_gui, "PROJECT", tmp_path)
    assert p.apply_humor()
    assert humor.load(tmp_path)["mode"] == "moderate"
    assert p.humor_mode == "moderate"
    p.reconnect.assert_not_called()
    p.audio.control.assert_not_called()
    p.audio.shutdown.assert_not_called()


def test_gui_does_not_apply_while_busy(monkeypatch):
    p = panel()
    p.engine_idle = Mock(return_value=False)
    save = Mock()
    monkeypatch.setattr(humor, "save", save)
    assert not p.apply_humor()
    save.assert_not_called()
