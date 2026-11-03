"""Общие фикстуры и фейки для тестов MartinVoice."""

from __future__ import annotations

from pathlib import Path

import pytest


class FakeClock:
    """Управляемые часы для проверки max_duration_s."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeRecorder:
    """Записывает вызовы start/stop, ничего не пишет на диск."""

    def __init__(self, fail_start: bool = False) -> None:
        self.fail_start = fail_start
        self.start_calls = 0
        self.stop_calls = 0
        self.stop_reasons: list[str] = []
        self.paths: list[Path | None] = []

    def start(self) -> None:
        self.start_calls += 1
        if self.fail_start:
            raise RuntimeError("нет микрофона")

    def stop(self, reason: str = "released") -> Path | None:
        self.stop_calls += 1
        self.stop_reasons.append(reason)
        path = Path(f"take_{self.stop_calls}.wav")
        self.paths.append(path)
        return path


class FakeStream:
    """Фейковый поток захвата: тесты сами кормят sink аудиоданными."""

    def __init__(
        self, sink=None, fail_start: bool = False, fail_stop: bool = False, **_ignored
    ) -> None:
        self.sink = sink
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.start_calls = 0
        self.stop_calls = 0
        self.close_calls = 0

    def start(self) -> None:
        self.start_calls += 1
        if self.fail_start:
            raise RuntimeError("нет микрофона")

    def stop(self) -> None:
        self.stop_calls += 1
        if self.fail_stop:
            raise RuntimeError("stream stop error")

    def close(self) -> None:
        self.close_calls += 1


class FakeStreamFactory:
    """Создаёт FakeStream и запоминает их — чтобы тест подал данные в sink."""

    def __init__(self, fail_start: bool = False, fail_stop: bool = False) -> None:
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.created: list[FakeStream] = []

    def __call__(self, **kwargs) -> FakeStream:
        stream = FakeStream(fail_start=self.fail_start, fail_stop=self.fail_stop, **kwargs)
        self.created.append(stream)
        return stream


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def recorder() -> FakeRecorder:
    return FakeRecorder()


@pytest.fixture
def stream_factory() -> FakeStreamFactory:
    return FakeStreamFactory()
