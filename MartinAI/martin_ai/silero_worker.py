"""Isolated Silero CPU worker. Fixed trusted model; bounded JSON/PCM, no downloads."""

import base64
import contextlib
import hashlib
import json
import sys

MAX_INPUT = 32768
MAX_SAMPLES = 48000 * 180


def emit(data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


def run(model_path, expected, speaker="aidar"):
    from pathlib import Path

    if speaker not in {"aidar", "xenia"}:
        raise ValueError("invalid_speaker")
    if hashlib.sha256(Path(model_path).read_bytes()).hexdigest() != expected:
        raise ValueError("model_integrity")
    # PackageImporter executes the explicitly approved, SHA-pinned upstream model.
    with contextlib.redirect_stdout(sys.stderr):
        import torch

        torch.set_num_threads(2)
        model = torch.package.PackageImporter(model_path).load_pickle(
            "tts_models", "model"
        )
        model.to(torch.device("cpu"))
    emit({"ready": True})
    while True:
        line = sys.stdin.readline(MAX_INPUT + 1)
        if not line:
            return
        if len(line) > MAX_INPUT:
            return
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or len(request) != 1:
                raise ValueError("invalid_request")
            key = next(iter(request))
            text = request[key]
            if (
                key not in {"text", "ssml_text"}
                or not isinstance(text, str)
                or not text.strip()
                or len(text) > (4000 if key == "text" else 24000)
            ):
                raise ValueError("invalid_text")
            with contextlib.redirect_stdout(sys.stderr), torch.inference_mode():
                audio = model.apply_tts(
                    **{key: text},
                    speaker=speaker,
                    sample_rate=48000,
                    put_accent=True,
                    put_yo=True,
                )
                audio = audio.detach().cpu().flatten()
                if (
                    not 0 < audio.numel() <= MAX_SAMPLES
                    or not torch.isfinite(audio).all()
                ):
                    raise ValueError("invalid_audio")
                pcm = (
                    (audio.clamp(-1, 1) * 32767)
                    .to(torch.int16)
                    .numpy()
                    .astype("<i2")
                    .tobytes()
                )
            emit({"pcm": base64.b64encode(pcm).decode("ascii"), "samplerate": 48000})
        except Exception:
            emit({"error": True})  # No transcript or exception text.


def main():
    try:
        run(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else "aidar")
    except Exception:
        emit({"error": True})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
