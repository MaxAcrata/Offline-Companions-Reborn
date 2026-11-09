"""Opt-in real Windows GUI + MAJOR III capture and OFF/reopen acceptance check."""

from __future__ import annotations

import contextlib
import time
import tkinter as tk
import wave

import pytest
from pynput import keyboard

from martin_voice import gui, gui_process
from martin_voice.config import config_path, load_config
from martin_voice.push_to_talk import PTT_KEYS

pytestmark = pytest.mark.hardware


def pump(root, condition, timeout=60):
    deadline = time.monotonic() + timeout
    while not condition():
        root.update()
        if time.monotonic() > deadline:
            pytest.fail("GUI runtime condition timed out")
        time.sleep(0.03)
    root.update()


def test_major_gui_off_releases_real_device_and_restarts(monkeypatch, tmp_path):
    import sounddevice as sd

    settings = tmp_path / "gui_config.json"
    load = gui_process.load_selection
    from martin_voice.gui_settings import load_preferences, save_preferences

    monkeypatch.setattr(gui, "load_preferences", lambda: load_preferences(settings))
    monkeypatch.setattr(gui, "save_preferences", lambda prefs: save_preferences(prefs, settings))
    cfg = load_config(config_path(gui_process.BASE_DIR))
    # Runtime acceptance does not issue commands to the live game.
    monkeypatch.delenv(cfg.command_bridge_token_env, raising=False)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    root = tk.Tk()
    panel = gui.ControlPanel(root)
    keys = keyboard.Controller()
    held = False
    try:
        pump(root, lambda: not panel.scanning)
        for label in ("Светлая", "Тёмная", "Системная"):
            panel.theme_choice.set(label)
            panel.change_theme()
            root.update()
            assert panel.current_theme in {"light", "dark"}
        # Real Tcl popdown focus must not interrupt the control/status loop.
        root.tk.call("ttk::combobox::Post", str(panel.theme_combo))
        root.update()
        panel.sync_controls()
        root.tk.call("ttk::combobox::Unpost", str(panel.theme_combo))
        root.update()
        candidates = [
            i for i, d in enumerate(panel.devices) if "MAJOR III" in d.name and d.hostapi == "MME"
        ]
        assert candidates, "Connect MAJOR III before running this opt-in hardware test"
        panel.combo.current(candidates[0])
        panel.choose()
        selected = panel.devices[candidates[0]]
        assert load(settings)["name"] == selected.name
        for _ in range(2):
            before = set((gui_process.BASE_DIR / cfg.output_dir).glob("*.wav"))
            pump(root, lambda: str(panel.power_button["state"]) == "normal", timeout=5)
            panel.power_button.invoke()
            pump(root, lambda: panel.state.get() in {"работает", "ошибка"})
            assert panel.state.get() == "работает", panel.log.get("1.0", "end")
            assert panel.session.active
            keys.press(PTT_KEYS[cfg.ptt_key])
            held = True
            # Bluetooth hands-free capture can take over a second to begin delivering PCM.
            until = time.monotonic() + 3.0
            pump(root, lambda until=until: time.monotonic() >= until, timeout=5)
            panel.power_button.invoke()  # OFF during capture must finalize WAV, too.
            keys.release(PTT_KEYS[cfg.ptt_key])
            held = False
            pump(
                root,
                lambda: not panel.session.active and panel.state.get() in {"выключен", "ошибка"},
                timeout=30,
            )
            assert panel.state.get() == "выключен", panel.log.get("1.0", "end")
            assert "аудиоресурсы освобождены" in panel.log.get("1.0", "end")
            created = set((gui_process.BASE_DIR / cfg.output_dir).glob("*.wav")) - before
            assert len(created) == 1
            with wave.open(str(created.pop()), "rb") as wav:
                assert wav.getnframes() > 1000
            # A new audio client can open, capture and close after OFF.
            with sd.RawInputStream(
                device=selected.index,
                samplerate=cfg.sample_rate,
                channels=cfg.channels,
                dtype="int16",
            ) as stream:
                data, _overflowed = stream.read(1600)
                assert len(data) > 0
        panel.close()
        pump(root, lambda: not panel.session.active, timeout=5)
    finally:
        if held:
            keys.release(PTT_KEYS[cfg.ptt_key])
        panel.session.stop()
        if panel.session.active:
            pump(root, lambda: not panel.session.active, timeout=30)
        with contextlib.suppress(tk.TclError):
            root.destroy()
    # Restart the actual Tk panel with persisted identity, after PortAudio refresh.
    root2 = tk.Tk()
    panel2 = gui.ControlPanel(root2)
    try:
        pump(root2, lambda: not panel2.scanning)
        assert panel2.combo.current() >= 0
        assert panel2.saved == load(settings)
        assert panel2.devices[panel2.combo.current()].name == selected.name
    finally:
        root2.destroy()


def test_main_close_stops_real_stt_without_desktop_input(monkeypatch, tmp_path):
    """Real main + hidden Tk + real STT, with close while backend is running."""
    import ctypes
    import os
    import re
    from ctypes import wintypes

    import sounddevice as sd

    from martin_voice import gui
    from martin_voice.gui_instance import GuiInstance
    from martin_voice.gui_settings import GuiPreferences, save_preferences

    cfg = load_config(config_path(gui_process.BASE_DIR))
    monkeypatch.delenv(cfg.command_bridge_token_env, raising=False)
    monkeypatch.delenv(cfg.llm_api_key_env, raising=False)
    guard_dir = tmp_path / "instance"
    monkeypatch.setattr(gui, "BASE_DIR", guard_dir)
    monkeypatch.setattr(gui, "load_preferences", lambda: GuiPreferences())
    monkeypatch.setattr(
        gui, "save_preferences", lambda prefs: save_preferences(prefs, tmp_path / "gui.json")
    )
    original_tk, original_panel = tk.Tk, gui.ControlPanel
    captured = {}
    failures = []
    handles = []
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    deadline = time.monotonic() + 45

    def make_root():
        root = original_tk()
        root.withdraw()
        return root

    def build(root):
        panel = original_panel(root)
        captured["panel"] = panel

        def drive():
            if time.monotonic() > deadline:
                failures.append("STT startup timed out")
                panel.close()
                return
            if panel.scanning:
                root.after(50, drive)
                return
            if "selected" not in captured:
                choices = [d for d in panel.devices if "MAJOR III" in d.name and d.hostapi == "MME"]
                if not choices:
                    failures.append("MAJOR III unavailable")
                    panel.close()
                    return
                selected = choices[0]
                captured["selected"] = selected
                panel.combo.current(panel.devices.index(selected))
                panel.choose()
                panel.on()
                root.after(50, drive)
                return
            if panel.state.get() == "ошибка":
                failures.append("STT reported an error")
                panel.close()
                return
            if panel.state.get() != "работает":
                root.after(50, drive)
                return
            lines = panel.log.get("1.0", "end")
            runtime = re.findall(r"Управляемый STT: runtime PID=(\d+)", lines)
            launcher = re.findall(r"STT запущен: process handle PID=(\d+)", lines)
            captured["runtime_pids"] = runtime
            for pid in runtime + launcher:
                handle = api.OpenProcess(0x00100000, False, int(pid))
                if handle:
                    handles.append(handle)
                else:
                    failures.append("Could not observe backend process")
            panel.close()  # Close while STT is active: must quit, wait, then release guard.

        root.after(50, drive)
        return panel

    monkeypatch.setattr(gui.tk, "Tk", make_root)
    monkeypatch.setattr(gui, "ControlPanel", build)
    try:
        gui.main()
        assert not failures, failures
        assert len(captured["runtime_pids"]) == 1
        assert int(captured["runtime_pids"][0]) != os.getpid()
        assert not captured["panel"].session.active
        assert len(handles) == 2
        assert all(api.WaitForSingleObject(handle, 2000) == 0 for handle in handles)
        instance = GuiInstance(guard_dir)
        assert instance.acquire()
        instance.close()
        with sd.RawInputStream(
            device=captured["selected"].index,
            samplerate=cfg.sample_rate,
            channels=cfg.channels,
            dtype="int16",
        ) as stream:
            pcm, _ = stream.read(1600)
            assert len(pcm) > 0
    finally:
        for handle in handles:
            api.CloseHandle(handle)
