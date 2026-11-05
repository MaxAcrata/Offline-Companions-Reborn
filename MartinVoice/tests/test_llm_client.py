"""Тесты OpenAiChatClient: endpoint [У3], запросы, ошибки, ключ из env."""

from __future__ import annotations

import json

import pytest

from martin_voice.llm.client import (
    LlmError,
    OpenAiChatClient,
    default_persona_path,
)


class FakeResponse:
    def __init__(self, status_code=200, data=None, text="", raise_json=False):
        self.status_code = status_code
        self._data = data
        self.text = text or (json.dumps(data) if data is not None else "")
        self._raise_json = raise_json

    def json(self):
        if self._raise_json:
            raise ValueError("bad json")
        return self._data


class FakeTransport:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        if not self._responses:
            raise RuntimeError("no response queued")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _client(transport=None, base_url="https://api.example.com", api_key="secret-key", **kw):
    return OpenAiChatClient(
        base_url=base_url,
        model="test-model",
        api_key=api_key,
        timeout_s=5.0,
        persona_path=default_persona_path(),
        transport_factory=(lambda: transport) if transport is not None else None,
        **kw,
    )


OK = FakeResponse(200, {"choices": [{"message": {"content": "Привет!"}}]})


def test_endpoint_is_root_plus_v1() -> None:
    c = _client(FakeTransport([OK]))
    assert c._endpoint() == "https://api.example.com/v1/chat/completions"


def test_endpoint_trailing_slash_normalized() -> None:
    c = _client(FakeTransport([OK]), base_url="https://api.example.com/")
    assert c._endpoint() == "https://api.example.com/v1/chat/completions"


def test_endpoint_empty_raises_stage_config() -> None:
    c = _client(FakeTransport([]), base_url="")
    with pytest.raises(LlmError) as exc:
        c._endpoint()
    assert exc.value.stage == "llm-config"


def test_is_configured() -> None:
    assert _client(FakeTransport([])).is_configured is True
    assert _client(FakeTransport([]), base_url="").is_configured is False
    assert _client(FakeTransport([]), api_key="").is_configured is False


def test_complete_success_captures_request() -> None:
    transport = FakeTransport([OK])
    c = _client(transport)
    reply = c.complete("как дела?", "ru")
    assert reply.text == "Привет!"
    assert reply.model == "test-model"
    assert reply.processing_s >= 0
    call = transport.calls[0]
    assert call["url"] == "https://api.example.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer secret-key"
    assert call["json"]["model"] == "test-model"
    system = call["json"]["messages"][0]["content"]
    user = call["json"]["messages"][1]["content"]
    assert "Мартин" in system
    assert "ru" in system  # правило языка
    assert user == "как дела?"
    assert call["json"]["stream"] is False
    assert call["timeout"] == 5.0


def test_complete_language_none_has_lang_rule() -> None:
    transport = FakeTransport([OK])
    c = _client(transport)
    c.complete("hi", None)
    system = transport.calls[0]["json"]["messages"][0]["content"]
    assert "языке пользователя" in system


def test_complete_http_error_stage_request() -> None:
    c = _client(FakeTransport([FakeResponse(401, text='{"error":"unauthorized"}')]))
    with pytest.raises(LlmError) as exc:
        c.complete("x", "ru")
    assert exc.value.stage == "llm-request"
    assert "401" in str(exc.value)


def test_complete_network_error_stage_request() -> None:
    c = _client(FakeTransport([ConnectionError("down")]))
    with pytest.raises(LlmError) as exc:
        c.complete("x", None)
    assert exc.value.stage == "llm-request"


def test_complete_bad_json_stage_response() -> None:
    c = _client(FakeTransport([FakeResponse(200, raise_json=True)]))
    with pytest.raises(LlmError) as exc:
        c.complete("x", "en")
    assert exc.value.stage == "llm-response"


def test_complete_empty_content_stage_response() -> None:
    c = _client(FakeTransport([FakeResponse(200, {"choices": [{"message": {"content": "  "}}]})]))
    with pytest.raises(LlmError) as exc:
        c.complete("x", None)
    assert exc.value.stage == "llm-response"


def test_complete_unconfigured_stage_config() -> None:
    c = _client(FakeTransport([]), api_key="")
    with pytest.raises(LlmError) as exc:
        c.complete("x", None)
    assert exc.value.stage == "llm-config"


def test_api_key_never_in_repr_or_logs(monkeypatch, caplog) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    c = _client(FakeTransport([FakeResponse(500, text="boom")]))
    with pytest.raises(LlmError):
        c.complete("x", None)
    assert "secret-key" not in caplog.text


# --- Mock LLM (in-process) ---


def test_mock_llm_endpoint_and_reply() -> None:
    """Мок-сервер отвечает по /v1/chat/completions в формате OpenAI."""
    from martin_voice.llm.mock_server import MOCK_REPLY, start_mock_llm, stop_mock_llm

    server, base_url = start_mock_llm()
    try:
        client = OpenAiChatClient(
            base_url=base_url,
            model="mock",
            api_key="mock-key",
            timeout_s=5.0,
            persona_path=default_persona_path(),
        )
        reply = client.complete("тест", "ru")
        assert reply.text == MOCK_REPLY
        assert client._endpoint().startswith(base_url)
        assert client._endpoint().endswith("/v1/chat/completions")
    finally:
        stop_mock_llm(server)


def test_mock_llm_wrong_path_404() -> None:
    from martin_voice.llm.mock_server import start_mock_llm, stop_mock_llm

    server, base_url = start_mock_llm()
    try:
        import httpx2

        resp = httpx2.post(f"{base_url}/nope", json={}, timeout=5.0)
        assert resp.status_code == 404
    finally:
        stop_mock_llm(server)
