"""Machine-framed stdin/stdout adapter around the unchanged A8 console launcher."""

from __future__ import annotations

import builtins
import json
import os
import sys
import threading
from contextlib import redirect_stderr, redirect_stdout

from .ui_state import choice_for


class Protocol:
    def __init__(self, output):
        self.output = output
        self.lock = threading.RLock()
        self.buffer = ""

    def emit(self, kind, value):
        if isinstance(value, str):
            for key in ("MARTINBRIDGE_TOKEN", "MARTIN_VOICE_API_KEY"):
                secret = os.environ.get(key)
                if secret:
                    value = value.replace(secret, "[скрыто]")
        with self.lock:
            self.output.write(
                json.dumps(
                    {"kind": kind, "value": value}, ensure_ascii=False, allow_nan=False
                )
                + "\n"
            )
            self.output.flush()

    def write(self, text):
        with self.lock:
            self.buffer += text
            while "\n" in self.buffer:
                line, self.buffer = self.buffer.split("\n", 1)
                self.emit("output", line)
            if len(self.buffer) >= 16000:
                self.emit("output", self.buffer)
                self.buffer = ""
        return len(text)

    def flush(self):
        with self.lock:
            if self.buffer:
                self.emit("output", self.buffer)
                self.buffer = ""

    def input(self, source, prompt=""):
        self.flush()
        if prompt == "Игрок> ":
            self.emit("prompt", "dialogue")
        else:
            self.emit("choice", choice_for(prompt))
        line = source.readline(4097)
        if not line:
            raise EOFError
        if len(line.rstrip("\r\n")) > 4000 or not line.endswith("\n"):
            raise ValueError("invalid_gui_input")
        return line.rstrip("\r\n")


def main():
    sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    source = sys.stdin
    protocol = Protocol(sys.stdout)
    original = builtins.input
    # Import AFTER replacing input: session_options captures its default ask callable.
    builtins.input = lambda prompt="": protocol.input(source, prompt)
    try:
        with redirect_stdout(protocol), redirect_stderr(protocol):
            from .character_launcher import PROJECT
            from .character_launcher import main as memory_main
            from .chasm_memory_policy import HomeError
            from .persona_profile import memory_arguments

            try:
                options = memory_arguments(PROJECT)
            except HomeError:
                protocol.emit("error", "invalid_persona_profile_settings")
                return 1
            return memory_main(options, events=protocol.emit)
    finally:
        builtins.input = original
        protocol.flush()


if __name__ == "__main__":
    raise SystemExit(main())
