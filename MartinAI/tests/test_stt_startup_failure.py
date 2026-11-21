"""A failed STT model load must be visible and release only the mic."""

from unittest.mock import Mock

import pytest
from test_panel_a132 import panel

from martin_ai.ui_state import error_message
from martin_ai.unified_process import UnifiedProcess
from martin_live.ru_quality import RussianTranscriber


def test_model_load_failure_emits_bounded_error_and_preserves_exception():
    failure = RuntimeError("private local path should not enter UI")

    class Broken:
        def __init__(self, **kwargs):
            self.is_ready = False

        def load(self):
            raise failure

    emit = Mock()
    transcriber = RussianTranscriber(Broken, Mock(), Mock(), "baseline", emit)
    with pytest.raises(RuntimeError) as caught:
        transcriber.load()
    assert caught.value is failure
    assert not transcriber.is_ready
    emit.assert_called_once_with("stt_load_error", reason="stt_model_unavailable")


def test_stt_failure_stops_mic_without_stopping_text_or_output():
    p = panel()
    p.stt_state = "starting"
    p.memory = Mock()
    p.handle(("audio", 1), "voice", {"stage": "stt_load_error"})
    p.audio.stop.assert_called_once()
    p.audio.shutdown.assert_not_called()
    p.memory.stop.assert_not_called()
    assert p.mode == "dialogue"
    assert p.stt_state == "stopping"
    assert p.error_code == "stt_model_unavailable"
    assert "small" in error_message(p.error_code)


def test_old_mic_load_failure_cannot_stop_new_mic_request():
    owner = UnifiedProcess(Mock(), None, 8765)
    owner.mic_request = "new"
    assert not owner.accept_microphone_event(
        {"stage": "stt_load_error", "request_id": "old"}
    )
    assert owner.accept_microphone_event(
        {"stage": "stt_load_error", "request_id": "new"}
    )
