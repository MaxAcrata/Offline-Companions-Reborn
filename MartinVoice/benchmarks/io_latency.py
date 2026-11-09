"""Measure actual loopback HTTP and microphone I/O, never contact the game bridge."""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from martin_ai.client import BridgeClient

from martin_voice import audio_storage, command_dispatch
from martin_voice.gui_process import BASE_DIR, probe_devices

CONTROL = "3fce5ec"


def load_control(relative, name, folder):
    source = subprocess.run(
        ["git", "show", f"{CONTROL}:{relative}"],
        cwd=BASE_DIR.parent,
        capture_output=True,
        check=True,
    ).stdout
    file = folder / f"{name}.py"
    file.write_bytes(source)
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run(baseline=False, capture=False):
    with tempfile.TemporaryDirectory(prefix="martin-ru-io-") as name:
        folder = Path(name).resolve()
        assert folder.parent == Path(tempfile.gettempdir()).resolve()
        dispatch = (
            load_control("MartinVoice/martin_voice/command_dispatch.py", "old_dispatch", folder)
            if baseline
            else command_dispatch
        )
        storage = (
            load_control("MartinVoice/martin_voice/audio_storage.py", "old_audio", folder)
            if baseline
            else audio_storage
        )
        posts = []
        reads = []
        http = []
        receipts = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def respond(self, body, status=200):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                index = len(posts) + 1
                cid = f"abc123-{index}"
                posts.append(time.perf_counter())
                receipts[cid] = dict(
                    api_version="1",
                    command_id=cid,
                    command=body["command"],
                    status="observing",
                    session_epoch=3,
                    invocation="called",
                    execution_verified=False,
                    observation=None,
                    terminal=None,
                )
                time.sleep(0.02)
                self.respond(receipts[cid], 202)

            def do_GET(self):
                if self.path == "/v1/health":
                    self.respond(
                        dict(
                            api_version="1",
                            transport="ready",
                            game_session="active",
                            session_epoch=3,
                            world_uid="42",
                        )
                    )
                else:
                    time.sleep(0.5)
                    row = dict(receipts[self.path.rsplit("/", 1)[-1]])
                    row.update(
                        status="completed",
                        terminal=dict(
                            verdict="not_confirmed",
                            reason="mode_confirmed"
                            if row["command"] == "gather_wood"
                            else "observation_window_expired",
                        ),
                    )
                    self.respond(row)
                    reads.append(time.perf_counter())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        class MeteredClient(BridgeClient):
            def _request(self, method, *args, **kwargs):
                started = time.perf_counter()
                try:
                    return super()._request(method, *args, **kwargs)
                finally:
                    if method == "POST":
                        http.append((time.perf_counter() - started) * 1000)

        try:
            with (
                patch.object(dispatch, "BridgeClient", MeteredClient),
                patch.dict(os.environ, {"MARTINBRIDGE_TOKEN": "ab" * 32}),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                d = dispatch.CommandDispatcher(port=server.server_port)
                d.start()
                started = time.perf_counter()
                d.submit("Мартин, за мной")
                d.submit("Мартин, руби дерево")
                deadline = started + 8
                while len(reads) < 2 and time.perf_counter() < deadline:
                    time.sleep(0.005)
                d.close()
            assert len(posts) == 2 and len(reads) == 2
            result = dict(
                kind="real isolated loopback HTTP; synthetic 20ms POST/500ms observation; not game",
                baseline=baseline,
                post_http_ms=http,
                second_post_ms=(posts[1] - started) * 1000,
                post_gap_ms=(posts[1] - posts[0]) * 1000,
                terminal_received_ms=[(t - started) * 1000 for t in reads],
            )
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join()
        if capture:
            choices = [
                d
                for d in probe_devices()
                if "MAJOR III" in d.name and d.hostapi == "MME" and d.supports_target_format
            ]
            assert choices, "MAJOR III/MME is unavailable"
            recorder = storage.WavRecorder(
                device=choices[0].index,
                samplerate=16000,
                channels=1,
                out_dir=folder / "recordings",
                tail_ms=120,
                max_duration_s=60,
            )
            start = time.perf_counter()
            recorder.prepare()
            prepare = (time.perf_counter() - start) * 1000
            rows = []
            try:
                for _ in range(3):
                    start = time.perf_counter()
                    recorder.start()
                    start_ms = (time.perf_counter() - start) * 1000
                    time.sleep(1.2)
                    start = time.perf_counter()
                    wav = recorder.stop()
                    stop_ms = (time.perf_counter() - start) * 1000
                    import wave

                    with wave.open(str(wav), "rb") as audio:
                        frames = audio.getnframes()
                    rows.append(dict(start_ms=start_ms, finalize_ms=stop_ms, frames=frames))
            finally:
                recorder.close()
            result["capture"] = dict(
                device="MAJOR III/MME", prepare_ms=prepare, tail_ms=120, rows=rows
            )
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(run(args.baseline, args.capture), indent=2), encoding="utf-8")
    print("I/O benchmark saved; only isolated loopback HTTP and optional local capture")
