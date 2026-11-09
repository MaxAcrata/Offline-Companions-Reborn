"""Real hidden GUI, saved microphone and two ON/OFF cycles; no desktop key input."""

from __future__ import annotations

import contextlib
import gc
import time
import tkinter as tk

import pytest
import sounddevice as sd

from martin_voice import gui, gui_process
from martin_voice.gui_settings import load_preferences, save_preferences

pytestmark = pytest.mark.hardware


def pump(root, condition, timeout=60):
    deadline = time.monotonic() + timeout
    while not condition():
        root.update()
        assert time.monotonic() < deadline, "GUI did not reach expected state"
        time.sleep(0.02)
    root.update()


def test_two_gui_cycles_restore_major_and_release_device(monkeypatch, tmp_path):
    path = tmp_path / "gui.json"
    monkeypatch.setattr(gui, "load_preferences", lambda: load_preferences(path))
    monkeypatch.setattr(gui, "save_preferences", lambda prefs: save_preferences(prefs, path))
    monkeypatch.delenv("MARTINBRIDGE_TOKEN", raising=False)
    root = tk.Tk()
    root.withdraw()
    panel = gui.ControlPanel(root)
    try:
        pump(root, lambda: not panel.scanning)
        selected = next(d for d in panel.devices if "MAJOR III" in d.name and d.hostapi == "MME")
        panel.combo.current(panel.devices.index(selected))
        panel.choose()
        saved = load_preferences(path).microphone
        for _ in range(2):
            panel.on()
            pump(root, lambda: panel.state.get() in {"работает", "ошибка"})
            assert panel.state.get() == "работает"
            assert not panel.session.start(saved)
            panel.off()
            pump(root, lambda: not panel.session.active)
            assert "аудиоресурсы освобождены" in panel.log.get("1.0", "end")
            with sd.RawInputStream(
                device=selected.index, samplerate=16000, channels=1, dtype="int16"
            ) as stream:
                pcm, _ = stream.read(1600)
                assert pcm
        # Cancel the third launch as soon as Popen is observed, before STT ready.
        ready_count = panel.log.get("1.0", "end").count("[CONTROL] stt-ready")
        panel.on()
        pump(root, lambda: panel.log.get("1.0", "end").count("STT запущен:") == 3)
        panel.off()
        pump(root, lambda: not panel.session.active)
        assert panel.log.get("1.0", "end").count("[CONTROL] stt-ready") == ready_count
        with sd.RawInputStream(
            device=selected.index, samplerate=16000, channels=1, dtype="int16"
        ) as stream:
            pcm, _ = stream.read(1600)
            assert pcm
    finally:
        panel.session.stop()
        panel.session.wait_stopped()
        panel.wait_scanned()
        with contextlib.suppress(tk.TclError):
            root.destroy()
    panel = None
    root = None
    gc.collect()  # Dispose prior hidden Tk cycles on their creating thread.
    root = tk.Tk()
    root.withdraw()
    panel = gui.ControlPanel(root)
    try:
        pump(root, lambda: not panel.scanning)
        assert panel.saved == saved
        assert panel.combo.current() >= 0
        restored = panel.devices[panel.combo.current()]
        assert gui_process.resolve(saved, [restored]).name == selected.name
    finally:
        panel.wait_scanned()
        with contextlib.suppress(tk.TclError):
            root.destroy()

    panel = None
    root = None
    gc.collect()
