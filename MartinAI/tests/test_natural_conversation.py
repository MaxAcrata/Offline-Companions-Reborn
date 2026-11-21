"""Natural PTT dialogue and fork styles, offline and without model execution."""

import json
import xml.etree.ElementTree as ET
from unittest.mock import Mock

import pytest
from test_factual_a133 import session as session
from test_panel_a132 import panel
from test_unified_a12 import policy, result

from martin_ai import speech_engine, speech_styles, unified_gui
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.chasm_memory_store import atomic_json
from martin_integration.router import Router
from martin_live import silero


@pytest.mark.parametrize(
    "text", ["Привет, как дела", "Расскажи про лес", "Защита", "Руби дерево"]
)
def test_unaddressed_ptt_is_dialogue_never_game_command(text):
    p = policy()
    out = p.route(result(text), p.begin())
    assert out["route"] == "dialogue_candidate"
    assert out["intent"] is None
    assert out["reason"] == "unaddressed_dialogue"


def test_address_is_not_itself_game_authority():
    p = policy()
    assert (
        p.route(result("Мартин, расскажи историю"), p.begin())["route"]
        == "dialogue_candidate"
    )
    p = policy()
    assert p.route(result("Мартин, защита"), p.begin())["route"] == "command_candidate"


@pytest.mark.parametrize(
    "text", ["/remember слово=тест", "Мартин /forget слово", "/quit", "одна / две"]
)
def test_voice_cannot_become_service_command(text):
    p = policy()
    out = p.route(result(text), p.begin())
    assert out["route"] == "rejected"
    assert out["reason"] == "voice_control_denied"
    assert p.turn is None


def test_unaddressed_busy_capture_not_replayed_when_ready():
    p = policy()
    p.memory = "busy"
    captured = p.begin()
    p.memory = "ready"
    assert p.route(result("Как дела"), captured)["reason"] == "memory_busy"
    assert p.turn is None


@pytest.mark.parametrize("language", ["de", "en", None])
def test_unaddressed_keeps_language_gate(language):
    p = policy()
    value = result("Как дела")
    value.language = language
    assert p.route(value, p.begin())["route"] == "rejected"


def test_old_epoch_still_blocks_unaddressed_speech():
    p = policy()
    captured = p.begin()
    p.bind(dict(p.session, session_epoch="13"))
    assert p.route(result("Как дела"), captured)["route"] == "blocked"


def test_default_offline_router_does_not_change_address_policy():
    assert Router()._allow_unaddressed_dialogue is False


@pytest.mark.parametrize("profile", speech_styles.PROFILES)
def test_fork_profile_persists_atomically_with_legacy_neutral(
    tmp_path, monkeypatch, profile
):
    path = tmp_path / "speech-engine-settings.json"
    monkeypatch.setattr(speech_engine, "settings_path", lambda _: path)
    monkeypatch.setattr(speech_engine, "available", lambda _: True)
    atomic_json(path, {"schema_version": 1, "mode": "silero_xenia"})
    before = path.read_bytes()
    assert speech_engine.load(tmp_path)["profile"] == "neutral"
    assert path.read_bytes() == before
    speech_engine.save(tmp_path, "silero_xenia", profile)
    assert speech_engine.load(tmp_path)["profile"] == profile
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("profile", [None, [], True, "bad"])
def test_invalid_style_rejected_before_saving(tmp_path, profile):
    with pytest.raises(HomeError):
        speech_engine.save(tmp_path, "piper", profile)


@pytest.mark.parametrize("profile", ["friendly", "concerned", "storytelling"])
def test_style_uses_only_escaped_fixed_ssml(profile):
    text = '<audio src="https://invalid.test"/> Я & ты. Привет!'
    doc = ET.fromstring(speech_styles.synthesis_request(text, profile)["ssml_text"])
    assert {node.tag for node in doc.iter()} == {"speak", "prosody", "break"}
    assert "https://invalid.test" in "".join(doc.itertext())
    assert not doc.findall("audio")
    assert speech_styles.synthesis_request(text, "neutral") == {"text": text}


@pytest.mark.parametrize("adapter", [speech_engine, silero])
def test_both_adapters_forward_style_to_same_owned_worker(tmp_path, adapter):
    synth = adapter.SileroSynthesizer(tmp_path, speaker="xenia", profile="friendly")
    synth.process = Mock()
    synth.process.poll.return_value = None
    synth._receive = Mock(return_value={"pcm": "AAA=", "samplerate": 48000})
    audio = synth.synthesize("Привет & мир", "ru")
    assert audio.samplerate == 48000
    payload = json.loads(synth.process.stdin.write.call_args.args[0])
    assert "ssml_text" in payload and "&amp;" in payload["ssml_text"]


def test_style_change_restarts_audio_once_and_preserves_history(monkeypatch):
    p = panel()
    p.engine_idle = Mock(return_value=True)
    p.tts_mode, p.tts_profile = "silero_xenia", "neutral"
    p.tts_combo.current.return_value = 2
    p.tts_profile_combo.current.return_value = 1
    p.reconnect = Mock()
    save = Mock()
    monkeypatch.setattr(speech_engine, "save", save)
    p.apply_tts_engine()
    save.assert_called_once_with(
        unified_gui.dialogue_gui.PROJECT, "silero_xenia", "friendly"
    )
    p.audio.shutdown.assert_called_once_with(expected=True)
    p.reconnect.assert_called_once()
    assert p.tts_profile == "friendly"


def test_preview_does_not_silently_use_unapplied_style():
    p = panel()
    p.tts_profile_combo.current.return_value = 1
    assert not p.test_sound()
    p.audio.control.assert_not_called()


@pytest.mark.parametrize(
    "text,source", [("как дела", "model"), ("сколько у тебя здоровья", "bridge")]
)
def test_timing_has_only_stage_numbers_and_source(session, text, source):
    d, _ = session
    d.ask(text)
    metrics = d.last_turn_metrics
    assert set(metrics) == {"source", "total_ms", "generation_ms"}
    assert metrics["source"] == source and metrics["total_ms"] >= 0
    if source == "model":
        assert 0 <= metrics["generation_ms"] <= metrics["total_ms"]
    else:
        assert metrics["generation_ms"] is None
