"""A8 local speech for confirmed dialogue answers; no microphone or game writes."""

from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import logging
import math
import os
import re
import sys
import threading
import time
from pathlib import Path

from .chasm_facts import reject_known_secrets
from .chasm_memory_policy import HomeError, bound, read_json
from .chasm_memory_store import atomic_json
from .persona_speech import spoken_for_display
from .ui_state import ERRORS as SAFE_ERROR_CODES

VOICE = "ru_RU-irina-medium"
MODEL_HASHES = {
    "ru_RU-irina-medium.onnx": (
        "8ff38212d23da300bbe3705c645e6e5b9475f0bfde01558eb17813e22acaaaaa"
    ),
    "ru_RU-irina-medium.onnx.json": (
        "c2ec28bb38e2b59e93b959b3e40348c1afebbd272f30fed5d41205d08e98a9d7"
    ),
}


def safe_error_label(error):
    """Allowlisted diagnostic code only; never exception bodies or credentials."""
    stage = getattr(error, "stage", "")
    if stage in {"play-open", "play-write", "tts-load", "tts-synth"}:
        return stage
    if isinstance(error, HomeError) and str(error) in SAFE_ERROR_CODES:
        return str(error)
    return "unknown"


def speech_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise HomeError("speech_text_invalid_or_too_long")
    reject_known_secrets(text)
    # Do not read code blocks, URLs or Markdown punctuation aloud.
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[*_`#]", "", text)
    text = " ".join(text.split())
    if not text:
        raise HomeError("speech_text_empty")
    return text


def speech_settings(path):
    defaults = {
        "schema_version": 1,
        "enabled": True,
        "speed": 1.0,
        "output_device": None,
    }
    data = read_json(path) if path.exists() else defaults
    if (
        set(data) != set(defaults)
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or type(data["enabled"]) is not bool
        or type(data["speed"]) not in (int, float)
        or not math.isfinite(data["speed"])
        or not 0.5 <= data["speed"] <= 2.0
        or (
            data["output_device"] is not None
            and (type(data["output_device"]) is not int or data["output_device"] < 0)
        )
    ):
        raise HomeError("invalid_speech_settings")
    if not path.exists():
        atomic_json(path, data)
    return data


def load_module(name, path):
    # Only callers with verified fixed paths may load external approved modules.
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    logging.getLogger(name).addHandler(logging.NullHandler())
    logging.getLogger(name).propagate = False
    spec.loader.exec_module(module)
    return module


def build_backend(project, combat, settings):
    from .character_launcher import verify_combat

    verify_combat(project, combat)
    from . import speech_engine

    mode = speech_engine.load(project)["mode"]
    if mode in speech_engine.SILERO_SPEAKERS:
        player_module = load_module(
            "_a8_output", combat / "MartinVoice/martin_voice/audio_output.py"
        )
        synth = speech_engine.SileroSynthesizer(
            project, speaker=speech_engine.SILERO_SPEAKERS[mode]
        )
        synth.load()
        return synth, player_module.WavPlayer(device=settings["output_device"])
    # Existing COMBAT models may be a junction to the approved shared store.
    # Trust the pinned content, not containment within the source checkout.
    directory = (combat / "MartinVoice/models/piper").resolve()
    for filename, expected in MODEL_HASHES.items():
        path = bound(directory / filename, directory)
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise HomeError("speech_model_missing_or_changed")
    synth_module = load_module(
        "_a8_piper", combat / "MartinVoice/martin_voice/tts/piper_synth.py"
    )
    player_module = load_module(
        "_a8_output", combat / "MartinVoice/martin_voice/audio_output.py"
    )
    synth = synth_module.PiperSynthesizer(directory, VOICE, "", settings["speed"])
    synth.load()
    return synth, player_module.WavPlayer(device=settings["output_device"])


def key_reader(ptt_key):
    keys = {
        "ctrl_l": 0xA2,
        "ctrl_r": 0xA3,
        "alt_l": 0xA4,
        "alt_r": 0xA5,
        "shift_l": 0xA0,
        "shift_r": 0xA1,
    }
    if os.name != "nt" or ptt_key not in keys:
        raise HomeError("speech_ptt_key_unsupported")
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.GetAsyncKeyState.argtypes = [ctypes.c_int]
    api.GetAsyncKeyState.restype = ctypes.c_short
    return lambda: bool(api.GetAsyncKeyState(keys[ptt_key]) & 0x8000)


class DialogueSpeech:
    """One synthesis/playback thread and one replaceable answer; no WAV files."""

    def __init__(
        self,
        factory,
        *,
        guard=lambda: True,
        key_down=lambda: False,
        enabled=True,
        save_enabled=None,
        report=print,
        events=None,
        dialogue=None,
    ):
        self.events = events
        self.dialogue = dialogue
        self.factory, self.guard, self.key_down = factory, guard, key_down
        self.enabled, self.save_enabled, self.report = enabled, save_enabled, report
        self._condition = threading.Condition()
        self._closed = threading.Event()
        self._pending = None
        self._active = None
        self._backend = None
        self._backend_lock = threading.Lock()
        self._worker = threading.Thread(target=self._run, name="a8-speech", daemon=True)
        self._watcher = threading.Thread(
            target=self._watch, name="a8-speech-cancel", daemon=True
        )
        self._worker.start()
        self._watcher.start()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def notify(self, stage, reason=None):
        if self.events is not None:
            self.events("speech", stage)
            if reason is not None:
                self.events("speech_reason", reason)

    def cancel(self, reason="input"):
        cancelled = False
        with self._condition:
            if self._active is not None:
                cancelled = not self._active.is_set()
                self._active.set()
            if self._pending is not None:
                cancelled = True
                self._pending[1].set()
            self._pending = None
        if cancelled:
            self.notify("canceled", reason)

    def prepare(self):
        with self._backend_lock:
            if self._backend is None:
                self.notify("loading")
                self._backend = self.factory()
        return self._backend

    def prepare_for_ui(self):
        try:
            self.prepare()
            self.notify("idle")
            return True
        except Exception as error:
            self.enabled = False
            self.notify("error")
            if self.events is not None:
                self.events("speech_enabled", "off")
                self.events("error", "speech_unavailable")
            self.report(
                "A9: подготовка голоса "
                f"[{type(error).__name__}/{safe_error_label(error)}]."
            )
            return False

    def command(self, text):
        if not text.strip().startswith("/speech"):
            return False
        action = text.strip()
        if action not in {"/speech", "/speech on", "/speech off", "/speech stop"}:
            self.report("A8: /speech on | off | stop")
            return True
        self.cancel()
        if action in {"/speech on", "/speech off"}:
            enabled = action == "/speech on"
            if self.save_enabled is not None:
                self.save_enabled(enabled)
            self.enabled = enabled
            if self.events is not None:
                self.events("speech_enabled", "on" if enabled else "off")
            if enabled and self.events is not None:
                self.prepare_for_ui()
            else:
                self.notify("idle" if enabled else "off")
        self.report("A8: озвучивание " + ("включено" if self.enabled else "выключено"))
        return True

    def speak(self, answer):
        if not self.enabled or self._closed.is_set():
            return
        # One shared speech owner: the prepared spoken form of this turn's
        # outcome, or an explicit skip (never legacy display cleanup).
        text = spoken_for_display(
            answer, getattr(self.dialogue, "last_speech_result", None)
        )
        if text is None:
            self.report("A8: ответ не озвучен; текст доступен в консоли.")
            return
        self.cancel()
        with self._condition:
            self._pending = (text, threading.Event())
            self._condition.notify()

    def _watch(self):
        last_check = 0.0
        while not self._closed.wait(0.05):
            with self._condition:
                event = self._active
            if event is None or event.is_set():
                continue
            try:
                if self.key_down():
                    event.set()
                    self.notify("canceled", "ptt")
                now = time.monotonic()
                if now - last_check >= 1:
                    last_check = now
                    if not self.guard():
                        event.set()
                        self.notify("canceled", "session")
            except Exception:
                event.set()  # Fail closed; never expose exception bodies or tokens.
                self.notify("canceled", "session_unavailable")

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._closed.is_set() or self._pending is not None
                )
                if self._closed.is_set():
                    return
                text, cancelled = self._pending
                self._pending = None
                self._active = cancelled
            try:
                if self.key_down() or not self.guard():
                    cancelled.set()
                if not cancelled.is_set():
                    synth, player = self.prepare()
                    started = time.monotonic()
                    self.notify("synthesizing")
                    audio = synth.synthesize(text, "ru")
                    synth_seconds = time.monotonic() - started
                    if not cancelled.is_set() and not self.key_down() and self.guard():
                        started = time.monotonic()
                        self.notify("speaking")
                        player.play_blocking(
                            audio.pcm,
                            audio.samplerate,
                            audio.channels,
                            audio.sampwidth,
                            cancelled=cancelled,
                        )
                        if not cancelled.is_set():
                            self.notify("idle")
                            self.report(
                                f"A8: озвучено; синтез {synth_seconds:.2f} с, "
                                f"вывод {time.monotonic() - started:.2f} с."
                            )
                        else:
                            self.notify("canceled")
                    else:
                        self.notify("canceled")
                else:
                    self.notify("canceled")
            except Exception as error:
                self.notify("error")
                if self.events is not None:
                    self.events("error", "speech_failed")
                code = safe_error_label(error)
                self.report(f"A9: звук [{type(error).__name__}/{code}].")
                self.report(
                    "A8: ошибка озвучивания; текст и память сохранены, повтора нет."
                )
            finally:
                with self._condition:
                    self._active = None

    def close(self):
        self._closed.set()
        self.cancel("close")
        with self._condition:
            self._condition.notify_all()
        self._watcher.join(timeout=3)
        self._worker.join(timeout=5)
        if self._backend is not None:
            close_backend = getattr(self._backend[0], "close", None)
            if close_backend is not None:
                close_backend()
        if self._worker.is_alive():
            self.report("A8: синтез завершается в фоне; воспроизведение отменено.")


def for_dialogue(project: Path, combat: Path, dialogue, *, events=None):
    from .character_launcher import state_root

    path = state_root(project) / "speech-settings.json"
    settings = speech_settings(path)
    cfg = read_json(combat / "MartinVoice/config.json")
    key_down = key_reader(cfg.get("ptt_key", "ctrl_l"))
    epoch = dialogue.load()["epoch"]
    expected = (dialogue.identity.world_uid, epoch, dialogue.identity.companion_id)

    def guard():
        stamp, _ = dialogue.bridge.current()
        return stamp == expected

    def save(enabled):
        settings["enabled"] = enabled
        atomic_json(path, settings)

    from . import speech_engine

    mode = speech_engine.load(project)["mode"]
    print(
        f"Озвучивание: {speech_engine.MODES[mode]}; "
        "/speech on | off | stop. CTRL отменяет речь."
    )
    if events is not None:
        events("speech_enabled", "on" if settings["enabled"] else "off")
        if not settings["enabled"]:
            events("speech", "off")
    speaker = DialogueSpeech(
        lambda: build_backend(project, combat, settings),
        guard=guard,
        key_down=key_down,
        enabled=settings["enabled"],
        save_enabled=save,
        events=events,
        dialogue=dialogue,
    )
    if events is not None and settings["enabled"]:
        speaker.prepare_for_ui()
    return speaker
