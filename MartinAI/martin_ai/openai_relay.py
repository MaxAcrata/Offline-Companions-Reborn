"""Explicit opt-in loopback adapter for pinned Chasm; no key reaches Chasm."""

from __future__ import annotations

import contextlib
import http.client
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .chasm_memory_policy import HomeError
from .client import _reject_constant, _strict_object

MAX_BYTES = 1024 * 1024
MAX_INPUT_CHARS = 64000


def request_body(raw, model, protected=()):
    if not isinstance(raw, dict) or raw.get("tools") or raw.get("functions"):
        raise HomeError("openai_payload_denied")
    messages = raw.get("messages")
    if not isinstance(messages, list) or not 1 <= len(messages) <= 256:
        raise HomeError("openai_payload_denied")
    cleaned = []
    total = 0
    for item in messages:
        if (
            not isinstance(item, dict)
            or item.get("role") not in {"system", "developer", "user", "assistant"}
            or not isinstance(item.get("content"), str)
            or item.get("tool_calls")
            or item.get("function_call")
        ):
            raise HomeError("openai_payload_denied")
        text = item["content"]
        total += len(text)
        if total > MAX_INPUT_CHARS or any(key and key in text for key in protected):
            raise HomeError("openai_payload_denied")
        cleaned.append({"role": item["role"], "content": text})
    limit = raw.get("max_tokens", 384)
    if type(limit) is not int or not 1 <= limit <= 4096:
        raise HomeError("openai_payload_denied")
    body = {
        "model": model,
        "messages": cleaned,
        "max_completion_tokens": limit,
        "stream": False,
        "store": False,
    }
    formatting = raw.get("response_format")
    if formatting is not None:
        if not isinstance(formatting, dict) or formatting.get("type") not in {
            "json_object",
            "json_schema",
            "text",
        }:
            raise HomeError("openai_payload_denied")
        # JSON schema is data, never an executable action/tool definition.
        body["response_format"] = formatting
    serialized = json.dumps(body, ensure_ascii=False, allow_nan=False)
    if any(key and key in serialized for key in protected):
        raise HomeError("openai_payload_denied")
    return body


def complete(body, key, connection_factory=None):
    factory = (
        http.client.HTTPSConnection
        if connection_factory is None
        else connection_factory
    )
    connection = factory("api.openai.com", timeout=90)
    try:
        connection.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8"),
            {"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            code = {
                401: "openai_auth_failed",
                403: "openai_access_denied",
                404: "openai_model_unavailable",
                429: "openai_rate_or_quota",
            }.get(response.status, "openai_service_error")
            raise HomeError(code)
        if (
            response.getheader("Content-Type", "").split(";")[0].strip().lower()
            != "application/json"
        ):
            raise HomeError("openai_protocol_error")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HomeError("openai_protocol_error")
        value = json.loads(
            data, object_pairs_hook=_strict_object, parse_constant=_reject_constant
        )
        choice = value["choices"][0]
        message = choice["message"]
        text = message["content"]
        if (
            not isinstance(text, str)
            or message.get("role") != "assistant"
            or not text.strip()
            or len(text) > 16000
            or key in text
            or message.get("tool_calls")
            or message.get("function_call")
            or choice.get("finish_reason") in {"length", "content_filter", "tool_calls"}
        ):
            raise HomeError("openai_invalid_reply")
        # Forward only text; never echo headers, request IDs, upstream errors or tools.
        return {
            "id": "martin-openai",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
        }
    except (OSError, http.client.HTTPException):
        raise HomeError("openai_network_error_no_retry") from None
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        raise HomeError("openai_protocol_error") from None
    finally:
        connection.close()


class OpenAIRelay:
    def __init__(
        self, port, model, key, *, protected=(), on_error=None, requester=complete
    ):
        self.model, self._key = model, key
        self.protected = (key, *protected)
        self.on_error, self.requester = on_error, requester
        self.prefix = "/" + secrets.token_urlsafe(32)
        self.busy = threading.Lock()
        self.closed = threading.Event()
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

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
                        raise HomeError("openai_payload_denied")
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= size <= MAX_BYTES:
                        raise HomeError("openai_payload_denied")
                    raw = json.loads(
                        self.rfile.read(size),
                        object_pairs_hook=_strict_object,
                        parse_constant=_reject_constant,
                    )
                    body = request_body(raw, relay.model, relay.protected)
                    if body["max_completion_tokens"] == 1:
                        # Local llama warmup is not a user request; never bill it.
                        value = {
                            "choices": [
                                {
                                    "message": {"role": "assistant", "content": ""},
                                    "finish_reason": "stop",
                                }
                            ]
                        }
                    else:
                        value = relay.requester(body, relay._key)
                    if any(
                        secret and secret in json.dumps(value)
                        for secret in relay.protected
                    ):
                        raise HomeError("openai_invalid_reply")
                    if relay.closed.is_set():
                        return
                    if raw.get("stream") is True:
                        text = value["choices"][0]["message"]["content"]
                        chunk = {
                            "id": "martin-openai",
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
                            "id": "martin-openai",
                            "object": "chat.completion.chunk",
                            "choices": [
                                {"index": 0, "delta": {}, "finish_reason": "stop"}
                            ],
                        }
                        data = (
                            "data: "
                            + json.dumps(chunk, ensure_ascii=False)
                            + "\n\ndata: "
                            + json.dumps(end)
                            + "\n\ndata: [DONE]\n\n"
                        ).encode("utf-8")
                        self.reply(200, data, content_type="text/event-stream")
                    else:
                        self.reply(200, value)
                except HomeError as error:
                    if relay.on_error is not None:
                        relay.on_error(str(error))
                    self.reply(502, {"error": str(error)})
                except (OSError, ValueError, TypeError, KeyError, RecursionError):
                    with contextlib.suppress(OSError):
                        self.reply(400, {"error": "openai_payload_denied"})
                finally:
                    relay.busy.release()

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 4

            def handle_error(self, request, client_address):
                pass  # No tracebacks containing prompts or credentials.

        self.server = Server(("127.0.0.1", port), Handler)
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}" + self.prefix
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.closed.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self._key = ""
        self.protected = ()
