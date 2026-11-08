"""Stable microphone selection and fresh PortAudio discovery in a short-lived process."""

from __future__ import annotations

import json
from dataclasses import asdict

from martin_voice.audio_input import DeviceInfo, list_input_devices


def identity(device: DeviceInfo) -> dict[str, str | int]:
    return {
        "name": device.name,
        "hostapi": device.hostapi,
        "channels": device.max_input_channels,
    }


def resolve(saved: dict, devices: list[DeviceInfo]) -> DeviceInfo:
    def normalized(value: object) -> str:
        return " ".join(str(value).casefold().split())

    matches = [
        d
        for d in devices
        if normalized(d.name) == normalized(saved.get("name", ""))
        and normalized(d.hostapi) == normalized(saved.get("hostapi", ""))
        and d.max_input_channels == saved.get("channels")
        and d.supports_target_format is True
    ]
    if len(matches) != 1:
        raise ValueError(
            "Микрофон отсутствует, не поддерживает формат или неоднозначен. Выберите другой."
        )
    return matches[0]


def main() -> None:
    from pathlib import Path

    from martin_voice.config import config_path, load_config

    cfg = load_config(config_path(Path(__file__).resolve().parent.parent))
    print(
        json.dumps(
            [asdict(d) for d in list_input_devices(cfg.sample_rate, cfg.channels)],
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
