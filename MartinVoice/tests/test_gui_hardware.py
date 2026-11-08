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
    save = gui_process.save_selection
    load = gui_process.load_selection
    monkeypatch.setattr(gui, "save_selection", lambda saved: save(saved, settings))
    monkeypatch.setattr(gui_process, "save_selection", lambda saved: save(saved, settings))
    monkeypatch.setattr(gui, "load_selection", lambda: load(settings))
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
            pump(root, lambda: str(panel.on_button["state"]) == "normal", timeout=5)
            panel.on_button.invoke()
            pump(root, lambda: panel.state.get() in {"работает", "ошибка"})
            assert panel.state.get() == "работает", panel.log.get("1.0", "end")
            assert panel.session.active
            keys.press(PTT_KEYS[cfg.ptt_key])
            held = True
            # Bluetooth hands-free capture can take over a second to begin delivering PCM.
            until = time.monotonic() + 3.0
            pump(root, lambda until=until: time.monotonic() >= until, timeout=5)
            panel.off_button.invoke()  # OFF during capture must finalize WAV, too.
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
