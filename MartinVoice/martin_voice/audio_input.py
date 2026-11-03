"""Обнаружение аудиоустройств ввода и захват микрофона (sounddevice/PortAudio)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import sounddevice as sd

log = logging.getLogger(__name__)


class AudioStream(Protocol):
    """Поток захвата: устройство открыто заранее, данные идут только между start/stop."""

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    hostapi: str
    max_input_channels: int
    default_samplerate: float
    supports_target_format: bool | None = None


def supports_format(device: int | None, samplerate: int, channels: int) -> bool:
    """Поддерживает ли устройство указанные частоту/каналы (PCM 16-bit)."""
    try:
        sd.check_input_settings(
            device=device, samplerate=samplerate, channels=channels, dtype="int16"
        )
    except Exception:
        return False
    return True


def list_input_devices(
    samplerate: int | None = None, channels: int | None = None
) -> list[DeviceInfo]:
    """Возвращает устройства ввода (только те, у которых есть входные каналы).

    Если заданы samplerate и channels, для каждого устройства проверяется
    поддержка целевого формата записи.
    """
    hostapis = sd.query_hostapis()
    result: list[DeviceInfo] = []
    for index, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] <= 0:
            continue
        supports = None
        if samplerate is not None and channels is not None:
            supports = supports_format(index, samplerate, channels)
        result.append(
            DeviceInfo(
                index=index,
                name=dev["name"],
                hostapi=hostapis[dev["hostapi"]]["name"],
                max_input_channels=dev["max_input_channels"],
                default_samplerate=dev["default_samplerate"],
                supports_target_format=supports,
            )
        )
    return result


def format_device_table(devices: list[DeviceInfo]) -> str:
    """Текстовая таблица устройств для консоли."""
    if not devices:
        return "Аудиоустройства ввода не найдены."
    with_support = any(d.supports_target_format is not None for d in devices)
    header = f"{'idx':>3}  {'hostapi':<20}  {'chan':>4}"
    if with_support:
        header += f"  {'target':>6}"
    header += "  name"
    lines = [header]
    for d in devices:
        row = f"{d.index:>3}  {d.hostapi:<20}  {d.max_input_channels:>4}"
        if with_support:
            mark = {True: "ok", False: "нет", None: "?"}[d.supports_target_format]
            row += f"  {mark:>6}"
        row += f"  {d.name}"
        lines.append(row)
    return "\n".join(lines)


class MicStream:
    """Захват PCM int16 (RawInputStream — без зависимости от numpy).

    Устройство открывается при создании/prepare() (конструкция потока на MME может
    занимать сотни миллисекунд), но сам захват идёт только между start() и stop().
    """

    def __init__(
        self,
        device: int | None,
        samplerate: int,
        channels: int,
        sink: Callable[[bytes], None],
    ) -> None:
        self._device = device
        self._samplerate = samplerate
        self._channels = channels
        self._sink = sink
        self._stream: sd.RawInputStream | None = None
        self._open()

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001, ARG002
        if status:
            log.warning("Статус аудиопотока: %s", status)
        self._sink(bytes(indata))

    def _open(self) -> None:
        if self._stream is not None:
            return
        try:
            self._stream = sd.RawInputStream(
                device=self._device,
                samplerate=self._samplerate,
                channels=self._channels,
                dtype="int16",
                latency="low",
                callback=self._callback,
            )
        except Exception as exc:
            raise RuntimeError(
                f"Не удалось открыть микрофон (устройство {self._device}, "
                f"{self._samplerate} Гц, {self._channels} кан.): {exc}"
            ) from exc

    def start(self) -> None:
        self._open()
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop(ignore_errors=False)

    def close(self) -> None:
        if self._stream is None:
            return
        stream = self._stream
        self._stream = None  # обнуляем ДО вызова — предотвращаем повторный close
        stream.close(ignore_errors=False)  # исключение пробрасывается
