"""Тесты STT: валидация WAV, однократная загрузка модели, worker, shutdown (моки faster-whisper)."""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from martin_voice.speech.transcriber import (
    SpeechTranscriber,
    TranscriberError,
    TranscriptionWorker,
    validate_wav,
)

# --- фикстуры / помощники -------------------------------------------------


def write_wav(
    path: Path,
    *,
    nframes: int = 1600,
    sampwidth: int = 2,
    channels: int = 1,
    framerate: int = 16000,
) -> Path:
    """Создаёт WAV с заданными параметрами (валидный или нет)."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(framerate)
        wf.writeframes(b"\x00\x00" * nframes * channels)
    return path


@pytest.fixture
def valid_wav(tmp_path: Path) -> Path:
    return write_wav(tmp_path / "ok.wav")


def make_model_factory(
    result_texts: list[str] | None = None,
    fail_load: bool = False,
    fail_transcribe: bool = False,
):
    """Фабрика моков faster-whisper.WhisperModel."""

    def factory(model_size: str, **kwargs):
        if fail_load:
            raise RuntimeError("model load failed")
        model = MagicMock()
        model.load_kwargs = kwargs
        model.load_size = model_size

        def _transcribe(audio, **_kw):
            if fail_transcribe:
                raise RuntimeError("transcribe failed")
            texts = result_texts if result_texts is not None else ["hello"]
            segments = []
            for t in texts:
                seg = MagicMock()
                seg.text = t
                segments.append(seg)
            info = MagicMock()
            info.language = "en"
            return iter(segments), info

        model.transcribe = MagicMock(side_effect=_transcribe)
        return model

    return factory


# --- 1. Инициализация и однократная загрузка модели -----------------------


def test_load_once_and_reuse_model() -> None:
    factory = make_model_factory()
    tr = SpeechTranscriber(model_factory=factory)
    tr.load()
    tr.load()  # повторная load — тот же экземпляр
    assert tr.is_ready
    assert tr.load_seconds is not None and tr.load_seconds >= 0


def test_load_sets_model_params() -> None:
    created: list = []

    def factory(model_size: str, **kwargs):
        created.append((model_size, kwargs))
        return MagicMock()

    tr = SpeechTranscriber(model_factory=factory)
    tr.load()
    assert len(created) == 1
    size, kw = created[0]
    assert size == "small"
    assert kw["device"] == "cpu"
    assert kw["compute_type"] == "int8"


def test_transcribe_does_not_reload_model(valid_wav: Path) -> None:
    calls: list = []

    def factory(model_size: str, **kwargs):
        calls.append(model_size)
        model = MagicMock()
        seg = MagicMock()
        seg.text = "hi"
        model.transcribe = MagicMock(return_value=(iter([seg]), MagicMock(language="en")))
        return model

    tr = SpeechTranscriber(model_factory=factory)
    tr.load()
    tr.transcribe(valid_wav)
    tr.transcribe(valid_wav)
    assert len(calls) == 1


# --- 2. Передача готового WAV ---------------------------------------------


def test_transcribe_passes_wav_path(valid_wav: Path) -> None:
    model = MagicMock()
    seg = MagicMock()
    seg.text = "text"
    model.transcribe = MagicMock(return_value=(iter([seg]), MagicMock(language="en")))

    def factory(model_size: str, **kwargs):
        return model

    tr = SpeechTranscriber(model_factory=factory)
    tr.load()
    result = tr.transcribe(valid_wav)
    assert result.path == valid_wav
    model.transcribe.assert_called_once()
    assert model.transcribe.call_args[0][0] == str(valid_wav)


# --- 3. Распознавание текста ----------------------------------------------


def test_transcribe_returns_text_and_metadata(valid_wav: Path) -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory(["привет ", "мир"]))
    tr.load()
    result = tr.transcribe(valid_wav)
    assert result.text == "привет мир"
    assert result.language == "en"
    assert result.duration_s == pytest.approx(0.1, abs=0.01)  # 1600/16000
    assert result.processing_s >= 0
    assert result.empty is False


# --- 4. Пустой результат ---------------------------------------------------


def test_transcribe_empty_result(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "silence.wav")
    tr = SpeechTranscriber(model_factory=make_model_factory(["", "  "]))
    tr.load()
    result = tr.transcribe(wav)
    assert result.text == ""
    assert result.empty is True


def test_transcribe_no_segments(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "none.wav")
    tr = SpeechTranscriber(model_factory=make_model_factory([]))
    tr.load()
    result = tr.transcribe(wav)
    assert result.empty is True
    assert result.text == ""


# --- 5. Отсутствующий и повреждённый WAV; строгий формат -------------------


def test_validate_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(tmp_path / "missing.wav")
    assert exc_info.value.stage == "validate"


def test_validate_corrupt_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav at all")
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(bad)
    assert exc_info.value.stage == "validate"


def test_validate_wrong_sampwidth(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "sw.wav", sampwidth=1)
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(wav)
    assert "sampwidth" in str(exc_info.value)


def test_validate_wrong_channels(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "st.wav", channels=2)
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(wav)
    assert "channels" in str(exc_info.value)


def test_validate_wrong_framerate(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "sr.wav", framerate=44100)
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(wav)
    assert "framerate" in str(exc_info.value)


def test_validate_zero_frames(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "empty.wav", nframes=0)
    with pytest.raises(TranscriberError) as exc_info:
        validate_wav(wav)
    assert "nframes" in str(exc_info.value)


def test_transcribe_invalid_wav_skips_inference(tmp_path: Path) -> None:
    bad = write_wav(tmp_path / "badfmt.wav", framerate=8000)
    model = MagicMock()
    model.transcribe = MagicMock()
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    with pytest.raises(TranscriberError):
        tr.transcribe(bad)
    model.transcribe.assert_not_called()


# --- 6. Ошибка загрузки модели ---------------------------------------------


def test_load_failure_sets_not_ready() -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory(fail_load=True))
    assert tr.is_ready is False
    with pytest.raises(TranscriberError) as exc_info:
        tr.load()
    assert exc_info.value.stage == "load"
    assert tr.is_ready is False


def test_transcribe_before_load_raises() -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory())
    with pytest.raises(TranscriberError) as exc_info:
        tr.transcribe(Path("any.wav"))
    assert "не готов" in str(exc_info.value)


# --- 7. Ошибка во время распознавания --------------------------------------


def test_transcribe_error_has_stage(valid_wav: Path) -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory(fail_transcribe=True))
    tr.load()
    with pytest.raises(TranscriberError) as exc_info:
        tr.transcribe(valid_wav)
    assert exc_info.value.stage == "transcribe"


# --- 8. Несколько последовательных записей ---------------------------------


def test_multiple_recordings_sequential(tmp_path: Path) -> None:
    wavs = [write_wav(tmp_path / f"r{i}.wav") for i in range(3)]
    tr = SpeechTranscriber(model_factory=make_model_factory(["one"]))
    tr.load()
    results = [tr.transcribe(w) for w in wavs]
    assert len(results) == 3
    assert all(r.text == "one" for r in results)


def test_worker_processes_queue_fifo(tmp_path: Path) -> None:
    wavs = [write_wav(tmp_path / f"q{i}.wav") for i in range(3)]
    processed: list[str] = []
    done = threading.Event()

    def on_result(result):
        processed.append(result.path.name)
        if len(processed) == 3:
            done.set()

    tr = SpeechTranscriber(model_factory=make_model_factory(["x"]))
    tr.load()
    worker = TranscriptionWorker(tr, on_result=on_result)
    worker.start()
    for w in wavs:
        assert worker.enqueue(w) is True
    assert done.wait(timeout=5.0)
    assert processed == [w.name for w in wavs]
    worker.shutdown(timeout=2.0)


# --- 9. Неблокирующая работа PTT -------------------------------------------


def test_enqueue_before_ready_rejected() -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory())
    worker = TranscriptionWorker(tr)
    worker.start()
    assert worker.enqueue(Path("x.wav")) is False
    worker.shutdown(timeout=1.0)


def test_enqueue_does_not_block_caller(tmp_path: Path) -> None:
    """enqueue возвращает сразу, даже если inference долгий."""

    def slow_transcribe(audio, **_kw):
        time.sleep(1.0)
        seg = MagicMock()
        seg.text = "slow"
        return iter([seg]), MagicMock(language="en")

    model = MagicMock()
    model.transcribe = MagicMock(side_effect=slow_transcribe)
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    worker = TranscriptionWorker(tr)
    worker.start()
    wav = write_wav(tmp_path / "slow.wav")
    started = time.monotonic()
    assert worker.enqueue(wav) is True
    assert worker.enqueue(write_wav(tmp_path / "slow2.wav")) is True
    elapsed = time.monotonic() - started
    assert elapsed < 0.2  # enqueue не ждал inference
    worker.shutdown(timeout=5.0)


# --- 10. Shutdown worker ---------------------------------------------------


def test_shutdown_empty_queue_stops_thread() -> None:
    tr = SpeechTranscriber(model_factory=make_model_factory())
    tr.load()
    worker = TranscriptionWorker(tr)
    worker.start()
    report = worker.shutdown(timeout=2.0)
    assert report.thread_stopped is True
    assert report.timed_out is False
    assert report.remaining_tasks == 0
    assert report.in_progress is None


def test_shutdown_full_queue_delivers_sentinel(tmp_path: Path) -> None:
    """Sentinel доставляется даже при заполненной очереди (дренаж по timeout)."""

    def slow_transcribe(audio, **_kw):
        time.sleep(0.3)
        seg = MagicMock()
        seg.text = "s"
        return iter([seg]), MagicMock(language="en")

    model = MagicMock()
    model.transcribe = MagicMock(side_effect=slow_transcribe)
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    worker = TranscriptionWorker(tr, maxsize=2)
    worker.start()
    for i in range(4):  # больше maxsize — часть сразу, часть после drain
        worker.enqueue(write_wav(tmp_path / f"f{i}.wav"))
    report = worker.shutdown(timeout=5.0)
    assert report.thread_stopped is True


def test_shutdown_join_timeout_reports_not_stopped(tmp_path: Path, monkeypatch) -> None:
    """Если join(timeout) не подтвердил завершение — thread_stopped=False."""

    def stuck_transcribe(audio, **_kw):
        time.sleep(10.0)
        seg = MagicMock()
        seg.text = "x"
        return iter([seg]), MagicMock(language="en")

    model = MagicMock()
    model.transcribe = MagicMock(side_effect=stuck_transcribe)
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    worker = TranscriptionWorker(tr)
    worker.start()
    worker.enqueue(write_wav(tmp_path / "stuck.wav"))
    time.sleep(0.15)  # дать worker войти в inference
    report = worker.shutdown(timeout=0.3)
    assert report.thread_stopped is False
    assert report.timed_out is True
    assert report.in_progress is not None
    # WAV не удалён
    assert (tmp_path / "stuck.wav").exists()


def test_shutdown_does_not_kill_inference(tmp_path: Path) -> None:
    """Inference не прерывается принудительно; поток завершается сам после него."""
    started = threading.Event()
    finished = threading.Event()

    def slow_transcribe(audio, **_kw):
        started.set()
        time.sleep(0.8)
        finished.set()
        seg = MagicMock()
        seg.text = "done"
        return iter([seg]), MagicMock(language="en")

    model = MagicMock()
    model.transcribe = MagicMock(side_effect=slow_transcribe)
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    worker = TranscriptionWorker(tr)
    worker.start()
    worker.enqueue(write_wav(tmp_path / "inf.wav"))
    assert started.wait(timeout=2.0)
    report = worker.shutdown(timeout=3.0)
    assert finished.is_set()  # inference дошёл до конца, не был убит
    assert report.thread_stopped is True


def test_shutdown_logs_pending_tasks(tmp_path: Path, caplog) -> None:
    import logging

    def slow_transcribe(audio, **_kw):
        time.sleep(2.0)
        seg = MagicMock()
        seg.text = "x"
        return iter([seg]), MagicMock(language="en")

    model = MagicMock()
    model.transcribe = MagicMock(side_effect=slow_transcribe)
    tr = SpeechTranscriber(model_factory=lambda *a, **k: model)
    tr.load()
    worker = TranscriptionWorker(tr, maxsize=8)
    worker.start()
    for i in range(3):
        worker.enqueue(write_wav(tmp_path / f"p{i}.wav"))
    time.sleep(0.1)
    with caplog.at_level(logging.WARNING, logger="martin_voice.speech.transcriber"):
        worker.shutdown(timeout=0.2)
    text = caplog.text
    assert "осталось заданий" in text or "НЕ завершился" in text or "не завершено" in text


def test_worker_exception_does_not_kill_thread(valid_wav: Path, tmp_path: Path) -> None:
    results: list = []
    tr = SpeechTranscriber(model_factory=make_model_factory(fail_transcribe=True))
    tr.load()
    worker = TranscriptionWorker(tr, on_result=results.append)
    worker.start()
    assert worker.enqueue(valid_wav) is True
    assert worker.enqueue(write_wav(tmp_path / "second.wav")) is True
    deadline = time.monotonic() + 3.0
    while len(results) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(results) == 2
    assert all(isinstance(r, TranscriberError) for r in results)
    assert worker.is_running
    worker.shutdown(timeout=2.0)


def test_wav_not_deleted_on_shutdown(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "keep.wav")
    tr = SpeechTranscriber(model_factory=make_model_factory())
    tr.load()
    worker = TranscriptionWorker(tr)
    worker.start()
    worker.enqueue(wav)
    worker.shutdown(timeout=2.0)
    assert wav.exists()
