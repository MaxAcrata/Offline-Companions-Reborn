"""Persistent panel preferences; backward-compatible with the V1.1 microphone JSON."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from martin_voice.config import save_config

SETTINGS = Path(__file__).resolve().parent.parent / "gui_config.json"
THEMES = ("system", "light", "dark")


@dataclass
class GuiPreferences:
    microphone: dict | None = None
    remember_microphone: bool = True
    theme: str = "system"


def clean_microphone(value: object) -> dict:
    if not isinstance(value, dict) or (
        not all(isinstance(value.get(k), str) and value[k] for k in ("name", "hostapi"))
        or type(value.get("channels")) is not int
        or value["channels"] < 1
    ):
        raise ValueError("Некорректное описание микрофона")
    return {key: value[key] for key in ("name", "hostapi", "channels")}


def load_preferences(path: Path = SETTINGS) -> GuiPreferences:
    if not path.exists():
        return GuiPreferences()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "microphone" not in raw:
        raise ValueError("Некорректный gui_config.json")
    remember = raw.get("remember_microphone", True)
    theme = raw.get("theme", "system")
    if type(remember) is not bool or theme not in THEMES:
        raise ValueError("Некорректные настройки панели")
    microphone = raw["microphone"]
    if microphone is not None:
        microphone = clean_microphone(microphone)
    return GuiPreferences(microphone if remember else None, remember, theme)


def save_preferences(prefs: GuiPreferences, path: Path = SETTINGS) -> None:
    if type(prefs.remember_microphone) is not bool or prefs.theme not in THEMES:
        raise ValueError("Некорректные настройки панели")
    safe = GuiPreferences(
        clean_microphone(prefs.microphone)
        if prefs.remember_microphone and prefs.microphone is not None
        else None,
        prefs.remember_microphone,
        prefs.theme,
    )
    if not save_config(path, safe):  # type: ignore[arg-type]
        raise OSError("Не удалось сохранить настройки панели")
