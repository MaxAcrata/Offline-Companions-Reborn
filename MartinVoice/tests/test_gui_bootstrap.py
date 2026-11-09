"""Standalone BAT, safe bridge token loading and real hidden Tk reopen coverage."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from martin_voice.gui_bootstrap import GuiLaunchError, configure_bridge_token, read_bridge_token
from martin_voice.gui_process import BASE_DIR, child_env

TOKEN = "ab" * 32


def write_cfg(path, content=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content or f"[Http]\nHttpToken = {TOKEN}\n", encoding="utf-8-sig")


def test_read_bridge_token_with_bepinex_comments_and_bom(tmp_path):
    path = tmp_path / "Martin.Bridge.cfg"
    write_cfg(path, f"## Bridge config\n[Http]\n# Secret\nHttpToken = {TOKEN}\nHttpPort = 8765\n")
    assert read_bridge_token(path) == TOKEN


@pytest.mark.parametrize(
    "content",
    [
        "[Other]\nHttpToken = private-value\n",
        "[Http]\nHttpToken = \n",
        "[Http]\nHttpToken = private-value\n",
        "[Http]\nHttpToken = " + "z" * 64 + "\n",
        "[Http]\nHttpToken = private-value\nHttpToken = duplicate-secret\n",
        "[Http]\nprivate-value without equals\n",
        "private-value without section\n",
    ],
)
def test_invalid_cfg_has_sanitized_diagnostic(tmp_path, content):
    path = tmp_path / "Martin.Bridge.cfg"
    write_cfg(path, content)
    with pytest.raises(GuiLaunchError) as error:
        read_bridge_token(path)
    assert "private-value" not in str(error.value)
    assert "duplicate-secret" not in str(error.value)


def test_missing_unreadable_or_invalid_utf8_cfg(tmp_path):
    path = tmp_path / "Martin.Bridge.cfg"
    with pytest.raises(GuiLaunchError, match="открыть"):
        read_bridge_token(path)
    path.write_bytes(b"[Http]\nHttpToken = \xff")
    with pytest.raises(GuiLaunchError, match="формат"):
        read_bridge_token(path)
    with (
        patch.object(Path, "open", side_effect=PermissionError("private-value")),
        pytest.raises(GuiLaunchError) as error,
    ):
        read_bridge_token(path)
    assert "private-value" not in str(error.value)


def test_token_overrides_stale_env_and_reaches_child_without_output(tmp_path, monkeypatch):
    path = tmp_path / "Martin.Bridge.cfg"
    write_cfg(path)
    original = path.read_bytes()
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "stale-value")
    configure_bridge_token(path)
    env = child_env()
    assert env["MARTINBRIDGE_TOKEN"] == TOKEN
    result = subprocess.run(
        [sys.executable, "-c", "import os; assert len(os.environ['MARTINBRIDGE_TOKEN']) == 64"],
        env=env,
        capture_output=True,
        timeout=8,
        check=True,
    )
    assert not result.stdout and not result.stderr
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_bad_cfg_rejected_before_tk_and_guard_released(tmp_path, monkeypatch, capsys):
    from martin_voice import gui

    path = tmp_path / "Martin.Bridge.cfg"
    write_cfg(path, "[Http]\nHttpToken = private-value\n")
    monkeypatch.setenv("MARTINBRIDGE_CFG", str(path))
    with patch.object(gui, "GuiInstance") as guard, patch.object(gui.tk, "Tk") as root:
        guard.return_value.acquire.return_value = True
        assert gui.main() == 1
        root.assert_not_called()
        guard.return_value.close.assert_called_once()
    assert "private-value" not in capsys.readouterr().out


@pytest.fixture
def bat_fixture(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows BAT/GUI")
    project = tmp_path / "Проект с пробелами & GUI"
    voice = project / "MartinVoice"
    voice.mkdir(parents=True)
    shutil.copy(BASE_DIR.parent / "Start-MartinVoice-GUI.bat", project)
    shutil.copytree(
        BASE_DIR / "martin_voice",
        voice / "martin_voice",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (voice / "config.json").write_text("{}", encoding="utf-8")
    ai = project / "MartinAI" / "martin_ai"
    ai.mkdir(parents=True)
    (ai / "__init__.py").write_text("", encoding="utf-8")
    appdata = tmp_path / "AppData"
    cfg = appdata / "r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg"
    write_cfg(cfg)
    control = tmp_path / "control"
    control.mkdir()
    # Runs in the real interpreter before -m. Keep the real gui.main, singleton,
    # token setup and Tk loop; disable audio probing and hide only the test window.
    (voice / "sitecustomize.py").write_text(
        """
import json, os, sys, tkinter
from pathlib import Path
from martin_voice import gui_process
control = Path(os.environ['GUI_TEST_CONTROL'])
gui_process.probe_devices = lambda: []
real_tk = tkinter.Tk

def make_root():
    root = real_tk()
    root.withdraw()
    assert os.environ.get('MARTINBRIDGE_TOKEN') == 'ab' * 32
    assert Path.cwd() == gui_process.BASE_DIR
    assert Path(sys.executable).resolve() == Path(os.environ['GUI_TEST_PYTHON']).resolve()
    assert str(Path.cwd().parent/'MartinAI') in os.environ['PYTHONPATH'].split(os.pathsep)
    with (control/'opened.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps({'pid': os.getpid(), 'token_loaded': True}) + '\\n')
    def poll():
        if (control/'close').exists():
            root.quit()
        else:
            root.after(30, poll)
    root.after(30, poll)
    return root

tkinter.Tk = make_root
""",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update(
        APPDATA=str(appdata),
        MARTINBRIDGE_TOKEN="stale-value",
        GUI_TEST_CONTROL=str(control),
        GUI_TEST_PYTHON=r"D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe",
    )
    command = [
        os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
        "/d",
        "/c",
        "call",
        str(project / "Start-MartinVoice-GUI.bat"),
    ]
    return project, cfg, control, env, command


def test_real_bat_one_gui_then_close_and_reopen(bat_fixture):
    project, cfg, control, env, command = bat_fixture
    opened = control / "opened.jsonl"
    original = cfg.read_bytes()

    def launch():
        return subprocess.Popen(
            command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )

    def wait_open(process, count):
        deadline = time.monotonic() + 12
        while not opened.exists() or len(opened.read_text(encoding="utf-8").splitlines()) < count:
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail("BAT did not open the real hidden GUI")
            time.sleep(0.03)

    def close(process):
        (control / "close").write_text("close")
        output, error = process.communicate(b"\n", timeout=12)
        assert process.returncode == 0, (output, error)
        assert TOKEN.encode() not in output + error

    first = launch()
    try:
        wait_open(first, 1)
        second = subprocess.run(
            command, env=env, input=b"\n", capture_output=True, timeout=12, check=True
        )
        assert "уже запущена" in second.stdout.decode("utf-8")
        assert len(opened.read_text(encoding="utf-8").splitlines()) == 1
        assert TOKEN.encode() not in second.stdout + second.stderr
        close(first)
        (control / "close").unlink()
        reopened = launch()
        try:
            wait_open(reopened, 2)
            close(reopened)
        finally:
            (control / "close").touch()
            if reopened.poll() is None:
                reopened.communicate(b"\n", timeout=12)
    finally:
        (control / "close").touch()
        if first.poll() is None:
            first.communicate(b"\n", timeout=12)
    assert cfg.read_bytes() == original
    for name in ("gui_config.json", "config.json"):
        path = project / "MartinVoice" / name
        if path.exists():
            assert TOKEN not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("missing", ["cfg", "gui", "ai", "config"])
def test_real_bat_reports_missing_files_without_opening_gui(bat_fixture, missing):
    project, cfg, control, env, command = bat_fixture
    paths = {
        "cfg": cfg,
        "gui": project / "MartinVoice/martin_voice/gui.py",
        "ai": project / "MartinAI/martin_ai/__init__.py",
        "config": project / "MartinVoice/config.json",
    }
    paths[missing].unlink()
    result = subprocess.run(command, env=env, input=b"\n", capture_output=True, timeout=12)
    assert result.returncode == 1
    assert b"ERROR:" in result.stdout
    assert not (control / "opened.jsonl").exists()
    assert TOKEN.encode() not in result.stdout + result.stderr


def test_real_bat_rejects_malformed_cfg_without_leaking_secret(bat_fixture):
    _project, cfg, control, env, command = bat_fixture
    write_cfg(cfg, f"[Http]\nHttpToken = {TOKEN}\nHttpToken = duplicate-secret\n")
    result = subprocess.run(command, env=env, input=b"\n", capture_output=True, timeout=12)
    assert result.returncode == 1
    assert "Некорректный формат" in result.stdout.decode("utf-8")
    assert not (control / "opened.jsonl").exists()
    assert TOKEN.encode() not in result.stdout + result.stderr
    assert b"duplicate-secret" not in result.stdout + result.stderr
