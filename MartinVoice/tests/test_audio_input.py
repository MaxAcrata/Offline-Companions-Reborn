"""Тесты обнаружения и форматирования аудиоустройств (без реального железа)."""

from __future__ import annotations

from martin_voice.audio_input import DeviceInfo, format_device_table


def test_format_device_table_shows_fields() -> None:
    devices = [
        DeviceInfo(
            index=0,
            name="Microphone (Realtek)",
            hostapi="MME",
            max_input_channels=2,
            default_samplerate=44100.0,
        ),
        DeviceInfo(
            index=3,
            name="Headset Mic",
            hostapi="WASAPI",
            max_input_channels=1,
            default_samplerate=48000.0,
        ),
    ]
    table = format_device_table(devices)
    assert "idx" in table
    assert "Microphone (Realtek)" in table
    assert "Headset Mic" in table
    assert "WASAPI" in table
    assert "MME" in table
    assert " 0 " in table or table.splitlines()[2].strip().startswith("0")
    assert "3" in table


def test_format_device_table_empty() -> None:
    assert format_device_table([]) == "Аудиоустройства ввода не найдены."


def test_format_device_table_support_column() -> None:
    devices = [
        DeviceInfo(
            index=1,
            name="Mic MME",
            hostapi="MME",
            max_input_channels=1,
            default_samplerate=44100.0,
            supports_target_format=True,
        ),
        DeviceInfo(
            index=12,
            name="Mic WASAPI",
            hostapi="WASAPI",
            max_input_channels=2,
            default_samplerate=48000.0,
            supports_target_format=False,
        ),
    ]
    table = format_device_table(devices)
    assert "target" in table
    assert "ok" in table
    assert "нет" in table
