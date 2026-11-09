"""Martin Voice Control V1.2 RU: supervised STT and explicit delivery stages."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from martin_voice.gui_bootstrap import GuiLaunchError, configure_bridge_token
from martin_voice.gui_devices import identity, resolve
from martin_voice.gui_instance import GuiInstance
from martin_voice.gui_process import BASE_DIR, VoiceSession, probe_devices
from martin_voice.gui_settings import GuiPreferences, load_preferences, save_preferences
from martin_voice.gui_theme import PALETTES, effective_theme, style_titlebar
from martin_voice.gui_widgets import PillButton, RoundedCard
from martin_voice.voice_events import describe

THEME_LABELS = {"Системная": "system", "Светлая": "light", "Тёмная": "dark"}


class ControlPanel:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.session = VoiceSession()
        self.devices = []
        self.scanning = False
        self._scan_thread: threading.Thread | None = None
        self.closing = False
        self.stopping = False
        self.results: queue.Queue = queue.Queue()
        self.current_theme = ""
        self.journal_open = False
        self.delivery_id = ""
        self.delivery_stages: set[str] = set()
        self.delivery = tk.StringVar(value="Фактическое действие не проверено")
        problem = ""
        try:
            self.preferences = load_preferences()
        except (OSError, ValueError):
            self.preferences = GuiPreferences()
            problem = "Не удалось прочитать настройки. Выберите микрофон заново."
        self.saved = self.preferences.microphone
        self.remember = tk.BooleanVar(value=self.preferences.remember_microphone)
        self.theme_choice = tk.StringVar(
            value=next(k for k, v in THEME_LABELS.items() if v == self.preferences.theme)
        )
        self.state = tk.StringVar(value="выключен")
        self.status_text = tk.StringVar(value="Выключено")
        self.notice = tk.StringVar(value=problem or "Выберите устройство записи.")
        self.labels: list[tuple[tk.Label, str]] = []
        self.frames: list[tk.Frame] = []
        root.title("Martin Voice Control · V1.2 RU")
        root.geometry("930x660")
        root.minsize(720, 600)
        self.outer = tk.Frame(root, padx=24, pady=22)
        self.outer.pack(fill="both", expand=True)
        self.header = tk.Frame(self.outer)
        self.header.pack(fill="x", pady=(0, 14))
        self.header_left = tk.Frame(self.header)
        self.header_left.pack(side="left", anchor="n")
        self.title = tk.Label(
            self.header_left, text="Martin Voice Control", font=("Segoe UI", 25, "bold"), anchor="w"
        )
        self.title.pack(anchor="w")
        self.subtitle = tk.Label(
            self.header_left,
            text="V1.2 · Русские голосовые команды",
            font=("Segoe UI", 13),
            anchor="w",
        )
        self.subtitle.pack(anchor="w", pady=(6, 0))
        self.badge_card = RoundedCard(self.header, padding=10, radius=20)
        self.badge_card.configure(width=235)
        self.badge_card.pack(side="right", anchor="n", pady=10)
        self.badge_icon = tk.Canvas(
            self.badge_card.body, width=20, height=24, borderwidth=0, highlightthickness=0
        )
        self.badge_icon.pack(side="left", padx=(0, 5))
        self.badge = tk.Label(
            self.badge_card.body, text="Панель управления", font=("Segoe UI", 11, "bold")
        )
        self.badge.pack(side="left")
        self.theme_row = tk.Frame(self.outer)
        self.theme_row.pack(fill="x", pady=(0, 14))
        self.theme_combo = ttk.Combobox(
            self.theme_row,
            textvariable=self.theme_choice,
            values=list(THEME_LABELS),
            state="readonly",
            width=13,
            style="Martin.TCombobox",
            font=("Segoe UI", 11),
        )
        self.theme_combo.pack(side="right")
        self.theme_combo.bind("<<ComboboxSelected>>", self.change_theme)
        self.theme_label = tk.Label(self.theme_row, text="Тема", font=("Segoe UI", 11))
        self.theme_label.pack(side="right", padx=10)
        self.card = RoundedCard(self.outer, padding=22, radius=24)
        self.card.pack(fill="x")
        body = self.card.body
        self.power_row = tk.Frame(body)
        self.power_row.pack(fill="x", pady=(0, 22))
        self.frames.append(self.power_row)
        self.power_icon = self.label(self.power_row, "⏻", size=28, color="muted")
        self.power_icon.pack(side="left", padx=(0, 14))
        power_text = tk.Frame(self.power_row)
        self.frames.append(power_text)
        power_text.pack(side="left")
        self.label(power_text, "Голосовое управление", size=19, bold=True).pack(anchor="w")
        self.status_label = self.label(power_text, "", size=13, color="muted")
        self.status_label.configure(textvariable=self.status_text)
        self.status_label.pack(anchor="w", pady=(6, 0))
        self.power_button = PillButton(
            self.power_row, "ON", self.toggle_power, width=90, height=52, primary=True
        )
        self.power_button.pack(side="right")
        self.separator = tk.Frame(body, height=1)
        self.separator.pack(fill="x", pady=(0, 23))
        self.label(body, "Устройство записи", size=14, bold=True, color="muted").pack(anchor="w")
        self.device_box = RoundedCard(body, padding=10, radius=25)
        self.device_box.pack(fill="x", pady=(13, 15))
        self.combo = ttk.Combobox(
            self.device_box.body, state="readonly", style="Martin.TCombobox", font=("Segoe UI", 14)
        )
        self.combo.pack(fill="x", padx=8, pady=2)
        self.combo.bind("<<ComboboxSelected>>", self.choose)
        self.remember_row = tk.Frame(body)
        self.frames.append(self.remember_row)
        self.remember_row.pack(fill="x")
        self.check_icon = tk.Canvas(
            self.remember_row, width=28, height=28, highlightthickness=0, cursor="hand2"
        )
        self.check_icon.pack(side="left", padx=(0, 9))
        self.check_icon.bind("<Button-1>", lambda _: self.remember_check.invoke())
        self.remember_check = tk.Checkbutton(
            self.remember_row,
            text="Запоминать выбранный микрофон",
            variable=self.remember,
            indicatoron=False,
            command=self.change_remember,
            font=("Segoe UI", 14),
            borderwidth=0,
            relief="flat",
            padx=2,
            pady=2,
            highlightthickness=1,
        )
        self.remember_check.pack(side="left")
        self.actions = tk.Frame(body)
        self.frames.append(self.actions)
        self.actions.pack(fill="x", pady=(15, 0))
        self.refresh_button = PillButton(
            self.actions, "⟳  Обновить устройства", self.refresh, width=250, height=44
        )
        self.refresh_button.pack(side="right")
        self.notice_label = tk.Label(
            self.outer,
            textvariable=self.notice,
            anchor="w",
            justify="left",
            wraplength=850,
            font=("Segoe UI", 10),
        )
        self.notice_label.pack(fill="x", pady=(12, 6))
        self.delivery_label = tk.Label(
            self.outer,
            textvariable=self.delivery,
            anchor="w",
            justify="left",
            wraplength=850,
            font=("Segoe UI", 10),
        )
        self.delivery_label.pack(fill="x", pady=(0, 6))
        self.journal_button = tk.Button(
            self.outer,
            text="Последние события  ▸",
            command=self.toggle_journal,
            anchor="w",
            relief="flat",
            borderwidth=0,
            font=("Segoe UI", 11),
            cursor="hand2",
        )
        self.journal_button.pack(fill="x")
        self.log = ScrolledText(
            self.outer,
            height=8,
            state="disabled",
            wrap="word",
            font=("Consolas", 10),
            borderwidth=0,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.apply_theme()
        self.append(f"GUI готова: runtime PID={os.getpid()}; ON запускает только STT.")
        root.bind("<Configure>", self.resize_notice)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        self.poll()
        self.watch_theme()

    def label(self, parent, text: str, *, size=12, bold=False, color="text") -> tk.Label:
        label = tk.Label(parent, text=text, font=("Segoe UI", size, "bold" if bold else "normal"))
        self.labels.append((label, color))
        return label

    def resize_notice(self, event) -> None:
        if event.widget == self.root:
            self.notice_label.configure(wraplength=max(200, event.width - 50))
            self.delivery_label.configure(wraplength=max(200, event.width - 50))

    def apply_theme(self) -> None:
        self.current_theme = effective_theme(self.preferences.theme)
        c = PALETTES[self.current_theme]
        self.colors = c
        for widget in (self.root, self.outer, self.header, self.header_left, self.theme_row):
            widget.configure(bg=c["window"])
        for widget in (
            self.title,
            self.subtitle,
            self.theme_label,
            self.notice_label,
            self.delivery_label,
        ):
            widget.configure(bg=c["window"], fg=c["text"] if widget == self.title else c["muted"])
        self.badge_card.recolor(c["window"], c["badge"])
        self.badge.configure(bg=c["badge"], fg=c["badge_text"])
        self.badge_icon.configure(bg=c["badge"])
        self.badge_icon.delete("all")
        self.badge_icon.create_oval(7, 2, 13, 14, outline=c["badge_text"], width=2)
        self.badge_icon.create_arc(
            3, 4, 17, 20, start=180, extent=180, style="arc", outline=c["badge_text"], width=2
        )
        self.badge_icon.create_line(10, 20, 10, 23, fill=c["badge_text"], width=2)
        self.card.recolor(c["window"], c["card"])
        self.device_box.recolor(c["card"], c["card"], c["border"])
        for frame in self.frames:
            frame.configure(bg=c["card"])
        for label, color in self.labels:
            label.configure(bg=c["card"], fg=c[color])
        self.separator.configure(bg=c["line"])
        self.remember_check.configure(
            bg=c["card"],
            fg=c["text"],
            selectcolor=c["card"],
            activebackground=c["card"],
            activeforeground=c["text"],
            highlightbackground=c["card"],
            highlightcolor=c["accent"],
        )
        self.journal_button.configure(
            bg=c["window"], fg=c["muted"], activebackground=c["window"], activeforeground=c["text"]
        )
        self.log.configure(
            bg=c["log"],
            fg=c["text"],
            insertbackground=c["text"],
            highlightbackground=c["border"],
            selectbackground=c["accent"],
            selectforeground="#ffffff",
        )
        self.log.vbar.configure(bg=c["card"], troughcolor=c["log"], activebackground=c["border"])
        self.style.configure(
            "Martin.TCombobox",
            fieldbackground=c["card"],
            background=c["card"],
            foreground=c["text"],
            arrowcolor=c["muted"],
            bordercolor=c["card"],
            lightcolor=c["card"],
            darkcolor=c["card"],
            padding=4,
        )
        self.style.map(
            "Martin.TCombobox",
            fieldbackground=[("readonly", c["card"]), ("disabled", c["card"])],
            foreground=[("disabled", c["disabled_text"]), ("readonly", c["text"])],
            selectbackground=[("readonly", c["card"])],
            selectforeground=[("readonly", c["text"])],
        )
        self.root.option_add("*TCombobox*Listbox.background", c["card"])
        self.root.option_add("*TCombobox*Listbox.foreground", c["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        # ttk popdown listboxes are Tcl widgets, not Python child widgets.
        # Recolor already-created dropdowns as well as the option defaults above.
        for combo in (self.combo, self.theme_combo):
            popup = self.root.tk.call("ttk::combobox::PopdownWindow", str(combo))
            pending = [popup]
            while pending:
                widget = pending.pop()
                if self.root.tk.call("winfo", "class", widget) == "Listbox":
                    self.root.tk.call(
                        widget,
                        "configure",
                        "-background",
                        c["card"],
                        "-foreground",
                        c["text"],
                        "-selectbackground",
                        c["accent"],
                        "-selectforeground",
                        "#ffffff",
                    )
                pending.extend(
                    self.root.tk.splitlist(self.root.tk.call("winfo", "children", widget))
                )
        self.draw_check()
        self.sync_controls()
        style_titlebar(self.root, self.current_theme == "dark")

    def draw_check(self) -> None:
        c = self.colors
        self.check_icon.configure(bg=c["card"])
        self.check_icon.delete("all")
        selected = self.remember.get()
        self.check_icon.create_oval(
            2,
            2,
            26,
            26,
            fill=c["check"] if selected else c["card"],
            outline=c["check"] if selected else c["border"],
            width=2,
        )
        if selected:
            self.check_icon.create_line(7, 14, 12, 19, 22, 8, fill=c["check_mark"], width=3)

    def persist(self) -> None:
        self.preferences.remember_microphone = self.remember.get()
        self.preferences.microphone = self.saved if self.remember.get() else None
        try:
            save_preferences(self.preferences)
        except (OSError, ValueError):
            self.notice.set("Не удалось сохранить настройки. Проверьте права записи в MartinVoice.")

    def change_remember(self) -> None:
        self.persist()
        self.draw_check()

    def change_theme(self, _event=None) -> None:
        self.preferences.theme = THEME_LABELS[self.theme_choice.get()]
        self.persist()
        self.apply_theme()

    def watch_theme(self) -> None:
        if effective_theme(self.preferences.theme) != self.current_theme:
            self.apply_theme()
        self.root.after(1000, self.watch_theme)

    def toggle_journal(self) -> None:
        self.journal_open = not self.journal_open
        self.journal_button.configure(
            text="Последние события  ▾" if self.journal_open else "Последние события  ▸"
        )
        if self.journal_open:
            self.log.pack(fill="both", expand=True, pady=(8, 0))
            self.root.geometry(f"{self.root.winfo_width()}x{max(810, self.root.winfo_height())}")
        else:
            self.log.pack_forget()
            self.root.geometry(f"{self.root.winfo_width()}x660")

    def append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 300:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def show_voice(self, value: str) -> None:
        try:
            event = json.loads(value)
            detail = describe(event)
        except (ValueError, TypeError, AttributeError):
            self.append("Нечитаемое событие голосовой команды пропущено.")
            return
        self.append(detail)
        stage, utterance = event.get("stage"), event.get("utterance")
        if stage == "recognized":
            self.delivery_id = utterance
            self.delivery_stages.clear()
        if (
            not utterance
            or utterance != self.delivery_id
            or stage in {"http", "recorded", "routed"}
        ):
            return
        self.delivery_stages.add(stage)
        pieces = []
        for key, label in (
            ("recognized", "Распознано"),
            ("sent", "Отправлено"),
            ("accepted", "Принято Bridge"),
            ("mode_confirmed", "Подтверждён режим"),
        ):
            pieces.append(label + (" ✓" if key in self.delivery_stages else " —"))
        if "target_confirmed" in self.delivery_stages:
            pieces.append("Цель Follow подтверждена")
        pieces.append("Фактическое действие не проверено")
        self.delivery.set(" · ".join(pieces) + "\n" + detail)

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
                    ("error", "Нет доступа к аудио. Проверьте микрофон и обновите список.")
                )

        self._scan_thread = threading.Thread(target=work, daemon=True)
        self._scan_thread.start()

    def wait_scanned(self) -> None:
        """Wait after the Tk loop so the device probe cannot outlive this GUI."""
        if self._scan_thread is not None:
            self._scan_thread.join()

    def choose(self, _event=None) -> None:
        index = self.combo.current()
        if index < 0:
            return
        self.saved = identity(self.devices[index])
        self.notice.set("Микрофон выбран. Для смены устройства: OFF → выбор → ON.")
        self.persist()
        self.sync_controls()

    def toggle_power(self) -> None:
        if self.session.active:
            self.off()
        else:
            self.on()

    def on(self) -> None:
        if self.scanning or self.combo.current() < 0 or self.session.active:
            return
        self.stopping = False
        if not self.journal_open:
            self.toggle_journal()
        self.state.set("запуск")
        self.session.start(identity(self.devices[self.combo.current()]))
        self.sync_controls()

    def off(self) -> None:
        self.stopping = True
        if self.session.active:
            self.state.set("остановка")
        self.session.stop()
        self.notice.set("Остановка… ожидается освобождение микрофона.")
        self.sync_controls()

    def close(self) -> None:
        self.closing = True
        if not self.session.active:
            self.root.destroy()
        else:
            self.off()

    def sync_controls(self) -> None:
        active = self.session.active
        self.combo.configure(state="disabled" if active or self.scanning else "readonly")
        self.refresh_button.update_view(self.colors, disabled=active or self.scanning)
        can_start = not self.scanning and self.combo.current() >= 0
        self.power_button.update_view(
            self.colors,
            text="OFF" if active else "ON",
            disabled=self.closing or (active and self.stopping) or (not active and not can_start),
            danger=active,
        )
        value = self.state.get()
        self.status_text.set(
            {
                "выключен": "Выключено",
                "работает": "Работает",
                "запуск": "Запуск…",
                "остановка": "Выключение…",
                "ошибка": "Ошибка — откройте последние события",
            }.get(value, value)
        )
        color = "error" if value == "ошибка" else "badge_text" if value == "работает" else "muted"
        self.status_label.configure(fg=self.colors[color])

    def poll(self) -> None:
        for _ in range(100):
            try:
                kind, value = self.session.events.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self.state.set(value)
            elif kind == "voice":
                self.show_voice(value)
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
                self.combo["values"] = [f"{d.name} · {d.hostapi}" for d in self.devices]
                if self.saved:
                    try:
                        device = resolve(self.saved, self.devices)
                        self.combo.current(self.devices.index(device))
                        self.notice.set(
                            "Микрофон восстановлен. PTT — клавиша из настроек MartinVoice."
                        )
                    except ValueError:
                        self.notice.set(
                            "Сохранённый микрофон отсутствует или неоднозначен. Выберите другой."
                        )
                elif self.devices:
                    self.notice.set("Выберите микрофон из списка.")
                if not self.devices:
                    self.notice.set(
                        "Нет подходящих микрофонов. Подключите устройство и обновите список."
                    )
        if self.stopping and not self.session.active:
            self.notice.set("Процесс завершён, микрофон освобождён. Можно нажать ON.")
            self.stopping = False
        self.sync_controls()
        if self.closing and not self.session.active:
            self.root.destroy()
            return
        self.root.after(100, self.poll)


def main() -> int:
    instance = GuiInstance(BASE_DIR)
    if not instance.acquire():
        print("MartinVoice GUI уже запущена для этого проекта. Второе окно не создано.", flush=True)
        return 0
    root = None
    panel = None
    try:
        if "MARTINBRIDGE_CFG" in os.environ:
            try:
                configure_bridge_token(Path(os.environ["MARTINBRIDGE_CFG"]))
            except GuiLaunchError as exc:
                print(f"Ошибка запуска: {exc}", flush=True)
                return 1
        root = tk.Tk()
        panel = ControlPanel(root)
        root.mainloop()
    finally:
        try:
            if panel is not None:
                panel.session.stop()
                panel.session.wait_stopped()
                panel.wait_scanned()
            if root is not None:
                with contextlib.suppress(tk.TclError):
                    root.destroy()
        finally:
            instance.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
