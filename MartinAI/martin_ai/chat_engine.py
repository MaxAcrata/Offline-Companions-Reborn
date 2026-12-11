"""OpenAI-compatible chat transport: fixed loopback or explicit cloud, no retries."""

from __future__ import annotations

import http.client
import json
import math

from .client import _reject_constant, _strict_object
from .state_policy import HomeError

MAX_BYTES = 1024 * 1024
MAX_INPUT_CHARS = 64000
MAX_MESSAGES = 256
MAX_ANSWER_CHARS = 16000
LOCAL_MODEL = "martin-local"
CLOUD_HOST = "api.openai.com"
ROUTE = "/v1/chat/completions"
TEMPLATE_ROUTE = "/apply-template"
TOKENIZE_ROUTE = "/tokenize"
# Conservative Cyrillic ratio for the cloud path, where no tokenizer is available.
ESTIMATE_CHARS_PER_TOKEN = 1.6
_PER_MESSAGE_OVERHEAD = 8
_ROLES = {"system", "user", "assistant"}
_HTTP_ERRORS = {
    401: "openai_auth_failed",
    403: "openai_access_denied",
    404: "openai_model_unavailable",
    429: "openai_rate_or_quota",
}


def request_body(messages, model, max_tokens, protected=()):
    if not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES:
        raise HomeError("chat_payload_denied")
    if type(max_tokens) is not int or not 1 <= max_tokens <= 4096:
        raise HomeError("chat_payload_denied")
    if not isinstance(model, str) or not model:
        raise HomeError("chat_payload_denied")
    cleaned, total = [], 0
    for item in messages:
        if (
            not isinstance(item, dict)
            or set(item) != {"role", "content"}
            or item["role"] not in _ROLES
            or not isinstance(item["content"], str)
            or not item["content"]
        ):
            raise HomeError("chat_payload_denied")
        total += len(item["content"])
        if total > MAX_INPUT_CHARS:
            raise HomeError("chat_payload_denied")
        cleaned.append({"role": item["role"], "content": item["content"]})
    body = {
        "model": model,
        "messages": cleaned,
        "max_tokens": max_tokens,
        "stream": False,
    }
    serialized = json.dumps(body, ensure_ascii=False, allow_nan=False)
    if any(key and key in serialized for key in protected):
        raise HomeError("chat_payload_denied")
    return body


def estimate_tokens(messages) -> int:
    """Upper-ish bound for engines without a tokenizer; never used for admission."""
    chars = 0
    for item in messages:
        chars += len(item["content"]) if isinstance(item, dict) else 0
    return math.ceil(chars / ESTIMATE_CHARS_PER_TOKEN) + _PER_MESSAGE_OVERHEAD * len(
        messages
    )


def _post_json(connection, path, body):
    connection.request(
        "POST",
        path,
        json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    response = connection.getresponse()
    raw = response.read(MAX_BYTES + 1)
    if response.status != 200 or len(raw) > MAX_BYTES:
        return None
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, UnicodeError, RecursionError):
        return None


def local_token_count(port, messages, *, timeout=60, connection_factory=None) -> int:
    """Exact rendered-prompt token count from the local server.

    Returns -1 when the pinned build does not expose /apply-template or
    /tokenize: the caller then falls back to a conservative estimate instead of
    guessing the chat template.
    """
    if type(port) is not int or not 1024 <= port <= 65535:
        raise HomeError("chat_payload_denied")
    factory = connection_factory or http.client.HTTPConnection
    connection = factory("127.0.0.1", port, timeout=timeout)
    try:
        rendered = _post_json(connection, TEMPLATE_ROUTE, {"messages": messages})
        prompt = rendered.get("prompt") if isinstance(rendered, dict) else None
        if not isinstance(prompt, str) or not prompt:
            return -1
        counted = _post_json(connection, TOKENIZE_ROUTE, {"content": prompt})
        tokens = counted.get("tokens") if isinstance(counted, dict) else None
        if not isinstance(tokens, list) or not tokens or len(tokens) > 100_000:
            return -1
        return len(tokens)
    except (OSError, http.client.HTTPException):
        raise HomeError("chat_unavailable") from None
    except HomeError:
        raise
    finally:
        connection.close()


def parse_reply(status, content_type, raw):
    if status != 200:
        raise HomeError(_HTTP_ERRORS.get(status, "chat_http_error"))
    if (
        len(raw) > MAX_BYTES
        or str(content_type or "").split(";")[0].strip().lower() != "application/json"
    ):
        raise HomeError("chat_protocol_error")
    try:
        payload = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, UnicodeError, RecursionError):
        raise HomeError("chat_protocol_error") from None
    try:
        choice = payload["choices"][0]
        if choice["finish_reason"] == "length":
            raise HomeError("chat_invalid_reply")
        answer = choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise HomeError("chat_protocol_error") from None
    if not isinstance(answer, str) or not answer.strip():
        raise HomeError("chat_invalid_reply")
    if len(answer) > MAX_ANSWER_CHARS:
        raise HomeError("chat_invalid_reply")
    return answer


def chat(
    messages,
    *,
    model,
    max_tokens=384,
    timeout=120,
    port=None,
    host="127.0.0.1",
    route=ROUTE,
    key=None,
    protected=(),
    connection_factory=None,
):
    """One non-streamed completion; every failure is typed and never retried."""
    body = request_body(messages, model, max_tokens, protected)
    if type(timeout) not in (int, float) or not math.isfinite(timeout):
        raise HomeError("chat_payload_denied")
    if not 1 <= timeout <= 300:
        raise HomeError("chat_payload_denied")
    if port is None:
        if not isinstance(key, str) or not key:
            raise HomeError("openai_key_missing")
        factory = connection_factory or http.client.HTTPSConnection
        connection = factory(CLOUD_HOST, timeout=timeout)
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        }
    else:
        if type(port) is not int or not 1024 <= port <= 65535:
            raise HomeError("chat_payload_denied")
        if not isinstance(route, str) or not route.startswith("/"):
            raise HomeError("chat_payload_denied")
        factory = connection_factory or http.client.HTTPConnection
        connection = factory(host, port, timeout=timeout)
        headers = {"Content-Type": "application/json"}
    try:
        connection.request(
            "POST",
            route,
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8"),
            headers,
        )
        response = connection.getresponse()
        raw = response.read(MAX_BYTES + 1)
        answer = parse_reply(
            response.status, response.getheader("Content-Type", ""), raw
        )
    except (OSError, http.client.HTTPException):
        raise HomeError(
            "openai_network_error_no_retry" if port is None else "chat_unavailable"
        ) from None
    finally:
        connection.close()
    if any(secret and secret in answer for secret in protected):
        raise HomeError("chat_invalid_reply")
    return answer
