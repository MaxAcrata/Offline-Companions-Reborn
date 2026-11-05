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


# --- Stage 3: интеграция reply ---


def _run_app_with_reply(tmp_path: Path, backend_configured: bool = True):
    """Прогоняет run_app с моками STT+reply; (on_event, stt_worker, reply_worker)."""
    import contextlib

    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True
    p1, p2, _transcriber, stt_worker = _stt_patches()
    backend = MagicMock() if backend_configured else None
    tts = MagicMock()
    tts.is_ready = False
    player = MagicMock()
    reply_worker = MagicMock()
    reply_worker.shutdown.return_value = MagicMock(
        thread_stopped=True, remaining_tasks=0, in_progress=None, timed_out=False
    )
    captured: dict = {}

    def make_ctrl(**kwargs):
        captured["on_event"] = kwargs.get("on_event")
        ctrl = MagicMock()
        ctrl.shutdown = MagicMock(__name__="shutdown")
        return ctrl

    from martin_voice.main import run_app

    with contextlib.ExitStack() as stack:
        stack.enter_context(patch("martin_voice.main._select_device"))
        stack.enter_context(patch("martin_voice.main.WavRecorder", return_value=recorder))
        stack.enter_context(patch("martin_voice.main.PttController", side_effect=make_ctrl))
        mock_listener = stack.enter_context(patch("martin_voice.main.make_listener"))
        stack.enter_context(patch("martin_voice.main._install_console_handler"))
        stack.enter_context(
            patch("martin_voice.main.config_path", return_value=tmp_path / "config.json")
        )
        stack.enter_context(patch("martin_voice.main.threading.Event", return_value=stop_event))
        mock_thread = stack.enter_context(patch("martin_voice.main.threading.Thread"))
        stack.enter_context(p1)
        stack.enter_context(p2)
        stack.enter_context(patch("martin_voice.main._build_llm_backend", return_value=backend))
        stack.enter_context(patch("martin_voice.main.ReplyWorker", return_value=reply_worker))
        stack.enter_context(patch("martin_voice.main._build_tts", return_value=tts))
        stack.enter_context(patch("martin_voice.main.WavPlayer", return_value=player))
        mock_listener.return_value.stop = MagicMock(__name__="stop")
        mock_listener.return_value.start = MagicMock()
        mock_thread.return_value.start = MagicMock()
        run_app(Config(device=0))
    return captured.get("on_event"), stt_worker, reply_worker


def test_stt_result_submits_to_reply() -> None:
    from pathlib import Path as P

    from martin_voice.main import _on_transcription_result
    from martin_voice.speech.transcriber import TranscriptionResult

    reply = MagicMock()
    result = TranscriptionResult(
        path=P("x.wav"),
        text="привет",
        language="ru",
        duration_s=1.0,
        processing_s=0.1,
        empty=False,
    )
    _on_transcription_result(result, reply)
    reply.submit.assert_called_once_with(result)


def test_empty_stt_not_submitted() -> None:
    from pathlib import Path as P

    from martin_voice.main import _on_transcription_result
    from martin_voice.speech.transcriber import TranscriptionResult

    reply = MagicMock()
    result = TranscriptionResult(
        path=P("x.wav"),
        text="",
        language=None,
        duration_s=0.5,
        processing_s=0.1,
        empty=True,
    )
    _on_transcription_result(result, reply)
    reply.submit.assert_not_called()


def test_recording_started_cancels_reply(tmp_path: Path) -> None:
    """[У4] recording_started -> reply_worker.cancel_pending()."""
    on_event, _stt, reply = _run_app_with_reply(tmp_path)
    assert on_event is not None
    on_event("recording_started", {})
    reply.cancel_pending.assert_called_once()


def test_recording_stopped_enqueues_stt(tmp_path: Path) -> None:
    on_event, stt_worker, _reply = _run_app_with_reply(tmp_path)
    on_event(
        "recording_stopped",
        {"path": str(tmp_path / "z.wav"), "duration_s": 1.0, "reason": "r"},
    )
    stt_worker.enqueue.assert_called_once()
    _reply.submit.assert_not_called()


def test_reply_shutdown_called_in_finally(tmp_path: Path) -> None:
    _on_event, _stt, reply = _run_app_with_reply(tmp_path)
    reply.shutdown.assert_called_once()


def test_no_backend_no_reply_worker(tmp_path: Path) -> None:
    """Без backend -> ReplyWorker не создаётся."""
    from unittest.mock import patch as _patch

    from martin_voice.main import run_app

    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True
    p1, p2, _t, _w = _stt_patches()
    reply_cls = MagicMock()
    with (
        _patch("martin_voice.main._select_device"),
        _patch("martin_voice.main.WavRecorder", return_value=recorder),
        _patch("martin_voice.main.PttController") as MockCtrl,
        _patch("martin_voice.main.make_listener") as MockListener,
        _patch("martin_voice.main._install_console_handler"),
        _patch("martin_voice.main.config_path", return_value=tmp_path / "c.json"),
        _patch("martin_voice.main.threading.Event", return_value=stop_event),
        _patch("martin_voice.main.threading.Thread") as MockThread,
        _patch("martin_voice.main._build_llm_backend", return_value=None),
        _patch("martin_voice.main.ReplyWorker", reply_cls),
        p1,
        p2,
    ):
        MockCtrl.return_value.shutdown = MagicMock(__name__="shutdown")
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        result = run_app(Config(device=0))
    assert result == 0
    reply_cls.assert_not_called()


def test_llm_config_off_logs_and_runs(tmp_path: Path) -> None:
    """[У3] пустой base_url -> llm-config лог, приложение работает (exit 0)."""
    import logging
    from unittest.mock import patch as _patch

    from martin_voice.main import run_app

    recorder = MagicMock()
    stop_event = MagicMock()
    stop_event.is_set.return_value = True
    p1, p2, _t, _w = _stt_patches()
    with (
        _patch("martin_voice.main._select_device"),
        _patch("martin_voice.main.WavRecorder", return_value=recorder),
        _patch("martin_voice.main.PttController") as MockCtrl,
        _patch("martin_voice.main.make_listener") as MockListener,
        _patch("martin_voice.main._install_console_handler"),
        _patch("martin_voice.main.config_path", return_value=tmp_path / "c.json"),
        _patch("martin_voice.main.threading.Event", return_value=stop_event),
        _patch("martin_voice.main.threading.Thread") as MockThread,
        p1,
        p2,
    ):
        MockCtrl.return_value.shutdown = MagicMock(__name__="shutdown")
        MockListener.return_value.stop = MagicMock(__name__="stop")
        MockListener.return_value.start = MagicMock()
        MockThread.return_value.start = MagicMock()
        with patch.object(logging.getLogger("martin_voice.main"), "info") as mock_info:
            result = run_app(Config(device=0, llm_base_url=""))
    assert result == 0
    assert any("llm-config" in str(c) for c in mock_info.call_args_list)
    assert any("освобождены" in str(c) for c in mock_info.call_args_list)


# --- Режимы голосового ответа (--mode) ---


def test_parse_args_mode_choices() -> None:
    from martin_voice.main import parse_args

    assert parse_args([]).mode is None
    assert parse_args(["--mode", "voice"]).mode == "voice"
    assert parse_args(["--mode", "text"]).mode == "text"
    assert parse_args(["--mode", "stt"]).mode == "stt"


def test_parse_args_mode_invalid() -> None:
    import pytest

    from martin_voice.main import parse_args

    with pytest.raises(SystemExit):
        parse_args(["--mode", "wrong"])


def test_apply_mode_voice() -> None:
    from martin_voice.main import apply_mode

    cfg = apply_mode(Config(reply_enabled=False, tts_enabled=False), "voice")
    assert cfg.reply_enabled is True
    assert cfg.tts_enabled is True


def test_apply_mode_text_disables_tts_only() -> None:
    from martin_voice.main import apply_mode

    cfg = apply_mode(Config(), "text")
    assert cfg.reply_enabled is True
    assert cfg.tts_enabled is False


def test_apply_mode_stt_disables_reply() -> None:
    from martin_voice.main import apply_mode

    cfg = apply_mode(Config(reply_enabled=True, tts_enabled=True), "stt")
    assert cfg.reply_enabled is False
    assert cfg.tts_enabled is True  # tts не трогаем — reply и так выключен


def test_apply_mode_none_keeps_config() -> None:
    from martin_voice.main import apply_mode

    cfg = Config(reply_enabled=False, tts_enabled=False)
    out = apply_mode(cfg, None)
    assert out.reply_enabled is False
    assert out.tts_enabled is False


def test_parse_args_mock_llm_flag() -> None:
    from martin_voice.main import parse_args

    assert parse_args([]).mock_llm is False
    assert parse_args(["--mock-llm"]).mock_llm is True


def test_parse_args_tts_flag() -> None:
    from martin_voice.main import parse_args

    assert parse_args([]).tts is None
    assert parse_args(["--tts", "mimo"]).tts == "mimo"
    assert parse_args(["--tts", "piper"]).tts == "piper"


def test_apply_mode_tts_override() -> None:
    from martin_voice.main import apply_mode

    cfg = apply_mode(Config(tts_backend="piper"), "voice", "mimo")
    assert cfg.tts_backend == "mimo"
    cfg2 = apply_mode(Config(tts_backend="mimo"), "voice", None)
    assert cfg2.tts_backend == "mimo"  # без флага не трогаем
