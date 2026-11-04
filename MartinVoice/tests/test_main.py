"""Тесты команд main.py (use N, --list-devices) и интеграции STT без реального оборудования."""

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


def _stt_patches():
    """Моки STT для тестов run_app — без faster-whisper и модели."""
    transcriber = MagicMock()
    transcriber.is_ready = True
    worker = MagicMock()
    worker.enqueue.return_value = True
    worker.shutdown.return_value = MagicMock(
        thread_stopped=True, remaining_tasks=0, in_progress=None, timed_out=False
    )
    return (
        patch("martin_voice.main.SpeechTranscriber", return_value=transcriber),
        patch("martin_voice.main.TranscriptionWorker", return_value=worker),
        transcriber,
        worker,
    )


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
    p1, p2, transcriber, worker = _stt_patches()
    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController") as MockCtrl,
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
        p1,
        p2,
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
    p1, p2, transcriber, worker = _stt_patches()
    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController") as MockCtrl,
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
        p1,
        p2,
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


# --- Stage 2: интеграция STT ---


def _run_app_until_event(tmp_path: Path, events: list, ready: bool = True):
    """Прогоняет run_app с контролируемым событием PTT (recording_stopped)."""
    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True
    p1, p2, transcriber, worker = _stt_patches()
    transcriber.is_ready = ready
    captured_on_event = {}

    def make_ctrl(**kwargs):
        captured_on_event["cb"] = kwargs.get("on_event")
        ctrl = MagicMock()
        ctrl.shutdown = MagicMock(__name__="shutdown")
        return ctrl

    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController", side_effect=make_ctrl),
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
        p1,
        p2,
    ):
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        from martin_voice.main import run_app

        run_app(Config(device=0))
    on_event = captured_on_event["cb"]
    assert on_event is not None
    for name, payload in events:
        on_event(name, payload)
    return worker, transcriber


def test_stt_enqueue_on_recording_stopped(tmp_path: Path) -> None:
    """recording_stopped с path → worker.enqueue вызван."""
    worker, _ = _run_app_until_event(
        tmp_path,
        [
            (
                "recording_stopped",
                {"path": str(tmp_path / "a.wav"), "duration_s": 1.0, "reason": "released"},
            )
        ],
    )
    worker.enqueue.assert_called_once()
    assert worker.enqueue.call_args[0][0] == Path(tmp_path / "a.wav")


def test_stt_no_enqueue_when_path_none(tmp_path: Path) -> None:
    worker, _ = _run_app_until_event(
        tmp_path,
        [("recording_stopped", {"path": None, "duration_s": 1.0, "reason": "released"})],
    )
    worker.enqueue.assert_not_called()


def test_stt_no_enqueue_for_other_events(tmp_path: Path) -> None:
    worker, _ = _run_app_until_event(
        tmp_path,
        [("recording_started", {}), ("error", {"message": "x"})],
    )
    worker.enqueue.assert_not_called()


def test_stt_shutdown_called_in_finally(tmp_path: Path) -> None:
    worker, _ = _run_app_until_event(tmp_path, [])
    worker.shutdown.assert_called_once()


def test_stt_load_failure_keeps_app_running(tmp_path: Path) -> None:
    """Ошибка load STT не роняет приложение — PTT-цикл работает."""
    import logging

    from martin_voice.main import run_app

    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True
    transcriber = MagicMock()
    transcriber.is_ready = False
    worker = MagicMock()
    worker.enqueue.return_value = False
    worker.shutdown.return_value = MagicMock(
        thread_stopped=True, remaining_tasks=0, in_progress=None, timed_out=False
    )
    with (
        patch("martin_voice.main._select_device"),
        patch("martin_voice.main.WavRecorder", return_value=recorder),
        patch("martin_voice.main.PttController") as MockCtrl,
        patch("martin_voice.main.make_listener") as MockListener,
        patch("martin_voice.main._install_console_handler"),
        patch("martin_voice.main.config_path", return_value=tmp_path / "config.json"),
        patch("martin_voice.main.threading.Event", return_value=stop_event),
        patch("martin_voice.main.threading.Thread") as MockThread,
        patch("martin_voice.main.SpeechTranscriber", return_value=transcriber),
        patch("martin_voice.main.TranscriptionWorker", return_value=worker),
    ):
        MockCtrl.return_value.shutdown = MagicMock(__name__="shutdown")
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        with patch.object(logging.getLogger("martin_voice.main"), "info") as mock_info:
            result = run_app(Config(device=0))
    assert result == 0
    assert any("освобождены" in str(c) for c in mock_info.call_args_list)
