"""GUI device identity, privacy, lifecycle and real subprocess shutdown tests."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from martin_voice.audio_input import DeviceInfo
from martin_voice.gui_devices import identity, resolve
from martin_voice.gui_process import VoiceSession, load_selection, redact, save_selection


def device(index=1, name="MAJOR III", hostapi="MME", supported=True):
    return DeviceInfo(index, name, hostapi, 1, 44100.0, supported)


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail("Timed out waiting for lifecycle transition")
        time.sleep(0.02)


def drain(session):
    result = []
    while not session.events.empty():
        result.append(session.events.get_nowait())
    return result


def test_identity_restores_after_index_change():
    saved = identity(device(1, "Микрофон MAJOR III"))
    current = device(19, "МИКРОФОН   MAJOR III")
    assert resolve(saved, [device(1, "other"), current]) == current
    assert "index" not in saved


@pytest.mark.parametrize(
    "devices",
    [
        [],
        [device(name="other")],
        [device(hostapi="WASAPI")],
        [device(supported=False)],
        [device(2), device(3)],
    ],
)
def test_missing_incompatible_or_ambiguous_device_never_falls_back(devices):
    with pytest.raises(ValueError):
        resolve(identity(device()), devices)


def test_selection_round_trip_utf8_and_whitelist(tmp_path):
    path = tmp_path / "gui_config.json"
    saved = identity(device(name="Микрофон MAJOR III"))
    save_selection({**saved, "token": "never-store-this"}, path)
    assert load_selection(path) == saved
    content = path.read_bytes()
    assert not content.startswith(b"\xef\xbb\xbf")
    assert "Микрофон" in content.decode("utf-8")
    assert b"never-store-this" not in content
    assert set(json.loads(content)) == {"microphone", "remember_microphone", "theme"}


@pytest.mark.parametrize(
    "value",
    [
        "[]",
        "{}",
        "null",
        '{"microphone": {"name": "x", "hostapi": "MME", "channels": true}}',
        "bad-json",
    ],
)
def test_corrupt_settings(tmp_path, value):
    path = tmp_path / "gui_config.json"
    path.write_text(value, encoding="utf-8")
    with pytest.raises(ValueError):
        load_selection(path)


def test_no_saved_selection(tmp_path):
    assert load_selection(tmp_path / "missing.json") is None


def test_redaction():
    line = 'STT: private-value; Authorization: Bearer unknown-value token="another"'
    cleaned = redact(line, ("private-value", ""))
    assert all(secret not in cleaned for secret in ("private-value", "unknown-value", "another"))


def test_bounded_events_and_redaction():
    session = VoiceSession()
    session._secrets = ("test-secret",)
    for _ in range(700):
        session.emit("log", "test-secret")
    assert session.events.qsize() == 500
    assert all("test-secret" not in value for _, value in drain(session))


@pytest.fixture
def fake_child(monkeypatch, tmp_path):
    """A real subprocess simulates the protocol; shutdown deliberately takes time."""
    from martin_voice import gui_process

    marker = tmp_path / "released.txt"
    real_popen = subprocess.Popen
    children = []
    script = (
        "import sys,time; from pathlib import Path; "
        "print('[CONTROL] stt-ready', flush=True); "
        "line=sys.stdin.readline(); time.sleep(.3); "
        "Path(sys.argv[1]).write_text(line); print('resources released', flush=True)"
    )

    def spawn(args, **kwargs):
        assert args[args.index("-m") + 1] == "martin_voice"
        assert "martin_voice.gui" not in args
        assert args[args.index("--mode") + 1] == "stt"
        assert "--gui-device" in args
        child = real_popen([sys.executable, "-u", "-c", script, str(marker)], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(gui_process.subprocess, "Popen", spawn)
    monkeypatch.setattr(gui_process, "probe_devices", lambda: [device()])
    monkeypatch.setattr(gui_process, "save_selection", lambda *_: None)
    yield marker, children
    for child in children:
        if child.poll() is None:
            child.communicate("quit\n", timeout=8)


def test_off_waits_for_child_exit_and_allows_restart(fake_child):
    marker, children = fake_child
    session = VoiceSession()
    for _ in range(2):
        assert session.start(identity(device()))
        assert not session.start(identity(device()))
        wait_until(lambda: any(value == "работает" for _, value in drain(session)))
        session.stop()
        # Child still owns resources while it handles quit.
        assert session.active
        assert children[-1].poll() is None
        assert ("state", "выключен") not in drain(session)
        wait_until(lambda: not session.active)
        assert marker.read_text() == "quit\n"
        assert children[-1].poll() == 0
        assert ("state", "выключен") in drain(session)


def test_off_during_probe_never_launches_child(monkeypatch):
    from martin_voice import gui_process

    entered = threading.Event()
    release = threading.Event()

    def probe():
        entered.set()
        assert release.wait(5)
        return [device()]

    monkeypatch.setattr(gui_process, "probe_devices", probe)
    monkeypatch.setattr(gui_process, "save_selection", lambda *_: None)
    with patch.object(gui_process.subprocess, "Popen") as spawn:
        session = VoiceSession()
        assert session.start(identity(device()))
        assert entered.wait(5)
        session.stop()
        release.set()
        wait_until(lambda: not session.active)
        spawn.assert_not_called()
    assert ("state", "выключен") in drain(session)


def test_no_microphone_produces_error_without_launch(monkeypatch):
    from martin_voice import gui_process

    monkeypatch.setattr(gui_process, "probe_devices", lambda: [])
    with patch.object(gui_process.subprocess, "Popen") as spawn:
        session = VoiceSession()
        session.start(identity(device()))
        wait_until(lambda: not session.active)
        spawn.assert_not_called()
    assert ("state", "ошибка") in drain(session)


def test_bridge_error_is_visible_and_secret_redacted():
    session = VoiceSession()
    session._secrets = ("bridge-secret",)
    process = MagicMock()
    process.stdout = io.StringIO("ERROR command-dispatch: bridge-secret connection refused\n")
    session._read_output(process)
    events = drain(session)
    assert ("state", "ошибка") not in events
    assert all("bridge-secret" not in value for _, value in events)


def test_managed_stdin_eof_requests_shutdown():
    import queue

    from martin_voice.main import _stdin_loop

    events = queue.Queue()
    with patch("martin_voice.main.sys.stdin", io.StringIO("")):
        _stdin_loop(events, quit_on_eof=True)
    assert events.get_nowait() == ("cmd", "quit")


def test_gui_backend_never_uses_llm_or_tts():
    from martin_voice import main

    cfg = main.Config(reply_enabled=True, tts_enabled=True, command_enabled=False)
    with (
        patch.object(main, "load_config", return_value=cfg),
        patch.object(main, "setup_logging"),
        patch.object(main.importlib, "import_module"),
        patch.object(main, "list_input_devices", return_value=[device()]),
        patch.object(main, "run_app", return_value=0) as run,
        patch.object(main.sys, "stdout"),
    ):
        assert main.main(["--mode", "stt", "--gui-device", json.dumps(identity(device()))]) == 0
    assert not cfg.reply_enabled and not cfg.tts_enabled and cfg.command_enabled
    run.assert_called_once_with(cfg, managed=True)


def test_bluetooth_loss_requests_graceful_quit(fake_child, monkeypatch):
    import itertools
    from types import SimpleNamespace

    from martin_voice import gui_process

    marker, children = fake_child
    calls = iter([[device()], []])
    monkeypatch.setattr(gui_process, "probe_devices", lambda: next(calls, []))
    ticks = itertools.count(0, 6)
    monkeypatch.setattr(
        gui_process, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=time.sleep)
    )
    session = VoiceSession()
    session.start(identity(device()))
    wait_until(lambda: not session.active)
    assert children[0].poll() == 0
    assert marker.read_text() == "quit\n"
    events = drain(session)
    assert ("state", "ошибка") in events
    assert any("Микрофон отключён" in value for _, value in events)


def test_bridge_absent_is_nonfatal_and_does_not_log_token(monkeypatch, caplog, capsys):
    import socket

    from martin_voice.command_dispatch import CommandDispatcher

    # Reserved loopback port without a listening bridge guarantees connection refused.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        token = "a" * 64
        monkeypatch.setenv("GUI_TEST_BRIDGE_TOKEN", token)
        dispatcher = CommandDispatcher(
            port=reserved.getsockname()[1], token_env="GUI_TEST_BRIDGE_TOKEN", timeout=0.1
        )
        assert dispatcher.submit("Мартин, за мной")
        dispatcher._dispatch(dispatcher._queue.get_nowait())
    output = capsys.readouterr().out
    assert '"stage": "unknown"' in output
    assert token not in caplog.text + output
