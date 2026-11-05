"""Тесты MimoTtsSynthesizer (MiMo-V2.5-TTS API): конфиг, запрос, WAV из ответа."""

from __future__ import annotations

import base64
import io
import json
import wave

import pytest

from martin_voice.tts.mimo_tts import DEFAULT_MODEL, MimoTtsSynthesizer, _wav_bytes_to_tts_audio
from martin_voice.tts.piper_synth import TtsError


def _make_wav_bytes(samplerate: int = 24000, nframes: int = 4800) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(samplerate)
        wf.writeframes(b"\x01\x00" * nframes)
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status_code=200, data=None, text=""):
        self.status_code = status_code
        self._data = data
        self.text = text or (json.dumps(data) if data is not None else "")

    def json(self):
        return self._data


class FakeTransport:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        if not self._responses:
            raise RuntimeError("no response")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _tts(transport, base="https://api.mimo.mi.com", key="secret-key", voice="mimo_default"):
    return MimoTtsSynthesizer(
        base_url=base,
        api_key=key,
        voice=voice,
        timeout_s=10.0,
        transport_factory=lambda: transport,
    )


def _ok_response(wav_bytes: bytes | None = None) -> FakeResponse:
    wav = wav_bytes if wav_bytes is not None else _make_wav_bytes()
    return FakeResponse(
        200,
        {"choices": [{"message": {"audio": {"data": base64.b64encode(wav).decode("ascii")}}}]},
    )


def test_load_requires_base_url() -> None:
    tts = _tts(FakeTransport([]), base="")
    with pytest.raises(TtsError) as exc:
        tts.load()
    assert exc.value.stage == "tts-load"


def test_load_requires_api_key() -> None:
    tts = _tts(FakeTransport([]), key="")
    with pytest.raises(TtsError) as exc:
        tts.load()
    assert exc.value.stage == "tts-load"
    assert "ключа" in str(exc.value)


def test_load_ready_and_endpoint() -> None:
    transport = FakeTransport([_ok_response()])
    tts = _tts(transport)
    tts.load()
    assert tts.is_ready
    assert tts.endpoint == "https://api.mimo.mi.com/v1/chat/completions"


def test_endpoint_requires_base_url() -> None:
    """Пустой base_url → TtsError при сборке endpoint."""
    tts = _tts(FakeTransport([]), base="")
    with pytest.raises(TtsError) as exc:
        _ = tts.endpoint
    assert exc.value.stage == "tts-load"


def test_synthesize_request_shape() -> None:
    """Текст в assistant, audio.format=wav, оба заголовка auth [У3-стиль]."""
    transport = FakeTransport([_ok_response()])
    tts = _tts(transport, voice="Chloe")
    tts.load()
    audio = tts.synthesize("Привет", "ru")
    call = transport.calls[0]
    assert call["url"] == "https://api.mimo.mi.com/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer secret-key"
    assert call["headers"]["api-key"] == "secret-key"
    assert call["json"]["model"] == DEFAULT_MODEL
    roles = {m["role"]: m["content"] for m in call["json"]["messages"]}
    assert roles["assistant"] == "Привет"
    assert call["json"]["audio"] == {"format": "wav", "voice": "Chloe"}
    # параметры из WAV-заголовка [У2]
    assert audio.samplerate == 24000
    assert audio.channels == 1
    assert audio.sampwidth == 2
    assert audio.seconds == pytest.approx(4800 / 24000)
    assert len(audio.pcm) == 4800 * 2


def test_synthesize_custom_rate_from_header() -> None:
    transport = FakeTransport([_ok_response(_make_wav_bytes(samplerate=16000, nframes=1600))])
    tts = _tts(transport)
    tts.load()
    audio = tts.synthesize("x", None)
    assert audio.samplerate == 16000


def test_http_error_stage_synth() -> None:
    transport = FakeTransport([FakeResponse(401, text='{"error":"unauthorized"}')])
    tts = _tts(transport)
    tts.load()
    with pytest.raises(TtsError) as exc:
        tts.synthesize("x", None)
    assert exc.value.stage == "tts-synth"
    assert "401" in str(exc.value)


def test_api_key_not_in_error_body_log() -> None:
    transport = FakeTransport([FakeResponse(500, text="boom")])
    tts = _tts(transport)
    tts.load()
    with pytest.raises(TtsError) as exc:
        tts.synthesize("x", None)
    assert "secret-key" not in str(exc.value)


def test_bad_json_stage_synth() -> None:
    transport = FakeTransport([FakeResponse(200, {"choices": [{"message": {"audio": {}}}]})])
    tts = _tts(transport)
    tts.load()
    with pytest.raises(TtsError) as exc:
        tts.synthesize("x", None)
    assert exc.value.stage == "tts-synth"


def test_empty_text_rejected() -> None:
    tts = _tts(FakeTransport([_ok_response()]))
    tts.load()
    with pytest.raises(TtsError) as exc:
        tts.synthesize("  ", None)
    assert exc.value.stage == "tts-synth"


def test_synthesize_before_load() -> None:
    tts = _tts(FakeTransport([]))
    with pytest.raises(TtsError) as exc:
        tts.synthesize("x", None)
    assert exc.value.stage == "tts-load"


def test_network_error_stage_synth() -> None:
    transport = FakeTransport([ConnectionError("down")])
    tts = _tts(transport)
    tts.load()
    with pytest.raises(TtsError) as exc:
        tts.synthesize("x", None)
    assert exc.value.stage == "tts-synth"


def test_wav_bytes_helper_rejects_garbage() -> None:
    with pytest.raises(TtsError) as exc:
        _wav_bytes_to_tts_audio(b"not a wav")
    assert exc.value.stage == "tts-synth"
