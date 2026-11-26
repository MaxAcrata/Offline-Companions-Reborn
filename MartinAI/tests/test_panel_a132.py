"""A13.2 presentation and audio-test isolation, no models or devices."""

import gc
import queue
import subprocess  # nosec B404
import sys
import threading
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import panel_status, unified_gui
from martin_integration.catalog import iter_entries
from martin_live.live_policy import LivePolicy
from martin_live.voice_worker import Worker

SESSION = {"world_uid": "world-test", "session_epoch": 1, "companion_id": "npc-test"}


class Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def panel():
    p = unified_gui.Panel.__new__(unified_gui.Panel)
    p.audio_generation = p.memory_generation = 1
    p.audio = Mock()
    p.audio.closed = threading.Event()
    p.audio.active = False
    p.audio.control.return_value = True
    p.audio_ready = True
    p.binding = None
    p.last_status = None
    p.commands = Value(True)
    p.cue = Value(False)
    p.closing = p.restarting = p.starting = False
    p.speech_enabled = True
    p.speech_state = "idle"
    p.humor_mode = "rare"
    p.tts_mode, p.tts_profile = "piper", "neutral"
    p.tts_combo, p.tts_profile_combo = Mock(), Mock()
    p.tts_combo.current.return_value = p.tts_profile_combo.current.return_value = 0
    p.mode = "dialogue"
    p.sound_test_pending = False
    p.secret = None
    p.say = Mock()
    p.write = Mock()
    return p


def test_help_exactly_covers_current_catalog_and_explains_toggle_repeat():
    help_text = panel_status.command_help()
    for entry in iter_entries():
        for phrase in entry.phrases:
            assert "• " + phrase in help_text
    assert help_text.count("• ") == sum(len(e.phrases) for e in iter_entries())
    assert "повтор той же фразы при активном режиме отменяет" in help_text
    assert "отмена повтором ещё не реализована" in help_text


def test_old_bridge_invalid_command_is_clear_gui_refusal():
    """Codex audit F3: событие not_sent/invalid_command в GUI — понятный отказ.

    Сквозной путь: runtime шлёт stage=not_sent/reason=invalid_command;
    unified_gui для reason-событий добавляет panel_status.refusal(reason).
    """
    p = panel()
    p.handle(
        ("audio", 1),
        "voice",
        {"stage": "not_sent", "command": "toggle_forage", "reason": "invalid_command"},
    )
    message = p.say.call_args.args[1]
    assert "toggle_forage" in message
    assert "Bridge не поддерживает эту команду" in message
    assert "совместимая сборка" in message
    assert "неизвестен" not in message


@pytest.mark.parametrize(
    "reason",
    [
        "memory_busy",
        "unaddressed",
        "duplicate",
        "unsupported_language",
        "command_channel_disabled",
        "stale_generation",
    ],
)
def test_specific_refusals_never_use_old_ambiguous_combined_reason(reason):
    message = panel_status.refusal(reason)
    assert "или" not in message
    assert message != panel_status.refusal("unknown")


def test_unknown_reason_never_exposes_arbitrary_exception_or_secret():
    assert "fake-secret" not in panel_status.refusal("failure fake-secret")


@pytest.mark.parametrize(
    "bound,restarting,closing",
    [(False, False, False), (True, True, False), (True, False, True)],
)
def test_default_enabled_does_not_bypass_binding_or_lifecycle(
    bound, restarting, closing
):
    p = panel()
    p.binding = SESSION if bound else None
    p.restarting, p.closing = restarting, closing
    p.sync_audio()
    assert p.commands.get() is True
    assert p.audio.control.call_args.args[0]["commands"] is False


@pytest.mark.parametrize("enabled", [True, False])
def test_valid_rebinding_retains_explicit_command_preference(enabled):
    p = panel()
    p.commands.set(enabled)
    p.handle(("memory", 1), "speech_binding", SESSION)
    assert p.commands.get() is enabled
    assert p.audio.control.call_args_list[0].args[0] == {
        "type": "bind",
        "session": SESSION,
    }
    assert p.audio.control.call_args.args[0]["commands"] is enabled


@pytest.mark.parametrize("enabled", [True, False])
def test_reconnect_keeps_checkbox_but_disables_dispatch(monkeypatch, enabled):
    p = panel()
    p.commands.set(enabled)
    p.binding = SESSION
    monkeypatch.setattr(unified_gui.dialogue_gui.Panel, "reconnect", lambda self: None)
    p.reconnect()
    assert p.commands.get() is enabled
    assert p.binding is None
    assert p.audio.control.call_args.args[0]["commands"] is False


def check_hidden_build():
    from tkinter import ttk
    from unittest.mock import patch

    root = tk.Tk()
    root.withdraw()
    p = panel()
    p.root = root
    p.persona_mode = "persona"

    def base_build(self):
        controls = ttk.Frame(self.root)
        controls.pack()
        self.on_button = ttk.Button(controls)
        self.stop_button = ttk.Button(controls)
        self.tts_combo = ttk.Combobox(controls)
        self.tts_profile = "neutral"
        tabs = ttk.Notebook(self.root)
        self.chat = self.make_text(tabs)
        tabs.add(self.chat.master, text="Диалог")

    try:
        with (
            patch.object(unified_gui.dialogue_gui.Panel, "build", base_build),
            patch.object(unified_gui, "bridge_credentials", side_effect=ValueError),
        ):
            p.build()
        assert p.commands.get() is True
        assert p.sound_test_button["text"] == "Тест звука"
        assert p.chat.master.master.tab(1, "text") == "Команды и помощь"
    finally:
        root.destroy()
        del p, root
        gc.collect()


def test_default_checkbox_and_help_build_without_opening_runtime():
    # Tcl's native interpreter is process-global on this Windows runtime.
    subprocess.run(  # nosec B603
        [
            sys.executable,
            "-c",
            (
                "import runpy; "
                "runpy.run_path('tests/test_panel_a132.py')['check_hidden_build']()"
            ),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )


def test_sound_test_does_not_send_question_or_command_and_is_single_flight():
    p = panel()
    p.send = Mock()
    assert p.test_sound()
    assert not p.test_sound()
    p.audio.control.assert_called_once_with({"type": "test_speech"})
    p.send.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"audio_ready": False},
        {"closing": True},
        {"restarting": True},
        {"starting": True},
        {"speech_enabled": False},
        {"speech_state": "speaking"},
        {"speech_state": "error"},
        {"mode": "busy"},
        {"mode": "command"},
    ],
)
def test_sound_test_not_queued_in_conflicting_state(change):
    p = panel()
    for name, value in change.items():
        setattr(p, name, value)
    assert not p.test_sound()
    p.audio.control.assert_not_called()


def test_sound_test_is_available_before_memory_ready_but_only_with_mic_off():
    p = panel()
    p.mode = "starting"
    assert p.can_test_sound()
    p.audio.active = True
    assert not p.can_test_sound()


def test_stop_test_uses_owned_audio_not_memory_request():
    p = panel()
    p.sound_test_pending = True
    p.stop_sound()
    p.audio.control.assert_called_once_with({"type": "cancel"})
    assert p.sound_test_pending
    assert not p.test_sound()


@pytest.mark.parametrize("outcome", ["completed", "canceled", "error"])
def test_audio_test_terminal_outcome_unlocks_button_without_claim_of_hearing(outcome):
    p = panel()
    p.sound_test_pending = True
    p.handle(("audio", 1), "voice", {"stage": "sound_test_done", "outcome": outcome})
    assert not p.sound_test_pending
    assert "слышен" not in p.say.call_args.args[1]


@pytest.mark.parametrize(
    "reason", ["unaddressed", "memory_busy", "command_channel_disabled"]
)
def test_route_refusal_is_visible_in_dialogue_with_exact_reason(reason):
    p = panel()
    p.handle(
        ("audio", 1), "voice", {"stage": "route", "route": "blocked", "reason": reason}
    )
    assert panel_status.refusal(reason) in p.say.call_args.args[1]


def worker():
    w = Worker.__new__(Worker)
    w.policy = LivePolicy()
    w.player = Mock()
    w.mic_thread = None
    w.speech_enabled = True
    w.closed = threading.Event()
    w.speech_queue = queue.Queue(maxsize=1)
    w.emit = Mock()
    w.test_turn = None
    w.fresh = Mock(side_effect=AssertionError("No Bridge for test"))
    w.backend = Mock()
    return w


def test_worker_sound_sample_is_fixed_and_has_no_session():
    w = worker()
    w.control({"type": "test_speech"})
    text, turn, session = w.speech_queue.get_nowait()
    assert text.startswith("Проверка голоса Мартина.")
    assert session is None and w.policy.session is None and w.policy.turn is None
    assert turn == "sound-test:" + str(w.policy.generation)
    w.fresh.assert_not_called()
    with pytest.raises(ValueError, match="invalid_sound_test"):
        w.control({"type": "test_speech", "text": "мартин защита"})


@pytest.mark.parametrize(
    "cancel_during_synthesis,error", [(False, False), (True, False), (False, True)]
)
def test_test_sample_uses_existing_player_and_never_bridge(
    monkeypatch, cancel_during_synthesis, error
):
    w = worker()
    jobs = []

    class FakeJob:
        def __init__(self, audio, priority, valid):
            self.done = threading.Event()
            self.done.set()
            self.cancelled = threading.Event()
            self.error = RuntimeError("fake output error") if error else None
            jobs.append(self)

    monkeypatch.setitem(
        sys.modules, "martin_voice.playback_arbiter", SimpleNamespace(Job=FakeJob)
    )
    w.player.offer.return_value = True

    def synth(*args):
        if cancel_during_synthesis:
            w.control({"type": "cancel"})
        return b"fake-audio"

    w.backend.synthesize.side_effect = synth

    def emitted(stage, **fields):
        if stage == "sound_test_done":
            w.closed.set()

    w.emit.side_effect = emitted
    w.control({"type": "test_speech"})
    w.speech_loop()
    expected = (
        "error" if error else "canceled" if cancel_during_synthesis else "completed"
    )
    w.emit.assert_any_call("sound_test_done", outcome=expected)
    w.fresh.assert_not_called()
    assert len(jobs) == (0 if cancel_during_synthesis else 1)


def test_queued_sample_cannot_survive_ptt_cancel():
    w = worker()
    w.control({"type": "test_speech"})
    w.control({"type": "cancel"})

    def emitted(stage, **fields):
        if stage == "sound_test_done":
            w.closed.set()

    w.emit.side_effect = emitted
    w.speech_loop()
    w.backend.synthesize.assert_not_called()
    w.emit.assert_any_call("sound_test_done", outcome="canceled")


def test_component_labels_separate_cloud_session_from_mic():
    assert "OpenAI API" in panel_status.model_status("starting", "openai", "test-model")
    assert "ожидание готовности" in panel_status.model_status("starting", "local", "")
    assert "выключены" in panel_status.command_status(False, True)
    assert "ожидание" in panel_status.command_status(True, False)


def test_failed_test_enqueue_does_not_leave_panel_busy():
    p = panel()
    p.audio.control.return_value = False
    assert not p.test_sound()
    assert not p.sound_test_pending


@pytest.mark.parametrize("condition", ["mic", "disabled"])
def test_worker_refuses_sound_test_when_mic_on_or_speech_off(condition):
    w = worker()
    if condition == "mic":
        w.mic_thread = Mock()
        w.mic_thread.is_alive.return_value = True
    else:
        w.speech_enabled = False
    w.control({"type": "test_speech"})
    assert w.speech_queue.empty()
    w.emit.assert_called_once_with("sound_test_done", outcome="canceled")


def test_stale_memory_binding_never_enables_commands():
    p = panel()
    p.handle(("memory", 0), "speech_binding", SESSION)
    assert p.binding is None
    p.audio.control.assert_not_called()


def test_on_cannot_overlap_local_sound_test():
    p = panel()
    p.sound_test_pending = True
    p.on()
    p.audio.control.assert_not_called()


@pytest.mark.parametrize("reason", [None, {}, [], "fake-secret"])
def test_invalid_reason_has_safe_fallback(reason):
    assert panel_status.refusal(reason) == panel_status.refusal("unknown")


def test_legacy_toggle_unsupported_explains_compatible_build_required():
    """S28-2: the GUI refusal names the repeat-to-cancel gap and the fix."""
    message = panel_status.refusal("legacy_toggle_unsupported")
    assert "повтор-отмену" in message
    assert "совместимая сборка" in message
