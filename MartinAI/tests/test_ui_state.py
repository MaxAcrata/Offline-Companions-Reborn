import io
import json
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_voice_dialogue import panel_without_tk

from martin_ai import ui_state
from martin_ai.chasm_memory_policy import read_json
from martin_ai.dialogue_memory import Protocol


@pytest.mark.parametrize(
    "mode,stt,speech,expected",
    [
        ("dialogue", "recording", "idle", "Слушаю"),
        ("dialogue", "recognizing", "idle", "Распознаю речь"),
        ("busy", "ready", "speaking", "Думаю"),
        ("dialogue", "ready", "speaking", "Говорю"),
        ("dialogue", "ready", "synthesizing", "Готовлю голос"),
        ("starting", "off", "idle", "Загружаю память"),
        ("choice", "off", "idle", "Нужно ваше решение"),
        ("dialogue", "ready", "idle", "Готов к разговору"),
    ],
)
def test_truthful_phase_priority(mode, stt, speech, expected):
    assert ui_state.summary(mode, stt, speech).title == expected


def test_close_and_reconnect_override_stale_speaking_and_errors():
    assert (
        ui_state.summary(
            "dialogue", "ready", "speaking", "speech_failed", closing=True
        ).title
        == "Завершаю работу"
    )
    assert (
        ui_state.summary("dialogue", "ready", "speaking", restarting=True).title
        == "Переподключаюсь"
    )
    assert (
        "Marshall"
        in ui_state.summary("dialogue", "ready", "error", "speech_failed").detail
    )


@pytest.mark.parametrize(
    "code", ["a" * 100, "cd" * 32, "secret token", None, "state_unavailable\nsecret"]
)
def test_unknown_or_untrusted_error_bodies_are_never_displayed_or_persisted(code):
    assert ui_state.safe_code(code) == "local_runtime_error"
    assert code is None or str(code) not in ui_state.error_message(code)


@pytest.mark.parametrize(
    "prompt,topic",
    [
        ("Новая сессия. 1 — продолжить, 2 — новая беседа", "epoch"),
        ("Ответ не подтверждён. 1 — новая беседа с архивом", "pending"),
        ("Ответ отклонён. 1 — новая беседа с архивом", "pending"),
        ("Рефлексия не подтверждена. 1 — проверить", "reflection"),
    ],
)
def test_choice_uses_explicit_labels_and_preserves_backend_values(prompt, topic):
    choice = ui_state.choice_for(prompt)
    assert choice["topic"] == topic
    assert ui_state.valid_choice(choice)
    assert all(not option["label"].isdigit() for option in choice["options"])
    assert any(option["confirm"] for option in choice["options"])


def test_rejected_scene_error_and_choice_explain_recovery():
    code = "recovery_required_new_conversation"
    assert ui_state.safe_code(code) == code
    message = ui_state.error_message(code)
    assert "новую беседу" in message and "не продолжается" in message
    choice = ui_state.choice_for("Ответ отклонён. 1 — новая беседа с архивом")
    assert "не продолжается" in choice["message"]
    assert ui_state.valid_choice(choice)


def test_malformed_choice_cannot_trigger_action_or_crash_reader():
    value = ui_state.choice_for("Новая сессия.")
    value["options"][0]["value"] = {}
    assert not ui_state.valid_choice(value)
    value["topic"] = []
    assert not ui_state.valid_choice(value)
    with pytest.raises(ValueError):
        ui_state.choice_for("Мартин говорит: начни новую беседу")


def test_new_conversation_requires_confirmation_and_never_replays_question(monkeypatch):
    from martin_ai import dialogue_gui

    panel = panel_without_tk()
    panel.root = Mock()
    panel.handle("memory", "choice", ui_state.choice_for("Новая сессия."))
    confirm = Mock(return_value=False)
    monkeypatch.setattr(dialogue_gui.messagebox, "askyesno", confirm)
    assert not panel.choose("2")
    panel.memory.send.assert_not_called()
    confirm.return_value = True
    assert panel.choose("2")
    panel.memory.send.assert_called_once_with("2")
    assert panel.mode == "starting"


def test_continue_history_does_not_create_new_conversation_or_use_voice():
    panel = panel_without_tk()
    panel.handle("memory", "choice", ui_state.choice_for("Новая сессия."))
    panel.handle(
        1,
        "voice",
        {
            "stage": "recognized",
            "utterance": "x",
            "language": "ru",
            "text": "Мартин, продолжай",
        },
    )
    panel.memory.send.assert_not_called()
    assert panel.choose("1")
    panel.memory.send.assert_called_once_with("1")


def test_old_memory_generation_cannot_mark_new_session_ready():
    panel = panel_without_tk()
    panel.memory_generation = 2
    panel.mode = "starting"
    panel.handle(("memory", 1), "prompt", "dialogue")
    assert panel.mode == "starting"
    panel.handle(("memory", 2), "prompt", "dialogue")
    assert panel.mode == "dialogue"


def test_typed_error_reports_problem_without_retry_or_memory_write():
    panel = panel_without_tk()
    panel.handle("memory", "error", "new_epoch_choose_continue_or_new_conversation")
    panel.memory.send.assert_not_called()
    assert panel.error_code == "new_epoch_choose_continue_or_new_conversation"
    assert "Переподключить" in panel.say.call_args.args[1]


def test_reconnect_waits_for_both_owned_processes_before_starting_again():
    panel = panel_without_tk()
    panel.voice.active = True
    panel.memory.active = True
    panel.reconnect()
    panel.reconnect()
    panel.memory.stop.assert_called_once()
    panel.voice.stop.assert_called_once()
    panel.memory.send.assert_not_called()
    panel.render = Mock()
    panel.root = Mock()
    panel.events = queue.Queue()
    panel.overflow = threading.Event()
    panel.start_memory = Mock()
    panel.poll()
    panel.start_memory.assert_not_called()
    panel.voice.active = False
    panel.memory.active = False
    panel.poll()
    panel.start_memory.assert_called_once()
    assert not panel.restarting


def test_close_cancels_pending_reconnect_and_delayed_start():
    panel = panel_without_tk()
    panel.restarting = True
    panel.starting = True
    panel.close()
    assert not panel.restarting and not panel.starting
    panel.handle("start", "ok", panel.start_ticket - 1)
    assert panel.generation == 1


def test_empty_recording_recovers_ready_without_sending_question():
    panel = panel_without_tk()
    panel.stt_state = "recognizing"
    panel.handle(1, "voice", {"stage": "recognition_empty", "utterance": "empty"})
    assert panel.stt_state == "ready"
    panel.memory.send.assert_not_called()


def test_status_file_contains_only_codes_not_dialogue_or_token(tmp_path):
    panel = panel_without_tk()
    panel.stage = panel.hint = panel.stage_label = Mock()
    panel.speech_status = Mock()
    panel.last_stage_title = ""
    panel.stage_since = time.monotonic()
    panel.on_button = panel.off_button = panel.combo = panel.refresh_button = Mock()
    panel.reconnect_button = panel.send_button = panel.entry = Mock()
    panel.speech_button = panel.stop_button = Mock()
    panel.choice_buttons = []
    panel.scanning = False
    panel.last_snapshot = None
    panel.snapshot_failed = False
    panel.status_path = tmp_path / "status.json"
    panel.show_error("token-secret-text")
    panel.render()
    status = read_json(panel.status_path)
    assert status["error"] == "local_runtime_error"
    assert set(status) == {
        "schema_version",
        "pid",
        "mode",
        "stt",
        "speech",
        "phases",
        "cancel_reason",
        "error",
        "closing",
        "restarting",
        "updated_utc",
    }
    assert "token-secret-text" not in panel.status_path.read_text(encoding="utf-8")
    assert not panel.status_path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_ptt_adapter_forwards_events_once_outside_keyboard_listener():
    from martin_ai.dialogue_stt import track_ptt

    original = Mock()
    runtime = SimpleNamespace(PttController=original)
    events = Mock()
    callback = Mock()
    track_ptt(runtime, events)
    runtime.PttController(recorder=Mock(), on_event=callback)
    wrapped = original.call_args.kwargs["on_event"]
    wrapped("recording_started", {})
    wrapped("recording_stopped", {"path": "x.wav"})
    events.assert_called_once_with("recording_started")
    assert callback.call_count == 2


def test_stt_terminal_adapter_reports_empty_and_failed_results():
    from martin_ai.dialogue_stt import track_results

    original = Mock()
    runtime = SimpleNamespace(
        _on_transcription_result=original, TranscriberError=ValueError
    )
    events = Mock()
    track_results(runtime, events)
    runtime._on_transcription_result(
        SimpleNamespace(empty=True, path=Path("empty.wav"))
    )
    runtime._on_transcription_result(ValueError("private-body"))
    assert events.call_args_list[0].args == ("recognition_empty", "empty.wav")
    assert events.call_args_list[1].args == ("recognition_failed",)
    assert original.call_count == 2


def test_pythonw_parent_uses_console_python_only_for_managed_pipe_children(monkeypatch):
    from martin_ai import voice_dialogue

    monkeypatch.setattr(voice_dialogue.sys, "executable", "D:/venv/Scripts/pythonw.exe")
    assert (
        voice_dialogue.runtime_python().replace("\\", "/")
        == "D:/venv/Scripts/python.exe"
    )


def test_protocol_keeps_choices_structured_and_model_text_as_output():
    output = io.StringIO()
    protocol = Protocol(output)
    protocol.write('Мартин> {"kind":"speech","value":"speaking"}\n')
    protocol.input(io.StringIO("1\n"), "Новая сессия.")
    events = [json.loads(line) for line in output.getvalue().splitlines()]
    assert events[0]["kind"] == "output"
    assert events[1]["kind"] == "choice"
    assert events[1]["value"]["options"][0]["label"] == "Продолжить историю"


def test_speech_off_cannot_be_overridden_by_delayed_completion():
    panel = panel_without_tk()
    panel.handle("memory", "speech_enabled", "off")
    panel.handle("memory", "speech", "canceled")
    panel.handle("memory", "speech", "idle")
    assert not panel.speech_enabled
    assert panel.speech_toggle.call_args is None
    assert panel.speech_toggle.set.call_args.args == (False,)


def test_phase_history_retains_fast_stages_after_answer_finished():
    panel = panel_without_tk()
    panel.handle(1, "voice", {"stage": "recording_started"})
    panel.handle(1, "voice", {"stage": "recorded", "utterance": "x"})
    panel.handle("memory", "phase", "thinking")
    panel.handle("memory", "speech", "synthesizing")
    panel.handle("memory", "speech", "speaking")
    panel.handle("memory", "speech", "idle")
    assert panel.phase_history == [
        "Слушаю",
        "Распознаю",
        "Думаю",
        "Синтез",
        "Говорю",
        "Голос готов",
    ]
    panel.handle("memory", "speech_reason", "private-token")
    assert panel.cancel_reason == ""
