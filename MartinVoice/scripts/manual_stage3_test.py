# -*- coding: utf-8 -*-
"""Ручной тест Stage 3: локальный LLM-HTTP-мок + реальный Piper + воспроизведение.

Запуск:
    $env:PYTHONPATH="...MartinVoice"; .\\.venv\\Scripts\\python.exe scripts\\manual_stage3_test.py
"""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from martin_voice.audio_output import WavPlayer  # noqa: E402
from martin_voice.llm.client import OpenAiChatClient  # noqa: E402
from martin_voice.reply import ReplyError, ReplyResult, ReplyWorker  # noqa: E402
from martin_voice.speech.transcriber import TranscriptionResult  # noqa: E402
from martin_voice.tts.piper_synth import PiperSynthesizer  # noqa: E402

REPLY_TEXT = "Привет! Я Мартин, тебя отлично слышно."


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        assert self.path == "/v1/chat/completions", self.path
        assert body.get("model")
        resp = json.dumps(
            {
                "choices": [
                    {"message": {"content": REPLY_TEXT}},
                ]
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, *args):  # тихо
        pass


def main() -> int:
    print("=== Stage 3 manual test ===")
    results: list = []

    # 1. TTS load (real piper)
    tts = PiperSynthesizer(
        model_dir=BASE / "models" / "piper",
        voice="ru_RU-irina-medium",
        voice_en="en_US-lessac-medium",
        speed=1.0,
    )
    t0 = time.monotonic()
    try:
        tts.load()
    except Exception as exc:
        print(f"FAIL tts load: {exc}")
        return 1
    print(f"TTS load: {time.monotonic() - t0:.2f} s, ready={tts.is_ready}")

    # 2. Standalone synthesize + params check (У2)
    audio = tts.synthesize("Проверка синтеза речи.", "ru")
    print(
        f"Synthesize RU: rate={audio.samplerate} ch={audio.channels} "
        f"width={audio.sampwidth} dur={audio.seconds:.2f}s"
    )
    assert audio.samplerate > 0
    audio_en = tts.synthesize("This is an English test.", "en")
    print(f"Synthesize EN: rate={audio_en.samplerate} dur={audio_en.seconds:.2f}s")

    # 3. Direct playback (real speakers)
    player = WavPlayer()
    print("Playback RU test phrase...")
    player.play_blocking(
        audio.pcm,
        samplerate=audio.samplerate,
        channels=audio.channels,
        sampwidth=audio.sampwidth,
    )

    # 4. Local OpenAI-compatible mock server [У3 endpoint]
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{port}"
    print(f"Mock LLM endpoint: {base_url}/v1/chat/completions")

    backend = OpenAiChatClient(
        base_url=base_url,
        model="manual-test",
        api_key="test-key",
        timeout_s=10.0,
    )
    assert backend.is_configured
    print(f"endpoint() = {backend._endpoint()}")

    # 5. Full chain via ReplyWorker
    worker = ReplyWorker(
        backend=backend,
        tts=tts,
        player=player,
        on_result=results.append,
    )
    worker.start()
    stt = TranscriptionResult(
        path=BASE / "recordings" / "manual_stage3.wav",
        text="привет, как дела?",
        language="ru",
        duration_s=2.0,
        processing_s=0.5,
        empty=False,
    )
    t0 = time.monotonic()
    assert worker.submit(stt)
    deadline = time.monotonic() + 60
    while not results and time.monotonic() < deadline:
        time.sleep(0.05)
    total = time.monotonic() - t0
    if not results:
        print("FAIL: no reply result")
        worker.shutdown(timeout=5)
        return 1
    r = results[0]
    if isinstance(r, ReplyError):
        print(f"FAIL reply: {r}")
        worker.shutdown(timeout=5)
        return 1
    print(
        f"Full chain OK: total={total:.2f}s llm={r.llm_s:.2f}s tts={r.tts_s:.2f}s "
        f"play={r.play_s:.2f}s"
    )
    print(f"LLM text: {r.reply_text}")
    assert r.reply_text == REPLY_TEXT

    # 6. Cancel on "new PTT" [У4]
    results.clear()
    stt2 = TranscriptionResult(
        path=BASE / "recordings" / "manual_stage3_2.wav",
        text="вторая фраза",
        language="ru",
        duration_s=1.0,
        processing_s=0.3,
        empty=False,
    )
    worker.submit(stt2)
    time.sleep(0.02)
    t0 = time.monotonic()
    worker.cancel_pending()
    cancel_ms = (time.monotonic() - t0) * 1000
    print(f"cancel_pending: {cancel_ms:.1f} ms")
    assert cancel_ms < 50
    time.sleep(0.5)
    print(f"results after cancel: {len(results)} (0 = устаревший ответ отменён)")

    # 7. shutdown honesty
    report = worker.shutdown(timeout=10)
    print(f"shutdown: stopped={report.thread_stopped} remaining={report.remaining_tasks}")
    assert report.thread_stopped

    server.shutdown()
    print("=== ALL MANUAL CHECKS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
