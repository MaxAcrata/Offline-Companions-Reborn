"""Local offline comparison; no game requests, no transcript or secret in JSON."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import statistics
import time
from pathlib import Path
from unittest.mock import patch

from martin_ai.text_commands import parse_text_command

from martin_voice.gui_process import BASE_DIR
from martin_voice.speech.transcriber import SpeechTranscriber

SAMPLES = [
    "rec_20261108_150402_828672_0001.wav",
    "rec_20261108_150443_805137_0002.wav",
    "rec_20261108_150522_974877_0003.wav",
    "rec_20261108_143612_442638_0006.wav",
]


def run(russian=False):
    from martin_voice.command_dispatch import CommandDispatcher

    tr = SpeechTranscriber(
        download_root=BASE_DIR / "models/whisper",
        local_files_only=True,
        **({"language": "ru"} if russian else {}),
    )
    loaded = time.perf_counter()
    tr.load()
    load_s = time.perf_counter() - loaded
    tr.transcribe(BASE_DIR / "recordings" / SAMPLES[0])
    rows = []
    for _ in range(3):
        for name in SAMPLES:
            result = tr.transcribe(BASE_DIR / "recordings" / name)
            start = time.perf_counter()
            try:
                command = parse_text_command(result.text)
            except Exception:
                command = None
            rows.append(
                dict(
                    wav=name,
                    language=result.language,
                    command=command,
                    audio_s=result.duration_s,
                    stt_s=result.processing_s,
                    route_s=time.perf_counter() - start,
                )
            )
    posts = []

    class Client:
        def __init__(self, *a, **k):
            pass

        def command(self, command):
            time.sleep(0.02)
            posts.append(time.perf_counter())
            return {
                "command_id": str(len(posts)),
                "status": "observing",
                "execution_verified": False,
            }

        def get_command(self, *a, **k):
            time.sleep(0.5)
            return {
                "status": "completed",
                "terminal": {"reason": "observation_window_expired"},
                "execution_verified": False,
            }

        def wait_for_command(self, *a, **k):
            return self.get_command()

    with (
        patch("martin_voice.command_dispatch.BridgeClient", Client),
        patch.dict("os.environ", {"MARTINBRIDGE_TOKEN": "test-only"}),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        dispatcher = CommandDispatcher()
        dispatcher.start()
        start = time.perf_counter()
        dispatcher.submit("Мартин, за мной")
        dispatcher.submit("Мартин, руби дерево")
        deadline = start + 5
        while len(posts) < 2 and time.perf_counter() < deadline:
            time.sleep(0.005)
        dispatcher.close()
    assert len(posts) == 2
    return dict(
        model="small/cpu/int8",
        language="ru" if russian else "auto",
        quality_note="unlabelled archived WAVs; recognition rate is not accuracy",
        load_s=load_s,
        rows=rows,
        median_stt_s=statistics.median(r["stt_s"] for r in rows),
        median_route_s=statistics.median(r["route_s"] for r in rows),
        controlled_transport=dict(
            submit_delay_s=0.02,
            observation_delay_s=0.5,
            first_post_s=posts[0] - start,
            second_post_s=posts[1] - start,
            post_gap_s=posts[1] - posts[0],
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--russian", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(run(args.russian), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Offline benchmark saved; no HTTP/game action")
