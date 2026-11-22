"""A14.4 offline compute baseline: no microphone, playback, LLM or game POST.

Only approved runtime sources/models are used. Per-sample results belong in the
ignored .a14-latency directory; never export source WAV names or recognized text.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import platform
import sys
import time
import uuid
import wave
from pathlib import Path

from .character_launcher import bridge_credentials, verify_combat
from .client import BridgeClient
from .latency_stats import summarize_stages

PROJECT = Path(__file__).resolve().parents[1]
TEXT = "Проверка задержки. Я готов продолжать разговор."


def select_wavs(directory, count):
    root = Path(directory).resolve()
    valid = []
    for path in sorted(
        root.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        if path.is_symlink() or path.resolve().parent != root:
            continue
        try:
            with wave.open(str(path), "rb") as wav:
                duration = wav.getnframes() / wav.getframerate()
                correct = (
                    wav.getframerate(),
                    wav.getnchannels(),
                    wav.getsampwidth(),
                    wav.getcomptype(),
                ) == (16000, 1, 2, "NONE")
            if correct and 0.3 <= duration <= 30:
                valid.append(path)
        except (OSError, wave.Error, ZeroDivisionError, EOFError):
            continue
        if len(valid) == count:
            return valid
    raise ValueError("insufficient_valid_local_wavs")


def measure(samples, stage, action, **metadata):
    started = time.perf_counter()
    try:
        value = action()
    except Exception as error:
        samples.append(
            dict(
                stage=stage,
                outcome="error",
                elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
                error_type=type(error).__name__,
                **metadata,
            )
        )
        raise
    samples.append(
        dict(
            stage=stage,
            outcome="ok",
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
            **metadata,
        )
    )
    return value


def stt_baseline(runtime, wav_dir, count, samples):
    paths = select_wavs(wav_dir, count)
    corpus = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
    measure(
        samples, "stt_native_import", lambda: importlib.import_module("faster_whisper")
    )
    sys.path.insert(0, str(runtime / "MartinVoice"))
    from martin_voice.speech.transcriber import SpeechTranscriber

    decoder = SpeechTranscriber(
        download_root=runtime / "MartinVoice/models/whisper",
        local_files_only=True,
        language="ru",
    )
    measure(samples, "stt_model_load", decoder.load)
    measure(samples, "stt_first_inference", lambda: decoder.transcribe(paths[0]))
    for index, path in enumerate(paths):
        result = measure(
            samples,
            "stt_warm",
            lambda path=path: decoder.transcribe(path),
            sample=index,
        )
        samples[-1].update(
            audio_s=round(result.duration_s, 3),
            decoder_ms=round(result.processing_s * 1000, 3),
            empty=result.empty,
            language=result.language,
        )
    return corpus


def tts_baseline(runtime, asset_project, mode, count, samples, prewarm=False):
    if mode == "piper":
        sys.path.insert(0, str(runtime / "MartinVoice"))
        from martin_voice.tts.piper_synth import PiperSynthesizer

        lock = json.loads(
            (PROJECT / "chasm/A12_ASSETS_LOCK.json").read_text(encoding="utf-8")
        )
        for relative, expected in lock.items():
            if (
                "/piper/" in relative
                and hashlib.sha256((runtime / relative).read_bytes()).hexdigest()
                != expected
            ):
                raise ValueError("piper_asset_hash_mismatch")
        synth = PiperSynthesizer(
            runtime / "MartinVoice/models/piper", "ru_RU-irina-medium", "", 1.0
        )
    else:
        from martin_live.silero import SileroSynthesizer

        synth = SileroSynthesizer(
            asset_project,
            speaker="aidar" if mode == "silero" else "xenia",
            profile="neutral",
        )
    if prewarm:
        from martin_live.voice_worker import Backend

        synth = Backend(synth)
    try:
        measure(samples, "tts_model_load", synth.load)
        measure(samples, "tts_first_synthesis", lambda: synth.synthesize(TEXT, "ru"))
        for index in range(count):
            audio = measure(
                samples, "tts_warm", lambda: synth.synthesize(TEXT, "ru"), sample=index
            )
            samples[-1]["audio_s"] = round(
                len(audio.pcm) / audio.samplerate / audio.channels / audio.sampwidth, 3
            )
    finally:
        close = getattr(synth, "close", None)
        if close is not None:
            close()


def bridge_baseline(cfg, count, samples):
    token, port = bridge_credentials(cfg)
    client = BridgeClient(token, port=port, timeout=2)
    for index in range(count):
        measure(samples, "bridge_health", client.health, sample=index)
        measure(samples, "bridge_state", client.state, sample=index)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--wav-dir", type=Path)
    parser.add_argument("--asset-project", type=Path)
    parser.add_argument(
        "--tts", choices=["piper", "silero", "silero_xenia"], default="silero"
    )
    parser.add_argument("--bridge-cfg", type=Path)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument(
        "--stages", choices=["all", "stt", "tts", "bridge"], default="all"
    )
    parser.add_argument(
        "--condition",
        choices=["idle", "game_running", "uncontrolled"],
        default="uncontrolled",
    )
    parser.add_argument("--prewarm", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 20 <= args.count <= 100:
        parser.error("count must be 20..100")
    if args.output.exists():
        parser.error("output exists; refusing overwrite")
    needed = {"all": ["stt", "tts", "bridge"]}.get(args.stages, [args.stages])
    if any(
        {"stt": args.wav_dir, "tts": args.asset_project, "bridge": args.bridge_cfg}[s]
        is None
        for s in needed
    ):
        parser.error("selected stages need their input paths")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    runtime = args.runtime.resolve()
    verify_combat(PROJECT, runtime)
    run = {
        "schema_version": 1,
        "run_id": uuid.uuid4().hex,
        "status": "running",
        "python": platform.python_version(),
        "count": args.count,
        "condition": args.condition,
        "stt": "small/cpu/int8/ru",
        "tts": args.tts,
        "tts_profile": "neutral",
        "prewarm": args.prewarm,
        "tts_text_sha256": hashlib.sha256(TEXT.encode()).hexdigest(),
        "scope": (
            "offline compute and local read-only HTTP; excludes capture, "
            "playback, LLM and end-to-end latency"
        ),
        "samples": [],
    }
    exit_code = 0
    try:
        if "stt" in needed:
            run["corpus_sha256"] = stt_baseline(
                runtime, args.wav_dir, args.count, run["samples"]
            )
        if "tts" in needed:
            tts_baseline(
                runtime,
                args.asset_project.resolve(),
                args.tts,
                args.count,
                run["samples"],
                prewarm=args.prewarm,
            )
        if "bridge" in needed:
            bridge_baseline(args.bridge_cfg, args.count, run["samples"])
        run["status"] = "completed"
    except Exception as error:
        run["status"], run["error_type"] = "failed", type(error).__name__
        exit_code = 1
    run["summary"] = summarize_stages(run["samples"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(run, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")
    print(
        json.dumps(
            {"status": run["status"], "summary": run["summary"]}, ensure_ascii=False
        )
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
