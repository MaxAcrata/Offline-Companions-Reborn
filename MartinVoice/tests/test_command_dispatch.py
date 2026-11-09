"""Командный путь MartinVoice: распознавание фразы, очередь, отказы без I/O."""

from __future__ import annotations

import pytest

from martin_voice.command_dispatch import CommandDispatcher
from martin_voice.config import Config, _validated

PHRASES = [
    ("Мартин, за мной", "follow_player"),
    ("Мартин, руби дерево", "gather_wood"),
    ("Мартин, добывай камень", "gather_stone"),
    ("Мартин, ремонтируй", "repair_restock"),
]


@pytest.mark.parametrize("text,command", PHRASES)
def test_submit_accepts_known_phrases(text, command):
    dispatcher = CommandDispatcher()
    if not dispatcher.available():
        pytest.skip("martin_ai is not importable in this environment")
    assert dispatcher.submit(text) is True
    job = dispatcher._queue.get_nowait()
    assert job.phrase == text and job.command == command
    dispatcher.close()


@pytest.mark.parametrize(
    "text",
    [
        "просто болтовня",
        "Мартин, убей врага",
        "Мартин, телепортируйся",
        "",
        "   ",
    ],
)
def test_submit_rejects_unknown_phrases(text):
    dispatcher = CommandDispatcher()
    if not dispatcher.available():
        pytest.skip("martin_ai is not importable in this environment")
    assert dispatcher.submit(text) is False
    assert dispatcher._queue.empty()
    dispatcher.close()


def test_submit_after_close_is_rejected():
    dispatcher = CommandDispatcher()
    dispatcher.close()
    assert dispatcher.submit("Мартин, за мной") is False


def test_available_reflects_import():
    assert isinstance(CommandDispatcher.available(), bool)
    assert isinstance(CommandDispatcher.import_error(), str)


def test_config_defaults():
    cfg = Config()
    assert cfg.command_enabled is False
    assert cfg.command_bridge_port == 8765
    assert cfg.command_bridge_token_env == "MARTINBRIDGE_TOKEN"


@pytest.mark.parametrize(
    "name,value,expected",
    [
        ("command_enabled", True, True),
        ("command_enabled", False, False),
        ("command_bridge_port", 9000, 9000),
        ("command_bridge_token_env", "MY_TOKEN", "MY_TOKEN"),
    ],
)
def test_config_validation_accepts(name, value, expected):
    assert _validated(name, value) == expected


@pytest.mark.parametrize(
    "name,value",
    [
        ("command_enabled", "yes"),
        ("command_bridge_port", 80),
        ("command_bridge_port", 70000),
        ("command_bridge_port", True),
        ("command_bridge_token_env", ""),
        ("command_bridge_token_env", "   "),
    ],
)
def test_config_validation_rejects(name, value):
    with pytest.raises(ValueError):
        _validated(name, value)
