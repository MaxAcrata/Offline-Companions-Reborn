import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_speech as speech
from martin_ai.chasm_memory_policy import HomeError, read_json
from martin_ai.chasm_memory_store import atomic_json


def wait_for(predicate, timeout=3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        threading.Event().wait(0.01)
    raise AssertionError("background condition timed out")


class Synth:
    def __init__(self, gate=None):
        self.calls = []
        self.gate = gate
        self.started = threading.Event()

    def synthesize(self, text, language):
        self.calls.append((text, language))
        self.started.set()
        if self.gate is not None:
            assert self.gate.wait(3)
        return SimpleNamespace(pcm=b"00", samplerate=22050, channels=1, sampwidth=2)


class Player:
    def __init__(self, block=False):
        self.calls = []
        self.block = block
        self.started = threading.Event()
        self.finished = threading.Event()

    def play_blocking(self, *args, cancelled):
        self.calls.append(args)
        self.started.set()
        if self.block:
            assert cancelled.wait(3)
        self.finished.set()


@pytest.mark.parametrize("value", ["", " ", None, "x" * 4001, "```only code```"])
def test_empty_long_or_non_text_not_synthesized(value):
    with pytest.raises(HomeError):
        speech.speech_text(value)


def test_text_cleanup_and_secret_refusal(monkeypatch):
    assert (
        speech.speech_text("**Привет!** https://example.test\n```code```") == "Привет!"
    )
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "cd" * 32)
    with pytest.raises(HomeError):
        speech.speech_text("cd" * 32)


@pytest.mark.parametrize(
    "field,value",
    [
        ("token", "secret"),
        ("enabled", 1),
        ("speed", True),
        ("speed", 0),
        ("speed", 3),
        ("output_device", True),
        ("output_device", -1),
        ("schema_version", True),
    ],
)
def test_invalid_settings_never_reset(tmp_path, field, value):
    path = tmp_path / "speech-settings.json"
    data = speech.speech_settings(path)
    data[field] = value
    atomic_json(path, data)
    before = path.read_bytes()
    with pytest.raises(HomeError):
        speech.speech_settings(path)
    assert path.read_bytes() == before


def test_single_backend_loaded_once_and_actual_audio_format_forwarded():
    synth, player = Synth(), Player()
    factory = Mock(return_value=(synth, player))
    with speech.DialogueSpeech(factory, report=lambda _: None) as speaker:
        speaker.speak("Первый ответ")
        wait_for(lambda: len(player.calls) == 1)
        speaker.speak("Второй ответ")
        wait_for(lambda: len(player.calls) == 2)
    factory.assert_called_once()
    assert player.calls[0] == (b"00", 22050, 1, 2)
    assert synth.calls == [("Первый ответ", "ru"), ("Второй ответ", "ru")]
    assert not speaker._worker.is_alive() and not speaker._watcher.is_alive()


def test_latest_pending_replaces_old_and_synthesis_cancel_skips_play():
    gate = threading.Event()
    synth, player = Synth(gate), Player()
    with speech.DialogueSpeech(
        lambda: (synth, player), report=lambda _: None
    ) as speaker:
        speaker.speak("Устаревший ответ")
        assert synth.started.wait(2)
        speaker.speak("Промежуточный ответ")
        speaker.speak("Актуальный ответ")
        gate.set()
        wait_for(lambda: len(player.calls) == 1)
    assert [text for text, _ in synth.calls] == ["Устаревший ответ", "Актуальный ответ"]


@pytest.mark.parametrize("trigger", ["key", "guard", "cancel", "close"])
def test_playback_cancels_without_replay(trigger):
    key, valid = threading.Event(), threading.Event()
    valid.set()
    player = Player(block=True)
    speaker = speech.DialogueSpeech(
        lambda: (Synth(), player),
        key_down=key.is_set,
        guard=valid.is_set,
        report=lambda _: None,
    )
    try:
        speaker.speak("Длинный ответ")
        assert player.started.wait(2)
        if trigger == "key":
            key.set()
        elif trigger == "guard":
            valid.clear()
        elif trigger == "cancel":
            speaker.cancel()
        else:
            speaker.close()
        assert player.finished.wait(2)
        assert len(player.calls) == 1
    finally:
        speaker.close()


def test_guard_or_held_ptt_prevents_loading_backend():
    factory = Mock()
    with speech.DialogueSpeech(
        factory, guard=lambda: False, report=lambda _: None
    ) as speaker:
        speaker.speak("Нельзя говорить")
        wait_for(lambda: speaker._pending is None)
    factory.assert_not_called()
    with speech.DialogueSpeech(
        factory, key_down=lambda: True, report=lambda _: None
    ) as speaker:
        speaker.speak("И снова нельзя")
        wait_for(lambda: speaker._pending is None)
    factory.assert_not_called()


def test_backend_errors_are_redacted_and_text_channel_remains_available():
    reports = []
    factory = Mock(side_effect=RuntimeError("secret-model-path-token"))
    with speech.DialogueSpeech(factory, report=reports.append) as speaker:
        speaker.speak("Ответ в консоли уже сохранён")
        wait_for(lambda: bool(reports))
        assert speaker.command("/speech off")
        speaker.speak("Не озвучивать")
    assert "secret-model-path-token" not in " ".join(reports)
    assert factory.call_count == 1


def test_home_error_reports_allowlisted_code_instead_of_unknown():
    reports = []
    factory = Mock(side_effect=HomeError("combat_version_changed"))
    with speech.DialogueSpeech(factory, report=reports.append) as speaker:
        speaker.speak("Ответ сохранён текстом")
        wait_for(lambda: bool(reports))
    joined = " ".join(reports)
    assert "HomeError/combat_version_changed" in joined
    assert "HomeError/unknown" not in joined


def test_unlisted_error_code_stays_unknown_without_exception_body():
    reports = []
    factory = Mock(side_effect=HomeError("not_an_allowlisted_code"))
    with speech.DialogueSpeech(factory, report=reports.append) as speaker:
        speaker.speak("Ответ сохранён текстом")
        wait_for(lambda: bool(reports))
    joined = " ".join(reports)
    assert "not_an_allowlisted_code" not in joined
    assert "HomeError/unknown" in joined


def test_prepare_for_ui_reports_allowlisted_code():
    reports = []
    factory = Mock(side_effect=HomeError("speech_model_missing_or_changed"))
    with speech.DialogueSpeech(factory, report=reports.append) as speaker:
        assert not speaker.prepare_for_ui()
    joined = " ".join(reports)
    assert "HomeError/speech_model_missing_or_changed" in joined
    assert "HomeError/unknown" not in joined


def test_speech_controls_persist_without_changing_dialogue_files(tmp_path):
    path = tmp_path / "speech-settings.json"
    data = speech.speech_settings(path)

    def save(enabled):
        data["enabled"] = enabled
        atomic_json(path, data)

    factory = Mock()
    with speech.DialogueSpeech(
        factory, save_enabled=save, report=lambda _: None
    ) as speaker:
        assert speaker.command("/speech off")
        assert read_json(path)["enabled"] is False
        speaker.speak("Не произносить")
        assert speaker.command("/speech on")
        assert read_json(path)["enabled"] is True
        assert speaker.command("/speech stop")
        assert not speaker.command("/remember key=value")
    factory.assert_not_called()
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_model_mismatch_refused_before_import_or_execution(tmp_path, monkeypatch):
    from martin_ai import character_launcher

    monkeypatch.setattr(character_launcher, "verify_combat", Mock())
    load = Mock()
    monkeypatch.setattr(speech, "load_module", load)
    with pytest.raises(HomeError, match="speech_model_missing_or_changed"):
        speech.build_backend(tmp_path, tmp_path, {"speed": 1, "output_device": None})
    load.assert_not_called()


def test_dialogue_guard_checks_binding_and_epoch_without_game_posts(
    tmp_path, monkeypatch
):
    from martin_ai import character_launcher

    monkeypatch.setattr(character_launcher, "state_root", lambda _: tmp_path)
    voice = tmp_path / "MartinVoice"
    voice.mkdir()
    atomic_json(voice / "config.json", {"ptt_key": "ctrl_l"})
    monkeypatch.setattr(speech, "key_reader", lambda _: lambda: False)
    bridge = Mock()
    bridge.current.return_value = (("world", 7, "martin"), "context")
    dialogue = SimpleNamespace(
        identity=SimpleNamespace(world_uid="world", companion_id="martin"),
        bridge=bridge,
        load=lambda: {"epoch": 7},
    )
    with speech.for_dialogue(tmp_path, tmp_path, dialogue) as speaker:
        assert speaker.guard()
        bridge.current.return_value = (("world", 8, "martin"), "context")
        assert not speaker.guard()
    bridge.request.assert_not_called()


@pytest.mark.parametrize(
    "speech_unavailable,once_speech", [(False, False), (True, False), (False, True)]
)
def test_cli_only_speaks_successful_model_answers(
    tmp_path, monkeypatch, speech_unavailable, once_speech
):
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    from martin_ai import chasm_memory_a4 as cli

    bridge = Mock()
    bridge.current.return_value = (("world", 7, "martin"), "context")
    bridge.current_details.return_value = (*bridge.current.return_value, {}, False)
    monkeypatch.setattr(cli, "LocalJSON", lambda *a, **k: bridge)
    homes = Mock(base=tmp_path)
    monkeypatch.setattr(cli, "MemoryHomes", lambda _: homes)
    monkeypatch.setattr(cli, "home_lock", lambda _: nullcontext())
    monkeypatch.setattr(cli, "configure_journaling", lambda *a, **k: None)
    monkeypatch.setattr(cli, "Backends", lambda *a: SimpleNamespace(run=nullcontext))
    dialogue = Mock()
    dialogue.verified_details = (
        ("world", 7, "martin"),
        {"observed_at_utc": "2026-11-17T12:00:00+00:00"},
        True,
    )
    dialogue.fact_command.side_effect = lambda text: (
        '{"key":"k","value":"v"}' if text == "/recall k" else None
    )
    dialogue.ask.side_effect = ["Подтверждённый ответ", HomeError("state_unavailable")]
    monkeypatch.setattr(cli, "MemoryDialogue", lambda *a: dialogue)
    monkeypatch.setattr(cli, "Reflection", lambda *a: Mock())
    speaker = MagicMock()
    speaker.__enter__.return_value = speaker
    speaker.command.side_effect = lambda text: text == "/speech off"
    factory = Mock(return_value=speaker)
    if speech_unavailable:
        factory.side_effect = HomeError("speech_model_missing_or_changed")
    lines = iter(["Привет", "Второй вопрос", "/recall k", "/quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    args = ["--once", "/speech off"] if once_speech else []
    events = Mock()
    assert cli.main(args, speech_factory=factory, events=events) == 0
    if not once_speech:
        assert ("answer", "Подтверждённый ответ") in [
            c.args for c in events.call_args_list
        ]
        assert ("error", "state_unavailable") in [c.args for c in events.call_args_list]
    assert dialogue.ask.call_count == (0 if once_speech else 2)
    if speech_unavailable:
        speaker.speak.assert_not_called()
    else:
        if once_speech:
            speaker.speak.assert_not_called()
        else:
            speaker.speak.assert_called_once_with("Подтверждённый ответ")
        assert speaker.cancel.call_count == (1 if once_speech else 4)
        speaker.__exit__.assert_called_once()


def test_speech_lifecycle_events_do_not_confuse_ready_with_speaking():
    synth, player = Synth(), Player()
    events = Mock()
    with speech.DialogueSpeech(
        lambda: (synth, player), events=events, report=lambda _: None
    ) as speaker:
        speaker.speak("Проверка статусов")
        wait_for(lambda: ("speech", "idle") in [c.args for c in events.call_args_list])
    stages = [c.args[1] for c in events.call_args_list if c.args[0] == "speech"]
    assert stages[:4] == ["loading", "synthesizing", "speaking", "idle"]


def test_speech_failure_is_a_safe_typed_event_without_retry():
    player = Mock()
    player.play_blocking.side_effect = RuntimeError("private-token-body")
    factory = Mock(return_value=(Synth(), player))
    events = Mock()
    reports = []
    with speech.DialogueSpeech(
        factory, events=events, report=reports.append
    ) as speaker:
        speaker.speak("Вопрос уже отвечен")
        wait_for(
            lambda: (
                ("error", "speech_failed") in [c.args for c in events.call_args_list]
            )
        )
    factory.assert_called_once()
    player.play_blocking.assert_called_once()
    assert "private-token-body" not in " ".join(reports)


def test_gui_voice_is_prepared_before_accepting_first_question(tmp_path, monkeypatch):
    from martin_ai import character_launcher
    from martin_ai.chasm_memory_store import atomic_json

    monkeypatch.setattr(character_launcher, "state_root", lambda _: tmp_path)
    (tmp_path / "MartinVoice").mkdir()
    atomic_json(tmp_path / "MartinVoice/config.json", {"ptt_key": "ctrl_l"})
    monkeypatch.setattr(speech, "key_reader", lambda _: lambda: False)
    bridge = Mock()
    bridge.current.return_value = (("world", 7, "martin"), "context")
    dialogue = SimpleNamespace(
        bridge=bridge,
        identity=SimpleNamespace(world_uid="world", companion_id="martin"),
        load=lambda: {"epoch": 7},
    )
    main_thread = threading.get_ident()
    factory = Mock(
        side_effect=lambda *a: (
            (Synth(), Player())
            if threading.get_ident() == main_thread
            else (_ for _ in ()).throw(AssertionError("cold load on worker"))
        )
    )
    monkeypatch.setattr(speech, "build_backend", factory)
    with speech.for_dialogue(tmp_path, tmp_path, dialogue, events=Mock()) as speaker:
        assert speaker._backend is not None
        speaker.speak("Первый ответ")
        wait_for(lambda: bool(speaker._backend[1].calls))
    factory.assert_called_once()


def test_failed_voice_preparation_is_text_only_until_explicit_enable():
    backend = (Synth(), Player())
    factory = Mock(side_effect=[RuntimeError("private-data"), backend])
    events = Mock()
    reports = []
    with speech.DialogueSpeech(
        factory, events=events, report=reports.append
    ) as speaker:
        assert not speaker.prepare_for_ui()
        assert not speaker.enabled
        speaker.speak("Не повторять")
        assert factory.call_count == 1
        assert speaker.command("/speech on")
        assert speaker.enabled and speaker._backend is backend
    assert ("error", "speech_unavailable") in [c.args for c in events.call_args_list]
    assert "private-data" not in " ".join(reports)
