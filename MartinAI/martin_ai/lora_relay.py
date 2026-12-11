"""Loopback OpenAI-compatible endpoint in front of the offline LoRA engine.

Chasm (the pinned desktop dialogue runtime) talks to an OpenAI-shaped HTTP
endpoint. For the local GGUF engine that endpoint is ``llama-server``; for the
"Qwen3.5-4B + Martin LoRA" profile this relay plays the same role, while the
weights are served in-process by :mod:`martin_ai.lora_engine`.

Only loopback is used, one request at a time, request shapes are validated with
the same rules as the cloud relay, and nothing about a prompt is logged.
"""

from __future__ import annotations

import contextlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .client import _reject_constant, _strict_object
from .lora_engine import PROFILE_LABEL, LoraRuntime, default_profile
from .openai_relay import MAX_BYTES, request_body
from .state_policy import HomeError


class LoRARelay:
    """Serve ``/v1/chat/completions`` from an already loaded adapted model."""

    def __init__(
        self,
        port: int,
        runtime: LoraRuntime,
        *,
        model_id: str = PROFILE_LABEL,
        on_error=None,
    ) -> None:
        self.runtime = runtime
        self.model = model_id
        self.on_error = on_error
        self.prefix = "/" + secrets.token_urlsafe(32)
        self.busy = threading.Lock()
        self.closed = threading.Event()
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # no request lines: prompts must never reach a log

            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def reply(self, status, value, *, content_type="application/json"):
                data = (
                    value
                    if isinstance(value, bytes)
                    else json.dumps(value, ensure_ascii=False).encode("utf-8")
                )
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == relay.prefix + "/health":
                    self.reply(200, {"status": "ok"})
                elif self.path == relay.prefix + "/v1/models":
                    self.reply(200, {"data": [{"id": relay.model, "object": "model"}]})
                else:
                    self.reply(404, {"error": "route_denied"})

            def do_POST(self):
                if (
                    self.path != relay.prefix + "/v1/chat/completions"
                    or relay.closed.is_set()
                ):
                    self.reply(404, {"error": "route_denied"})
                    return
                if not relay.busy.acquire(blocking=False):
                    self.reply(503, {"error": "request_in_progress"})
                    return
                try:
                    if self.headers.get("Transfer-Encoding"):
                        raise HomeError("lora_payload_denied")
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= size <= MAX_BYTES:
                        raise HomeError("lora_payload_denied")
                    raw = json.loads(
                        self.rfile.read(size),
                        object_pairs_hook=_strict_object,
                        parse_constant=_reject_constant,
                    )
                    try:
                        body = request_body(raw, relay.model)
                    except HomeError:
                        raise HomeError("lora_payload_denied") from None
                    text = relay.generate(body)
                    if relay.closed.is_set():
                        return
                    if raw.get("stream") is True:
                        self.reply(
                            200,
                            _stream_payload(text),
                            content_type="text/event-stream",
                        )
                    else:
                        self.reply(200, _completion_payload(text))
                except HomeError as error:
                    if relay.on_error is not None:
                        relay.on_error(str(error))
                    with contextlib.suppress(OSError):
                        self.reply(502, {"error": str(error)})
                except (OSError, ValueError, TypeError, KeyError, RecursionError):
                    with contextlib.suppress(OSError):
                        self.reply(400, {"error": "lora_payload_denied"})
                finally:
                    relay.busy.release()

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 4

            def handle_error(self, request, client_address):
                pass  # no tracebacks that could contain prompts

        self.server = Server(("127.0.0.1", port), Handler)
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}" + self.prefix
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def generate(self, body: dict) -> str:
        messages = [
            {"role": str(item["role"]), "content": str(item["content"])}
            for item in body.get("messages") or []
        ]
        limit = int(body.get("max_completion_tokens") or 320)
        if limit <= 1:
            # Warm-up probe of the dialogue runtime: never generate, never bill.
            return ""
        return self.runtime.chat(messages, max_tokens=min(limit, 1024))

    def __enter__(self) -> LoRARelay:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.closed.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _completion_payload(text: str) -> dict:
    return {
        "id": "martin-lora",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
    }


def _stream_payload(text: str) -> bytes:
    chunk = {
        "id": "martin-lora",
        "object": "chat.completion.chunk",
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": text},
                "finish_reason": None,
            }
        ],
    }
    end = {
        "id": "martin-lora",
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    return (
        "data: "
        + json.dumps(chunk, ensure_ascii=False)
        + "\n\ndata: "
        + json.dumps(end, ensure_ascii=False)
        + "\n\ndata: [DONE]\n\n"
    ).encode("utf-8")


def build(port: int, *, loader=None, on_error=None) -> LoRARelay:
    """Load the configured profile and wrap it into a relay on ``port``."""
    from .lora_engine import load_engine

    runtime = load_engine(default_profile(), loader=loader)
    return LoRARelay(port, runtime, on_error=on_error)
