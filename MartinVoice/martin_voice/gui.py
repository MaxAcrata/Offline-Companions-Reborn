"""Martin Voice Control GUI V1.1 (Tkinter, Windows)."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from martin_voice.gui_devices import identity, resolve
from martin_voice.gui_process import VoiceSession, load_selection, probe_devices, save_selection


class ControlPanel:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.session = VoiceSession()
        self.devices = []
        self.saved = None
        self.scanning = False
        self.closing = False
        self.stopping = False
        self.results: queue.Queue = queue.Queue()
        root.title("Martin Voice Control · V1.1")
        root.geometry("860x540")
        root.minsize(660, 400)
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Martin Voice", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        self.state = tk.StringVar(value="выключен")
        ttk.Label(frame, textvariable=self.state, font=("Segoe UI", 13)).pack(anchor="w", pady=8)
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=6)
        self.combo = ttk.Combobox(row, state="readonly")
        self.combo.pack(side="left", fill="x", expand=True)
        self.combo.bind("<<ComboboxSelected>>", self.choose)
        self.refresh_button = ttk.Button(row, text="Обновить", command=self.refresh)
        self.refresh_button.pack(side="left", padx=(8, 0))
        self.notice = tk.StringVar(
            value="Выберите микрофон. Запись — удержание Left Ctrl (или PTT из config.json)."
        )
        ttk.Label(frame, textvariable=self.notice, wraplength=780).pack(anchor="w", pady=6)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=6)
        self.on_button = ttk.Button(buttons, text="ON", command=self.on)
        self.on_button.pack(side="left")
        self.off_button = ttk.Button(buttons, text="OFF", command=self.off)
        self.off_button.pack(side="left", padx=8)
        self.log = ScrolledText(
            frame, height=16, state="disabled", wrap="word", font=("Consolas", 10)
        )
        self.log.pack(fill="both", expand=True, pady=(8, 0))
        try:
            self.saved = load_selection()
        except (OSError, ValueError):
            self.notice.set("Не удалось прочитать выбор микрофона. Выберите его заново.")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.poll()

    def append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 300:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def refresh(self) -> None:
        if self.scanning or self.session.active:
            return
        self.scanning = True
        self.combo.set("")
        self.devices = []

        def work() -> None:
            try:
                self.results.put(("devices", probe_devices()))
            except Exception:
                self.results.put(
                    (
                        "error",
                        "Нет доступа к аудио. Проверьте окружение и микрофон; затем "
                        "нажмите Обновить.",
                    )
                )

        threading.Thread(target=work, daemon=True).start()

    def choose(self, _event=None) -> None:
        index = self.combo.current()
        if index < 0:
            return
        self.saved = identity(self.devices[index])
        try:
            save_selection(self.saved)
            self.notice.set("Выбор сохранён. Для смены микрофона: OFF → выбор → ON.")
        except OSError:
            self.notice.set("Не удалось сохранить выбор. Проверьте права записи в MartinVoice.")

    def on(self) -> None:
        if self.scanning or self.combo.current() < 0 or self.session.active:
            return
        self.stopping = False
        self.session.start(identity(self.devices[self.combo.current()]))

    def off(self) -> None:
        self.stopping = True
        if self.session.active:
            self.state.set("остановка")
        self.session.stop()
        self.notice.set("Остановка… ожидается освобождение микрофона.")

    def close(self) -> None:
        self.closing = True
        self.off()

    def poll(self) -> None:
        for _ in range(100):
            try:
                kind, value = self.session.events.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self.state.set(value)
            else:
                self.append(value)
        try:
            kind, value = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.scanning = False
            if kind == "error":
                self.notice.set(value)
            else:
                self.devices = [d for d in value if d.supports_target_format is True]
                self.combo["values"] = [
                    f"{d.name} · {d.hostapi} · #{d.index}" for d in self.devices
                ]
                if self.saved:
                    try:
                        device = resolve(self.saved, self.devices)
                        self.combo.current(self.devices.index(device))
                        self.notice.set(
                            "Сохранённый микрофон восстановлен. Смена: OFF → выбор → ON."
                        )
                    except ValueError:
                        self.notice.set(
                            "Сохранённый микрофон отсутствует или неоднозначен. "
                            "Подключите его и обновите список либо выберите другой."
                        )
                elif self.devices:
                    self.notice.set("Выберите микрофон из списка.")
                if not self.devices:
                    self.notice.set(
                        "Нет подходящих микрофонов (16 кГц). Подключите устройство и "
                        "нажмите Обновить."
                    )
        active = self.session.active
        if self.stopping and not active:
            self.notice.set(
                "Процесс завершён, микрофон освобождён. Можно выбрать устройство и нажать ON."
            )
            self.stopping = False
        self.combo.configure(state="disabled" if active or self.scanning else "readonly")
        self.refresh_button.configure(state="disabled" if active or self.scanning else "normal")
        can_start = (
            not active and not self.scanning and self.combo.current() >= 0 and not self.closing
        )
        self.on_button.configure(state="normal" if can_start else "disabled")
        self.off_button.configure(state="normal" if active and not self.stopping else "disabled")
        if self.closing and not active:
            self.root.destroy()
            return
        self.root.after(100, self.poll)


def main() -> None:
    root = tk.Tk()
    ControlPanel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
