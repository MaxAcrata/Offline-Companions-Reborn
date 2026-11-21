"""Cold/replacement audio owners must retain the native STT import contract."""

import queue
import threading
from unittest.mock import Mock

import pytest

from martin_live import voice_worker


@pytest.mark.parametrize("mode", ["silero", "silero_xenia", "piper"])
def test_every_new_owner_warms_stt_on_main_thread_before_tts(monkeypatch, mode):
    order = []
    config = {"tts": mode}
    frames = iter([config, None])
    monkeypatch.setattr(voice_worker.sys, "argv", ["voice_worker.py"])
    monkeypatch.setattr(voice_worker.sys, "stdout", Mock())
    monkeypatch.setattr(voice_worker, "bootstrap", lambda: None)
    monkeypatch.setattr(voice_worker, "read_frame", lambda: next(frames))
    monkeypatch.setattr(voice_worker.logging, "basicConfig", Mock())
    original_import = voice_worker.importlib.import_module

    def import_module(name):
        if name == "faster_whisper":
            order.append(("stt_import", threading.current_thread()))
            return Mock()
        return original_import(name)

    monkeypatch.setattr(voice_worker.importlib, "import_module", import_module)
    worker = Mock()

    def create(value):
        assert value is config
        order.append((mode, threading.current_thread()))
        return worker

    monkeypatch.setattr(voice_worker, "Worker", create)
    assert voice_worker.main() == 0
    assert order == [
        ("stt_import", threading.main_thread()),
        (mode, threading.main_thread()),
    ]
    worker.close.assert_called_once()


def test_background_thread_cannot_perform_first_native_import(monkeypatch):
    loader = Mock()
    monkeypatch.setattr(voice_worker.importlib, "import_module", loader)
    errors = queue.Queue()

    def run():
        try:
            voice_worker.warm_stt_imports()
        except RuntimeError as error:
            errors.put(str(error))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert errors.get_nowait() == "stt_import_requires_main_thread"
    loader.assert_not_called()
