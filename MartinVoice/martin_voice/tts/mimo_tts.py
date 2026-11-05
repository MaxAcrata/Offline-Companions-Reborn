"""Облачный TTS Xiaomi MiMo-V2.5-TTS (тестовый бэкенд, потом заменим).

API OpenAI-совместимо: POST {base}/v1/chat/completions, текст в роли
assistant, опции в объекте audio, ответ — base64 WAV в message.audio.data.
Аудио: 24 kHz PCM16LE mono (частота читается из WAV-заголовка — У2).
"""

from __future__ import annotations

import base64
import contextlib
import io
import logging
import time
import wave

from martin_voice.tts.piper_synth import TtsAudio, TtsError

log = logging.getLogger(__name__)

STAGE_LOAD = "tts-load"
STAGE_SYNTH = "tts-synth"

DEFAULT_MODEL = "mimo-v2.5-tts"
MIN_FRAMES = 1


class MimoTtsSynthesizer:
    """TTS через API MiMo; интерфейс совместим с PiperSynthesizer (is_ready/synthesize)."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        voice: str = "mimo_default",
        model: str = DEFAULT_MODEL,
        timeout_s: float = 30.0,
        transport_factory=None,
    ) -> None:
        self._base_url = (base_url or "").strip().rstrip("/")
        self._api_key = api_key or ""
        self._voice = voice
        self._model = model
        self._timeout_s = timeout_s
        self._transport_factory = transport_factory
        self._ready = False

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def endpoint(self) -> str:
        """Единственное место сборки URL (корень → /v1/chat/completions) [У3]."""
        if not self._base_url:
            raise TtsError(STAGE_LOAD, "tts_base_url/llm_base_url пуст")
        return f"{self._base_url}/v1/chat/completions"

    def load(self) -> None:
        """Проверка конфига; веса не качаются (облачный API)."""
        if self._ready:
            return
        if not self._base_url:
            raise TtsError(
                STAGE_LOAD,
                "нет base_url для MiMo TTS (llm_base_url или tts_base_url)",
            )
        if not self._api_key:
            raise TtsError(
                STAGE_LOAD,
                "нет API-ключа (env llm_api_key_env) для MiMo TTS",
            )
        self._endpoint_check()
        self._ready = True
        log.info(
            "MiMo TTS активен: %s, voice=%s, model=%s",
            self.endpoint,
            self._voice,
            self._model,
        )

    def _endpoint_check(self) -> None:
        _ = self.endpoint  # бросает TtsError при пустом base_url

    def synthesize(self, text: str, language: str | None) -> TtsAudio:
        if not self._ready:
            raise TtsError(STAGE_LOAD, "MiMo TTS не готов")
        if not text or not text.strip():
            raise TtsError(STAGE_SYNTH, "пустой текст для синтеза")
        url = self.endpoint
        # Стиль/инструкция — в user (не озвучивается); текст — в assistant
        user_msg = ""
        if language:
            user_msg = f"Speak naturally in language code: {language}."
        payload = {
            "model": self._model,
            "messages": [
                {"role": "user", "content": user_msg},
                {"role": "assistant", "content": text},
            ],
            "audio": {"format": "wav", "voice": self._voice},
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "api-key": self._api_key,  # официальные примеры используют api-key
            "Content-Type": "application/json",
        }
        started = time.monotonic()
        try:
            if self._transport_factory is not None:
                transport = self._transport_factory()
                response = transport.post(
                    url, headers=headers, json=payload, timeout=self._timeout_s
                )
            else:
                import httpx2

                with httpx2.Client(timeout=self._timeout_s) as client:
                    response = client.post(url, headers=headers, json=payload)
        except TtsError:
            raise
        except Exception as exc:
            log.error("Ошибка запроса MiMo TTS (%s): %s", STAGE_SYNTH, exc)
            raise TtsError(STAGE_SYNTH, f"запрос не удался: {exc}") from exc

        status = getattr(response, "status_code", None)
        if status != 200:
            body = ""
            with contextlib.suppress(Exception):
                body = str(response.text)[:200]
            # Authorization/api-key не логируем
            log.error("MiMo TTS HTTP %s (%s): %s", status, STAGE_SYNTH, body)
            raise TtsError(STAGE_SYNTH, f"HTTP {status}: {body}")

        try:
            data = response.json()
            audio_field = data["choices"][0]["message"]["audio"]["data"]
            wav_bytes = base64.b64decode(audio_field)
        except Exception as exc:
            log.error("Некорректный ответ MiMo TTS (%s): %s", STAGE_SYNTH, exc)
            raise TtsError(STAGE_SYNTH, f"формат ответа: {exc}") from exc

        tts_audio = _wav_bytes_to_tts_audio(wav_bytes)
        processing_s = time.monotonic() - started
        log.info(
            "MiMo TTS: %d мс, %d Гц, %.2f с, voice=%s",
            int(processing_s * 1000),
            tts_audio.samplerate,
            tts_audio.seconds,
            self._voice,
        )
        return tts_audio


def _wav_bytes_to_tts_audio(wav_bytes: bytes) -> TtsAudio:
    """Параметры — из WAV-заголовка ответа [У2], не хардкод 24000."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as rf:
            samplerate = rf.getframerate()
            channels = rf.getnchannels()
            sampwidth = rf.getsampwidth()
            nframes = rf.getnframes()
            pcm = rf.readframes(nframes)
    except wave.Error as exc:
        raise TtsError(STAGE_SYNTH, f"битый WAV от API: {exc}") from exc
    if nframes < MIN_FRAMES or samplerate <= 0:
        raise TtsError(STAGE_SYNTH, "пустое аудио от API")
    return TtsAudio(
        pcm=pcm,
        samplerate=samplerate,
        channels=channels,
        sampwidth=sampwidth,
        seconds=nframes / samplerate,
    )


def build_mimo_tts_from_config(
    base_url: str,
    api_key_env_value: str,
    voice: str,
    timeout_s: float = 30.0,
    transport_factory=None,
) -> MimoTtsSynthesizer:
    """Фабрика: base_url может быть пустым — load() сообщит об этом."""
    return MimoTtsSynthesizer(
        base_url=base_url,
        api_key=api_key_env_value,
        voice=voice,
        timeout_s=timeout_s,
        transport_factory=transport_factory,
    )
