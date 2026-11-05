"""Синтез речи через Piper (in-process, CPU).

У1: используется только `voice.synthesize_wav(text, wav_file, ...)`;
потоковый разбор `AudioChunk` не применяется.
У2: частота/каналы/ширина берутся из фактического WAV-заголовка голоса,
не константируются.
"""

from __future__ import annotations

import io
import logging
import time
import wave
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

STAGE_LOAD = "tts-load"
STAGE_SYNTH = "tts-synth"

MIN_FRAMES = 1


class TtsError(Exception):
    """Ошибка TTS с этапом: tts-load | tts-synth."""

    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        super().__init__(f"[{stage}] {message}")


@dataclass(frozen=True)
class TtsAudio:
    """Фактические параметры синтезированного аудио (из WAV-заголовка)."""

    pcm: bytes
    samplerate: int
    channels: int
    sampwidth: int
    seconds: float


class PiperSynthesizer:
    """Обёртка PiperVoice: load() один раз, synthesize() → TtsAudio."""

    def __init__(
        self,
        model_dir: Path,
        voice: str,
        voice_en: str,
        speed: float,
        voice_factory=None,
    ) -> None:
        self._model_dir = Path(model_dir)
        self._voice = voice
        self._voice_en = voice_en
        self._speed = speed
        self._voice_factory = voice_factory
        self._voices: dict[str, object] = {}
        self._ready = False

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def load_seconds(self) -> float | None:
        return getattr(self, "_load_seconds", None)

    def _voice_files(self, name: str) -> tuple[Path, Path]:
        model = self._model_dir / f"{name}.onnx"
        config = self._model_dir / f"{name}.onnx.json"
        return model, config

    def load(self) -> None:
        """Загружает основной голос (+ EN-голос, если файл есть). Ошибка → TtsError('tts-load')."""
        if self._ready:
            return
        started = time.monotonic()
        try:
            self._load_voice(self._voice)
        except TtsError:
            raise
        except Exception as exc:
            log.error("Ошибка загрузки голоса TTS (%s): %s", STAGE_LOAD, exc)
            raise TtsError(STAGE_LOAD, f"не удалось загрузить голос: {exc}") from exc
        # EN-голос опционален
        if self._voice_en and self._voice_en != self._voice:
            model_en, _ = self._voice_files(self._voice_en)
            if model_en.exists():
                try:
                    self._load_voice(self._voice_en)
                except Exception as exc:
                    log.warning(
                        "EN-голос %s не загружен (%s): %s — будет основной",
                        self._voice_en,
                        STAGE_LOAD,
                        exc,
                    )
            else:
                log.info(
                    "EN-голос %s не скачан — будет основной (запустите download_piper_voice)",
                    self._voice_en,
                )
        self._ready = True
        self._load_seconds = time.monotonic() - started
        log.info(
            "Голоса TTS загружены: ru=%s en=%s, speed=%.2f, %.2f с",
            self._voice,
            self._voice_en,
            self._speed,
            self._load_seconds,
        )

    def _load_voice(self, name: str) -> None:
        model, config = self._voice_files(name)
        if not model.exists():
            raise TtsError(
                STAGE_LOAD,
                f"файл голоса отсутствует: {model} — выполните scripts/download_piper_voice.py",
            )
        if self._voice_factory is not None:
            self._voices[name] = self._voice_factory(
                str(model), str(config) if config.exists() else None
            )
            return
        from piper import PiperVoice

        self._voices[name] = PiperVoice.load(model, config if config.exists() else None)

    def _pick_voice(self, language: str | None) -> str:
        if language == "en" and self._voice_en in self._voices and self._voice_en != self._voice:
            return self._voice_en
        return self._voice if self._voice in self._voices else next(iter(self._voices))

    def synthesize(self, text: str, language: str | None) -> TtsAudio:
        """Синтез в память: WAV-параметры берутся из заголовка (У2)."""
        if not self._ready or not self._voices:
            raise TtsError(STAGE_LOAD, "TTS не готов (голос не загружен)")
        if not text or not text.strip():
            raise TtsError(STAGE_SYNTH, "пустой текст для синтеза")
        name = self._pick_voice(language)
        voice = self._voices[name]
        started = time.monotonic()
        buf = io.BytesIO()
        try:
            with wave.open(buf, "wb") as wf:
                self._synthesize_to_wave(voice, text, wf)
        except TtsError:
            raise
        except Exception as exc:
            log.error("Ошибка синтеза TTS (%s): %s", STAGE_SYNTH, exc)
            raise TtsError(STAGE_SYNTH, f"синтез не удался: {exc}") from exc
        raw = buf.getvalue()
        try:
            with wave.open(io.BytesIO(raw), "rb") as rf:
                samplerate = rf.getframerate()
                channels = rf.getnchannels()
                sampwidth = rf.getsampwidth()
                nframes = rf.getnframes()
                pcm = rf.readframes(nframes)
        except wave.Error as exc:
            raise TtsError(STAGE_SYNTH, f"битый WAV синтеза: {exc}") from exc
        if nframes < MIN_FRAMES:
            raise TtsError(STAGE_SYNTH, "синтез дал пустое аудио")
        seconds = nframes / samplerate if samplerate else 0.0
        processing_s = time.monotonic() - started
        log.info(
            "TTS: %d мс, %d Гц, %.2f с, голос=%s",
            int(processing_s * 1000),
            samplerate,
            seconds,
            name,
        )
        return TtsAudio(
            pcm=pcm,
            samplerate=samplerate,
            channels=channels,
            sampwidth=sampwidth,
            seconds=seconds,
        )

    def _synthesize_to_wave(self, voice, text: str, wf: wave.Wave_write) -> None:
        """У1: единственная точка вызова Piper — synthesize_wav()."""
        from piper import SynthesisConfig

        syn_config = SynthesisConfig(length_scale=1.0 / self._speed if self._speed else 1.0)
        voice.synthesize_wav(text, wf, syn_config=syn_config, set_wav_format=True)
