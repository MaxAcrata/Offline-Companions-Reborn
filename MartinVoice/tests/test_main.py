"""Тесты команд main.py (use N, --list-devices) без реального оборудования."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from martin_voice.config import Config
from martin_voice.main import _handle_command, main


def _make_device(index: int, supports: bool | None = True):
    d = MagicMock()
    d.index = index
    d.name = f"Device {index}"
    d.supports_target_format = supports
    return d


def test_use_valid_index_switches_and_saves(tmp_path: Path) -> None:
    cfg = Config(device=0)
    recorder = MagicMock()
    with patch("martin_voice.main.list_input_devices", return_value=[_make_device(5)]):
        result = _handle_command("use 5", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_called_once_with(5)
    assert cfg.device == 5


def test_use_invalid_index_does_not_switch(tmp_path: Path) -> None:
    cfg = Config(device=0)
    recorder = MagicMock()
    with patch("martin_voice.main.list_input_devices", return_value=[_make_device(5)]):
        result = _handle_command("use 999", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_not_called()
    assert cfg.device == 0


def test_use_incompatible_format_does_not_switch(tmp_path: Path) -> None:
    cfg = Config(device=0)
    recorder = MagicMock()
    with patch("martin_voice.main.list_input_devices", return_value=[_make_device(5, False)]):
        result = _handle_command("use 5", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_not_called()
    assert cfg.device == 0


def test_use_non_integer_shows_help(tmp_path: Path) -> None:
    cfg = Config(device=0)
    recorder = MagicMock()
    result = _handle_command("use abc", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_not_called()


def test_use_device_list_error_does_not_switch(tmp_path: Path) -> None:
    cfg = Config(device=0)
    recorder = MagicMock()
    with patch("martin_voice.main.list_input_devices", side_effect=RuntimeError("no audio")):
        result = _handle_command("use 5", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_not_called()
    assert cfg.device == 0


def test_list_devices_error_returns_cleanly() -> None:
    with (
        patch("martin_voice.main.parse_args", return_value=MagicMock(list_devices=True)),
        patch("martin_voice.main.load_config", return_value=Config()),
        patch("martin_voice.main.setup_logging"),
        patch("martin_voice.main.list_input_devices", side_effect=RuntimeError("fail")),
    ):
        result = main([])
    assert result == 1


def test_use_save_config_failure_logs_warning(tmp_path: Path) -> None:
    """Если save_config вернул False, 'переключён' не логируется."""
    import logging

    cfg = Config(device=0)
    recorder = MagicMock()
    with (
        patch("martin_voice.main.list_input_devices", return_value=[_make_device(5)]),
        patch("martin_voice.main.save_config", return_value=False),
        patch.object(logging.getLogger("martin_voice.main"), "warning") as mock_warn,
    ):
        result = _handle_command("use 5", cfg, tmp_path / "config.json", recorder)
    assert result is True
    recorder.set_device.assert_called_once_with(5)
    assert cfg.device == 5  # в памяти обновлено
    # save_config вернул False → warning, а не info "переключён"
    assert mock_warn.called


# --- D4: cleanup success/failure ---


def test_run_app_cleanup_success_logs_info(tmp_path: Path) -> None:
    """Если все cleanup-функции успешны, логируется info об освобождении."""
    import logging

    from martin_voice.main import run_app

    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True  # сразу завершаем цикл
    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController") as MockCtrl,
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
    ):
        MockCtrl.return_value.shutdown = MagicMock(__name__="shutdown")
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        with patch.object(logging.getLogger("martin_voice.main"), "info") as mock_info:
            run_app(Config(device=0))
    assert any("освобождены" in str(c) for c in mock_info.call_args_list)


def test_run_app_cleanup_failure_logs_warning(tmp_path: Path) -> None:
    """Если cleanup-функция бросает, логируется warning, а не info."""
    import logging

    from martin_voice.main import run_app

    def failing_close():
        raise RuntimeError("close failed")

    recorder = MagicMock()
    recorder.close = failing_close
    stop_event = MagicMock()
    stop_event.is_set.return_value = True  # сразу завершаем цикл
    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController") as MockCtrl,
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
    ):
        MockCtrl.return_value.shutdown = MagicMock(__name__="shutdown")
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        with (
            patch.object(logging.getLogger("martin_voice.main"), "info") as mock_info,
            patch.object(logging.getLogger("martin_voice.main"), "warning") as mock_warn,
        ):
            run_app(Config(device=0))
    assert mock_warn.called
    assert not any("освобождены" in str(c) for c in mock_info.call_args_list)
