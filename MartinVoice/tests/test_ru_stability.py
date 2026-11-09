"""Russian stability: bounded transport, truthful GUI stages and graceful shutdown."""

from __future__ import annotations

import io
import json
import threading
import time
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from martin_ai.errors import MartinAIError
from martin_ai.text_commands import _PHRASE_TO_COMMAND, parse_text_command

from martin_voice import command_dispatch as dispatch
from martin_voice.command_dispatch import CommandDispatcher, CommandJob
from martin_voice.main import _shutdown_worker
from martin_voice.speech.transcriber import SpeechTranscriber
from martin_voice.voice_events import PREFIX, describe


@pytest.mark.parametrize("phrase,command", list(_PHRASE_TO_COMMAND.items()))
def test_russian_dictionary_unchanged(phrase, command):
    assert len(_PHRASE_TO_COMMAND) == 9
    assert phrase.startswith("мартин ")
    assert parse_text_command(phrase) == command
    assert set(_PHRASE_TO_COMMAND.values()) == {
        "follow_player",
        "gather_wood",
        "gather_stone",
        "repair_restock",
    }


@pytest.mark.parametrize(
    "phrase", ["Martin, follow me", "Мартин, не руби дерево", "за мной", "просто разговор"]
)
def test_no_other_phrase_constructs_http(monkeypatch, phrase):
    client = MagicMock()
    monkeypatch.setattr(dispatch, "BridgeClient", client)
    d = CommandDispatcher()
    assert not d.submit(phrase)
    d.close()
    client.assert_not_called()


def test_russian_parameters_keep_one_small_model(tmp_path):
    model = MagicMock()
    model.transcribe.return_value = ([], SimpleNamespace(language="ru"))
    factory = MagicMock(return_value=model)
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 1600)
    tr = SpeechTranscriber(language="ru", model_factory=factory)
    tr.load()
    tr.load()
    tr.transcribe(path)
    tr.transcribe(path)
    factory.assert_called_once()
    assert factory.call_args.args == ("small",)
    assert factory.call_args.kwargs["compute_type"] == "int8"
    for call in model.transcribe.call_args_list:
        assert call.kwargs["language"] == "ru"
        assert call.kwargs["temperature"] == 0
        assert call.kwargs["task"] == "transcribe"
        assert call.kwargs["condition_on_previous_text"] is False


def test_slow_observation_does_not_delay_second_delivery(monkeypatch):
    waiting = threading.Event()
    release = threading.Event()
    second = threading.Event()
    posts = []
    events = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def command(self, command):
            posts.append(command)
            if len(posts) == 2:
                second.set()
            return {"command_id": str(len(posts)), "status": "observing"}

        def get_command(self, *args):
            waiting.set()
            assert release.wait(5)
            return {"status": "completed", "terminal": {"reason": "observation_window_expired"}}

    monkeypatch.setattr(dispatch, "BridgeClient", Client)
    monkeypatch.setattr(dispatch, "emit", lambda stage, *a, **k: events.append(stage))
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "test-only")
    d = CommandDispatcher()
    d.start()
    try:
        assert d.submit("Мартин, за мной")
        assert waiting.wait(3)
        assert d.submit("Мартин, руби дерево")
        assert second.wait(2), "observer blocked delivery worker"
        assert len(posts) == 2
    finally:
        release.set()
        d.close()
    assert not d._thread.is_alive() and not d._observer.is_alive()
    assert "sent" in events and "accepted" in events
    assert not d.submit("Мартин, за мной")
    d.start()
    assert len(posts) == 2


def test_queued_commands_not_sent_after_off(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(dispatch, "BridgeClient", factory)
    d = CommandDispatcher()
    d.submit("Мартин, за мной")
    d.close()
    d.start()
    assert d._thread is None
    factory.assert_not_called()


def test_shutdown_waits_for_inference_instead_of_claiming_success():
    worker = MagicMock()
    worker.shutdown.side_effect = [
        SimpleNamespace(thread_stopped=False),
        SimpleNamespace(thread_stopped=True, remaining_tasks=0),
    ]
    _shutdown_worker(worker)
    assert worker.shutdown.call_count == 2


@pytest.mark.parametrize(
    "reason,expected",
    [("mode_confirmed", "mode_confirmed"), ("observation_window_expired", "observation_timeout")],
)
def test_terminal_observation_is_not_proof_of_action(monkeypatch, reason, expected):
    events = []
    monkeypatch.setattr(dispatch, "emit", lambda stage, *a, **k: events.append((stage, k)))
    job = CommandJob("Мартин, руби дерево", "gather_wood", "one", time.monotonic())
    CommandDispatcher._report(
        job,
        {"status": "completed", "terminal": {"reason": reason}, "execution_verified": False},
        time.monotonic(),
    )
    assert expected in [stage for stage, _ in events]
    assert events[-1][0] == "unverified"
    assert events[-1][1]["execution_verified"] is False
    if reason == "observation_window_expired":
        message = describe({"stage": expected})
        assert "не доказывает невыполнение" in message


def test_secret_free_transport_error_and_stt_lifecycle(monkeypatch, capsys):
    token = "de" * 32

    class Client:
        def __init__(self, *a, **k):
            pass

        def command(self, *a):
            raise MartinAIError("timeout", token)

    monkeypatch.setattr(dispatch, "BridgeClient", Client)
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    d = CommandDispatcher()
    assert d.submit("Мартин, за мной")
    d._dispatch(d._queue.get_nowait())
    output = capsys.readouterr().out
    assert token not in output and "timeout" in output
    from martin_voice.gui_process import VoiceSession

    session = VoiceSession()
    session._read_output(SimpleNamespace(stdout=io.StringIO(output)))
    assert not session._fault.is_set()
    assert all(kind != "state" for kind, _ in list(session.events.queue))


def test_gui_displays_distinct_stages_and_ignores_old_confirmation():
    from martin_voice.gui import ControlPanel

    panel = SimpleNamespace(
        delivery_id="", delivery_stages=set(), delivery=MagicMock(), append=MagicMock()
    )
    for stage in ["recognized", "sent", "accepted", "mode_confirmed", "unverified"]:
        ControlPanel.show_voice(panel, json.dumps({"stage": stage, "utterance": "latest"}))
    text = panel.delivery.set.call_args.args[0]
    for phrase in [
        "Распознано ✓",
        "Отправлено ✓",
        "Принято Bridge ✓",
        "Подтверждён режим ✓",
        "Фактическое действие не проверено",
    ]:
        assert phrase in text
    panel.delivery.set.reset_mock()
    ControlPanel.show_voice(panel, json.dumps({"stage": "mode_confirmed", "utterance": "older"}))
    panel.delivery.set.assert_not_called()


def test_bad_voice_event_never_breaks_reader():
    from martin_voice.gui_process import VoiceSession

    session = VoiceSession()
    session._read_output(SimpleNamespace(stdout=io.StringIO(PREFIX + "not json\n")))
    assert not session._fault.is_set()


@pytest.mark.parametrize("status", ["refused", "aborted"])
def test_bridge_refusal_is_visible_beyond_transport_acceptance(status):
    description = describe(
        {
            "stage": "unverified",
            "status": status,
            "command": "follow_player",
            "reason": "superseded",
        }
    )
    assert ("отказал" if status == "refused" else "прервал") in description
    assert "Фактическое действие не проверено" in description
