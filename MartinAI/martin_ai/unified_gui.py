"""A12 opt-in unified GUI. Existing standalone launchers remain available."""

import os
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import ttk

from . import dialogue_gui
from .character_launcher import bridge_credentials
from .unified_process import UnifiedProcess
from .voice_dialogue import LocalProcess


class Panel(dialogue_gui.Panel):
    def __init__(self, root):
        self.audio = None
        self.binding = None
        self.turn = None
        self.admitted = None
        self.last_status = None
        self.audio_port = 8765
        self.restart_audio = False
        super().__init__(root)
        self.audio.token = self.secret
        self.audio.port = self.audio_port
        self.audio.launch()

    def process_factory(self, kind, emit):
        if kind == "memory":
            return LocalProcess(
                kind, emit, environment={"MARTIN_A12_REMOTE_SPEECH": "1"}
            )
        if self.audio is None:
            self.audio = UnifiedProcess(
                lambda k, v: self.emit("audio", k, v), None, self.audio_port
            )
        return self.audio

    def build(self):
        super().build()
        self.root.title("Martin — A12 · единый голосовой контур")
        row = ttk.Frame(self.root)
        row.pack(fill="x", padx=15, pady=5)
        self.commands = tk.BooleanVar(value=False)
        self.cue = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row,
            text="Игровые команды (7 действий)",
            variable=self.commands,
            command=self.sync_audio,
        ).pack(side="left")
        ttk.Checkbutton(
            row,
            text="Локальный боевой сигнал",
            variable=self.cue,
            command=self.sync_audio,
        ).pack(side="left", padx=10)
        ttk.Label(row, text="Текст и ответы модели — только диалог").pack(side="left")
        cfg = (
            Path(os.environ["APPDATA"])
            / "r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg"
        )
        try:
            _, self.audio_port = bridge_credentials(cfg)
        except Exception:
            self.audio_port = 8765

    def sync_audio(self):
        if self.audio is None:
            return
        data = {
            "type": "status",
            "commands": self.commands.get(),
            "cue": self.cue.get(),
            "speech": self.speech_enabled,
            "memory": "ready"
            if self.mode == "dialogue"
            else "busy"
            if self.mode in {"busy", "command"}
            else "unavailable",
        }
        if data != self.last_status:
            self.audio.control(data)
            self.last_status = data

    def apply_tts_engine(self):
        previous = self.tts_mode
        super().apply_tts_engine()
        if previous != self.tts_mode:
            self.restart_audio = True
            self.audio.shutdown()

    def start_memory(self):
        if self.restart_audio:
            if self.audio.thread is not None and self.audio.thread.is_alive():
                self.root.after(100, self.start_memory)
                return
            if self.closing:
                return
            self.audio = UnifiedProcess(
                lambda k, v: self.emit("audio", k, v), self.secret, self.audio_port
            )
            self.voice = self.audio
            self.audio.launch()
            self.restart_audio = False
            self.last_status = None
        super().start_memory()

    def on(self):
        self.audio.profile = self.quality_profile
        super().on()

    def send(self, text):
        if self.closing or self.restarting or self.mode != "dialogue":
            return False
        if self.admitted is not None:
            self.turn = self.admitted
        else:
            self.turn = uuid.uuid4().hex
            self.audio.control({"type": "turn", "turn": self.turn})
        self.admitted = None
        ok = super().send(text)
        self.sync_audio()
        return ok

    def handle(self, source, kind, value):
        if (
            isinstance(source, tuple)
            and source[0] == "memory"
            and source[1] != self.memory_generation
        ):
            return
        is_memory = (
            source == "memory" or isinstance(source, tuple) and source[0] == "memory"
        )
        if is_memory and kind == "speech_binding":
            self.binding = dict(value)
            self.commands.set(False)
            self.audio.control({"type": "bind", "session": self.binding})
            self.last_status = None
            self.sync_audio()
            return
        if is_memory and kind == "speech_request":
            if value.get("session") == self.binding and self.turn is not None:
                self.audio.control(
                    {
                        "type": "speak",
                        "text": value["text"],
                        "turn": self.turn,
                        "session": self.binding,
                    }
                )
            return
        if is_memory and kind in {"error", "stopped"}:
            self.audio.control({"type": "cancel"})
        if source == "audio":
            if kind == "voice":
                stage = value.get("stage")
                if stage == "recording_started":
                    self.turn = None
                if stage == "speech":
                    super().handle("memory", "speech", value.get("value"))
                elif stage == "dialogue":
                    self.admitted = value["utterance"]
                    self.send(value["text"])
                elif stage == "route":
                    self.write(
                        "Маршрут: "
                        + str(value.get("route"))
                        + " · "
                        + str(value.get("reason"))
                    )
                elif stage == "recognized":
                    self.stt_state = "ready"
                    self.write("Распознано (RU): " + str(value.get("text", "")))
                elif stage == "mic_off":
                    self.stt_state = "off"
                elif stage in {"worker_error", "recording_error"}:
                    self.show_error("stt_failed")
                elif stage in {
                    "sending",
                    "sent",
                    "accepted",
                    "mode_confirmed",
                    "target_confirmed",
                    "stance_confirmed",
                    "unverified",
                    "observation_timeout",
                    "not_sent",
                    "unknown",
                }:
                    labels = {
                        "sending": "Отправка",
                        "sent": "Отправлено",
                        "accepted": "Принято Bridge",
                        "stance_confirmed": "Read-back стойки подтверждён",
                        "mode_confirmed": "Режим подтверждён",
                        "target_confirmed": "Цель Follow подтверждена",
                        "unverified": "Фактическое действие не проверено",
                        "observation_timeout": (
                            "Окно наблюдения завершено; действие не проверено"
                        ),
                    }
                    self.say(
                        "Команды",
                        labels.get(stage, stage)
                        + " · "
                        + str(value.get("command", ""))
                        + " · "
                        + str(value.get("reason", "")),
                    )
                elif stage in {
                    "recording_started",
                    "recorded",
                    "recognition_empty",
                    "recognition_failed",
                    "stt_quality",
                }:
                    super().handle(self.generation, "voice", value)
            elif kind == "stt_ready":
                self.stt_state = "ready"
            elif kind in {"warning", "stopped"}:
                self.stt_state = "off"
                if not self.closing:
                    self.show_error("stt_failed")
            return
        # Preserve instance/conflict check while reusing the single owned process.
        super().handle(source, kind, value)
        if is_memory:
            self.sync_audio()

    def reconnect(self):
        if self.audio.closed.is_set():
            self.restart_audio = True
        self.audio.control({"type": "cancel"})
        self.binding = None
        self.commands.set(False)
        super().reconnect()
        self.sync_audio()

    def close(self):
        super().close()
        if self.audio is not None:
            self.audio.shutdown()


def main():
    original = dialogue_gui.Panel
    dialogue_gui.Panel = Panel
    try:
        return dialogue_gui.main()
    finally:
        dialogue_gui.Panel = original


if __name__ == "__main__":
    raise SystemExit(main())
