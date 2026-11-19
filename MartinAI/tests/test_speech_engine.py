import base64
import hashlib
import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import dialogue_speech, speech_engine
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.chasm_memory_store import atomic_json


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(
        speech_engine, "settings_path", lambda _: tmp_path / "engine.json"
    )
    return tmp_path


def test_piper_default_and_persistent_roundtrip(project):
    assert speech_engine.load(project)["mode"] == "piper"
    python, model = speech_engine.runtime_paths(project)
    python.parent.mkdir(parents=True)
    python.touch()
    model.write_bytes(b"fixture")
    speech_engine.save(project, "silero")
    assert speech_engine.load(project)["mode"] == "silero"
    speech_engine.save(project, "piper")
    assert speech_engine.load(project)["mode"] == "piper"
    assert (
        not speech_engine.settings_path(project)
        .read_bytes()
        .startswith(b"\xef\xbb\xbf")
    )


@pytest.mark.parametrize(
    "data",
    [
        {"schema_version": True, "mode": "piper"},
        {"schema_version": 1, "mode": "remote"},
        {"schema_version": 1, "mode": []},
        {"schema_version": 1, "mode": "piper", "secret": "x"},
    ],
)
def test_invalid_engine_settings_not_overwritten(project, data):
    path = speech_engine.settings_path(project)
    atomic_json(path, data)
    before = path.read_bytes()
    with pytest.raises(HomeError):
        speech_engine.load(project)
    assert path.read_bytes() == before


def test_missing_silero_does_not_replace_saved_piper(project):
    speech_engine.save(project, "piper")
    with pytest.raises(HomeError, match="silero_runtime_missing"):
        speech_engine.save(project, "silero")
    assert speech_engine.load(project)["mode"] == "piper"


def test_model_hash_checked_before_subprocess(project, monkeypatch):
    python, model = speech_engine.runtime_paths(project)
    python.parent.mkdir(parents=True)
    python.touch()
    model.write_bytes(b"changed-model")
    popen = Mock()
    monkeypatch.setattr(speech_engine.subprocess, "Popen", popen)
    with pytest.raises(HomeError, match="silero_model_changed"):
        speech_engine.SileroSynthesizer(project).load()
    popen.assert_not_called()


def test_cpu_child_gets_no_bridge_or_openai_credentials(project, monkeypatch):
    python, model = speech_engine.runtime_paths(project)
    python.parent.mkdir(parents=True)
    python.touch()
    model.write_bytes(b"trusted-fixture")
    monkeypatch.setattr(
        speech_engine, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest()
    )
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "fixture-bridge-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-api-secret")
    process = Mock()
    process.stdout = io.StringIO('{"ready":true}\n')
    process.stdin = io.StringIO()
    popen = Mock(return_value=process)
    monkeypatch.setattr(speech_engine.subprocess, "Popen", popen)
    synth = speech_engine.SileroSynthesizer(project)
    synth.load()
    args, kwargs = popen.call_args
    assert args[0][0] == str(python)
    assert "-I" in args[0]
    assert kwargs.get("shell", False) is False
    assert kwargs["env"]["CUDA_VISIBLE_DEVICES"] == ""
    assert kwargs["env"]["OMP_NUM_THREADS"] == "2"
    assert "MARTINBRIDGE_TOKEN" not in kwargs["env"]
    assert "OPENAI_API_KEY" not in kwargs["env"]
    synth.close()
    process.terminate.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"pcm": "AAAA", "samplerate": True},
        {"pcm": "AAAA", "samplerate": 22050},
        {"pcm": "!!", "samplerate": 48000},
        {"pcm": "", "samplerate": 48000},
        {"pcm": "AA==", "samplerate": 48000},
        {"pcm": [], "samplerate": 48000},
    ],
)
def test_bad_pcm_is_never_played(payload):
    with pytest.raises(HomeError):
        speech_engine.decode_audio(payload)


def test_pcm_format_matches_worker_header():
    audio = speech_engine.decode_audio(
        {"pcm": base64.b64encode(b"\x01\x00").decode(), "samplerate": 48000}
    )
    assert (audio.pcm, audio.samplerate, audio.channels, audio.sampwidth) == (
        b"\x01\x00",
        48000,
        1,
        2,
    )


def test_dialogue_shutdown_closes_owned_tts_child():
    synth, player = Mock(), Mock()
    speaker = dialogue_speech.DialogueSpeech(lambda: (synth, player))
    speaker.prepare()
    speaker.close()
    synth.close.assert_called_once()
    assert not speaker._worker.is_alive()
    assert not speaker._watcher.is_alive()


def test_gui_tts_selection_saves_and_reconnects_without_starting_stt(
    project, monkeypatch
):
    from martin_ai import dialogue_gui

    panel = dialogue_gui.Panel.__new__(dialogue_gui.Panel)
    panel.engine_idle = lambda: True
    panel.tts_combo = Mock()
    panel.tts_combo.current.return_value = 1
    panel.tts_mode = "piper"
    panel.say, panel.reconnect = Mock(), Mock()
    save = Mock()
    monkeypatch.setattr(speech_engine, "save", save)
    panel.apply_tts_engine()
    save.assert_called_once_with(dialogue_gui.PROJECT, "silero")
    assert panel.tts_mode == "silero"
    panel.reconnect.assert_called_once()
    panel.engine_idle = lambda: False
    panel.apply_tts_engine()
    assert save.call_count == 1


def test_silero_backend_does_not_require_piper_model_files(project, monkeypatch):
    from martin_ai import character_launcher

    monkeypatch.setattr(character_launcher, "verify_combat", Mock())
    monkeypatch.setattr(speech_engine, "load", lambda _: {"mode": "silero"})
    synth = Mock()
    monkeypatch.setattr(speech_engine, "SileroSynthesizer", Mock(return_value=synth))
    player = Mock()
    monkeypatch.setattr(
        dialogue_speech,
        "load_module",
        Mock(return_value=SimpleNamespace(WavPlayer=player)),
    )
    assert (
        dialogue_speech.build_backend(project, project, {"output_device": None})[0]
        is synth
    )
    synth.load.assert_called_once()
    player.assert_called_once_with(device=None)


def test_real_tk_panel_lists_both_backends_without_starting_runtime(
    project, monkeypatch
):
    import tkinter as tk

    from martin_ai import dialogue_gui

    monkeypatch.setattr(dialogue_gui, "PROJECT", project)
    monkeypatch.setenv("APPDATA", str(project))
    monkeypatch.setattr(dialogue_gui, "state_root", lambda _: project)
    monkeypatch.setattr(dialogue_gui, "load_profile", lambda _: "baseline")
    monkeypatch.setattr(
        dialogue_gui.engines, "load", lambda _: dialogue_gui.engines.defaults()
    )
    monkeypatch.setattr(dialogue_gui.Panel, "load_microphone", lambda _: None)
    monkeypatch.setattr(dialogue_gui.Panel, "refresh", lambda _: None)
    start_memory = Mock()
    monkeypatch.setattr(dialogue_gui.Panel, "start_memory", start_memory)
    monkeypatch.setattr(
        dialogue_gui,
        "bridge_credentials",
        Mock(side_effect=HomeError("test_no_bridge")),
    )
    root = tk.Tk()
    root.withdraw()
    try:
        panel = dialogue_gui.Panel(root)
        assert tuple(panel.tts_combo["values"]) == tuple(speech_engine.MODES.values())
        assert panel.tts_combo.get() == speech_engine.MODES["piper"]
        assert panel.tts_apply["text"] == "Применить голос"
        start_memory.assert_called_once()
        # No refresh/start was executed by this hidden widget test.
    finally:
        root.destroy()


@pytest.mark.parametrize("mode", ["silero", "silero_xenia"])
def test_each_silero_voice_persists_and_piper_remains_available(project, mode):
    python, model = speech_engine.runtime_paths(project)
    python.parent.mkdir(parents=True)
    python.touch()
    model.touch()
    speech_engine.save(project, mode)
    assert speech_engine.load(project)["mode"] == mode
    speech_engine.save(project, "piper")
    assert speech_engine.load(project)["mode"] == "piper"


@pytest.mark.parametrize("speaker", ["unknown", "../xenia", "", None])
def test_unknown_speaker_refused_before_child_launch(project, speaker):
    with pytest.raises(HomeError, match="silero_invalid_speaker"):
        speech_engine.SileroSynthesizer(project, speaker=speaker)


def test_female_selection_builds_xenia_backend(project, monkeypatch):
    from martin_ai import character_launcher

    monkeypatch.setattr(character_launcher, "verify_combat", Mock())
    monkeypatch.setattr(speech_engine, "load", lambda _: {"mode": "silero_xenia"})
    constructor = Mock(return_value=Mock())
    monkeypatch.setattr(speech_engine, "SileroSynthesizer", constructor)
    monkeypatch.setattr(
        dialogue_speech,
        "load_module",
        Mock(return_value=SimpleNamespace(WavPlayer=Mock())),
    )
    dialogue_speech.build_backend(project, project, {"output_device": None})
    constructor.assert_called_once_with(project, speaker="xenia")
