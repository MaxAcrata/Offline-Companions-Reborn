"""Тесты PiperSynthesizer: synthesize_wav [У1], rate из данных [У2], ошибки."""

from __future__ import annotations

from pathlib import Path

import pytest

from martin_voice.tts.piper_synth import PiperSynthesizer, TtsError


def _write_fake_voice_files(model_dir: Path, *names: str) -> None:
    model_dir.mkdir(parents=True, exist_ok=True)
    for name in names:
        (model_dir / f"{name}.onnx").write_bytes(b"fake")
        (model_dir / f"{name}.onnx.json").write_text("{}", encoding="utf-8")


class FakeVoice:
    """Мок PiperVoice: фиксирует вызовы synthesize_wav, пишет WAV заданного rate."""

    def __init__(self, samplerate: int = 22050, fail: bool = False):
        self.samplerate = samplerate
        self.fail = fail
        self.wav_calls = []
        self.iterate_calls = 0

    def synthesize_wav(self, text, wav_file, syn_config=None, set_wav_format=True, **kw):
        self.wav_calls.append(
            {"text": text, "syn_config": syn_config, "set_wav_format": set_wav_format}
        )
        if self.fail:
            raise RuntimeError("synth boom")
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(self.samplerate)
        n = self.samplerate // 4  # 0.25 с
        wav_file.writeframes(b"\x01\x00" * n)

    def synthesize(self, text, syn_config=None, **kw):  # не должен использоваться
        self.iterate_calls += 1
        raise AssertionError("потоковый synthesize() не должен вызываться [У1]")


def _make(model_dir: Path, voice="ru_test", voice_en="en_test", speed=1.0, factory=None):
    _write_fake_voice_files(model_dir, voice, voice_en)
    return PiperSynthesizer(
        model_dir=model_dir, voice=voice, voice_en=voice_en, speed=speed, voice_factory=factory
    )


def test_missing_voice_file_stage_load(tmp_path: Path) -> None:
    synth = PiperSynthesizer(
        model_dir=tmp_path,
        voice="ru_x",
        voice_en="en_x",
        speed=1.0,
        voice_factory=lambda *a: FakeVoice(),
    )
    with pytest.raises(TtsError) as exc:
        synth.load()
    assert exc.value.stage == "tts-load"
    assert "download_piper_voice" in str(exc.value)


def test_load_and_ready(tmp_path: Path) -> None:
    created = []

    def factory(model, config):
        v = FakeVoice()
        created.append(v)
        return v

    synth = _make(tmp_path / "voices", factory=factory)
    synth.load()
    assert synth.is_ready
    synth.load()  # идемпотентно
    assert len(created) == 2  # ru + en


def test_synthesize_uses_synthesize_wav_only(tmp_path: Path) -> None:
    """[У1] только synthesize_wav, потоковый synthesize не вызывается."""
    voice = FakeVoice()
    synth = _make(tmp_path / "v", factory=lambda *a: voice)
    synth.load()
    audio = synth.synthesize("привет", "ru")
    assert len(voice.wav_calls) == 1
    assert voice.iterate_calls == 0
    assert voice.wav_calls[0]["text"] == "привет"
    assert voice.wav_calls[0]["set_wav_format"] is True
    assert audio.pcm


def test_synthesize_length_scale_from_speed(tmp_path: Path) -> None:
    voice = FakeVoice()
    synth = _make(tmp_path / "v", speed=2.0, factory=lambda *a: voice)
    synth.load()
    synth.synthesize("x", None)
    cfg = voice.wav_calls[0]["syn_config"]
    assert cfg.length_scale == pytest.approx(0.5)  # 1/2.0


def test_samplerate_from_wav_header_not_hardcoded(tmp_path: Path) -> None:
    """[У2] частота берётся из WAV-заголовка голоса."""
    for rate in (16000, 22050, 44100):
        voice = FakeVoice(samplerate=rate)
        synth = _make(tmp_path / f"v{rate}", factory=lambda *a, _v=voice: _v)
        synth.load()
        audio = synth.synthesize("x", None)
        assert audio.samplerate == rate
        assert audio.channels == 1
        assert audio.sampwidth == 2
        assert audio.seconds == pytest.approx(0.25, abs=0.01)


def test_en_voice_selected_for_en_language(tmp_path: Path) -> None:
    ru, en = FakeVoice(), FakeVoice(samplerate=16000)
    voices = {"ru_test": ru, "en_test": en}

    def factory(model, config):
        name = Path(model).stem
        return voices[name]

    synth = _make(tmp_path / "v", factory=factory)
    synth.load()
    audio_en = synth.synthesize("hello", "en")
    assert len(en.wav_calls) == 1
    assert audio_en.samplerate == 16000
    audio_ru = synth.synthesize("привет", "ru")
    assert len(ru.wav_calls) == 1
    assert audio_ru.samplerate == 22050


def test_en_fallback_when_en_file_missing(tmp_path: Path) -> None:
    model_dir = tmp_path / "voices"
    _write_fake_voice_files(model_dir, "ru_test")  # только RU
    ru = FakeVoice()

    def factory(model, config):
        return ru

    synth = PiperSynthesizer(
        model_dir=model_dir,
        voice="ru_test",
        voice_en="en_missing",
        speed=1.0,
        voice_factory=factory,
    )
    synth.load()
    assert synth.is_ready
    synth.synthesize("hello", "en")
    assert len(ru.wav_calls) == 1  # fallback на RU


def test_synthesize_error_stage_synth(tmp_path: Path) -> None:
    voice = FakeVoice(fail=True)
    synth = _make(tmp_path / "v", factory=lambda *a: voice)
    synth.load()
    with pytest.raises(TtsError) as exc:
        synth.synthesize("x", None)
    assert exc.value.stage == "tts-synth"


def test_synthesize_before_load_stage_load(tmp_path: Path) -> None:
    synth = _make(tmp_path / "v", factory=lambda *a: FakeVoice())
    with pytest.raises(TtsError) as exc:
        synth.synthesize("x", None)
    assert exc.value.stage == "tts-load"


def test_empty_text_stage_synth(tmp_path: Path) -> None:
    synth = _make(tmp_path / "v", factory=lambda *a: FakeVoice())
    synth.load()
    with pytest.raises(TtsError) as exc:
        synth.synthesize("   ", None)
    assert exc.value.stage == "tts-synth"
