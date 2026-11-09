"""Read the local bridge secret in Python, never through CMD or persisted GUI data."""

from __future__ import annotations

import configparser
import os
import re
from pathlib import Path


class GuiLaunchError(Exception):
    """A sanitized diagnostic safe to display without configuration contents."""


def read_bridge_token(path: Path) -> str:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as stream:
            parser.read_file(stream)
    except OSError:
        raise GuiLaunchError(
            "Не удалось открыть Martin.Bridge.cfg профиля New. Проверьте файл и права доступа."
        ) from None
    except (UnicodeError, configparser.Error):
        # ConfigParser errors may include the source line and secret. Never expose them.
        raise GuiLaunchError("Некорректный формат Martin.Bridge.cfg профиля New.") from None
    token = parser.get("Http", "HttpToken", fallback="").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", token):
        raise GuiLaunchError(
            "В [Http] файла Martin.Bridge.cfg нужен HttpToken: 64 шестнадцатеричных символа."
        )
    return token


def configure_bridge_token(path: Path) -> None:
    # Overrides inherited/stale PowerShell values; only this process and its children.
    os.environ["MARTINBRIDGE_TOKEN"] = read_bridge_token(path)
