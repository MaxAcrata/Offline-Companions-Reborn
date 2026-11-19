"""Owned A12 audio process with bounded controls; OFF closes only the microphone."""

import contextlib
import json
import queue
import subprocess  # nosec B404
import threading
from pathlib import Path

from . import speech_engine
from .character_launcher import load_settings, verify_combat
from .dialogue_speech import speech_settings
from .voice_dialogue import PROJECT, child_environment, runtime_python


class UnifiedProcess:
    def __init__(self, emit, token, port):
        self.emit, self.token, self.port = emit, token, port
        self.process = self.thread = None
        self.stopping = threading.Event()
        self.closed = threading.Event()
        self.controls = queue.Queue(maxsize=128)
        self.requested = False
        self.profile = "baseline"

    @property
    def active(self):
        return self.requested

    def control(self, frame):
        if self.closed.is_set():
            return False
        try:
            self.controls.put_nowait(frame)
            return True
        except queue.Full:
            self.shutdown()
            return False

    def launch(self):
        if self.thread is not None:
            return
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def start(self, selection=None):
        if self.active or self.closed.is_set():
            return False
        self.requested = True
        self.stopping.clear()
        return self.control(
            {"type": "mic_on", "microphone": selection, "profile": self.profile}
        )

    def stop(self):
        self.stopping.set()
        if self.requested:
            self.control({"type": "mic_off"})

    def shutdown(self):
        self.closed.set()
        self.stopping.set()

    def _write(self):
        try:
            while not self.closed.is_set():
                try:
                    frame = self.controls.get(timeout=0.1)
                except queue.Empty:
                    continue
                self.process.stdin.write(json.dumps(frame, ensure_ascii=True) + "\n")
                self.process.stdin.flush()
        except (OSError, ValueError):
            self.closed.set()
        finally:
            with contextlib.suppress(OSError, ValueError):
                # Worker closes microphone/audio on EOF.
                self.process.stdin.close()

    def _run(self):
        writer = None
        try:
            settings = load_settings(PROJECT)
            verify_combat(PROJECT, Path(settings["voice_project"]))
            speech = speech_settings(PROJECT / ".chasm-memory-a7/speech-settings.json")
            env = child_environment()
            if self.token:
                env["MARTINBRIDGE_TOKEN"] = self.token
            self.process = subprocess.Popen(  # nosec B603
                [runtime_python(), "-u", str(PROJECT / "martin_live/voice_worker.py")],
                cwd=PROJECT,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="strict",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.process.stdin.write(
                json.dumps(
                    {
                        "port": self.port,
                        "tts": speech_engine.load(PROJECT)["mode"],
                        "output_device": speech["output_device"],
                    }
                )
                + "\n"
            )
            self.process.stdin.flush()
            writer = threading.Thread(target=self._write, daemon=True)
            writer.start()
            while line := self.process.stdout.readline(32769):
                if len(line) > 32768:
                    raise ValueError("oversize_event")
                if line.startswith("[VOICE] "):
                    frame = json.loads(line[8:])
                    if (
                        isinstance(frame, dict)
                        and type(frame.get("v")) is int
                        and frame["v"] == 1
                    ):
                        if frame.get("stage") == "mic_off":
                            self.requested = False
                        self.emit("voice", frame)
                elif "[CONTROL] stt-ready" in line:
                    self.emit("stt_ready", None)
            self.process.wait()
        except Exception:
            self.emit("warning", "worker_unavailable")
        finally:
            self.shutdown()
            if writer is not None:
                writer.join()
            if self.process is not None:
                self.process.wait()
                self.process.stdout.close()
            self.requested = False
            self.emit(
                "stopped",
                0 if self.process is not None and self.process.returncode == 0 else 1,
            )
