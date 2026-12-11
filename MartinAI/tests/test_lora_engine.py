"""Qwen3.5-4B + Martin LoRA engine: preflight, load seam, evidence, relay, GUI.

Every weight load here is a test double. Nothing in this module reads the real
base model or the real adapter: the point is the contract (blocker codes, the
adapter-attached proof, the local transport) and the refusal paths. Real
end-to-end inference on the specified adapter is a separate reviewer check.
"""

import contextlib
import http.client
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_gui
from martin_ai import engine_settings as engines
from martin_ai import lora_engine as lora
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.lora_relay import LoRARelay, build

PROJECT = "Qwen/Qwen3.5-4B"


# -- fixtures and doubles ---------------------------------------------------
def adapter_config(**overrides):
    data = {
        "peft_type": "LORA",
        "task_type": "CAUSAL_LM",
        "r": 8,
        "lora_alpha": 16,
        "base_model_name_or_path": PROJECT,
        "inference_mode": True,
    }
    data.update(overrides)
    return data


def make_tree(
    root,
    *,
    base=True,
    base_weights=True,
    adapter=True,
    adapter_weights=True,
    config=None,
    adapter_config_present=True,
):
    """Build a profile on disk; flags drop parts to model each blocker."""
    base_dir = root / "base"
    base_dir.mkdir()
    if base:
        (base_dir / "config.json").write_text("{}", encoding="utf-8")
    if base_weights:
        (base_dir / "model-00001-of-00001.safetensors").write_bytes(b"\x00\x01")
    adapter_dir = root / "adapter"
    adapter_dir.mkdir()
    if adapter:
        (adapter_dir / "file.txt").write_text("x", encoding="utf-8")
    if adapter_config_present:
        payload = adapter_config() if config is None else config
        text = payload if isinstance(payload, str) else json.dumps(payload)
        (adapter_dir / "adapter_config.json").write_text(text, encoding="utf-8")
    if adapter_weights is True:
        (adapter_dir / "adapter_model.safetensors").write_bytes(b"\x02\x03")
    elif adapter_weights == "empty":
        (adapter_dir / "adapter_model.safetensors").write_bytes(b"")
    return lora.Profile(base_dir=base_dir, adapter_dir=adapter_dir)


def present(name):
    return object()


def no_peft(name):
    return None if name == "peft" else object()


def snapshot(root):
    return {
        str(path.relative_to(root)): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in sorted(Path(root).rglob("*"))
        if path.is_file()
    }


class StubRuntime:
    """Stands in for a loaded base+adapter; records what the caller asked."""

    def __init__(self, reply="готово", evidence=None):
        self.reply = reply
        self.evidence = dict(evidence or {"adapter_loaded": True, "lora_modules": 24})
        self.calls = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True

    def chat(self, messages, max_tokens=320):
        self.calls.append((messages, max_tokens))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


# -- profile ----------------------------------------------------------------
def test_profile_pins_the_verified_read_only_locations(monkeypatch):
    monkeypatch.delenv(lora.ENV_BASE_DIR, raising=False)
    monkeypatch.delenv(lora.ENV_ADAPTER_DIR, raising=False)
    default = lora.default_profile()
    assert default.base_dir == Path(
        r"D:\Projects\Martin-Model-Training\models\Qwen3.5-4B-BF16"
    )
    assert default.adapter_dir == Path(
        r"D:\Projects\Martin-Model-Training\outputs\bf16-lora-correction-01"
        r"\20261206-180502-da98444f\adapter"
    )
    assert lora.PROFILE_LABEL == "Qwen3.5-4B + Martin LoRA"
    assert lora.ENGINE_MODE == "lora"


def test_profile_can_be_overridden_per_machine_by_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(lora.ENV_BASE_DIR, str(tmp_path / "b"))
    monkeypatch.setenv(lora.ENV_ADAPTER_DIR, str(tmp_path / "a"))
    profile = lora.default_profile()
    assert profile.base_dir == tmp_path / "b"
    assert profile.adapter_dir == tmp_path / "a"
    assert str(tmp_path / "b") in profile.describe()


# -- preflight --------------------------------------------------------------
def test_preflight_reports_a_missing_base_directory_and_continues_the_scan(tmp_path):
    profile = lora.Profile(tmp_path / "absent", tmp_path / "also-absent")
    result = lora.inspect(profile, find_spec=present)
    assert result.ok is False
    assert result.code == "lora_base_missing"
    assert str(profile.base_dir) in result.detail
    assert result.adapter == {}
    payload = result.to_dict()
    assert set(payload) == {
        "ok",
        "code",
        "detail",
        "label",
        "base_dir",
        "adapter_dir",
        "base_files",
        "adapter_files",
        "adapter",
        "dependencies",
    }
    assert payload["label"] == lora.PROFILE_LABEL
    assert payload["base_dir"] == str(profile.base_dir)


@pytest.mark.parametrize(
    ("flags", "missing"),
    [
        ({"base": False}, "config.json"),
        ({"base_weights": False}, "weights"),
    ],
)
def test_preflight_reports_an_incomplete_base_and_names_the_gap(
    tmp_path, flags, missing
):
    profile = make_tree(tmp_path, **flags)
    result = lora.inspect(profile, find_spec=present)
    assert result.code == "lora_base_incomplete"
    assert missing in result.detail
    assert result.base_files[missing] is False


def test_preflight_reports_a_missing_adapter_directory(tmp_path):
    profile = make_tree(tmp_path)
    missing = lora.Profile(profile.base_dir, tmp_path / "no-adapter")
    result = lora.inspect(missing, find_spec=present)
    assert result.code == "lora_adapter_missing"
    assert result.detail == str(missing.adapter_dir)


@pytest.mark.parametrize("adapter_weights", [False, "empty"])
def test_preflight_reports_an_incomplete_adapter(tmp_path, adapter_weights):
    profile = make_tree(tmp_path, adapter_weights=adapter_weights)
    result = lora.inspect(profile, find_spec=present)
    assert result.code == "lora_adapter_incomplete"
    assert lora.EXPECTED_ADAPTER_FILE in result.detail
    assert result.adapter == {}


@pytest.mark.parametrize(
    ("config", "code"),
    [
        ("{not json", "lora_adapter_config_invalid"),
        (
            {"peft_type": "LORA", "task_type": "CAUSAL_LM"},
            "lora_adapter_config_invalid",
        ),
        (adapter_config(peft_type="IA3"), "lora_adapter_config_invalid"),
        (adapter_config(task_type="SEQ_CLS"), "lora_adapter_config_invalid"),
        (adapter_config(r=16), "lora_adapter_config_invalid"),
        (adapter_config(lora_alpha=32), "lora_adapter_config_invalid"),
        (
            adapter_config(base_model_name_or_path="Qwen/Qwen2.5-7B"),
            "lora_adapter_base_mismatch",
        ),
    ],
)
def test_preflight_refuses_an_adapter_that_is_not_the_martin_lora(
    tmp_path, config, code
):
    profile = make_tree(tmp_path, config=config)
    result = lora.inspect(profile, find_spec=present)
    assert result.ok is False
    assert result.code == code
    assert result.detail == str(profile.adapter_dir)
    assert result.adapter == {}


def test_preflight_reports_missing_python_modules_last(tmp_path):
    profile = make_tree(tmp_path)
    result = lora.inspect(profile, find_spec=no_peft)
    assert result.code == "lora_runtime_missing"
    assert "peft" in result.detail
    assert result.dependencies == {"torch": True, "transformers": True, "peft": False}
    # Files and metadata were fine: only the runtime stops the switch.
    assert result.adapter["rank"] == lora.EXPECTED_RANK


def test_preflight_accepts_a_complete_profile_without_touching_it(tmp_path):
    profile = make_tree(tmp_path)
    before = snapshot(tmp_path)
    result = lora.inspect(profile, find_spec=present)
    assert result.ok is True
    assert result.code is None
    assert result.detail == ""
    assert result.adapter == {
        "peft_type": "LORA",
        "task_type": "CAUSAL_LM",
        "base_model": PROJECT,
        "rank": 8,
        "alpha": 16,
        "inference_mode": True,
    }
    assert set(result.dependencies) == {"torch", "transformers", "peft"}
    assert all(result.dependencies.values())
    # Read-only proof: no file appeared, nothing was rewritten.
    assert snapshot(tmp_path) == before


def test_adapter_metadata_accepts_peft_enum_values():
    config = SimpleNamespace(peft_type=SimpleNamespace(value="lora"))
    payload = dict(adapter_config(), inference_mode=False)
    payload["peft_type"] = config.peft_type
    result = lora.validate_adapter_config(payload)
    assert result["peft_type"] == "LORA"
    assert result["inference_mode"] is False


# -- load seam --------------------------------------------------------------
def test_load_engine_hands_the_profile_to_the_injected_loader(tmp_path):
    profile = make_tree(tmp_path)
    runtime = StubRuntime()
    seen = []

    def loader(requested):
        seen.append(requested)
        return runtime

    assert lora.load_engine(profile, loader=loader) is runtime
    assert seen == [profile]


def test_hugging_face_loader_refuses_before_importing_torch(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def guard(name, *args, **kwargs):
        if name in {"torch", "transformers", "peft"}:
            raise AssertionError("imported a weights stack despite the blocker")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    monkeypatch.setattr(
        lora,
        "inspect",
        Mock(
            return_value=lora.Preflight(
                profile=lora.default_profile(), ok=False, code="lora_base_missing"
            )
        ),
    )
    with pytest.raises(HomeError, match="lora_base_missing"):
        lora.HuggingFaceLoader()(lora.default_profile())


def test_adapter_evidence_counts_lora_modules_and_reads_the_peft_config(tmp_path):
    class LoraLinear:
        lora_A = {"default": object()}
        lora_B = {"default": object()}

    class PlainLinear:
        pass

    model = Mock()
    model.modules.return_value = [PlainLinear(), LoraLinear(), LoraLinear()]
    model.peft_config = {
        "default": SimpleNamespace(
            peft_type=SimpleNamespace(value="LORA"), r=8, lora_alpha=16
        )
    }
    profile = lora.Profile(tmp_path / "b", tmp_path / "a")
    evidence = lora.adapter_evidence(model, profile)
    assert evidence["adapter_loaded"] is True
    assert evidence["lora_modules"] == 2
    assert evidence["peft_type"] == "LORA"
    assert evidence["rank"] == 8
    assert evidence["alpha"] == 16
    assert evidence["base_model"] == PROJECT
    assert evidence["base_dir"] == str(profile.base_dir)
    assert evidence["adapter_dir"] == str(profile.adapter_dir)


def test_adapter_evidence_refuses_a_bare_base_model():
    class PlainLinear:
        pass

    model = Mock()

    class LoraModel:
        pass

    model.modules.return_value = [LoraModel(), PlainLinear()]
    with pytest.raises(HomeError, match="lora_adapter_not_applied"):
        lora.adapter_evidence(model, lora.default_profile())


# -- generation -------------------------------------------------------------
class FakeTensor(list):
    @property
    def shape(self):
        return (1, len(self))

    def to(self, _device):
        return self


class FakeTokenizer:
    def __init__(self, text=" Готово "):
        self.text = text
        self.prompts = []
        self.decoded = []

    def apply_chat_template(
        self, messages, tokenize=False, add_generation_prompt=True, *, enable_thinking
    ):
        assert enable_thinking is False
        self.prompts.append(messages)
        return "<|im_start|>user\n" + messages[0]["content"]

    def __call__(self, prompt, return_tensors=None):
        assert return_tensors == "pt"
        return {
            "input_ids": FakeTensor([1, 2, 3]),
            "attention_mask": FakeTensor([1, 1, 1]),
        }

    def decode(self, generated, skip_special_tokens=True):
        self.decoded.append(list(generated))
        return self.text

    eos_token_id = 0


class FakeModel:
    device = "cpu"

    def __init__(self):
        self.calls = []

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        return FakeTensor([[1, 2, 3, 10, 11]])


def runtime_with(text=" Готово ", evidence=None):
    model, tokenizer = FakeModel(), FakeTokenizer(text)
    torch = SimpleNamespace(inference_mode=contextlib.nullcontext)
    return lora.LoraRuntime(model, tokenizer, torch, evidence or {"lora_modules": 24})


def test_runtime_generates_greedily_and_strips_the_answer():
    runtime = runtime_with()
    text = runtime.chat([{"role": "user", "content": "привет"}], max_tokens=64)
    assert text == "Готово"
    call = runtime.model.calls[0]
    assert call["do_sample"] is False
    assert call["max_new_tokens"] == 64
    assert call["pad_token_id"] == 0
    assert runtime.tokenizer.decoded == [[10, 11]]
    assert runtime.tokenizer.prompts == [[{"role": "user", "content": "привет"}]]
    assert runtime.evidence == {"lora_modules": 24}


def test_runtime_refuses_an_empty_generation():
    runtime = runtime_with(text="  ")
    with pytest.raises(HomeError, match="lora_generation_empty"):
        runtime.chat([{"role": "user", "content": "привет"}])


def test_runtime_refuses_to_generate_after_close():
    runtime = runtime_with()
    with runtime as entered:
        assert entered is runtime
    assert runtime.model is None and runtime.tokenizer is None
    with pytest.raises(HomeError, match="lora_runtime_failed"):
        runtime.chat([{"role": "user", "content": "привет"}])


# -- smoke ------------------------------------------------------------------
def test_run_smoke_reports_the_loaded_adapter_and_the_reply_length():
    runtime = StubRuntime(reply="готово")
    payload = lora.run_smoke(lora.default_profile(), loader=lambda _p: runtime)
    assert payload["ok"] is True
    assert payload["reply_chars"] == 6
    assert payload["adapter_loaded"] is True
    assert payload["lora_modules"] == 24
    assert runtime.closed is True
    assert runtime.calls[0][0] == [{"role": "user", "content": lora.SMOKE_PROMPT}]
    assert runtime.calls[0][1] == lora.SMOKE_MAX_TOKENS


def test_run_smoke_propagates_the_refusal_code():
    runtime = StubRuntime(reply=HomeError("lora_adapter_not_applied"))
    with pytest.raises(HomeError, match="lora_adapter_not_applied"):
        lora.run_smoke(lora.default_profile(), loader=lambda _p: runtime)


def test_smoke_rejects_nonempty_text_that_is_not_the_requested_answer():
    runtime = StubRuntime(reply="Мне нужно ответить одним словом")
    with pytest.raises(HomeError, match="lora_smoke_unexpected_reply"):
        lora.run_smoke(lora.default_profile(), loader=lambda _p: runtime)
    assert runtime.closed is True


def test_smoke_runs_in_a_child_process_through_the_runner_seam():
    payload = {"ok": True, "reply_chars": 3, "lora_modules": 1}
    assert lora.smoke(lora.default_profile(), runner=lambda _p: payload) == payload


def test_last_json_object_takes_the_final_object_after_child_noise():
    text = (
        "warning: something\n"
        "Traceback (most recent call last):\n"
        '{"ok": false, "code": "lora_runtime_failed"}\n'
        '{"ok": true, "lora_modules": 24}\n'
        "[1, 2, 3]\n"
    )
    assert lora._last_json_object(text) == {"ok": True, "lora_modules": 24}
    assert lora._last_json_object("no json here") is None
    assert lora._last_json_object("") is None


def test_cli_inspect_prints_the_blocker_and_exits_zero(tmp_path, monkeypatch, capsys):
    profile = lora.Profile(tmp_path / "absent", tmp_path / "absent")
    result = lora.inspect(profile, find_spec=present)
    monkeypatch.setattr(lora, "inspect", lambda: result)
    assert lora.main(["--inspect"]) == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["ok"] is False
    assert payload["code"] == "lora_base_missing"


def test_cli_smoke_prints_the_refusal_code_and_exits_one(monkeypatch, capsys):
    def refuse():
        raise HomeError("lora_smoke_timeout")

    monkeypatch.setattr(lora, "run_smoke", refuse)
    assert lora.main(["--smoke"]) == 1
    assert json.loads(capsys.readouterr().out.strip()) == {
        "ok": False,
        "code": "lora_smoke_timeout",
    }


def test_cli_without_arguments_prints_help_and_exits_two(capsys):
    assert lora.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


# -- local transport --------------------------------------------------------
def chat_request(body, timeout=5):
    connection = http.client.HTTPConnection("127.0.0.1", body.port, timeout=timeout)
    try:
        connection.request("POST", body.path, body=json.dumps(body.payload))
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        connection.close()


def request_for(relay, payload, *, path=None):
    return SimpleNamespace(
        port=relay.server.server_port,
        path=path or relay.prefix + "/v1/chat/completions",
        payload=payload,
    )


def completion_body(**overrides):
    body = {
        "messages": [{"role": "user", "content": "Мартин, привет"}],
        "max_tokens": 128,
    }
    body.update(overrides)
    return body


def test_relay_answers_a_chat_completion_from_the_loaded_adapter():
    runtime = StubRuntime(reply="Привет, ярл")
    relay = LoRARelay(0, runtime)
    with relay:
        status, content_type, raw = chat_request(request_for(relay, completion_body()))
    assert status == 200
    assert content_type == "application/json"
    payload = json.loads(raw)
    assert payload["choices"][0]["message"] == {
        "role": "assistant",
        "content": "Привет, ярл",
    }
    assert payload["object"] == "chat.completion"
    assert runtime.calls == [([{"role": "user", "content": "Мартин, привет"}], 128)]


def test_relay_caps_the_generation_length():
    runtime = StubRuntime()
    relay = LoRARelay(0, runtime)
    with relay:
        chat_request(request_for(relay, completion_body(max_tokens=4096)))
    assert runtime.calls[0][1] == 1024


def test_relay_warmup_probe_never_generates():
    runtime = StubRuntime()
    relay = LoRARelay(0, runtime)
    with relay:
        status, _, raw = chat_request(request_for(relay, completion_body(max_tokens=1)))
    assert status == 200
    assert json.loads(raw)["choices"][0]["message"]["content"] == ""
    assert runtime.calls == []


def test_relay_streams_one_chunk_and_a_done_marker():
    runtime = StubRuntime(reply="Готово")
    relay = LoRARelay(0, runtime)
    with relay:
        status, content_type, raw = chat_request(
            request_for(relay, completion_body(stream=True))
        )
    assert status == 200
    assert content_type == "text/event-stream"
    text = raw.decode("utf-8")
    assert text.rstrip().endswith("data: [DONE]")
    assert "chat.completion.chunk" in text


def get(relay, path):
    connection = http.client.HTTPConnection(
        "127.0.0.1", relay.server.server_port, timeout=5
    )
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_relay_serves_health_and_models_only_under_its_own_prefix():
    relay = LoRARelay(0, StubRuntime(), model_id="Qwen3.5-4B + Martin LoRA")
    with relay:
        status, raw = get(relay, relay.prefix + "/health")
        assert status == 200
        assert json.loads(raw) == {"status": "ok"}
        status, raw = get(relay, relay.prefix + "/v1/models")
        assert status == 200
        assert json.loads(raw)["data"][0]["id"] == relay.model
        assert get(relay, "/health")[0] == 404


def test_relay_denies_a_payload_the_runtime_would_have_to_interpret():
    notices = []
    relay = LoRARelay(0, StubRuntime(), on_error=notices.append)
    payload = completion_body(tools=[{"type": "function"}])
    with relay:
        status, _, raw = chat_request(request_for(relay, payload))
    assert status == 502
    assert json.loads(raw) == {"error": "lora_payload_denied"}
    assert notices == ["lora_payload_denied"]


def test_relay_refuses_a_second_concurrent_request():
    runtime = StubRuntime()
    relay = LoRARelay(0, runtime)
    with relay:
        assert relay.busy.acquire(blocking=False)
        try:
            status, _, raw = chat_request(request_for(relay, completion_body()))
        finally:
            relay.busy.release()
    assert status == 503
    assert json.loads(raw) == {"error": "request_in_progress"}
    assert runtime.calls == []


def test_relay_build_loads_the_profile_through_the_loader_seam():
    runtime = StubRuntime()
    seen = []
    relay = build(0, loader=lambda profile: seen.append(profile) or runtime)
    with relay:
        status, _, raw = chat_request(request_for(relay, completion_body()))
    assert status == 200
    assert json.loads(raw)["choices"][0]["message"]["content"] == "готово"
    assert seen == [lora.default_profile()]


# -- explicit choice and rollback in the GUI --------------------------------
def panel(tmp_path, monkeypatch, settings=None):
    monkeypatch.setattr(dialogue_gui, "PROJECT", tmp_path)
    result = dialogue_gui.Panel.__new__(dialogue_gui.Panel)
    result.closing = False
    result.restarting = False
    result.mode = "dialogue"
    result.engine_settings = dict(settings or engines.defaults())
    result.engine_testing = False
    result.engine_rollback = None
    result.engine_combo = Mock()
    result.root = Mock()
    result.say = Mock()
    result.write = Mock()
    result.reconnect = Mock()
    return result


def previous_index(settings):
    return list(engines.MODES).index(settings["mode"])


def test_lora_is_an_explicit_choice_that_is_not_the_default(tmp_path):
    assert engines.defaults()["mode"] == "local"
    assert engines.MODES["lora"] == lora.PROFILE_LABEL
    chosen = dict(engines.defaults(), mode="lora", cloud_consent=False)
    engines.save(tmp_path, chosen)
    assert engines.load(tmp_path) == chosen
    assert not engines.path_for(tmp_path).read_bytes().startswith(b"\xef\xbb\xbf")


def test_preflight_refusal_keeps_the_working_engine(tmp_path, monkeypatch):
    view = panel(tmp_path, monkeypatch)
    kind, payload = "error", {"code": "lora_base_missing", "detail": str(tmp_path)}
    assert view.lora_preflight_result(kind, payload) is False
    assert view.engine_settings == engines.defaults()
    assert view.engine_testing is False
    assert view.engine_rollback is None
    assert view.engine_combo.current.call_args.args == (
        previous_index(view.engine_settings),
    )
    assert view.say.call_args.args[1].startswith(
        engines.public_error("lora_base_missing")
    )
    assert "Работавший движок сохранён" in view.say.call_args.args[1]
    assert "lora_base_missing" in view.write.call_args.args[0]
    assert not engines.path_for(tmp_path).exists()
    view.reconnect.assert_not_called()


def test_preflight_success_persists_the_choice_and_arms_the_rollback(
    tmp_path, monkeypatch
):
    view = panel(tmp_path, monkeypatch)
    payload = {"ok": True, "adapter": {"peft_type": "LORA", "rank": 8, "alpha": 16}}
    assert view.lora_preflight_result("ok", payload) is True
    assert view.engine_settings["mode"] == "lora"
    assert view.engine_settings["cloud_consent"] is False
    assert engines.load(tmp_path)["mode"] == "lora"
    assert view.engine_rollback == {"previous": engines.defaults(), "mode": "lora"}
    assert "r=8" in view.write.call_args.args[0]
    assert "alpha=16" in view.write.call_args.args[0]
    view.reconnect.assert_called_once_with()


@pytest.mark.parametrize(
    "code",
    ["lora_runtime_failed", "backend_start_timeout", "backend_exited_see_private_logs"],
)
def test_rollback_restores_the_previous_engine_after_a_failed_start(
    tmp_path, monkeypatch, code
):
    view = panel(tmp_path, monkeypatch)
    view.lora_preflight_result("ok", {"ok": True, "adapter": {"rank": 8, "alpha": 16}})
    view.handle("memory", "engine_start_error", code)
    assert view.engine_settings == engines.defaults()
    assert engines.load(tmp_path) == engines.defaults()
    assert view.engine_rollback is None
    assert view.engine_combo.current.call_args.args == (
        previous_index(view.engine_settings),
    )
    assert "начинаю откат" in view.write.call_args.args[0]
    assert "Запускаю прежний движок" in view.say.call_args.args[1]
    assert view.engine_restore_pending is True
    assert view.reconnect.call_count == 2

    view.restarting = False
    view.admission = SimpleNamespace(ready=False)
    view.memory_generation = 2
    view.handle(("memory", 1), "prompt", None)
    assert view.engine_restore_pending is True
    view.handle(("memory", 2), "engine_ready", "local")
    assert view.engine_restore_pending is False
    assert "Прежний движок восстановлен" in view.say.call_args.args[1]


def test_rollback_ignores_codes_that_are_not_about_the_new_engine(
    tmp_path, monkeypatch
):
    view = panel(tmp_path, monkeypatch)
    view.show_error = Mock()
    view.lora_preflight_result("ok", {"ok": True, "adapter": {}})
    saved = dict(view.engine_settings)
    view.handle("memory", "error", "openai_network_error_no_retry")
    assert view.engine_settings == saved
    assert view.engine_rollback is not None
    view.handle("memory", "engine_start_error", "lora_runtime_failed")
    view.handle("memory", "engine_start_error", "lora_runtime_failed")
    assert view.reconnect.call_count == 2


def test_switching_to_lora_needs_an_explicit_confirmation(tmp_path, monkeypatch):
    view = panel(tmp_path, monkeypatch)
    monkeypatch.setattr(
        dialogue_gui, "messagebox", SimpleNamespace(askyesno=Mock(return_value=False))
    )
    assert view.apply_lora_engine() is False
    assert view.engine_testing is False
    assert view.engine_combo.current.call_args.args == (
        previous_index(view.engine_settings),
    )
    assert not engines.path_for(tmp_path).exists()
    view.reconnect.assert_not_called()


def test_smoke_result_reports_adapter_evidence_or_the_code(tmp_path, monkeypatch):
    view = panel(tmp_path, monkeypatch)
    payload = {"lora_modules": 24, "rank": 8, "alpha": 16, "reply_chars": 6}
    assert view.lora_smoke_result("ok", payload) is True
    text = view.say.call_args.args[1]
    assert "LoRA-слоёв: 24" in text
    assert "6 символов" in text
    assert "lora_modules=24" in view.write.call_args.args[0]

    view = panel(tmp_path, monkeypatch)
    assert (
        view.lora_smoke_result("error", {"code": "lora_adapter_not_applied"}) is False
    )
    assert view.say.call_args.args[1] == engines.public_error(
        "lora_adapter_not_applied"
    )
    assert "lora_adapter_not_applied" in view.write.call_args.args[0]


def test_every_lora_code_has_actionable_russian_text():
    codes = [value for value in engines.ERRORS if value.startswith("lora_")]
    for code in codes:
        assert engines.ERRORS[code].startswith("Qwen3.5-4B + Martin LoRA")
    assert len(codes) >= 11


def test_smoke_child_uses_the_same_offline_profile(tmp_path, monkeypatch):
    from martin_ai.voice_dialogue import child_environment

    profile = lora.Profile(tmp_path / "base", tmp_path / "adapter")
    monkeypatch.setenv(lora.ENV_ADAPTER_DIR, str(profile.adapter_dir))
    monkeypatch.setenv("OPENAI_API_KEY", "must-stay-out-of-child")
    assert lora.ENV_ADAPTER_DIR not in child_environment()
    assert child_environment(lora_profile=True)[lora.ENV_ADAPTER_DIR] == str(
        profile.adapter_dir
    )
    process = Mock(return_value=SimpleNamespace(stdout='{"ok": true}'))
    monkeypatch.setattr(lora.subprocess, "run", process)

    assert lora.smoke(profile) == {"ok": True}
    env = process.call_args.kwargs["env"]
    assert env[lora.ENV_BASE_DIR] == str(profile.base_dir)
    assert env[lora.ENV_ADAPTER_DIR] == str(profile.adapter_dir)
    assert env["HF_HUB_OFFLINE"] == "1"
    assert "OPENAI_API_KEY" not in env
