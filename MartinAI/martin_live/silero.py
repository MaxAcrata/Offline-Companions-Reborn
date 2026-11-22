"""Optional local Silero CPU adapter; Piper remains the default."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import queue
import subprocess  # nosec B404
import threading
from pathlib import Path
from types import SimpleNamespace

_style_spec = importlib.util.spec_from_file_location(
    "_a13_speech_styles",
    Path(__file__).resolve().parents[1] / "martin_ai/speech_styles.py",
)
_styles = importlib.util.module_from_spec(_style_spec)
_style_spec.loader.exec_module(_styles)
PROFILES, synthesis_request = _styles.PROFILES, _styles.synthesis_request


class HomeError(RuntimeError):
    pass


def runtime_paths(project):
    from pathlib import Path

    root = Path(project) / ".silero"
    if not root.exists() and Path(project).resolve() == Path(
        "D:/Projects/Ai-character-A12/MartinAI"
    ):
        root = Path("D:/Projects/Ai-character/MartinAI/.silero")
    return root / "venv/Scripts/python.exe", root / MODEL_NAME


MODES = {
    "piper": "Piper · локально",
    "silero": "Silero · мужской (aidar)",
    "silero_xenia": "Silero · женский (xenia)",
}
SILERO_SPEAKERS = {"silero": "aidar", "silero_xenia": "xenia"}
MODEL_NAME = "v5_4_ru.pt"
MODEL_SHA256 = "10642dda88b3e2dd1685bf974253447bcf3c95333213d3e34f516ceab85580cc"
MAX_PCM_BYTES = 48000 * 2 * 180
MAX_REPLY_BYTES = MAX_PCM_BYTES * 4 // 3 + 1024


def decode_audio(reply):
    if not isinstance(reply, dict) or set(reply) != {"pcm", "samplerate"}:
        raise HomeError("silero_invalid_audio")
    if type(reply["samplerate"]) is not int or reply["samplerate"] != 48000:
        raise HomeError("silero_invalid_audio")
    if not isinstance(reply["pcm"], str) or len(reply["pcm"]) > MAX_REPLY_BYTES:
        raise HomeError("silero_invalid_audio")
    try:
        pcm = base64.b64decode(reply["pcm"], validate=True)
    except ValueError as exc:
        raise HomeError("silero_invalid_audio") from exc
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_PCM_BYTES:
        raise HomeError("silero_invalid_audio")
    return SimpleNamespace(pcm=pcm, samplerate=48000, channels=1, sampwidth=2)


class SileroSynthesizer:
    """One persistent CPU-only child; no torch imports in the GUI/voice venv."""

    def __init__(self, project, speaker="aidar", profile="neutral"):
        if speaker not in SILERO_SPEAKERS.values():
            raise HomeError("silero_invalid_speaker")
        if not isinstance(profile, str) or profile not in PROFILES:
            raise HomeError("invalid_speech_profile")
        self.profile = profile
        self.speaker = speaker
        self.python, self.model = runtime_paths(project)
        self.process = None
        self.replies = queue.Queue(maxsize=2)
        self.reader = None
        self.lock = threading.Lock()

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_REPLY_BYTES + 1)
                if not line or len(line) > MAX_REPLY_BYTES:
                    break
                try:
                    reply = json.loads(line)
                except (ValueError, RecursionError):
                    break
                self.replies.put_nowait(reply)
        except (OSError, ValueError, queue.Full):
            pass
        finally:
            try:
                self.replies.put_nowait({"error": True})
            except queue.Full:
                pass

    def _receive(self):
        try:
            reply = self.replies.get(timeout=120)
        except queue.Empty as exc:
            self.close()
            raise HomeError("silero_timeout") from exc
        if not isinstance(reply, dict) or "error" in reply:
            raise HomeError("silero_worker_failed")
        return reply

    def load(self):
        if not self.python.is_file() or not self.model.is_file():
            raise HomeError("silero_runtime_missing")
        if hashlib.sha256(self.model.read_bytes()).hexdigest() != MODEL_SHA256:
            raise HomeError("silero_model_changed")
        # No Bridge/OpenAI keys or user context are inherited by this TTS worker.
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LOCALAPPDATA"}
        }
        env.update(
            PYTHONIOENCODING="utf-8",
            PYTHONDONTWRITEBYTECODE="1",
            CUDA_VISIBLE_DEVICES="",
            OMP_NUM_THREADS="2",
            MKL_NUM_THREADS="2",
        )
        # One worker protocol for standalone and unified styles (text + SSML).
        worker = Path(__file__).resolve().parents[1] / "martin_ai/silero_worker.py"
        self.process = subprocess.Popen(  # nosec B603
            [
                str(self.python),
                "-I",
                "-u",
                str(worker),
                str(self.model),
                MODEL_SHA256,
                self.speaker,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=self.model.parent,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.reader = threading.Thread(
            target=self._read, name="silero-replies", daemon=True
        )
        self.reader.start()
        try:
            if self._receive() != {"ready": True}:
                raise HomeError("silero_worker_failed")
        except Exception:
            self.close()
            raise

    def synthesize(self, text, language):
        if (
            language != "ru"
            or not isinstance(text, str)
            or not text.strip()
            or len(text) > 4000
        ):
            raise HomeError("silero_invalid_text")
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                raise HomeError("silero_worker_failed")
            self.process.stdin.write(
                json.dumps(synthesis_request(text, self.profile), ensure_ascii=True)
                + "\n"
            )
            self.process.stdin.flush()
            return decode_audio(self._receive())

    def warmup(self):
        """Prime lazy inference before readiness; discard PCM, never play it."""
        self.synthesize("Проверка задержки. Я готов продолжать разговор.", "ru")

    def close(self):
        process = self.process
        if process is None:
            return
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.terminate()  # Owned TTS child only.
            process.wait(timeout=5)
        if self.reader is not None:
            self.reader.join(timeout=2)
        process.stdout.close()
