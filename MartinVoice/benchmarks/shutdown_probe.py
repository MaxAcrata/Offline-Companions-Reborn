"""Controlled slow-inference cleanup measurement; no audio hardware or HTTP."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from io_latency import load_control

from martin_voice import main
from martin_voice.config import Config


def measure(module):
    recorder = MagicMock()
    worker = MagicMock()
    controller = MagicMock()
    closed = []
    recorder.close.side_effect = lambda: closed.append(time.perf_counter())

    def slow_shutdown(**kwargs):
        time.sleep(0.4)
        return SimpleNamespace(thread_stopped=True, remaining_tasks=0)

    worker.shutdown.side_effect = slow_shutdown
    event = MagicMock()
    event.is_set.return_value = True
    with contextlib.ExitStack() as stack:
        for name, value in [
            ("WavRecorder", MagicMock(return_value=recorder)),
            ("TranscriptionWorker", MagicMock(return_value=worker)),
            ("SpeechTranscriber", MagicMock()),
            ("PttController", MagicMock(return_value=controller)),
            ("make_listener", MagicMock()),
            ("_install_console_handler", MagicMock()),
            ("WavPlayer", MagicMock()),
        ]:
            stack.enter_context(patch.object(module, name, value))
        stack.enter_context(patch.object(module.threading, "Event", return_value=event))
        stack.enter_context(patch.object(module.threading, "Thread"))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        started = time.perf_counter()
        module.run_app(Config(device=0), managed=True)
    assert closed
    return dict(
        microphone_close_ms=(closed[0] - started) * 1000,
        total_cleanup_ms=(time.perf_counter() - started) * 1000,
        controlled_stt_shutdown_ms=400,
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="martin-ru-shutdown-") as directory:
        folder = Path(directory).resolve()
        assert folder.parent == Path(tempfile.gettempdir()).resolve()
        before = measure(load_control("MartinVoice/martin_voice/main.py", "control_main", folder))
        after = measure(main)
    output = Path(__file__).with_name("shutdown_before_after.json")
    output.write_text(json.dumps(dict(before=before, after=after), indent=2), encoding="utf-8")
    print("Controlled shutdown timing saved; no model, microphone or game actions")
