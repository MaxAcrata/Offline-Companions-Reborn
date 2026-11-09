"""Light/dark palettes and the Windows app-theme preference (stdlib only)."""

from __future__ import annotations

import ctypes
import sys

PALETTES = {
    "dark": {
        "window": "#303030",
        "card": "#080808",
        "text": "#eeeeee",
        "muted": "#c2c2c2",
        "border": "#383838",
        "line": "#242424",
        "accent": "#008d3b",
        "accent_hover": "#00a448",
        "badge": "#244632",
        "badge_text": "#00c553",
        "disabled": "#333a35",
        "disabled_text": "#858b87",
        "danger": "#ac363c",
        "danger_hover": "#c33e45",
        "error": "#ff8b91",
        "log": "#141414",
        "check": "#eeeeee",
        "check_mark": "#080808",
    },
    "light": {
        "window": "#f0f2f1",
        "card": "#ffffff",
        "text": "#202624",
        "muted": "#59615d",
        "border": "#ccd3ce",
        "line": "#e4e9e6",
        "accent": "#00853b",
        "accent_hover": "#006d30",
        "badge": "#dfefe4",
        "badge_text": "#007d35",
        "disabled": "#e1e7e3",
        "disabled_text": "#89938d",
        "danger": "#b83740",
        "danger_hover": "#982c33",
        "error": "#b22330",
        "log": "#f6f8f7",
        "check": "#253d2e",
        "check_mark": "#ffffff",
    },
}


def system_theme() -> str:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "dark" if value == 0 else "light"
        except OSError:
            pass
    return "light"


def effective_theme(preference: str) -> str:
    return system_theme() if preference == "system" else preference


def style_titlebar(root, dark: bool) -> None:
    """Best effort: unsupported Windows versions retain the native title bar."""
    if sys.platform != "win32":
        return
    try:
        root.update_idletasks()
        get_parent = ctypes.windll.user32.GetParent
        get_parent.restype = ctypes.c_void_p
        hwnd = get_parent(ctypes.c_void_p(root.winfo_id()))
        value = ctypes.c_int(dark)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(value), ctypes.sizeof(value)
        )
    except (AttributeError, OSError):
        pass
