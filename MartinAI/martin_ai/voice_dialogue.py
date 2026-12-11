"""Local GUI transport. Bounded voice admission; existing A8 owns memory and Piper."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess  # nosec B404
import sys
import threading
from pathlib import Path

from .secrets import reject_known_secrets
from .state_policy import HomeError
from .turn_timing import valid_stage_metrics
from .ui_state import valid_choice

PROJECT = Path(__file__).resolve().parents[1]
PREFIX = "[VOICE] "
GAME_CONTEXT_KEYS = {
    "available",
    "source",
    "observed_at_utc",
    "epoch",
    "telemetry",
    "selected_mode",
    "in_combat",
    "has_target",
    "target_name",
    "weapon_name",
    "controllers_active",
    "controllers_partial",
    "harvest_state",
    "resting",
    "sleeping",
    "rested",
}


def valid_speech_outcome(value) -> bool:
    """Terminal outcome of one speak() call, as sent by RemoteSpeech."""
    if not isinstance(value, dict) or not set(value) <= {
        "correlation",
        "result",
        "delivered",
    }:
        return False
    if value.get("result") not in {
        "disabled",
        "stale_session",
        "revalidated",
        "skipped",
        "rejected",
    }:
        return False
    correlation = value.get("correlation")
    if correlation is not None and (
        not isinstance(correlation, str) or not 1 <= len(correlation) <= 128
    ):
        return False
    if "delivered" not in value:
        return True
    delivered = value["delivered"]
    return (
        isinstance(delivered, list)
        and len(delivered) <= 64
        and all(
            isinstance(item, dict)
            and set(item) == {"id", "stars"}
            and isinstance(item["id"], str)
            and (item["stars"] is None or type(item["stars"]) is int)
            for item in delivered
        )
    )


def accept_memory_event(event) -> bool:
    """Whitelist one JSON line from the memory child process."""
    if not isinstance(event, dict):
        return False
    kind = event.get("kind")
    value = event.get("value")
    if kind in {
        "output",
        "prompt",
        "phase",
        "speech",
        "speech_enabled",
        "speech_reason",
        "answer",
        "notice",
        "error",
        "engine_start_error",
    }:
        return isinstance(value, str)
    if kind == "engine_ready":
        from .engine_settings import MODES

        return isinstance(value, str) and value in MODES
    if kind == "turn_stage_metrics":
        return valid_stage_metrics(value)
    if kind == "turn_metrics":
        return (
            isinstance(value, dict)
            and set(value) == {"source", "total_ms", "generation_ms"}
            and isinstance(value["source"], str)
            and value["source"] in {"model", "bridge"}
            and type(value["total_ms"]) in (int, float)
            and 0 <= value["total_ms"] <= 3_600_000
            and (
                value["generation_ms"] is None
                or (
                    type(value["generation_ms"]) in (int, float)
                    and 0 <= value["generation_ms"] <= 3_600_000
                )
            )
        )
    if kind in {"speech_request", "speech_binding"}:
        return isinstance(value, dict)
    if kind == "speech_outcome":
        # Without this kind the child's ack/nack never reached the panel, so a
        # game-event reaction could stay unresolved forever.
        return valid_speech_outcome(value)
    if kind == "choice":
        return valid_choice(value)
    if kind == "game_context":
        return isinstance(value, dict) and set(value) <= GAME_CONTEXT_KEYS
    return False


def child_environment(*, lora_profile=False):
    # STT needs no token, API key, cloud endpoint or inherited Python overrides.
    names = {
        "systemroot",
        "windir",
        "path",
        "temp",
        "tmp",
        "userprofile",
        # torch resolves a user-scoped cache directory (getpass.getuser) before
        # the LoRA profile can import transformers; without a user name that
        # lookup falls back to the missing POSIX "pwd" module and the engine
        # reports lora_runtime_missing.
        "username",
        "userdomain",
        "localappdata",
        "appdata",
        "homedrive",
        "homepath",
        "programfiles",
        "programdata",
        "number_of_processors",
        "processor_architecture",
    }
    if lora_profile:
        names.update({"martin_lora_base_dir", "martin_lora_adapter_dir"})
        # The memory child is also the only one that can use Magnitude.
        names.add("martin_magnitude_model")
    env = {k: v for k, v in os.environ.items() if k.lower() in names}
    env.update(
        PYTHONPATH=str(PROJECT),
        PYTHONIOENCODING="utf-8",
        PYTHONUNBUFFERED="1",
        PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
    )
    return env


def runtime_python():
    path = Path(sys.executable)
    return (
        str(path.with_name("python.exe"))
        if path.name.lower() == "pythonw.exe"
        else str(path)
    )


# STAGE-A (PERCEPTION-AUDIO-01): bounded guaranteed release of OWNED child
# processes. Observed 2026-11-29: after the panel was closed, the memory and
# voice workers stayed alive for ~1 hour holding the microphone, the global
# PTT hook and the single-instance guard; the next launch then ran a SECOND
# live audio session on the same Bluetooth radio (audible doubling/stutter of
# game audio). The managed quit-on-EOF path stays primary; escalation only
# starts after the grace expires and only for a process this owner spawned.
OWNED_CHILD_EXIT_GRACE_S = 8.0
OWNED_CHILD_KILL_GRACE_S = 3.0


def _bounded_wait(process, timeout):
    try:
        process.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        return False
    except TypeError:
        # Test doubles may not accept a timeout; their wait() is immediate.
        process.wait()
        return True


def _terminate_owned(process):
    if sys.platform == "win32":
        # The spawned child may be a venv launcher stub whose REAL interpreter
        # runs as its own child (observed live); a stub-only terminate would
        # orphan the real worker holding the audio devices. Kill the whole
        # owned tree instead. Only processes this owner spawned are touched.
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            # B607: taskkill is a fixed Windows system utility resolved via
            # PATH; the only argument is the PID of a process this owner
            # spawned (int), never external input.
            subprocess.run(  # nosec B603 B607
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=OWNED_CHILD_KILL_GRACE_S,
            )
        return
    with contextlib.suppress(OSError):
        process.terminate()


def _kill_owned(process):
    if sys.platform == "win32":
        _terminate_owned(process)  # the tree kill is already forced
        return
    with contextlib.suppress(OSError):
        process.kill()


def release_owned_child(
    process,
    exit_grace_s=OWNED_CHILD_EXIT_GRACE_S,
    kill_grace_s=OWNED_CHILD_KILL_GRACE_S,
):
    """Bounded exit of an OWNED child: EOF grace → tree terminate → kill."""
    if process is None:
        return
    if _bounded_wait(process, exit_grace_s):
        return
    _terminate_owned(process)
    if _bounded_wait(process, kill_grace_s):
        return
    _kill_owned(process)
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        process.wait()


def probe_devices():
    result = subprocess.run(
        [runtime_python(), "-m", "martin_ai.dialogue_stt", "--probe"],
        cwd=PROJECT,
        env=child_environment(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=25,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )  # nosec B603
    devices = json.loads(result.stdout)
    if not isinstance(devices, list):
        raise HomeError("invalid_microphones")
    return [d for d in devices if d.get("supports_target_format") is True]


def microphone_identity(device):
    return {
        "name": device["name"],
        "hostapi": device["hostapi"],
        "channels": device["max_input_channels"],
    }


def resolve_index(saved, devices):
    def normalized(value):
        return " ".join(str(value).casefold().split())

    matches = [
        i
        for i, d in enumerate(devices)
        if all(
            normalized(microphone_identity(d).get(k)) == normalized(saved.get(k))
            for k in ("name", "hostapi", "channels")
        )
    ]
    return matches[0] if len(matches) == 1 else None


class LocalProcess:
    def __init__(self, kind, emit, *, environment=None):
        self.kind, self.emit = kind, emit
        self.environment = environment or {}
        self.thread = None
        self.process = None
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.release_thread = None

    @property
    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, selection=None):
        with self.lock:
            if self.active:
                return False
            self.stopping.clear()
            self.thread = threading.Thread(
                target=self._run, args=(selection,), daemon=True
            )
            self.thread.start()
            return True

    def send(self, text):
        if (
            not isinstance(text, str)
            or not 1 <= len(text) <= 4000
            or "\n" in text
            or "\r" in text
        ):
            return False
        with self.lock:
            if (
                self.stopping.is_set()
                or self.process is None
                or self.process.poll() is not None
            ):
                return False
            try:
                self.process.stdin.write(text + "\n")
                self.process.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def stop(self):
        self.stopping.set()
        with self.lock:
            if self.process is not None and self.process.stdin is not None:
                with contextlib.suppress(OSError, ValueError):
                    self.process.stdin.close()  # Existing managed quit-on-EOF.
            # STAGE-A: bounded guaranteed release — a hung child must not keep
            # the microphone/PTT hook or the single-instance guard alive.
            if self.process is not None and self.release_thread is None:
                self.release_thread = threading.Thread(
                    target=release_owned_child,
                    args=(self.process,),
                    daemon=True,
                )
                self.release_thread.start()

    def _run(self, selection):
        process = None
        code = 1
        try:
            module = (
                "martin_ai.dialogue_memory"
                if self.kind == "memory"
                else "martin_ai.dialogue_stt"
            )
            args = [runtime_python(), "-u", "-m", module]
            if self.stopping.is_set():
                return
            process = subprocess.Popen(
                args,
                cwd=PROJECT,
                env=dict(
                    child_environment(lora_profile=self.kind == "memory"),
                    **self.environment,
                ),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # nosec B603
            with self.lock:
                self.process = process
                if selection is not None:
                    process.stdin.write(
                        json.dumps(selection, ensure_ascii=False) + "\n"
                    )
                    process.stdin.flush()
                if self.stopping.is_set():
                    process.stdin.close()
            if self.kind == "memory":
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                        if accept_memory_event(event):
                            self.emit(event["kind"], event["value"])
                        else:
                            self.emit("warning", "Событие памяти пропущено.")
                    except ValueError:
                        self.emit("warning", "Нечитаемое событие памяти пропущено.")
            else:
                for line in process.stdout:
                    if self.stopping.is_set():
                        continue
                    if line.startswith(PREFIX):
                        try:
                            event = json.loads(line[len(PREFIX) :])
                            if isinstance(event, dict) and event.get("v") == 1:
                                self.emit("voice", event)
                        except ValueError:
                            self.emit("warning", "Событие STT пропущено.")
                    elif "[CONTROL] stt-ready" in line:
                        self.emit(
                            "stt_ready",
                            "Готово: удерживайте CTRL и обращайтесь к Мартину.",
                        )
                    elif "ERROR" in line:
                        self.emit(
                            "warning",
                            "Ошибка STT; нажмите OFF и проверьте микрофон/модель.",
                        )
            code = process.wait()
        except Exception:
            self.emit("warning", "Ошибка локального процесса; данные не сброшены.")
        finally:
            self.stop()
            if process is not None:
                # STAGE-A: bounded wait — the child owns audio/PTT resources,
                # so escalation after the grace replaces the old unbounded
                # "No kill" wait that could zombie the whole stack.
                release_owned_child(process)
                process.stdout.close()
            self.emit("stopped", code)


class VoiceAdmission:
    """Accept one addressed RU utterance while memory is ready; never replay."""

    def __init__(self):
        self.ready = False
        self.seen = set()
        self.blocked = set()

    def event(self, event):
        utterance = event.get("utterance")
        if not isinstance(utterance, str) or not utterance or len(utterance) > 256:
            return None
        if event.get("stage") == "recorded":
            if not self.ready:
                self.blocked.add(utterance)
            if len(self.blocked) > 256:
                self.blocked.clear()
                self.ready = False
            return None
        if event.get("stage") != "recognized" or utterance in self.seen:
            return None
        self.seen.add(utterance)
        if len(self.seen) > 256:
            self.ready = False
            self.seen.clear()
            return None
        if not self.ready or utterance in self.blocked or event.get("language") != "ru":
            return None
        text = event.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= 4000:
            return None
        text = " ".join(text.split())
        if not re.match(r"^мартин(?:\s|[,!:?.—–-])", text, re.I) or "/" in text:
            return None
        try:
            reject_known_secrets(text)
        except HomeError:
            return None
        self.ready = False
        return text
