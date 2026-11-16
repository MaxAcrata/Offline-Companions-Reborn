"""Voice dialogue GUI for the existing persistent A8 home. No game command channel."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .character_launcher import (
    any_voice_gui,
    bridge_credentials,
    load_settings,
    state_root,
)
from .chasm_memory_policy import HomeError, read_json
from .chasm_memory_store import atomic_json, home_lock
from .voice_dialogue import (
    LocalProcess,
    VoiceAdmission,
    microphone_identity,
    probe_devices,
    resolve_index,
)

PROJECT = Path(__file__).resolve().parents[1]


class Panel:
    def __init__(self, root):
        self.root = root
        self.events = queue.Queue(maxsize=1000)
        self.closing = False
        self.starting = False
        self.scanning = False
        self.generation = 0
        self.start_ticket = 0
        self.devices = []
        self.mode = "starting"
        self.admission = VoiceAdmission()
        self.secret = None
        self.path = state_root(PROJECT) / "voice-dialogue-settings.json"
        self.saved = self.load_microphone()
        self.memory = LocalProcess("memory", lambda k, v: self.emit("memory", k, v))
        self.voice = LocalProcess("stt", lambda k, v: None)
        cfg = Path(os.environ["APPDATA"]) / (
            "r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg"
        )
        try:
            self.secret, _ = bridge_credentials(cfg)
            os.environ["MARTINBRIDGE_TOKEN"] = self.secret
        except HomeError:
            pass  # The memory process gives the actionable launch diagnostic.
        self.build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.memory.start()
        self.root.after(100, self.poll)

    def load_microphone(self):
        if self.path.exists():
            data = read_json(self.path)
            if (
                set(data) != {"schema_version", "microphone"}
                or type(data["schema_version"]) is not int
                or data["schema_version"] != 1
            ):
                raise HomeError("invalid_voice_dialogue_settings")
            saved = data["microphone"]
        else:
            combat = Path(load_settings(PROJECT)["voice_project"])
            source = combat / "MartinVoice/gui_config.json"
            saved = read_json(source).get("microphone") if source.exists() else None
        if saved is not None and (
            not isinstance(saved, dict)
            or set(saved) != {"name", "hostapi", "channels"}
            or not isinstance(saved["name"], str)
            or not isinstance(saved["hostapi"], str)
            or type(saved["channels"]) is not int
            or saved["channels"] < 1
        ):
            raise HomeError("invalid_microphone")
        return saved

    def emit(self, source, kind, value):
        try:
            self.events.put_nowait((source, kind, value))
        except queue.Full:
            # Fail closed instead of silently losing readiness/utterance ordering.
            self.admission.ready = False

    def build(self):
        self.root.title("Martin — голосовой диалог с памятью A8")
        self.root.geometry("960x720")
        self.root.minsize(760, 540)
        self.root.configure(bg="#101010")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#101010")
        style.configure(
            "TLabel", background="#101010", foreground="#e8e8e8", font=("Segoe UI", 11)
        )
        style.configure("TButton", font=("Segoe UI", 11), padding=8)
        body = ttk.Frame(self.root, padding=22)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body, text="Martin · Голосовой диалог", font=("Segoe UI", 22, "bold")
        ).pack(anchor="w")
        ttk.Label(
            body,
            text="Постоянная память A8 • локальные STT / Piper • игровых действий нет",
        ).pack(anchor="w", pady=(5, 14))
        self.memory_status = tk.StringVar(value="Память: запуск…")
        self.voice_status = tk.StringVar(value="Микрофон: выключен")
        ttk.Label(body, textvariable=self.memory_status).pack(anchor="w")
        ttk.Label(body, textvariable=self.voice_status).pack(anchor="w", pady=(3, 10))
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.combo = ttk.Combobox(row, state="readonly", font=("Segoe UI", 10))
        self.combo.pack(side="left", fill="x", expand=True)
        self.refresh_button = ttk.Button(
            row, text="Обновить устройства", command=self.refresh
        )
        self.refresh_button.pack(side="left", padx=(8, 0))
        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=10)
        self.on_button = ttk.Button(
            controls, text="ON · CTRL для вопроса", command=self.on
        )
        self.on_button.pack(side="left")
        self.off_button = ttk.Button(
            controls, text="OFF · освободить микрофон", command=self.off
        )
        self.off_button.pack(side="left", padx=8)
        ttk.Button(
            controls, text="Речь OFF", command=lambda: self.send("/speech off")
        ).pack(side="right")
        ttk.Button(
            controls, text="Речь ON", command=lambda: self.send("/speech on")
        ).pack(side="right", padx=6)
        self.log = tk.Text(
            body,
            bg="#191919",
            fg="#eeeeee",
            insertbackground="white",
            wrap="word",
            height=10,
            font=("Segoe UI", 11),
            relief="flat",
            state="disabled",
        )
        self.log.pack(fill="both", expand=True, pady=(0, 10))
        choice_row = ttk.Frame(body)
        choice_row.pack(fill="x")
        ttk.Label(choice_row, text="Выбор сессии — по тексту выше:").pack(side="left")
        self.choice_buttons = []
        for number in (1, 2, 3):
            button = ttk.Button(
                choice_row, text=str(number), command=lambda n=number: self.send(str(n))
            )
            button.pack(side="left", padx=3)
            self.choice_buttons.append(button)
        entry_row = ttk.Frame(body)
        entry_row.pack(fill="x", pady=(8, 0))
        self.entry = ttk.Entry(entry_row, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _: self.submit_entry())
        self.send_button = ttk.Button(
            entry_row, text="Отправить текст", command=self.submit_entry
        )
        self.send_button.pack(side="right", padx=(8, 0))
        self.write(
            "ON включает только запись/STT. Удерживайте PTT (обычно левый CTRL), "
            "говорите: «Мартин, …», затем отпустите. Память должна быть готова. "
            "Служебные команды /remember и другие доступны только текстом."
        )

    def write(self, text):
        text = str(text)
        if self.secret:
            text = text.replace(self.secret, "[скрыто]")
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 500:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh(self):
        if self.scanning or self.voice.active or self.closing:
            return
        self.scanning = True

        def work():
            try:
                self.emit("devices", "ok", probe_devices())
            except Exception:
                self.emit(
                    "devices",
                    "error",
                    "Опрос устройств не удался. Проверьте доступ к микрофону.",
                )

        threading.Thread(target=work, daemon=True).start()

    def on(self):
        if (
            self.voice.active
            or self.starting
            or self.closing
            or self.mode != "dialogue"
        ):
            return
        index = self.combo.current()
        if not 0 <= index < len(self.devices):
            self.write("Выберите доступный микрофон.")
            return
        self.saved = microphone_identity(self.devices[index])
        atomic_json(self.path, {"schema_version": 1, "microphone": self.saved})
        self.starting = True
        self.start_ticket += 1
        ticket = self.start_ticket
        self.voice_status.set("Микрофон: проверка конфликта…")

        def check():
            try:
                present = any_voice_gui()
                self.emit("start", "conflict" if present else "ok", ticket)
            except Exception:
                self.emit("start", "conflict", ticket)

        threading.Thread(target=check, daemon=True).start()

    def off(self):
        self.start_ticket += 1
        self.starting = False
        self.voice.stop()
        self.voice_status.set("Микрофон: завершается; ожидается освобождение…")

    def submit_entry(self):
        text = self.entry.get().strip()
        if self.send(text):
            self.entry.delete(0, "end")

    def send(self, text):
        if self.closing or self.mode not in {"choice", "dialogue"}:
            return False
        if self.mode == "choice" and text not in {"1", "2", "3"}:
            self.write("Сначала выберите вариант 1/2/3 по показанному приглашению.")
            return False
        if self.memory.send(text):
            self.write("Игрок> " + text)
            self.mode = "busy"
            self.admission.ready = False
            self.memory_status.set("Память: обработка…")
            return True
        self.write("Ввод не отправлен; проверьте состояние памяти.")
        return False

    def handle(self, source, kind, value):
        if source == "memory":
            if kind == "prompt" and not self.closing:
                self.mode = "dialogue"
                self.admission.ready = True
                self.memory_status.set("Память: готова к вопросу")
            elif kind == "choice" and not self.closing:
                self.mode = "choice"
                self.admission.ready = False
                self.write(value)
                self.memory_status.set("Память: требуется явный выбор 1/2/3")
            elif kind == "stopped":
                self.mode = "stopped"
                self.admission.ready = False
                self.off()
                self.memory_status.set(
                    f"Память: завершена (код {value}); "
                    "для перезапуска откройте launcher"
                )
            else:
                self.write(value)
        elif source == "devices":
            self.scanning = False
            if kind == "ok":
                self.devices = value
                self.combo["values"] = [
                    " ".join(d["name"].split()) + " · " + d["hostapi"] for d in value
                ]
                index = resolve_index(self.saved, value) if self.saved else None
                if index is not None:
                    self.combo.current(index)
                    self.write("Сохранённый микрофон восстановлен.")
                else:
                    self.combo.set("")
                    self.write(
                        "Выберите микрофон: сохранённое устройство не найдено."
                        if self.saved
                        else "Выберите микрофон."
                    )
            else:
                self.write(value)
        elif source == "start":
            if value != self.start_ticket:
                return
            was_starting = self.starting
            self.starting = False
            if not was_starting or self.closing:
                return
            if kind == "conflict":
                self.voice_status.set("Микрофон: выключен")
                self.write(
                    "Закройте прежнюю MartinVoice/COMBAT GUI перед ON режима диалога."
                )
                return
            self.generation += 1
            generation = self.generation
            self.admission = VoiceAdmission()
            self.admission.ready = self.mode == "dialogue"
            self.voice = LocalProcess("stt", lambda k, v: self.emit(generation, k, v))
            self.voice.start(self.saved)
            self.voice_status.set("Микрофон: загрузка STT…")
        elif source == self.generation:
            if kind == "voice" and not self.voice.stopping.is_set():
                text = self.admission.event(value)
                if text is not None:
                    self.write(f"STT (ru, {value.get('stt_ms', 0):.0f} мс): {text}")
                    self.send(text)
                elif value.get("stage") == "recognized":
                    self.write(
                        "STT: пропущено — память занята, нет обращения «Мартин», "
                        "повтор или неподдерживаемый язык."
                    )
            elif kind == "stt_ready":
                self.voice_status.set(value)
            elif kind == "stopped":
                self.voice_status.set(
                    "Микрофон: выключен, процесс завершён"
                    if value == 0
                    else "Микрофон: ошибка, процесс завершён"
                )
            elif kind == "warning":
                self.write(value)

    def poll(self):
        for _ in range(200):
            try:
                source, kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            self.handle(source, kind, value)
        self.on_button.configure(
            state="normal"
            if self.mode == "dialogue"
            and not self.voice.active
            and not self.starting
            and not self.closing
            else "disabled"
        )
        self.off_button.configure(
            state="normal" if self.voice.active or self.starting else "disabled"
        )
        self.combo.configure(
            state="disabled" if self.voice.active or self.starting else "readonly"
        )
        self.refresh_button.configure(
            state="disabled"
            if self.voice.active or self.scanning or self.starting
            else "normal"
        )
        for button in self.choice_buttons:
            button.configure(
                state="normal"
                if self.mode == "choice" and not self.closing
                else "disabled"
            )
        self.send_button.configure(
            state="normal"
            if self.mode in {"choice", "dialogue"} and not self.closing
            else "disabled"
        )
        if (
            self.closing
            and not self.memory.active
            and not self.voice.active
            and not self.starting
        ):
            self.root.destroy()
            return
        self.root.after(100, self.poll)

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.admission.ready = False
        self.memory_status.set(
            "Завершение памяти и STT; ожидайте освобождения устройств…"
        )
        self.voice.stop()
        self.memory.stop()


def main():
    root = None
    try:
        with home_lock(state_root(PROJECT) / "voice-gui.lock"):
            root = tk.Tk()
            Panel(root)
            root.mainloop()
        return 0
    except (HomeError, OSError, ValueError):
        if root is None:
            root = tk.Tk()
            root.withdraw()
        messagebox.showerror(
            "Martin",
            "Диалог не открыт: проверьте настройки и другие окна. Данные не сброшены.",
            parent=root,
        )
        root.destroy()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
