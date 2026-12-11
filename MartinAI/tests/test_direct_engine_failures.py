import contextlib
import json
import os
from unittest.mock import Mock

import pytest

from martin_ai import engine_settings, persona_speech, runtime, session
from martin_ai.state_policy import HomeError


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (FileNotFoundError(), "backend_asset_missing"),
        (PermissionError(), "backend_start_failed"),
    ],
)
def test_local_start_refusal_leaves_the_session_available(
    tmp_path, monkeypatch, failure, code
):
    engine = runtime.Engine(tmp_path, tools=tmp_path)
    monkeypatch.setattr(engine, "_active", Mock(side_effect=failure))
    events = Mock()
    with contextlib.ExitStack() as stack:
        assert session.start_model(stack, engine, events) is False
        with pytest.raises(HomeError, match=code):
            engine.count_tokens([])
    events.assert_called_once_with("engine_start_error", code)


@pytest.mark.skipif(os.name != "nt", reason="Windows local backend")
def test_local_start_reports_an_occupied_port(tmp_path, monkeypatch):
    engine = runtime.Engine(tmp_path, tools=tmp_path)
    monkeypatch.setattr(runtime, "verify_assets", Mock(return_value=(None, None)))
    probe = Mock()
    probe.bind.side_effect = OSError(None, "port busy", None, 10048)
    monkeypatch.setattr(runtime.socket, "socket", lambda: contextlib.nullcontext(probe))
    events = Mock()

    with contextlib.ExitStack() as stack:
        assert session.start_model(stack, engine, events) is False
    events.assert_called_once_with("engine_start_error", "backend_port_in_use")


def _completion(content):
    response = Mock(status=200)
    response.getheader.return_value = "application/json"
    response.read.return_value = json.dumps(
        {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    ).encode()
    return response


def test_direct_openai_protects_the_vault_key_on_input_and_output(
    tmp_path, monkeypatch
):
    key = "test-vault-credential"
    bridge_token = "test-bridge-token"
    engine_settings.save(
        tmp_path, dict(engine_settings.defaults(), mode="openai", cloud_consent=True)
    )
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", bridge_token)
    monkeypatch.setattr(engine_settings, "get_key", lambda: key)
    connection = Mock()
    monkeypatch.setattr(
        runtime.http.client, "HTTPSConnection", Mock(return_value=connection)
    )
    engine = runtime.Engine(tmp_path)
    with engine.run():
        for secret in (key, bridge_token):
            with pytest.raises(HomeError, match="chat_payload_denied"):
                engine.reply([{"role": "user", "content": secret}])
        connection.request.assert_not_called()
        connection.getresponse.return_value = _completion(key)
        with pytest.raises(HomeError, match="chat_invalid_reply"):
            engine.reply([{"role": "user", "content": "hello"}])
        method, route, body, headers = connection.request.call_args.args
        assert (method, route) == ("POST", "/v1/chat/completions")
        assert headers["Authorization"] == f"Bearer {key}"
        assert key.encode() not in body and bridge_token.encode() not in body


def test_magnitude_uses_the_model_advertised_by_the_service(tmp_path, monkeypatch):
    engine_settings.save(tmp_path, dict(engine_settings.defaults(), mode="magnitude"))
    monkeypatch.delenv(runtime.MAGNITUDE_MODEL_ENV, raising=False)
    connection = Mock()
    catalogue = Mock(status=200)
    catalogue.read.return_value = b'{"data":[{"id":"local-model:gguf:q4"}]}'
    connection.getresponse.side_effect = [catalogue, _completion("local answer")]
    monkeypatch.setattr(
        runtime.http.client, "HTTPConnection", Mock(return_value=connection)
    )

    engine = runtime.Engine(tmp_path)
    with engine.run():
        assert engine.reply([{"role": "user", "content": "hello"}]) == "local answer"

    listing, completion = connection.request.call_args_list
    assert listing.args == ("GET", "/inference/v1/models")
    assert completion.args[:2] == ("POST", "/inference/v1/chat/completions")
    assert json.loads(completion.args[2])["model"] == "local-model:gguf:q4"


@pytest.mark.parametrize("harvest", [False, None, True])
def test_selected_mode_does_not_corroborate_gathering_claims(harvest):
    facts = {
        "selected_mode": "GatherWood",
        "telemetry": {"activity": {"controllers": {"harvest": harvest}}},
    }
    evidence = persona_speech.evidence_from_facts(facts)
    result = persona_speech.process_reply(
        "Сейчас я собираю древесину.", evidence=evidence, facts=facts
    )
    assert (result.decision == persona_speech.Decision.ACCEPTED) is (harvest is True)
    assert persona_speech.has_unverified_action_claim(
        "Я закончил сбор древесины.", evidence
    )
