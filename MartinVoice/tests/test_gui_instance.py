"""Windows redirector, single GUI ownership and shutdown regression coverage."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from martin_voice.gui_instance import GuiInstance
from martin_voice.gui_process import VoiceSession, child_env


def test_windows_redirector_is_one_python_execution():
    if os.name != "nt" or sys.prefix == sys.base_prefix:
        pytest.skip("Windows venv redirector")
    code = (
        "import os,json,sys; "
        "print(json.dumps(dict(pid=os.getpid(),ppid=os.getppid())),flush=True); "
        "sys.stdin.readline()"
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        record = json.loads(process.stdout.readline())
        assert record["pid"] != process.pid
        assert record["ppid"] == process.pid
        rest, error = process.communicate("quit\n", timeout=8)
        assert not rest and not error and process.returncode == 0
    finally:
        if process.poll() is None:
            process.communicate("quit\n", timeout=8)


def test_named_instance_excludes_another_process_and_releases(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows named mutex")
    code = (
        "import sys; from pathlib import Path; "
        "from martin_voice.gui_instance import GuiInstance; "
        "guard=GuiInstance(Path(sys.argv[1])); "
        "print(guard.acquire(),flush=True); sys.stdin.readline(); guard.close()"
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", code, str(tmp_path)],
        env=child_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    guard = GuiInstance(tmp_path)
    other = GuiInstance(tmp_path / "independent-checkout")
    try:
        assert process.stdout.readline().strip() == "True"
        assert guard.acquire() is False
        assert other.acquire() is True
        _, error = process.communicate("quit\n", timeout=8)
        assert not error and process.returncode == 0
        assert guard.acquire() is True
    finally:
        guard.close()
        other.close()
        if process.poll() is None:
            process.communicate("quit\n", timeout=8)


def test_second_gui_does_not_construct_tk_or_probe(capsys):
    from martin_voice import gui

    with (
        patch.object(gui, "GuiInstance") as factory,
        patch.object(gui.tk, "Tk") as tk,
        patch.object(gui, "ControlPanel") as panel,
    ):
        factory.return_value.acquire.return_value = False
        gui.main()
        tk.assert_not_called()
        panel.assert_not_called()
    assert "уже запущена" in capsys.readouterr().out


@pytest.mark.parametrize("interrupt", [False, True])
def test_main_retains_guard_until_session_has_stopped(interrupt):
    from martin_voice import gui

    events = []
    session = MagicMock()
    session.stop.side_effect = lambda: events.append("stop")
    session.wait_stopped.side_effect = lambda: events.append("wait")
    panel = MagicMock(session=session)
    panel.wait_scanned.side_effect = lambda: events.append("scan-wait")
    root = MagicMock()
    root.destroy.side_effect = lambda: events.append("destroy")
    if interrupt:
        root.mainloop.side_effect = KeyboardInterrupt
    with (
        patch.object(gui, "GuiInstance") as factory,
        patch.object(gui.tk, "Tk", return_value=root),
        patch.object(gui, "ControlPanel", return_value=panel),
    ):
        factory.return_value.acquire.return_value = True
        factory.return_value.close.side_effect = lambda: events.append("release")
        if interrupt:
            with pytest.raises(KeyboardInterrupt):
                gui.main()
        else:
            gui.main()
    assert events == ["stop", "wait", "scan-wait", "destroy", "release"]


def test_constructor_error_releases_single_instance():
    from martin_voice import gui

    with (
        patch.object(gui, "GuiInstance") as factory,
        patch.object(gui.tk, "Tk") as tk,
        patch.object(gui, "ControlPanel", side_effect=RuntimeError("construction failed")),
    ):
        factory.return_value.acquire.return_value = True
        with pytest.raises(RuntimeError):
            gui.main()
        tk.return_value.destroy.assert_called_once()
        factory.return_value.close.assert_called_once()


def test_simultaneous_on_starts_one_lifecycle(monkeypatch):
    session = VoiceSession()
    barrier = threading.Barrier(3)
    entered = threading.Event()
    release = threading.Event()
    calls = []
    results = []

    def run(saved):
        calls.append(saved)
        entered.set()
        assert release.wait(5)

    def start():
        barrier.wait(timeout=5)
        results.append(session.start({"test": "selection"}))

    monkeypatch.setattr(session, "_run", run)
    callers = [threading.Thread(target=start) for _ in range(2)]
    try:
        for thread in callers:
            thread.start()
        barrier.wait(timeout=5)
        assert entered.wait(5)
        for thread in callers:
            thread.join(timeout=3)
            assert not thread.is_alive()
        assert sorted(results) == [False, True]
        assert len(calls) == 1
    finally:
        release.set()
        session.stop()
        session.wait_stopped()


def test_two_real_main_invocations_create_one_hidden_tk(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows GUI entrypoint")
    # A real hidden Tk, no microphone, isolated guard path. No desktop input.
    helper = tmp_path / "gui_fixture.py"
    helper.write_text(
        """
import sys
from pathlib import Path
import time
from martin_voice import gui
from martin_voice.gui_instance import GuiInstance
folder = Path(sys.argv[1])
gui.BASE_DIR = folder
def delayed_probe():
    while not (folder/'close').exists():
        time.sleep(0.02)
    time.sleep(0.2)
    other = GuiInstance(folder)
    assert not other.acquire(), 'GUI released ownership before device probe stopped'
    (folder/'scan-finished').write_text('done')
    return []
gui.probe_devices = delayed_probe
real_tk = gui.tk.Tk
constructed = False

def make_root():
    global constructed
    constructed = True
    root = real_tk()
    root.withdraw()
    with (folder/'constructed.txt').open('a', encoding='utf-8') as stream:
        stream.write('one\\n')
    def check():
        (folder/'ready').write_text('ready')
        if (folder/'close').exists():
            root.quit()
        else:
            root.after(50, check)
    root.after(50, check)
    return root

gui.tk.Tk = make_root
gui.main()
if constructed:
    assert (folder/'scan-finished').exists(), 'Device probe outlived GUI'
""",
        encoding="utf-8",
    )
    kwargs = dict(
        env=child_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    first = subprocess.Popen([sys.executable, str(helper), str(tmp_path)], **kwargs)
    try:
        deadline = time.monotonic() + 12
        while not (tmp_path / "ready").exists():
            if first.poll() is not None or time.monotonic() > deadline:
                pytest.fail("Hidden Tk did not become ready")
            time.sleep(0.02)
        second = subprocess.run(
            [sys.executable, str(helper), str(tmp_path)], timeout=8, check=True, **kwargs
        )
        assert "уже запущена" in second.stdout
        assert (tmp_path / "constructed.txt").read_text() == "one\n"
        (tmp_path / "close").write_text("close")
        _, error = first.communicate(timeout=8)
        assert first.returncode == 0 and not error
        guard = GuiInstance(tmp_path)
        assert guard.acquire()
        guard.close()
    finally:
        (tmp_path / "close").write_text("close")
        if first.poll() is None:
            first.communicate(timeout=8)
