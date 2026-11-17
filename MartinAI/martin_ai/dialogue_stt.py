"""Existing PTT/STT in a dialogue-only child; no game credentials or dispatch."""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

from .character_launcher import load_settings, state_root, verify_combat
from .chasm_memory_policy import HomeError, bound
from .stt_quality import RussianTranscriber, load_profile, profile_path

PROJECT = Path(__file__).resolve().parents[1]


def configure(cfg, saved, devices, resolve):
    cfg.device = resolve(saved, devices).index
    cfg.command_enabled = False
    cfg.combat_voice_enabled = False
    cfg.reply_enabled = False
    cfg.tts_enabled = False
    cfg.llm_base_url = ""
    cfg.output_dir = str(state_root(PROJECT) / "dialogue-recordings")
    return cfg


def track_ptt(runtime, emit):
    original = runtime.PttController

    def create(*args, **kwargs):
        callback = kwargs.get("on_event")

        def event(name, payload):
            if name in {"recording_started", "error"}:
                emit(
                    "recording_started"
                    if name == "recording_started"
                    else "recording_error"
                )
            if callback is not None:
                callback(name, payload)

        kwargs["on_event"] = event
        return original(*args, **kwargs)

    runtime.PttController = create


def track_results(runtime, emit):
    original = runtime._on_transcription_result

    def result(value, *args, **kwargs):
        original(value, *args, **kwargs)
        if isinstance(value, runtime.TranscriberError):
            emit("recognition_failed")
        elif value.empty:
            emit("recognition_empty", value.path.name)

    runtime._on_transcription_result = result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    try:
        combat = Path(load_settings(PROJECT)["voice_project"])
        verify_combat(PROJECT, combat)
        directory = bound(combat / "MartinVoice", combat)
        sys.path.insert(0, str(directory))
        from martin_voice.audio_input import list_input_devices
        from martin_voice.gui_devices import resolve

        if args.probe:
            print(
                json.dumps(
                    [asdict(d) for d in list_input_devices(16000, 1)],
                    ensure_ascii=False,
                )
            )
            return 0
        # This process has one control input: selection, followed only by quit/EOF.
        line = sys.stdin.readline(16385)
        if len(line) > 16384:
            raise HomeError("invalid_microphone")
        saved = json.loads(line)
        if not isinstance(saved, dict):
            raise HomeError("invalid_microphone")
        from martin_voice import main as runtime
        from martin_voice.config import load_config

        cfg = configure(
            load_config(directory / "config.json"),
            saved,
            list_input_devices(16000, 1),
            resolve,
        )
        from martin_voice.speech.transcriber import TranscriptionResult, validate_wav
        from martin_voice.voice_events import emit

        original = runtime.SpeechTranscriber
        profile = load_profile(profile_path(PROJECT))
        runtime.SpeechTranscriber = lambda **kwargs: RussianTranscriber(
            original, validate_wav, TranscriptionResult, profile, emit, **kwargs
        )
        track_ptt(runtime, emit)
        track_results(runtime, emit)
        importlib.import_module("faster_whisper")
        if profile == "noise":
            # The installed Silero asset is local; initialize native ONNX on main.
            from faster_whisper.vad import get_vad_model

            get_vad_model()
        logging.basicConfig(level=logging.WARNING)
        return runtime.run_app(cfg, managed=True)
    except (Exception, SystemExit):
        print(
            "[CONTROL] ERROR: STT недоступен. Проверьте микрофон и локальную модель.",
            flush=True,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
