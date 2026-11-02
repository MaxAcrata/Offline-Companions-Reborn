"""Тесты конфигурации MartinVoice."""

from __future__ import annotations

import json
from pathlib import Path

from martin_voice.config import Config, config_path, load_config, save_config


def test_defaults_when_file_missing(tmp_path: Path) -> None:
    cfg = load_config(config_path(tmp_path))
    assert cfg == Config()


def test_defaults_when_file_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_config(path) == Config()


def test_defaults_when_root_not_object(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_config(path) == Config()


def test_load_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"device": 3, "sample_rate": 24000, "ptt_key": "ctrl_r", "log_level": "debug"}),
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.device == 3
    assert cfg.sample_rate == 24000
    assert cfg.ptt_key == "ctrl_r"
    assert cfg.log_level == "DEBUG"
    assert cfg.max_duration_s == 60.0  # не задано — дефолт


def test_invalid_values_fall_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "device": "микрофон",
                "sample_rate": 5,
                "channels": 7,
                "max_duration_s": -1,
                "ptt_key": "",
                "log_level": "VERBOSE",
                "tail_ms": 99999,
            }
        ),
        encoding="utf-8",
    )
    assert load_config(path) == Config()


def test_bool_not_accepted_as_number(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"sample_rate": True, "device": True}), encoding="utf-8")
    cfg = load_config(path)
    assert cfg.sample_rate == 16000
    assert cfg.device is None


def test_save_load_round_trip_persists_device(tmp_path: Path) -> None:
    path = config_path(tmp_path)
    original = Config(device=2, output_dir="clips", tail_ms=60)
    save_config(path, original)
    assert load_config(path) == original
