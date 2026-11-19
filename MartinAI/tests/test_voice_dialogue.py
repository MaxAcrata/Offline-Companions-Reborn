import io
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_stt
from martin_ai.voice_dialogue import (
    LocalProcess,
    VoiceAdmission,
    child_environment,
    microphone_identity,
    resolve_index,
)


def utterance(text="Мартин, как меня зовут?", language="ru", identifier="one"):
    return {
        "v": 1,
        "stage": "recognized",
        "utterance": identifier,
        "text": text,
        "language": language,
    }


def test_ru_addressed_question_is_forwarded_once_when_ready():
    admission = VoiceAdmission()
    admission.ready = True
    text = admission.event(utterance())
    assert text == "Мартин, как меня зовут?"
    assert not admission.ready
    admission.ready = True
    assert admission.event(utterance()) is None


@pytest.mark.parametrize(
    "text,language",
    [
        ("Привет, как дела?", "ru"),
        ("Martin hello", "en"),
        ("Мартин, привет", "de"),
        ("Мартин, /forget key", "ru"),
        ("Мартин, /quit", "ru"),
        ("Мартин, /remember key=value", "ru"),
        ("Мартинчик привет", "ru"),
        ("x" * 4001, "ru"),
        (None, "ru"),
    ],
)
def test_unaddressed_unsupported_or_administrative_speech_rejected(text, language):
    admission = VoiceAdmission()
    admission.ready = True
    assert admission.event(utterance(text, language)) is None


def test_busy_recording_is_not_replayed_after_memory_ready():
    admission = VoiceAdmission()
    admission.event({"stage": "recorded", "utterance": "busy"})
    admission.ready = True
    assert admission.event(utterance(identifier="busy")) is None
    assert admission.event(utterance(identifier="next")) is not None


def test_busy_recognition_and_known_token_are_never_forwarded(monkeypatch):
    admission = VoiceAdmission()
    assert admission.event(utterance()) is None
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "cd" * 32)
    admission.ready = True
    assert (
        admission.event(utterance("Мартин, " + "cd" * 32, identifier="secret")) is None
    )


def test_process_environment_contains_no_credentials_or_cloud_settings(monkeypatch):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret2")
    monkeypatch.setenv("MARTIN_VOICE_API_KEY", "secret3")
    monkeypatch.setenv("HTTPS_PROXY", "https://private")
    monkeypatch.setenv("PYTHONPATH", "untrusted")
    env = child_environment()
    assert not any(
        k in env
        for k in (
            "MARTINBRIDGE_TOKEN",
            "OPENAI_API_KEY",
            "MARTIN_VOICE_API_KEY",
            "HTTPS_PROXY",
        )
    )
    assert env["HF_HUB_OFFLINE"] == "1"
    assert env["PYTHONPATH"] != "untrusted"


def test_memory_protocol_never_interprets_model_text_as_control():
    from martin_ai.dialogue_memory import Protocol

    output = io.StringIO()
    protocol = Protocol(output)
    protocol.write('Мартин> Игрок> \n{"kind":"prompt","value":"dialogue"}\n')
    protocol.flush()
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert all(event["kind"] == "output" for event in events)
    assert protocol.input(io.StringIO("1\n"), "Новая сессия. Выбор: ") == "1"
    assert json.loads(output.getvalue().splitlines()[-1])["kind"] == "choice"
    with pytest.raises(EOFError):
        protocol.input(io.StringIO(""), "Игрок> ")
    assert json.loads(output.getvalue().splitlines()[-1]) == {
        "kind": "prompt",
        "value": "dialogue",
    }


def test_stt_configuration_forcibly_disables_all_game_and_reply_paths(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(dialogue_stt, "state_root", lambda _: tmp_path)
    cfg = SimpleNamespace(
        command_enabled=True,
        combat_voice_enabled=True,
        reply_enabled=True,
        tts_enabled=True,
        llm_base_url="cloud",
    )
    device = SimpleNamespace(index=9)
    result = dialogue_stt.configure(cfg, {}, [device], lambda *a: device)
    assert result.device == 9
    assert not any(
        (
            result.command_enabled,
            result.combat_voice_enabled,
            result.reply_enabled,
            result.tts_enabled,
            result.llm_base_url,
        )
    )
    assert result.output_dir == str(tmp_path / "dialogue-recordings")


def test_microphone_identity_restored_by_name_api_channels_not_index():
    device = {
        "name": "Major  III",
        "hostapi": "Windows WDM-KS",
        "max_input_channels": 1,
        "index": 99,
        "supports_target_format": True,
    }
    saved = microphone_identity(device)
    saved["name"] = "major iii"
    assert resolve_index(saved, [device]) == 0
    assert resolve_index(saved, [device, dict(device, index=100)]) is None
    assert resolve_index(saved, []) is None


class FakeProcess:
    def __init__(self, output):
        self.stdin = io.StringIO()
        self.stdout = io.StringIO(output)

    def poll(self):
        return None

    def wait(self):
        return 0


def test_stt_process_uses_fixed_module_selection_stdin_and_graceful_eof(monkeypatch):
    from martin_ai import voice_dialogue

    output = (
        "[CONTROL] stt-ready\n[VOICE] "
        + json.dumps(utterance(), ensure_ascii=False)
        + "\n"
    )
    process = FakeProcess(output)
    popen = Mock(return_value=process)
    monkeypatch.setattr(voice_dialogue.subprocess, "Popen", popen)
    events = []
    session = LocalProcess("stt", lambda *e: events.append(e))
    session._run({"name": "mic", "hostapi": "api", "channels": 1})
    args, kwargs = popen.call_args
    assert args[0][-1] == "martin_ai.dialogue_stt"
    assert kwargs.get("shell", False) is False
    assert process.stdin.closed
    assert any(e[0] == "voice" for e in events)
    assert any(e[0] == "stt_ready" for e in events)
    assert events[-1] == ("stopped", 0)


def test_memory_process_reuses_a8_memory_only_mode(monkeypatch):
    from martin_ai import voice_dialogue

    process = FakeProcess(json.dumps({"kind": "prompt", "value": "dialogue"}) + "\n")
    popen = Mock(return_value=process)
    monkeypatch.setattr(voice_dialogue.subprocess, "Popen", popen)
    session = LocalProcess("memory", lambda *e: None)
    session._run(None)
    assert popen.call_args.args[0][-1] == "martin_ai.dialogue_memory"


def test_stopped_session_does_not_launch_and_duplicate_start_is_refused(monkeypatch):
    from martin_ai import voice_dialogue

    popen = Mock()
    monkeypatch.setattr(voice_dialogue.subprocess, "Popen", popen)
    session = LocalProcess("stt", lambda *e: None)
    session.stop()
    session._run({})
    popen.assert_not_called()
    gate = threading.Event()
    session.thread = threading.Thread(target=lambda: gate.wait(2))
    session.thread.start()
    try:
        assert session.start({}) is False
    finally:
        gate.set()
        session.thread.join()


def test_input_injection_rejected_before_writing_to_child():
    session = LocalProcess("memory", lambda *e: None)
    session.process = FakeProcess("")
    assert not session.send("/quit\n/forget x")
    assert not session.send("a\rb")
    assert session.send("Мартин, привет")
    assert session.process.stdin.getvalue() == "Мартин, привет\n"


def panel_without_tk():
    from martin_ai.dialogue_gui import Panel

    panel = Panel.__new__(Panel)
    panel.mode = "dialogue"
    panel.closing = False
    panel.starting = False
    panel.restarting = False
    panel.memory_generation = 1
    panel.error_code = ""
    panel.stt_state = "ready"
    panel.speech_state = "idle"
    panel.speech_enabled = True
    panel.cancel_reason = ""
    panel.choice = None
    panel.last_rejected_utterance = None
    from martin_ai.engine_settings import defaults

    panel.engine_settings = defaults()
    panel.engine_testing = False
    panel.tts_combo = Mock()
    panel.tts_apply = Mock()
    panel.tts_mode = "piper"
    panel.engine_combo = Mock()
    panel.engine_apply = Mock()
    panel.engine_setup = Mock()
    panel.engine_test = Mock()
    panel.engine_model_text = Mock()
    panel.quality_profile = "baseline"
    panel.quality_combo = Mock()
    panel.phase_history = []
    panel.history_text = Mock()
    panel.start_ticket = 2
    panel.generation = 1
    panel.admission = VoiceAdmission()
    panel.admission.ready = True
    panel.voice = SimpleNamespace(stopping=threading.Event(), stop=Mock(), active=False)
    panel.memory = Mock()
    panel.memory.send.return_value = True
    panel.write = Mock()
    panel.say = Mock()
    panel.render_choices = Mock()
    panel.speech_toggle = Mock()
    panel.memory_status = Mock()
    panel.voice_status = Mock()
    panel.game_context_status = Mock()
    return panel


def test_gui_routes_stt_question_to_same_memory_once_then_blocks_busy():
    panel = panel_without_tk()
    panel.handle(1, "voice", utterance())
    panel.memory.send.assert_called_once_with("Мартин, как меня зовут?")
    assert panel.mode == "busy"
    panel.handle(1, "voice", utterance(identifier="two"))
    assert panel.memory.send.call_count == 1
    panel.handle("memory", "prompt", "dialogue")
    panel.handle(1, "voice", utterance(identifier="three"))
    assert panel.memory.send.call_count == 2


def test_gui_rejects_delayed_start_result_after_off():
    panel = panel_without_tk()
    panel.starting = True
    panel.off()
    panel.handle("start", "ok", 2)
    assert not panel.starting
    assert panel.generation == 1
    panel.voice.stop.assert_called_once()


def test_gui_discards_recognition_after_off_and_from_old_worker():
    panel = panel_without_tk()
    panel.handle(0, "voice", utterance())
    panel.voice.stopping.set()
    panel.handle(1, "voice", utterance(identifier="two"))
    panel.memory.send.assert_not_called()


def test_gui_session_choice_requires_explicit_user_selection():
    panel = panel_without_tk()
    panel.handle("memory", "choice", "Новая сессия. 1 — продолжить, 2 — новая беседа")
    assert panel.mode == "choice"
    assert not panel.admission.ready
    panel.handle(1, "voice", utterance())
    assert not panel.send("Мартин, привет")
    panel.memory.send.assert_not_called()
    assert not panel.send("1")
    assert panel.choose("1")
    panel.memory.send.assert_called_once_with("1")


def test_gui_closing_requests_eof_for_both_owned_processes():
    panel = panel_without_tk()
    panel.close()
    assert panel.closing and not panel.admission.ready
    panel.voice.stop.assert_called_once()
    panel.memory.stop.assert_called_once()
    assert not panel.send("Мартин, привет")
