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


def test_defaults_when_file_bad_utf8(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_bytes(b"\xff\xfe\x00\x00invalid")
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


def test_max_duration_rejects_over_60(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"max_duration_s": 61}), encoding="utf-8")
    cfg = load_config(path)
    assert cfg.max_duration_s == 60.0  # дефолт, значение отброшено


def test_save_config_oserror_does_not_raise(tmp_path: Path, monkeypatch) -> None:
    from pathlib import Path as P

    monkeypatch.setattr(P, "write_text", lambda *a, **k: (_ for _ in ()).throw(OSError("readonly")))
    save_config(tmp_path / "config.json", Config())  # не должно бросить


def test_save_config_unicode_error_does_not_raise(tmp_path: Path) -> None:
    """Суррогаты в output_dir не приводят к UnicodeEncodeError при сохранении."""
    cfg = Config(output_dir="\ud800")  # невалидный суррогат
    save_config(tmp_path / "config.json", cfg)  # не должно бросить


# --- D7: атомарность save_config ---


def test_save_config_atomic_preserves_original_on_error(tmp_path: Path) -> None:
    """При ошибке записи исходный config.json не изменяется."""
    path = tmp_path / "config.json"
    original_content = json.dumps({"device": 1}) + "\n"
    path.write_text(original_content, encoding="utf-8")
    result = save_config(path, Config(output_dir="\ud800"))  # UnicodeEncodeError
    assert result is False
    assert path.read_text(encoding="utf-8") == original_content  # не изменён


def test_save_config_atomic_success_no_tmp(tmp_path: Path) -> None:
    """Успешное сохранение создаёт файл и не оставляет .tmp."""
    path = tmp_path / "config.json"
    result = save_config(path, Config(device=5))
    assert result is True
    assert path.exists()
    assert not (tmp_path / "config.json.tmp").exists()
    cfg = load_config(path)
    assert cfg.device == 5


def test_save_config_returns_false_on_error(tmp_path: Path, monkeypatch) -> None:
    """При ошибке создания временного файла save_config возвращает False."""
    import tempfile

    def broken_mkstemp(*a, **k):
        raise OSError("readonly")

    monkeypatch.setattr(tempfile, "mkstemp", broken_mkstemp)
    result = save_config(tmp_path / "config.json", Config())
    assert result is False


# --- Проблема 2: уникальный временный файл ---


def test_save_config_uses_unique_tmp_file(tmp_path: Path) -> None:
    """Временный файл создаётся с уникальным именем, не config.json.tmp."""
    path = tmp_path / "config.json"
    result = save_config(path, Config(device=1))
    assert result is True
    assert path.exists()
    # Нет фиксированного config.json.tmp
    assert not (tmp_path / "config.json.tmp").exists()
    # Нет других .tmp файлов
    tmp_files = list(tmp_path.glob("*.tmp"))
    assert tmp_files == []


def test_save_config_preserves_existing_tmp_file(tmp_path: Path) -> None:
    """Уже существующий config.json.tmp не удаляется и не перезаписывается."""
    path = tmp_path / "config.json"
    foreign_tmp = tmp_path / "config.json.tmp"
    foreign_tmp.write_text("foreign data", encoding="utf-8")
    result = save_config(path, Config(device=1))
    assert result is True
    assert foreign_tmp.read_text(encoding="utf-8") == "foreign data"  # не тронут


def test_save_config_parallel_saves_no_interference(tmp_path: Path) -> None:
    """Параллельные сохранения не повреждают файл и не оставляют tmp."""
    import concurrent.futures

    path = tmp_path / "config.json"
    cfgs = [Config(device=i, tail_ms=i) for i in range(5)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda c: save_config(path, c), cfgs))
    # На Windows replace() может конфликтовать при параллельном доступе;
    # хотя бы одно сохранение должно быть успешным
    assert any(results)
    # Файл содержит валидный конфиг одного из вызовов
    loaded = load_config(path)
    assert loaded.device in {0, 1, 2, 3, 4}
    # Нет оставшихся .tmp файлов
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_config_closes_fd_on_open_error(tmp_path: Path, monkeypatch) -> None:
    """При ошибке open() дескриптор mkstemp() закрывается, tmp удаляется."""
    import os
    from unittest.mock import patch

    path = tmp_path / "config.json"
    path.write_text('{"device": 1}', encoding="utf-8")
    original_content = path.read_text(encoding="utf-8")

    captured_fds = []
    original_mkstemp = __import__("tempfile").mkstemp

    def record_fd(*args, **kwargs):
        fd, name = original_mkstemp(*args, **kwargs)
        captured_fds.append((fd, name))
        return fd, name

    with (
        patch("tempfile.mkstemp", side_effect=record_fd),
        patch("builtins.open", side_effect=OSError("open failed")),
    ):
        result = save_config(path, Config(output_dir="\ud800"))

    assert result is False
    # Исходный файл не изменён
    assert path.read_text(encoding="utf-8") == original_content
    # Дескриптор закрыт
    fd, _ = captured_fds[0]
    try:
        os.fstat(fd)
        fd_still_open = True
    except OSError:
        fd_still_open = False
    assert not fd_still_open, "fd от mkstemp() не был закрыт при ошибке open()"
    # Собственный tmp удалён
    assert list(tmp_path.glob("*.tmp")) == []


def test_save_config_keyboard_interrupt_cleans_fd_and_tmp(tmp_path: Path) -> None:
    """При KeyboardInterrupt после mkstemp() fd закрывается и tmp удаляется."""
    import os
    from unittest.mock import patch

    path = tmp_path / "config.json"
    path.write_text('{"device": 1}', encoding="utf-8")
    original_content = path.read_text(encoding="utf-8")

    captured_fds = []
    original_mkstemp = __import__("tempfile").mkstemp

    def record_fd(*args, **kwargs):
        fd, name = original_mkstemp(*args, **kwargs)
        captured_fds.append((fd, name))
        return fd, name

    with (
        patch("tempfile.mkstemp", side_effect=record_fd),
        patch("builtins.open", side_effect=KeyboardInterrupt()),
        __import__("contextlib").suppress(KeyboardInterrupt),
    ):
        save_config(path, Config())

    # Исходный файл не изменён
    assert path.read_text(encoding="utf-8") == original_content
    # Дескриптор закрыт
    fd, _ = captured_fds[0]
    try:
        os.fstat(fd)
        fd_still_open = True
    except OSError:
        fd_still_open = False
    assert not fd_still_open, "fd не был закрыт при KeyboardInterrupt"
    # Собственный tmp удалён
    assert list(tmp_path.glob("*.tmp")) == []


# --- Stage 3: поля reply/llm/tts ---

from martin_voice.config import _validated  # noqa: E402


def test_stage3_defaults() -> None:
    cfg = Config()
    assert cfg.reply_enabled is True
    assert cfg.llm_base_url == ""
    assert cfg.llm_model == "mimo-v2-flash"
    assert cfg.llm_api_key_env == "MARTIN_VOICE_API_KEY"
    assert cfg.llm_timeout_s == 15.0
    assert cfg.tts_enabled is True
    assert cfg.tts_voice == "ru_RU-irina-medium"
    assert cfg.tts_voice_en == "en_US-lessac-medium"
    assert cfg.tts_speed == 1.0
    assert cfg.output_device is None


def test_stage3_load_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "reply_enabled": False,
                "llm_base_url": "https://api.example.com/",
                "llm_model": "some/model",
                "llm_timeout_s": 30,
                "tts_speed": 1.5,
                "output_device": 2,
            }
        ),
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.reply_enabled is False
    assert cfg.llm_base_url == "https://api.example.com"  # rstrip /
    assert cfg.llm_model == "some/model"
    assert cfg.llm_timeout_s == 30.0
    assert cfg.tts_speed == 1.5
    assert cfg.output_device == 2


def test_llm_base_url_rejects_v1_path() -> None:
    """[У3] base_url с /v1/ отклоняется — только корень сервера."""
    import pytest

    with pytest.raises(ValueError):
        _validated("llm_base_url", "https://api.example.com/v1/chat/completions")
    with pytest.raises(ValueError):
        _validated("llm_base_url", "https://api.example.com/v1/")


def test_llm_base_url_rejects_non_http() -> None:
    import pytest

    with pytest.raises(ValueError):
        _validated("llm_base_url", "ftp://x")
    with pytest.raises(ValueError):
        _validated("llm_base_url", "api.example.com")


def test_llm_base_url_accepts_empty() -> None:
    assert _validated("llm_base_url", "") == ""
    assert _validated("llm_base_url", "  https://h.example  ") == "https://h.example"


def test_tts_speed_boundaries() -> None:
    import pytest

    assert _validated("tts_speed", 0.5) == 0.5
    assert _validated("tts_speed", 2.0) == 2.0
    with pytest.raises(ValueError):
        _validated("tts_speed", 0.49)
    with pytest.raises(ValueError):
        _validated("tts_speed", 2.01)
    with pytest.raises(ValueError):
        _validated("tts_speed", True)


def test_llm_timeout_boundaries() -> None:
    import pytest

    assert _validated("llm_timeout_s", 1) == 1.0
    assert _validated("llm_timeout_s", 120.0) == 120.0
    with pytest.raises(ValueError):
        _validated("llm_timeout_s", 0.5)
    with pytest.raises(ValueError):
        _validated("llm_timeout_s", 121)


def test_bool_flags_reject_non_bool() -> None:
    import pytest

    for name in ("reply_enabled", "tts_enabled"):
        with pytest.raises(ValueError):
            _validated(name, 1)
        with pytest.raises(ValueError):
            _validated(name, "true")
        assert _validated(name, False) is False


def test_output_device_validation() -> None:
    import pytest

    assert _validated("output_device", None) is None
    assert _validated("output_device", 0) == 0
    with pytest.raises(ValueError):
        _validated("output_device", -1)
    with pytest.raises(ValueError):
        _validated("output_device", True)


def test_llm_api_key_env_and_voices_non_empty() -> None:
    import pytest

    for name in ("llm_api_key_env", "llm_model", "tts_voice", "tts_voice_en"):
        with pytest.raises(ValueError):
            _validated(name, "")
        with pytest.raises(ValueError):
            _validated(name, 5)


def test_stage3_round_trip(tmp_path: Path) -> None:
    path = config_path(tmp_path)
    cfg = Config(
        reply_enabled=False,
        llm_base_url="https://m.example",
        llm_timeout_s=20.0,
        tts_speed=1.2,
        output_device=1,
    )
    assert save_config(path, cfg)
    assert load_config(path) == cfg


def test_unknown_stage3_like_key_falls_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"llm_top_p": 0.9}), encoding="utf-8")
    assert load_config(path) == Config()


def test_tts_backend_and_mimo_fields() -> None:
    import pytest

    assert _validated("tts_backend", "piper") == "piper"
    assert _validated("tts_backend", "mimo") == "mimo"
    with pytest.raises(ValueError):
        _validated("tts_backend", "edge")
    assert _validated("mimo_tts_voice", "Chloe") == "Chloe"
    with pytest.raises(ValueError):
        _validated("mimo_tts_voice", "")
    # tts_base_url — те же правила, что llm_base_url [У3]
    assert _validated("tts_base_url", "") == ""
    assert _validated("tts_base_url", "https://t.example/") == "https://t.example"
    with pytest.raises(ValueError):
        _validated("tts_base_url", "https://t.example/v1/")
    with pytest.raises(ValueError):
        _validated("tts_base_url", "ftp://x")


def test_stage3_defaults_include_tts_backend() -> None:
    cfg = Config()
    assert cfg.tts_backend == "piper"
    assert cfg.mimo_tts_voice == "mimo_default"
    assert cfg.tts_base_url == ""
