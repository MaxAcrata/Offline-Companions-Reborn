"""One GUI owner per checkout and Windows session; no process enumeration or kills."""

from __future__ import annotations

import ctypes
import hashlib
import os
from ctypes import wintypes
from pathlib import Path


class GuiInstance:
    """Keep a named object alive until GUI and its managed STT have both stopped."""

    def __init__(self, directory: Path) -> None:
        key = os.path.normcase(str(directory.resolve())).encode("utf-8")
        self.name = "Local\\MartinVoiceGUI-" + hashlib.sha256(key).hexdigest()[:24]
        self.handle: int | None = None

    def acquire(self) -> bool:
        if os.name != "nt":
            raise RuntimeError("MartinVoice GUI single-instance guard requires Windows")
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        api.CreateMutexW.restype = wintypes.HANDLE
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        ctypes.set_last_error(0)
        handle = api.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if not handle:
            raise OSError(error, "Не удалось создать блокировку MartinVoice GUI")
        if error == 183:  # ERROR_ALREADY_EXISTS: another GUI holds this checkout.
            api.CloseHandle(handle)
            return False
        self.handle = handle
        return True

    def close(self) -> None:
        if self.handle is not None:
            api = ctypes.WinDLL("kernel32", use_last_error=True)
            api.CloseHandle.argtypes = [wintypes.HANDLE]
            api.CloseHandle(self.handle)
            self.handle = None
