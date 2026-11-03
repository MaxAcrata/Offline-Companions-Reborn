"""Push-to-talk: стейт-машина записи и глобальный слушатель клавиатуры (pynput)."""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Protocol

from pynput import keyboard as pynput_keyboard

log = logging.getLogger(__name__)

# Имя клавиши в конфиге → клавиша pynput. Задел на переназначение PTT-клавиши.
PTT_KEYS: dict[str, object] = {
    "ctrl_l": pynput_keyboard.Key.ctrl_l,
    "ctrl_r": pynput_keyboard.Key.ctrl_r,
    "alt_l": pynput_keyboard.Key.alt_l,
    "alt_r": pynput_keyboard.Key.alt_r,
    "shift_l": pynput_keyboard.Key.shift_l,
    "shift_r": pynput_keyboard.Key.shift_r,
}

# Обратный маппинг: объект клавиши → имя в конфиге.
# Не используем key.name, т.к. в pynput Windows shift_l — alias shift (Enum),
# и .name возвращает каноническое имя ("shift"), а не "shift_l".
# alt_gr — отдельный Enum с тем же VK, что и alt_r; Windows backend отдаёт alt_gr.
_KEY_TO_CONFIG: dict[object, str] = {
    pynput_keyboard.Key.ctrl_l: "ctrl_l",
    pynput_keyboard.Key.ctrl_r: "ctrl_r",
    pynput_keyboard.Key.alt_l: "alt_l",
    pynput_keyboard.Key.alt_r: "alt_r",
    pynput_keyboard.Key.alt_gr: "alt_r",  # Windows backend: VK_RMENU → alt_gr
    pynput_keyboard.Key.shift_l: "shift_l",
    pynput_keyboard.Key.shift_r: "shift_r",
}


class Recorder(Protocol):
    """Интерфейс записи (см. audio_storage.WavRecorder)."""

    def start(self) -> None: ...

    def stop(self, reason: str = "released") -> Path | None: ...


class PttState(Enum):
    IDLE = "idle"
    RECORDING = "recording"


class PttController:
    """Стейт-машина push-to-talk: одно удержание PTT-клавиши = одна запись.

    Все методы потокобезопасны и вызываются из control-потока (колбэки клавиатуры
    только кладут события в очередь — см. make_listener).
    """

    def __init__(
        self,
        recorder: Recorder,
        ptt_key: str,
        max_duration_s: float,
        on_event: Callable[[str, dict], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._recorder = recorder
        self._ptt_key = ptt_key
        self._max_duration_s = max_duration_s
        self._on_event = on_event or (lambda _name, _payload: None)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = PttState.IDLE
        self._held = False
        self._started_at = 0.0

    @property
    def state(self) -> PttState:
        return self._state

    def on_key_down(self, key: str) -> None:
        with self._lock:
            if key != self._ptt_key or self._held:
                return
            self._held = True
            if self._state is PttState.IDLE:
                self._start_locked()

    def on_key_up(self, key: str) -> None:
        with self._lock:
            if key != self._ptt_key:
                return
            self._held = False
            if self._state is PttState.RECORDING:
                self._stop_locked("released")

    def tick(self) -> None:
        with self._lock:
            if (
                self._state is PttState.RECORDING
                and self._clock() - self._started_at >= self._max_duration_s
            ):
                log.info("Достигнут лимит записи %.1f с", self._max_duration_s)
                self._stop_locked("max_duration")

    def shutdown(self) -> None:
        with self._lock:
            if self._state is PttState.RECORDING:
                self._stop_locked("shutdown")

    def _start_locked(self) -> None:
        try:
            self._recorder.start()
        except Exception as exc:
            log.error("Не удалось начать запись: %s", exc)
            self._on_event("error", {"message": str(exc)})
            return
        self._started_at = self._clock()
        self._state = PttState.RECORDING
        self._on_event("recording_started", {})

    def _stop_locked(self, reason: str) -> None:
        self._state = PttState.IDLE
        try:
            path = self._recorder.stop(reason=reason)
        except Exception as exc:
            log.error("Ошибка остановки записи: %s", exc)
            self._on_event("error", {"message": str(exc)})
            return
        duration = self._clock() - self._started_at
        self._on_event(
            "recording_stopped",
            {"path": str(path) if path else None, "duration_s": duration, "reason": reason},
        )


def key_to_name(key: object) -> str | None:
    """Имя PTT-клавиши (например 'ctrl_l') или None, если клавиша посторонняя."""
    return _KEY_TO_CONFIG.get(key)


def make_handlers(
    event_queue: queue.Queue,
) -> tuple[Callable[[object], None], Callable[[object], None]]:
    """Колбэки для слушателя: только кладут события в очередь (не блокируя ввод)."""

    def on_press(key: object) -> None:
        name = key_to_name(key)
        if name is not None:
            event_queue.put(("down", name))

    def on_release(key: object) -> None:
        name = key_to_name(key)
        if name is not None:
            event_queue.put(("up", name))

    return on_press, on_release


def make_listener(event_queue: queue.Queue) -> pynput_keyboard.Listener:
    """Глобальный слушатель клавиатуры (события не подавляются — игра получает Ctrl)."""
    on_press, on_release = make_handlers(event_queue)
    return pynput_keyboard.Listener(on_press=on_press, on_release=on_release, suppress=False)
