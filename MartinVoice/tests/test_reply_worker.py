"""Тесты ReplyWorker: submit/drop-oldest [У5], cancel [У4], ошибки, shutdown [У6]."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from martin_voice.audio_output import AudioPlayerError
from martin_voice.llm.client import ChatReply, LlmError
from martin_voice.reply import ReplyError, ReplyResult, ReplyWorker
from martin_voice.speech.transcriber import TranscriptionResult


def _stt(text="привет", path="a.wav", empty=False) -> TranscriptionResult:
    return TranscriptionResult(
        path=Path(path),
        text=text,
        language="ru",
        duration_s=1.0,
        processing_s=0.1,
        empty=empty,
    )


class FakeBackend:
    def __init__(self, reply="ответ", delay=0.0, fail=False):
        self.reply = reply
        self.delay = delay
        self.fail = fail
        self.calls = []

    def complete(self, user_text, language):
        self.calls.append((user_text, language))
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise LlmError("llm-request", "boom")
        return ChatReply(text=self.reply, model="m", processing_s=0.01)


class FakeTts:
    def __init__(self, ready=True, rate=22050, fail=False):
        self._ready = ready
        self.rate = rate
        self.fail = fail
        self.calls = []

    @property
    def is_ready(self):
        return self._ready

    def synthesize(self, text, language):
        self.calls.append((text, language))
        if self.fail:
            from martin_voice.tts.piper_synth import TtsError

            raise TtsError("tts-synth", "boom")
        from martin_voice.tts.piper_synth import TtsAudio

        return TtsAudio(
            pcm=b"\x01\x00" * 100, samplerate=self.rate, channels=1, sampwidth=2, seconds=0.01
        )


class FakePlayer:
    def __init__(self, fail=False, delay=0.0):
        self.fail = fail
        self.delay = delay
        self.played = []
        self.aborted = 0

    def play_blocking(self, pcm, samplerate, channels, sampwidth=2, block_frames=4096):
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise AudioPlayerError("play-write", "boom")
        self.played.append({"pcm": pcm, "samplerate": samplerate, "channels": channels})

    def abort(self):
        self.aborted += 1


def _wait(cond, timeout=5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _make(backend=None, tts=None, player=None, maxsize=4, on_result=None):
    worker = ReplyWorker(
        backend=backend if backend is not None else FakeBackend(),
        tts=tts if tts is not None else FakeTts(),
        player=player if player is not None else FakePlayer(),
        maxsize=maxsize,
        on_result=on_result,
    )
    return worker


def test_start_submit_full_chain() -> None:
    results: list = []
    backend, tts, player = FakeBackend("привет-ответ"), FakeTts(), FakePlayer()
    worker = _make(backend, tts, player, on_result=results.append)
    worker.start()
    assert worker.submit(_stt()) is True
    assert _wait(lambda: len(results) == 1)
    r = results[0]
    assert isinstance(r, ReplyResult)
    assert r.reply_text == "привет-ответ"
    assert tts.calls == [("привет-ответ", "ru")]  # озвучивается ответ LLM
    assert player.played[0]["samplerate"] == 22050  # У2
    worker.shutdown(timeout=3.0)


def test_submit_without_start_returns_false() -> None:
    worker = _make()
    assert worker.submit(_stt()) is False


def test_llm_error_notifies_and_worker_survives() -> None:
    results: list = []
    worker = _make(backend=FakeBackend(fail=True), on_result=results.append)
    worker.start()
    worker.submit(_stt(path="x.wav"))
    assert _wait(lambda: len(results) == 1)
    assert isinstance(results[0], ReplyError)
    assert results[0].stage == "llm-request"
    # worker жив — второй job
    worker._backend = FakeBackend("ok")
    worker.submit(_stt(path="y.wav"))
    assert _wait(lambda: len(results) == 2)
    assert isinstance(results[1], ReplyResult)
    worker.shutdown(timeout=3.0)


def test_tts_not_ready_text_only() -> None:
    results: list = []
    player = FakePlayer()
    worker = _make(tts=FakeTts(ready=False), player=player, on_result=results.append)
    worker.start()
    worker.submit(_stt())
    assert _wait(lambda: len(results) == 1)
    assert isinstance(results[0], ReplyResult)
    assert player.played == []  # без озвучки
    worker.shutdown(timeout=3.0)


def test_tts_error_stage() -> None:
    results: list = []
    worker = _make(tts=FakeTts(fail=True), on_result=results.append)
    worker.start()
    worker.submit(_stt())
    assert _wait(lambda: len(results) == 1)
    assert isinstance(results[0], ReplyError)
    assert results[0].stage == "tts-synth"
    worker.shutdown(timeout=3.0)


def test_player_error_stage() -> None:
    results: list = []
    worker = _make(player=FakePlayer(fail=True), on_result=results.append)
    worker.start()
    worker.submit(_stt())
    assert _wait(lambda: len(results) == 1)
    assert isinstance(results[0], ReplyError)
    assert results[0].stage == "play-write"
    worker.shutdown(timeout=3.0)


def test_sequential_order_fifo() -> None:
    results: list = []
    worker = _make(on_result=results.append)
    worker.start()
    for i in range(3):
        worker.submit(_stt(text=f"фраза{i}", path=f"{i}.wav"))
    assert _wait(lambda: len(results) == 3)
    assert [r.source_path.name for r in results] == ["0.wav", "1.wav", "2.wav"]
    worker.shutdown(timeout=3.0)


def test_drop_oldest_on_full_queue() -> None:
    """[У5] при полной очереди вытесняется старый job, новый встаёт."""
    results: list = []
    slow = FakeBackend(reply="ok", delay=0.3)
    worker = _make(backend=slow, maxsize=2, on_result=results.append)
    worker.start()
    assert worker.submit(_stt(path="job0.wav"))  # worker возьмёт job0 (slow)
    time.sleep(0.05)
    assert worker.submit(_stt(path="job1.wav"))  # в очереди
    assert worker.submit(_stt(path="job2.wav"))  # в очереди (full)
    # job3: drop-oldest (job1) + put
    assert worker.submit(_stt(path="job3.wav"))
    # ждём именно job3 (shutdown не должен обгонять обработку)
    assert _wait(lambda: any(r.source_path.name == "job3.wav" for r in results), timeout=8.0)
    names = [r.source_path.name for r in results]
    assert "job3.wav" in names  # новый добрался
    assert "job1.wav" not in names  # вытеснен
    worker.shutdown(timeout=5.0)


def test_concurrent_submits_no_crash() -> None:
    """[У5] конкурентные submit не роняют worker и не превышают maxsize."""
    worker = _make(backend=FakeBackend(delay=0.02), maxsize=2)
    worker.start()

    def spam(n):
        for i in range(n):
            worker.submit(_stt(path=f"t{n}_{i}.wav"))

    threads = [threading.Thread(target=spam, args=(20,)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)
    assert worker.is_running
    report = worker.shutdown(timeout=5.0)
    assert report.thread_stopped is True


def test_cancel_pending_drains_queue_and_aborts() -> None:
    """[У4] cancel: дренаж очереди + abort текущего воспроизведения."""
    results: list = []
    player = FakePlayer()
    slow = FakeBackend(reply="ok", delay=0.4)
    worker = _make(backend=slow, player=player, maxsize=4, on_result=results.append)
    worker.start()
    worker.submit(_stt(path="cur.wav"))  # уйдёт в обработку
    time.sleep(0.05)
    worker.submit(_stt(path="q1.wav"))
    worker.submit(_stt(path="q2.wav"))
    worker.cancel_pending()
    assert player.aborted >= 1
    # После cancel: очередь пуста, устаревшие не должны отработать
    time.sleep(0.6)
    done_names = [r.source_path.name for r in results if isinstance(r, ReplyResult)]
    assert "q1.wav" not in done_names
    assert "q2.wav" not in done_names
    worker.shutdown(timeout=3.0)


def test_cancel_before_play_skips_playback() -> None:
    """[У4] cancel между LLM и play → аудио не играет."""
    results: list = []
    player = FakePlayer()

    class SlowTts(FakeTts):
        def synthesize(self, text, language):
            time.sleep(0.3)  # cancel случится во время TTS
            return super().synthesize(text, language)

    worker = _make(tts=SlowTts(), player=player, on_result=results.append)
    worker.start()
    worker.submit(_stt(path="old.wav"))
    time.sleep(0.08)  # LLM быстрый, job в TTS
    worker.cancel_pending()
    time.sleep(0.5)
    assert player.played == []
    assert results == []  # результат не опубликован
    worker.shutdown(timeout=3.0)


def test_cancel_is_fast_does_not_block() -> None:
    """[У6] cancel_pending не ждёт LLM/TTS/play — возврат быстро."""
    worker = _make(backend=FakeBackend(delay=1.0), maxsize=4)
    worker.start()
    worker.submit(_stt())
    time.sleep(0.05)
    started = time.monotonic()
    worker.cancel_pending()
    elapsed = time.monotonic() - started
    assert elapsed < 0.05  # control-поток не блокируется
    worker.shutdown(timeout=5.0)


def test_ptt_events_not_blocked_by_slow_llm() -> None:
    """[У6] при «спящем» LLM submit возвращает мгновенно."""
    worker = _make(backend=FakeBackend(delay=1.5), maxsize=4)
    worker.start()
    started = time.monotonic()
    assert worker.submit(_stt(path="s1.wav")) is True
    assert worker.submit(_stt(path="s2.wav")) is True
    elapsed = time.monotonic() - started
    assert elapsed < 0.1
    worker.shutdown(timeout=6.0)


def test_shutdown_honest_when_thread_missing() -> None:
    worker = _make()
    report = worker.shutdown(timeout=0.5)
    assert report.thread_stopped is True


def test_shutdown_stops_running_worker() -> None:
    worker = _make()
    worker.start()
    report = worker.shutdown(timeout=3.0)
    assert report.thread_stopped is True
    assert report.timed_out is False


def test_shutdown_with_pending_logs_remaining() -> None:
    worker = _make(backend=FakeBackend(delay=0.5), maxsize=4)
    worker.start()
    worker.submit(_stt(path="p1.wav"))
    time.sleep(0.05)
    report = worker.shutdown(timeout=0.01)  # слишком быстро — thread может быть жив
    if not report.thread_stopped:
        assert report.timed_out is True
        # дождаться корректного останова
        worker._stop.set()
        worker._thread.join(timeout=5.0)
    else:
        assert report.thread_stopped is True


def test_backend_none_skips_silently() -> None:
    results: list = []
    worker = ReplyWorker(backend=None, tts=FakeTts(), player=FakePlayer(), on_result=results.append)
    worker.start()
    worker.submit(_stt())
    time.sleep(0.2)
    assert results == []
    worker.shutdown(timeout=2.0)
