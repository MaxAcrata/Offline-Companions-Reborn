"""Stage 3: TTS-бэкенды (Piper локально, MiMo-V2.5-TTS облако)."""

from __future__ import annotations

from typing import Protocol

from martin_voice.tts.mimo_tts import MimoTtsSynthesizer
from martin_voice.tts.piper_synth import PiperSynthesizer, TtsAudio, TtsError


class TtsBackend(Protocol):
    """Общий интерфейс TTS для ReplyWorker."""

    @property
    def is_ready(self) -> bool: ...

    def load(self) -> None: ...

    def synthesize(self, text: str, language: str | None) -> TtsAudio: ...


__all__ = [
    "MimoTtsSynthesizer",
    "PiperSynthesizer",
    "TtsAudio",
    "TtsBackend",
    "TtsError",
]
