"""OpenAI opt-in tested offline: fake credentials, HTTPS and loopback Chasm."""

import contextlib
import ctypes
import hashlib
import http.client
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from martin_ai import chasm_dialogue_runtime as runtime
from martin_ai import engine_settings as engines
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.openai_relay import OpenAIRelay, complete, request_body

KEY = "sk-test-" + "x" * 32


def raw(**fields):
    return {
        "messages": [{"role": "user", "content": "Мартин, привет"}],
        "max_tokens": 384,
        **fields,
    }


def reply(text="Привет"):
    return {
        "choices": [
            {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ]
    }


def test_local_default_does_not_create_settings_or_load_credential(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(engines, "get_key", Mock(side_effect=AssertionError("no key")))
    assert engines.load(tmp_path) == engines.defaults()
    assert not engines.path_for(tmp_path).exists()


def test_cloud_settings_require_explicit_consent_and_contain_no_secret(tmp_path):
    settings = dict(engines.defaults(), mode="openai", cloud_consent=True)
    engines.save(tmp_path, settings)
    assert engines.load(tmp_path) == settings
    data = engines.path_for(tmp_path).read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    assert KEY.encode() not in data
    before = data
    with pytest.raises(HomeError):
        engines.save(tmp_path, dict(settings, cloud_consent=False))
    assert engines.path_for(tmp_path).read_bytes() == before


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": []},
        {"mode": "other"},
        {"model": "https://evil"},
        {"model": "bad\nmodel"},
        {"schema_version": True},
        {"cloud_consent": 1},
        {"api_key": KEY},
    ],
)
def test_invalid_settings_rejected(changes):
    with pytest.raises(HomeError):
        engines.validate(dict(engines.defaults(), **changes))


def test_vault_read_write_uses_fixed_target_and_clears_temporary_buffer(monkeypatch):
    saved = {}
    frees = []

    def write(pointer, flags):
        record = pointer._obj
        saved.update(
            target=record.TargetName,
            key=ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize),
            blob=record.CredentialBlob,
            size=record.CredentialBlobSize,
            record=record,
        )
        return 1

    api = SimpleNamespace(CredWriteW=write)
    monkeypatch.setattr(engines, "vault", lambda: api)
    engines.set_key(KEY)
    assert saved["target"] == engines.TARGET
    assert saved["key"] == KEY.encode()
    # Write implementation zeroes the temporary copy after CredWrite returns.
    assert ctypes.string_at(saved["blob"], saved["size"]) == bytes(saved["size"])
    blob = (ctypes.c_ubyte * len(KEY)).from_buffer_copy(KEY.encode())
    record = engines.Credential(CredentialBlobSize=len(KEY), CredentialBlob=blob)

    def read(target, kind, flags, pointer):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(engines.Credential)))[0] = (
            ctypes.pointer(record)
        )
        return 1

    api.CredReadW, api.CredFree = read, frees.append
    assert engines.get_key() == KEY
    assert len(frees) == 1


def test_missing_key_is_safe_code(monkeypatch):
    monkeypatch.setattr(
        engines, "vault", lambda: SimpleNamespace(CredReadW=Mock(return_value=0))
    )
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1168)
    with pytest.raises(HomeError, match="openai_key_missing"):
        engines.get_key()
    assert KEY not in engines.public_error(KEY)


def test_request_is_pinned_text_only_and_strips_llama_options():
    body = request_body(
        raw(cache_prompt=True, top_k=40, model="ignored", seed=2), "gpt-4.1-mini"
    )
    assert body == {
        "model": "gpt-4.1-mini",
        "messages": raw()["messages"],
        "max_completion_tokens": 384,
        "stream": False,
        "store": False,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"tools": [{"name": "attack"}]},
        {"messages": [{"role": "tool", "content": "attack"}]},
        {"messages": [{"role": "user", "content": "x" * 64001}]},
        {"max_tokens": True},
        {"max_tokens": 99999},
        {"messages": [{"role": "user", "content": KEY}]},
    ],
)
def test_payload_tools_limits_and_known_secrets_denied(change):
    with pytest.raises(HomeError):
        request_body(raw(**change), "gpt-4.1-mini", (KEY,))


def fake_https(status=200, value=None):
    response = Mock()
    response.status = status
    response.getheader.return_value = "application/json"
    response.read.return_value = json.dumps(
        reply() if value is None else value
    ).encode()
    connection = Mock()
    connection.getresponse.return_value = response
    factory = Mock(return_value=connection)
    return factory, connection, response


def test_https_uses_only_official_host_no_retry_and_no_raw_reply_metadata():
    factory, conn, response = fake_https(value=dict(reply(), private="not forwarded"))
    result = complete(request_body(raw(), "gpt-4.1-mini"), KEY, factory)
    factory.assert_called_once_with("api.openai.com", timeout=90)
    assert conn.request.call_args.args[:2] == ("POST", "/v1/chat/completions")
    assert conn.request.call_args.args[3]["Authorization"] == "Bearer " + KEY
    assert "private" not in result
    assert result["choices"][0]["message"]["content"] == "Привет"
    conn.close.assert_called_once()


@pytest.mark.parametrize(
    "status,code",
    [
        (301, "openai_service_error"),
        (401, "openai_auth_failed"),
        (403, "openai_access_denied"),
        (404, "openai_model_unavailable"),
        (429, "openai_rate_or_quota"),
        (500, "openai_service_error"),
    ],
)
def test_http_errors_never_retry_follow_redirect_or_echo_body(status, code):
    factory, conn, response = fake_https(status, {"error": {"message": KEY}})
    with pytest.raises(HomeError, match=code):
        complete(request_body(raw(), "gpt-4.1-mini"), KEY, factory)
    assert conn.request.call_count == 1
    response.read.assert_not_called()
    conn.close.assert_called_once()


@pytest.mark.parametrize(
    "value",
    [
        reply(KEY),
        reply(""),
        {"choices": []},
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "x",
                        "tool_calls": [{}],
                    },
                    "finish_reason": "stop",
                }
            ]
        },
        {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "truncated"},
                    "finish_reason": "length",
                }
            ]
        },
    ],
)
def test_bad_model_output_never_forwarded(value):
    factory, conn, response = fake_https(value=value)
    with pytest.raises(HomeError):
        complete(request_body(raw(), "gpt-4.1-mini"), KEY, factory)


def test_network_error_is_redacted_no_retry():
    factory, conn, response = fake_https()
    conn.request.side_effect = OSError(KEY)
    with pytest.raises(HomeError, match="^openai_network_error_no_retry$"):
        complete(request_body(raw(), "gpt-4.1-mini"), KEY, factory)
    assert conn.request.call_count == 1


def call_relay(relay, method, suffix, payload=None):
    conn = http.client.HTTPConnection("127.0.0.1", relay.server.server_port, timeout=3)
    try:
        conn.request(
            method,
            suffix,
            None if payload is None else json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def test_real_loopback_routes_warmup_and_stream_without_external_network():
    requester = Mock(return_value=reply())
    with OpenAIRelay(0, "gpt-4.1-mini", KEY, requester=requester) as relay:
        assert call_relay(relay, "GET", relay.prefix + "/v1/models")[0] == 200
        assert call_relay(relay, "GET", relay.prefix + "/health")[0] == 200
        assert call_relay(relay, "POST", "/v1/chat/completions", raw())[0] == 404
        assert call_relay(relay, "POST", relay.prefix + "/v1/commands", raw())[0] == 404
        assert (
            call_relay(
                relay, "POST", relay.prefix + "/v1/chat/completions", raw(max_tokens=1)
            )[0]
            == 200
        )
        requester.assert_not_called()
        status, data = call_relay(
            relay, "POST", relay.prefix + "/v1/chat/completions", raw(stream=True)
        )
        assert status == 200 and b"data: [DONE]" in data
        assert requester.call_count == 1
        assert requester.call_args.args[0]["model"] == "gpt-4.1-mini"
    assert not relay.thread.is_alive() and relay._key == ""


def test_relay_errors_have_safe_code_and_no_key_or_request_log():
    requester = Mock(side_effect=HomeError("openai_rate_or_quota"))
    notices = []
    with OpenAIRelay(
        0, "gpt-4.1-mini", KEY, requester=requester, on_error=notices.append
    ) as relay:
        status, data = call_relay(
            relay, "POST", relay.prefix + "/v1/chat/completions", raw()
        )
        assert status == 502 and KEY.encode() not in data
    assert notices == ["openai_rate_or_quota"]


def test_cloud_asset_check_requires_only_pinned_chasm(tmp_path):
    project, tools = tmp_path / "project", tmp_path / "tools"
    (project / "chasm").mkdir(parents=True)
    (tools / "chasm-d740b974").mkdir(parents=True)
    exe = tools / "chasm-d740b974/chasm-desktop.exe"
    exe.write_bytes(b"test file never executed")
    (project / "chasm/runtime-assets.json").write_text(
        json.dumps(
            {
                "chasm_commit": runtime.CHASM_SHA,
                "chasm_portable_exe_sha256": hashlib.sha256(
                    exe.read_bytes()
                ).hexdigest(),
            }
        )
    )
    assert runtime.verify_assets(project, tools, local=False) == (exe, None, None)
    exe.write_bytes(b"changed")
    with pytest.raises(HomeError, match="chasm_hash_mismatch"):
        runtime.verify_assets(project, tools, local=False)


@pytest.mark.parametrize("cloud", [False, True])
def test_backend_starts_one_selected_engine_and_never_passes_api_key(
    tmp_path, monkeypatch, cloud
):
    home = tmp_path / "home"
    home.mkdir()
    if cloud:
        engines.save(
            tmp_path, dict(engines.defaults(), mode="openai", cloud_consent=True)
        )
    key_read = Mock(return_value=KEY)
    monkeypatch.setattr(engines, "get_key", key_read)
    monkeypatch.setattr(runtime, "home_lock", lambda _: contextlib.nullcontext())
    monkeypatch.setattr(
        runtime,
        "verify_assets",
        lambda *a, **k: (Path("chasm.exe"), Path("llama.exe"), Path("model.gguf")),
    )
    monkeypatch.setattr(
        runtime.subprocess, "run", Mock(return_value=SimpleNamespace(stdout=b""))
    )
    process = Mock()
    starts = Mock(return_value=process)
    monkeypatch.setattr(runtime.subprocess, "Popen", starts)
    job = Mock()
    monkeypatch.setattr(runtime, "WindowsJob", lambda: job)
    monkeypatch.setattr(runtime.Backends, "wait", lambda *a: None)
    # Launch/credential unit test: never compete with a running user's backend.
    port_probe = MagicMock()
    monkeypatch.setattr(runtime.socket, "socket", port_probe)
    # Stub only the relay service here; the actual loopback path is tested above.
    from martin_ai import openai_relay

    relay = Mock(endpoint="http://127.0.0.1:5002/capability")
    relay.__enter__ = Mock(return_value=relay)
    relay.__exit__ = Mock(return_value=False)
    factory = Mock(return_value=relay)
    monkeypatch.setattr(openai_relay, "OpenAIRelay", factory)
    chasm = Mock(port=7342)
    with runtime.Backends(tmp_path, home, tmp_path, chasm).run():
        pass
    assert port_probe.call_count == 2
    assert port_probe.return_value.__enter__.return_value.bind.call_count == 2
    assert starts.call_count == (1 if cloud else 2)
    assert key_read.call_count == (1 if cloud else 0)
    assert factory.call_count == (1 if cloud else 0)
    for call in starts.call_args_list:
        assert KEY not in json.dumps(call.kwargs["env"])
        assert "OPENAI_API_KEY" not in call.kwargs["env"]
    assert str(starts.call_args_list[-1].args[0][0]) == "chasm.exe"
    job.close.assert_called_once()


@pytest.mark.parametrize("consent", [False, True])
def test_gui_cloud_choice_is_explicit_and_does_not_resend_question(
    monkeypatch, consent
):
    from test_voice_dialogue import panel_without_tk

    from martin_ai import dialogue_gui as gui

    panel = panel_without_tk()
    panel.root = Mock()
    panel.engine_combo.current.return_value = 1
    panel.reconnect = Mock()
    key = Mock(return_value=KEY)
    save = Mock()
    monkeypatch.setattr(engines, "get_key", key)
    monkeypatch.setattr(engines, "save", save)
    monkeypatch.setattr(gui.messagebox, "askyesno", Mock(return_value=consent))
    panel.apply_engine()
    assert panel.reconnect.call_count == int(consent)
    assert save.call_count == int(consent)
    if consent:
        settings = save.call_args.args[1]
        assert settings["mode"] == "openai" and settings["cloud_consent"] is True
        assert KEY not in json.dumps(settings)
    panel.memory.send.assert_not_called()


def test_gui_local_switch_needs_no_cloud_key_and_missing_key_keeps_backend(monkeypatch):
    from test_voice_dialogue import panel_without_tk

    panel = panel_without_tk()
    panel.engine_settings = dict(engines.defaults(), mode="openai", cloud_consent=True)
    panel.engine_combo.current.return_value = 0
    panel.reconnect = Mock()
    key = Mock(side_effect=HomeError("openai_key_missing"))
    save = Mock()
    monkeypatch.setattr(engines, "get_key", key)
    monkeypatch.setattr(engines, "save", save)
    panel.apply_engine()
    key.assert_not_called()
    panel.reconnect.assert_called_once()
    assert save.call_args.args[1]["mode"] == "local"
    panel.reconnect.reset_mock()
    save.reset_mock()
    panel.engine_combo.current.return_value = 1
    panel.apply_engine()
    panel.reconnect.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("state", ["busy", "command", "starting", "stopping"])
def test_gui_never_switches_engine_during_turn_or_start(monkeypatch, state):
    from test_voice_dialogue import panel_without_tk

    panel = panel_without_tk()
    panel.mode = state
    save = Mock()
    monkeypatch.setattr(engines, "save", save)
    panel.apply_engine()
    save.assert_not_called()


def test_gui_api_test_is_async_and_has_no_game_history(monkeypatch):
    import threading

    from test_voice_dialogue import panel_without_tk

    from martin_ai import dialogue_gui as gui
    from martin_ai import openai_relay

    panel = panel_without_tk()
    panel.root = Mock()
    emitted = []
    done = threading.Event()

    def emit(*args):
        emitted.append(args)
        done.set()

    panel.emit = emit
    monkeypatch.setattr(engines, "get_key", lambda: KEY)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    request = Mock(return_value=reply())
    monkeypatch.setattr(openai_relay, "complete", request)
    panel.test_engine()
    assert done.wait(2)
    body, key = request.call_args.args
    assert key == KEY and len(body["messages"]) == 1
    assert "CURRENT_SNAPSHOT" not in json.dumps(body)
    assert "USER_CONFIRMED_FACTS" not in json.dumps(body)
    panel.memory.send.assert_not_called()
    assert len(emitted) == 1 and emitted[0][:2] == ("engine_test", "ok")
    assert KEY not in emitted[0][2]
    panel.handle(*emitted[0])
    assert panel.engine_testing is False


def test_known_secret_in_response_schema_is_not_sent():
    with pytest.raises(HomeError):
        request_body(
            raw(response_format={"type": "json_schema", "json_schema": {"name": KEY}}),
            "gpt-4.1-mini",
            (KEY,),
        )
