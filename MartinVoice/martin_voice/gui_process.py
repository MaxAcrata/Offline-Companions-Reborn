"""Process supervision for the Tk panel. No Tk calls or secrets in persisted settings."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re

# Required for supervising fixed local Python modules, always without a shell.
import subprocess  # nosec B404
import sys
import threading
import time
from pathlib import Path

from martin_voice.audio_input import DeviceInfo
from martin_voice.config import load_config
from martin_voice.gui_devices import resolve
from martin_voice.gui_settings import load_preferences, save_preferences
from martin_voice.voice_events import PREFIX

BASE_DIR = Path(__file__).resolve().parent.parent
SETTINGS = BASE_DIR / "gui_config.json"


def load_selection(path: Path = SETTINGS) -> dict | None:
    return load_preferences(path).microphone


def save_selection(saved: dict, path: Path = SETTINGS) -> None:
    prefs = load_preferences(path)
    prefs.microphone = saved
    save_preferences(prefs, path)


def child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(
        [str(BASE_DIR), str(BASE_DIR.parent / "MartinAI"), env.get("PYTHONPATH", "")]
    )
    return env


def probe_devices() -> list[DeviceInfo]:
    # Fixed interpreter/module; no executable input and no shell.
    result = subprocess.run(  # nosec B603
        [sys.executable, "-m", "martin_voice.gui_devices"],
        cwd=BASE_DIR,
        env=child_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Не удалось опросить микрофоны. Проверьте sounddevice и доступ к аудио.")
    return [DeviceInfo(**d) for d in json.loads(result.stdout)]


def redact(text: str, secrets: tuple[str, ...]) -> str:
    for secret in sorted(filter(None, secrets), key=len, reverse=True):
        text = text.replace(secret, "[скрыто]")
    return re.sub(r"(?i)(bearer\s+|token[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]+", r"\1[скрыто]", text)


class VoiceSession:
    """One lifecycle worker per panel; OFF only requests the existing stdin quit."""

    def __init__(self) -> None:
        self.events: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=500)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._secrets: tuple[str, ...] = ()
        self._fault = threading.Event()
        self._start_lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def emit(self, kind: str, value: str) -> None:
        item = (kind, redact(value, self._secrets))
        try:
            self.events.put_nowait(item)
        except queue.Full:
            with contextlib.suppress(queue.Empty):
                self.events.get_nowait()
            with contextlib.suppress(queue.Full):
                self.events.put_nowait(item)

    def start(self, saved: dict) -> bool:
        # Callbacks are normally serialized by Tk, but the session also owns the
        # concurrency invariant when invoked by tests or another control thread.
        with self._start_lock:
            if self.active:
                return False
            cfg = load_config(BASE_DIR / "config.json")
            self._secrets = tuple(
                os.environ.get(k, "") for k in (cfg.command_bridge_token_env, cfg.llm_api_key_env)
            )
            self._stop.clear()
            self._fault.clear()
            self._thread = threading.Thread(target=self._run, args=(saved,), daemon=True)
            self._thread.start()
            return True

    def wait_stopped(self) -> None:
        """Called after the Tk loop exits; keep ownership until graceful shutdown."""
        if self._thread is not None:
            self._thread.join()

    def stop(self) -> None:
        self._stop.set()

    def _read_output(self, process: subprocess.Popen) -> None:
        for line in process.stdout:
            line = line.rstrip()
            if line.startswith(PREFIX):
                try:
                    event = json.loads(line[len(PREFIX) :])
                    if not isinstance(event, dict) or event.get("v") != 1:
                        raise ValueError
                    self.emit("voice", json.dumps(event, ensure_ascii=False))
                except (ValueError, TypeError):
                    self.emit("log", "Нечитаемое диагностическое событие пропущено.")
                continue
            self.emit("log", line)
            if (
                line == "[CONTROL] stt-ready"
                and not self._stop.is_set()
                and not self._fault.is_set()
            ):
                self.emit("state", "работает")
            elif "STT отключён" in line or ("ERROR" in line and "command-dispatch" not in line):
                self._fault.set()
                self.emit("state", "ошибка")
        process.stdout.close()

    def _run(self, saved: dict) -> None:
        process = None
        reader = None
        fault = False
        try:
            self.emit("state", "запуск")
            self.emit("log", "ON: запуск martin_voice --mode stt; проверка микрофона…")
            device = resolve(saved, probe_devices())
            if self._stop.is_set():
                return
            # Fixed interpreter/module; the JSON identity is one argument, no shell.
            process = subprocess.Popen(  # nosec B603
                [
                    sys.executable,
                    "-u",
                    "-m",
                    "martin_voice",
                    "--mode",
                    "stt",
                    "--gui-device",
                    json.dumps(saved, ensure_ascii=False),
                ],
                cwd=BASE_DIR,
                env=child_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.emit("log", f"STT запущен: process handle PID={process.pid}; ожидание готовности.")
            reader = threading.Thread(target=self._read_output, args=(process,), daemon=True)
            reader.start()
            quit_at = None
            next_probe = time.monotonic() + 5
            warned = False
            while process.poll() is None:
                if self._stop.is_set() and quit_at is None:
                    quit_at = time.monotonic()
                    with contextlib.suppress(OSError, ValueError):
                        process.stdin.write("quit\n")
                        process.stdin.flush()
                    self.emit("log", "OFF: ожидается штатное завершение и освобождение микрофона…")
                if quit_at is not None and not warned and time.monotonic() - quit_at > 20:
                    warned = True
                    self.emit(
                        "log", "Завершение занимает больше 20 с. Панель ждёт; процесс не убивается."
                    )
                if quit_at is None and time.monotonic() >= next_probe:
                    try:
                        current = resolve(saved, probe_devices())
                        if current.index != device.index:
                            raise ValueError("Индекс микрофона изменился; требуется повторный ON.")
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                        fault = True
                        self.emit(
                            "log",
                            "Микрофон отключён или изменился. После OFF обновите список "
                            "и выберите устройство.",
                        )
                        self._stop.set()
                    next_probe = time.monotonic() + 5
                time.sleep(0.1)
            reader.join(timeout=2)
            fault = (
                fault or self._fault.is_set() or process.returncode != 0 or not self._stop.is_set()
            )
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            fault = True
            self.emit(
                "log", "Ошибка запуска: проверьте выбранный микрофон, окружение и права доступа."
            )
        finally:
            if process is not None:
                # On normal OFF the process already exited through run_app's finally.
                with contextlib.suppress(OSError, ValueError):
                    if process.poll() is None:
                        process.stdin.write("quit\n")
                        process.stdin.flush()
                    process.stdin.close()
                process.wait()  # Never announce OFF while the child owns audio resources.
                if reader is not None:
                    reader.join(timeout=2)
            self.emit("state", "ошибка" if fault else "выключен")
