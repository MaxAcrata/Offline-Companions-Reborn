"""A9: one read-only dialogue panel with explicit lifecycle and recovery choices."""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import tkinter as tk
from datetime import UTC, datetime
from pathlib import Path
from tkinter import messagebox, ttk

from . import engine_settings as engines
from . import speech_engine as tts_engines
from .game_context import CONTEXT_LOSS_CODES
from .gui_clipboard import ClipboardActions
from .launcher import (
    any_voice_gui,
    bridge_credentials,
    load_settings,
    state_root,
)
from .state_policy import HomeError, read_json
from .state_store import atomic_json, home_lock
from .stt_quality import PROFILES, load_profile, profile_path, save_profile
from .ui_state import (
    choice_for,
    error_message,
    microphone_label,
    safe_code,
    summary,
    valid_choice,
)
from .voice_dialogue import (
    LocalProcess,
    VoiceAdmission,
    microphone_identity,
    probe_devices,
    release_owned_child,
    resolve_index,
)

PROJECT = Path(__file__).resolve().parents[1]
# STAGE-A: bounded wait for owned child reader threads on shutdown, with a
# margin over the child exit+kill grace in voice_dialogue.release_owned_child.
GUI_CHILD_JOIN_S = 12.0


class Panel:
    panel_subtitle = "A9 · постоянная память A8 · только диалог, без игровых действий"
    initial_memory_notice = (
        "Загружается прежняя постоянная память. Голосовые "
        "вопросы принимаются после ON и готовности STT."
    )
    panel_footer = (
        "PTT: удерживайте левый CTRL и говорите «Мартин, …». "
        "Вывод — системный звук Windows."
    )

    def process_factory(self, kind, emit):
        return LocalProcess(kind, emit)

    def __init__(self, root):
        self.root = root
        self.events = queue.Queue(maxsize=1000)
        self.overflow = threading.Event()
        self.closing = self.restarting = self.starting = self.scanning = False
        self.generation = self.start_ticket = self.memory_generation = 0
        self.devices = []
        self.mode, self.stt_state, self.speech_state = "starting", "off", "idle"
        self.error_code = ""
        self.speech_enabled = True
        self.cancel_reason = ""
        self.stage_since = time.monotonic()
        self.last_stage_title = ""
        self.choice = None
        self.engine_testing = False
        # A new selection remains provisional until the engine reports readiness.
        self.engine_rollback = None
        self.engine_restore_pending = False
        self.last_rejected_utterance = None
        self.phase_history = []
        self.admission = VoiceAdmission()
        self.secret = None
        # Prepare the state root before ANY setting is read: on the first start
        # after the move the saved values only exist as read-only legacy copies.
        base = state_root(PROJECT)
        self.quality_profile = load_profile(profile_path(PROJECT))
        self.engine_settings = engines.load(PROJECT)
        startup_engine_error = None
        if (
            os.environ.get("MARTIN_START_ENGINE") == "magnitude"
            and self.engine_settings["mode"] != "magnitude"
        ):
            try:
                self.save_engine_switch(
                    dict(self.engine_settings, mode="magnitude", cloud_consent=False)
                )
            except (HomeError, OSError):
                startup_engine_error = "Не удалось сохранить выбор Magnitude."
        self.tts_mode = tts_engines.load(PROJECT)["mode"]
        self.path = base / "voice-dialogue-settings.json"
        self.status_path = base / "a9-gui-status.json"
        self.last_snapshot = None
        self.snapshot_failed = False
        self.saved = self.load_microphone()
        self.voice = self.process_factory("stt", lambda k, v: None)
        self.memory = self.process_factory("memory", lambda k, v: None)
        cfg = (
            Path(os.environ["APPDATA"])
            / "r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg"
        )
        try:
            self.secret, _ = bridge_credentials(cfg)
            os.environ["MARTINBRIDGE_TOKEN"] = self.secret
        except HomeError:
            pass
        self.build()
        if startup_engine_error:
            self.say("Система", startup_engine_error)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.report_callback_exception = lambda *_: self.show_error(
            "local_runtime_error"
        )
        self.refresh()
        self.start_memory()
        self.root.after(100, self.poll)

    def engine_idle(self):
        return (
            not self.closing
            and not self.restarting
            and not self.starting
            and not self.voice.active
            and not self.engine_testing
            and self.mode not in {"busy", "command", "starting", "stopping"}
        )

    def configure_engine(self):
        if not self.engine_idle():
            return
        from .engine_dialog import EngineDialog

        dialog = EngineDialog(self.root, PROJECT)
        if dialog.result is not None:
            self.engine_settings = dialog.result
            self.engine_model_text.set("OpenAI: " + dialog.result["model"])
            self.say(
                "Система",
                "Настройки OpenAI сохранены. Примените движок для перезапуска backend.",
            )

    def apply_engine(self):
        if not self.engine_idle():
            return
        index = self.engine_combo.current()
        if not 0 <= index < len(engines.MODES):
            return
        mode = list(engines.MODES)[index]
        if mode == "lora":
            self.apply_lora_engine()
            return
        candidate = dict(
            self.engine_settings, mode=mode, cloud_consent=mode == "openai"
        )
        try:
            if mode == "openai":
                # Check the key before stopping the working backend.
                engines.get_key()
                if not messagebox.askyesno(
                    "OpenAI API",
                    (
                        "В OpenAI будут передаваться текст вопросов, "
                        "история разговора, "
                        "карточка Martin и проверенный игровой контекст.\n\n"
                        "Аудио остаётся локальным. Запросы платные. "
                        "Автоматического перехода между движками и повторов нет.\n\n"
                        "Включить OpenAI и перезапустить backend с сохранением памяти?"
                    ),
                    parent=self.root,
                ):
                    self.engine_combo.current(
                        list(engines.MODES).index(self.engine_settings["mode"])
                    )
                    return
            self.save_engine_switch(candidate)
        except (HomeError, OSError) as error:
            self.engine_combo.current(
                list(engines.MODES).index(self.engine_settings["mode"])
            )
            self.say("Система", engines.public_error(str(error)))
            return
        self.say(
            "Система",
            "Выбран движок: "
            + engines.MODES[mode]
            + ". Переподключаюсь; предыдущий вопрос не повторяется.",
        )
        self.reconnect()

    def save_engine_switch(self, candidate):
        engines.save(PROJECT, candidate)
        self.engine_rollback = {
            "previous": dict(self.engine_settings),
            "mode": candidate["mode"],
        }
        self.engine_settings = candidate

    def open_kto(self):
        """Open the separate KTO window (mock/dry-run only, one window per panel)."""
        if self.closing:
            return None
        window = getattr(self, "kto_window", None)
        if window is not None and window.winfo_exists():
            window.lift()
            window.focus_set()
            return window
        from .kto_gui import KtoWindow

        self.kto_window = KtoWindow(
            self.root,
            write=self.write,
            on_close=self.kto_window_closed,
            on_state=self.kto_state_changed,
            on_cycle_result=self.kto_cycle_result,
        )
        self.kto_window.lift()
        return self.kto_window

    def kto_cycle_result(self, line):
        # The main panel can still deliver this event after the KTO window closes.
        self.emit("kto", "cycle_result", line)

    def kto_window_closed(self, _window=None):
        self.kto_window = None

    def kto_state_changed(self, enabled):
        self.kto_state.set(
            "KTO включён: ручной mock-цикл доступен"
            if enabled
            else "KTO выключен: цикл не запускается, фоновых задач нет"
        )

    def close_kto(self):
        window = getattr(self, "kto_window", None)
        self.kto_window = None
        if window is not None:
            try:
                if window.winfo_exists():
                    window.destroy()
            except tk.TclError:
                pass

    def engine_model_label(self):
        mode = self.engine_settings["mode"]
        if mode == "openai":
            return "OpenAI: " + self.engine_settings["model"]
        if mode == "lora":
            return (
                "Qwen3.5-4B + Martin LoRA · офлайн база + PEFT-адаптер "
                "(без скачиваний, без облака)"
            )
        return engines.MODES.get(mode, mode)

    def apply_lora_engine(self):
        """Explicit opt-in for the offline base + Martin LoRA adapter profile.

        Files, adapter metadata and the Python runtime are checked *before* the
        working backend is stopped, in a worker thread. Nothing is switched when
        the check fails; the previous engine stays selected and running.
        """
        if not messagebox.askyesno(
            "Qwen3.5-4B + Martin LoRA",
            (
                "Локальный движок: базовая модель Qwen3.5-4B и PEFT-адаптер Martin "
                "загружаются офлайн, без скачиваний и без облачной подмены.\n\n"
                "Проверка выполняется до переключения. Если файлы, метаданные "
                "адаптера или окружение не подходят, работавший движок сохраняется.\n\n"
                "Переключить движок и перезапустить backend с сохранением памяти?"
            ),
            parent=self.root,
        ):
            self.restore_engine_combo()
            return False
        self.engine_testing = True
        self.write("LoRA: проверка профиля Qwen3.5-4B + Martin LoRA…")

        def work():
            from .lora_engine import inspect

            try:
                payload = inspect().to_dict()
            except Exception:  # noqa: BLE001 - a broken environment is reported, not raised
                payload = {"ok": False, "code": "lora_runtime_failed", "detail": ""}
            self.emit("lora_engine", "ok" if payload.get("ok") else "error", payload)

        threading.Thread(target=work, daemon=True).start()
        return True

    def restore_engine_combo(self):
        try:
            self.engine_combo.current(
                list(engines.MODES).index(self.engine_settings["mode"])
            )
        except ValueError:  # pragma: no cover - saved mode always exists
            pass

    def lora_preflight_result(self, kind, payload):
        """Finish (or refuse) the LoRA switch once the preflight is back."""
        self.engine_testing = False
        if getattr(self, "closing", False):
            return False
        payload = payload if isinstance(payload, dict) else {}
        if kind != "ok":
            code = str(payload.get("code") or "lora_runtime_failed")
            detail = str(payload.get("detail") or "")
            self.restore_engine_combo()
            self.write(
                "LoRA: профиль не применён — "
                + code
                + (" (" + detail + ")" if detail else "")
            )
            self.say(
                "Система",
                engines.public_error(code)
                + " Работавший движок сохранён; автоматической загрузки нет.",
            )
            return False
        candidate = dict(self.engine_settings, mode="lora", cloud_consent=False)
        try:
            self.save_engine_switch(candidate)
        except (HomeError, OSError):
            self.restore_engine_combo()
            self.say("Система", "Не удалось сохранить выбор движка; прежний сохранён.")
            return False
        adapter = payload.get("adapter") or {}
        self.write(
            "LoRA: профиль совместим ("
            + str(adapter.get("peft_type", "LORA"))
            + ", r="
            + str(adapter.get("rank", "-"))
            + ", alpha="
            + str(adapter.get("alpha", "-"))
            + "); загрузка base+adapter начнётся при переподключении."
        )
        self.say(
            "Система",
            "Выбран движок: "
            + engines.MODES["lora"]
            + ". Переподключаюсь; при ошибке запуска вернётся прежний движок.",
        )
        self.reconnect()
        return True

    def rollback_engine_start(self, code):
        """Put the previous engine back when the new profile could not start."""
        pending = getattr(self, "engine_rollback", None)
        if (
            pending is None
            or getattr(self, "closing", False)
            or getattr(self, "restarting", False)
        ):
            return False
        self.engine_rollback = None
        previous = pending["previous"]
        try:
            engines.save(PROJECT, previous)
        except (HomeError, OSError):
            self.show_error(code)
            self.say("Система", "Не удалось сохранить прежний движок.")
            return True

        self.engine_settings = previous
        self.engine_restore_pending = True
        self.restore_engine_combo()
        self.say(
            "Система",
            engines.public_error(code) + " Запускаю прежний движок.",
        )
        self.write("Движок: запуск не удался (" + code + "), начинаю откат.")
        self.reconnect()
        return True

    def lora_smoke_result(self, kind, payload):
        """Report the synthetic generation and the loaded-adapter evidence."""
        payload = payload if isinstance(payload, dict) else {}
        if kind == "ok":
            modules = payload.get("lora_modules")
            self.say(
                "Система",
                "Qwen3.5-4B + Martin LoRA: адаптер загружен (LoRA-слоёв: "
                + str(modules if modules is not None else "н/д")
                + ", r="
                + str(payload.get("rank", "-"))
                + ", alpha="
                + str(payload.get("alpha", "-"))
                + "). Тестовая генерация получена, "
                + str(payload.get("reply_chars", 0))
                + " символов. Игровой контекст не отправлялся.",
            )
            self.write(
                "LoRA: проверка пройдена · lora_modules="
                + str(modules)
                + " · r="
                + str(payload.get("rank"))
                + " · alpha="
                + str(payload.get("alpha"))
            )
            return True
        code = str(payload.get("code") or "lora_runtime_failed")
        self.say("Система", engines.public_error(code))
        self.write("LoRA: проверка не пройдена — " + code)
        return False

    def test_engine(self):
        if not self.engine_idle():
            return
        if self.engine_settings["mode"] == "lora":
            self.test_lora_engine()
            return
        try:
            key = engines.get_key()
        except HomeError as error:
            self.say("Система", engines.public_error(str(error)))
            return
        if not messagebox.askyesno(
            "Проверка OpenAI",
            (
                "Выполнить один платный API-запрос с фразой "
                "«Ответь одним словом: готово»? "
                "История и игровой контекст в проверку не входят."
            ),
            parent=self.root,
        ):
            return
        self.engine_testing = True
        model = self.engine_settings["model"]

        def work():
            from .openai_relay import complete

            try:
                complete(
                    {
                        "model": model,
                        "messages": [
                            {"role": "user", "content": "Ответь одним словом: готово"}
                        ],
                        "stream": False,
                        "max_completion_tokens": 128,
                        "store": False,
                    },
                    key,
                )
                self.emit(
                    "engine_test",
                    "ok",
                    "OpenAI: тестовый ответ получен. Игровой контекст не отправлялся.",
                )
            except HomeError as error:
                self.emit("engine_test", "error", engines.public_error(str(error)))

        threading.Thread(target=work, daemon=True).start()

    def test_lora_engine(self):
        """Short synthetic generation with proof that the adapter is attached."""
        if not messagebox.askyesno(
            "Проверка Qwen3.5-4B + Martin LoRA",
            (
                "Загрузить базовую модель и PEFT-адаптер в отдельном процессе "
                "и выполнить одну короткую синтетическую генерацию?\n\n"
                "Проверка занимает память и время. При неудаче дочерний процесс "
                "останавливается; движок, память и история не меняются."
            ),
            parent=self.root,
        ):
            return False
        self.engine_testing = True
        self.write("LoRA: проверочная генерация в отдельном процессе…")

        def work():
            from .lora_engine import smoke

            try:
                self.emit("lora_smoke", "ok", smoke())
            except HomeError as error:
                self.emit("lora_smoke", "error", {"code": str(error)})
            except Exception:  # noqa: BLE001 - a broken child is reported, not raised
                self.emit("lora_smoke", "error", {"code": "lora_runtime_failed"})

        threading.Thread(target=work, daemon=True).start()
        return True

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
            self.overflow.set()

    def build(self):
        self.root.title("Martin — голосовой диалог A9")
        width = min(1050, self.root.winfo_screenwidth() - 60)
        height = min(780, self.root.winfo_screenheight() - 90)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(820, width), min(620, height))
        self.root.configure(bg="#101010")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#101010")
        style.configure(
            "TLabel", background="#101010", foreground="#e8e8e8", font=("Segoe UI", 11)
        )
        style.configure("TButton", font=("Segoe UI", 10), padding=7)
        body = ttk.Frame(self.root, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body, text="Martin · Голосовой диалог", font=("Segoe UI", 21, "bold")
        ).pack(anchor="w")
        ttk.Label(body, text=self.panel_subtitle).pack(anchor="w", pady=(3, 10))
        self.stage = tk.StringVar(value="Загружаю память")
        self.hint = tk.StringVar()
        self.stage_label = ttk.Label(
            body, textvariable=self.stage, font=("Segoe UI", 18, "bold")
        )
        self.stage_label.pack(anchor="w")
        self.history_text = tk.StringVar(value="Последние этапы: —")
        ttk.Label(body, textvariable=self.history_text, wraplength=850).pack(
            anchor="w", pady=(3, 0)
        )
        ttk.Label(body, textvariable=self.hint, wraplength=850).pack(
            anchor="w", pady=(3, 8)
        )
        self.memory_status, self.voice_status, self.speech_status = (
            tk.StringVar(),
            tk.StringVar(),
            tk.StringVar(),
        )
        self.game_context_status = tk.StringVar(value="Состояние Bridge: н/д")
        for variable in (self.memory_status, self.voice_status, self.speech_status):
            ttk.Label(body, textvariable=variable).pack(anchor="w")
        ttk.Label(body, textvariable=self.game_context_status, wraplength=850).pack(
            anchor="w"
        )
        row = ttk.Frame(body)
        row.pack(fill="x", pady=10)
        ttk.Label(row, text="Микрофон:").pack(side="left", padx=(0, 6))
        self.combo = ttk.Combobox(row, state="readonly", font=("Segoe UI", 10))
        self.combo.pack(side="left", fill="x", expand=True)
        self.refresh_button = ttk.Button(row, text="Обновить", command=self.refresh)
        self.refresh_button.pack(side="right", padx=(6, 0))
        self.quality_combo = ttk.Combobox(
            row, state="readonly", values=list(PROFILES.values()), width=22
        )
        self.quality_combo.current(list(PROFILES).index(self.quality_profile))
        self.quality_combo.pack(side="right", padx=(8, 0))
        self.quality_combo.bind("<<ComboboxSelected>>", lambda _: self.set_quality())
        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=(0, 8))
        self.on_button = ttk.Button(controls, text="ON · микрофон", command=self.on)
        self.on_button.pack(side="left")
        self.off_button = ttk.Button(controls, text="OFF", command=self.off)
        self.off_button.pack(side="left", padx=6)
        self.reconnect_button = ttk.Button(
            controls, text="Переподключить", command=self.reconnect
        )
        self.reconnect_button.pack(side="left")
        self.speech_toggle = tk.BooleanVar(value=True)
        self.speech_button = ttk.Checkbutton(
            controls,
            text="Озвучивать",
            variable=self.speech_toggle,
            command=self.toggle_speech,
        )
        self.speech_button.pack(side="right")
        self.stop_button = ttk.Button(
            controls, text="Остановить речь", command=lambda: self.send("/speech stop")
        )
        self.stop_button.pack(side="right", padx=6)
        engine_row = ttk.Frame(body)
        engine_row.pack(fill="x", pady=(0, 8))
        ttk.Label(engine_row, text="Движок:").pack(side="left", padx=(0, 6))
        self.engine_combo = ttk.Combobox(
            engine_row, state="readonly", values=list(engines.MODES.values()), width=24
        )
        self.engine_combo.current(
            list(engines.MODES).index(self.engine_settings["mode"])
        )
        self.engine_combo.pack(side="left")
        self.engine_apply = ttk.Button(
            engine_row, text="Применить движок", command=self.apply_engine
        )
        self.engine_apply.pack(side="left", padx=6)
        self.engine_setup = ttk.Button(
            engine_row, text="Настроить OpenAI", command=self.configure_engine
        )
        self.engine_setup.pack(side="left")
        self.engine_test = ttk.Button(
            engine_row, text="Проверить API", command=self.test_engine
        )
        self.engine_test.pack(side="left", padx=6)
        self.engine_model_text = tk.StringVar(
            value="OpenAI: " + self.engine_settings["model"]
        )
        ttk.Label(body, textvariable=self.engine_model_text).pack(anchor="w")
        kto_row = ttk.Frame(body)
        kto_row.pack(fill="x", pady=(0, 8))
        self.kto_button = ttk.Button(
            kto_row, text="KTO · обучение (mock)", command=self.open_kto
        )
        self.kto_button.pack(side="left")
        self.kto_state = tk.StringVar(value="KTO: mock/dry-run, без фоновых задач")
        ttk.Label(kto_row, textvariable=self.kto_state).pack(side="left", padx=8)
        tts_row = ttk.Frame(body)
        tts_row.pack(fill="x", pady=(0, 8))
        ttk.Label(tts_row, text="Озвучивание:").pack(side="left", padx=(0, 6))
        self.tts_combo = ttk.Combobox(
            tts_row, state="readonly", values=list(tts_engines.MODES.values()), width=24
        )
        self.tts_combo.current(list(tts_engines.MODES).index(self.tts_mode))
        self.tts_combo.pack(side="left")
        self.tts_apply = ttk.Button(
            tts_row, text="Применить голос", command=self.apply_tts_engine
        )
        self.tts_apply.pack(side="left", padx=6)
        self.choice_frame = ttk.Frame(body)
        self.choice_frame.pack(fill="x", pady=(0, 6))
        self.choice_hint = tk.StringVar()
        ttk.Label(
            self.choice_frame, textvariable=self.choice_hint, wraplength=850
        ).pack(anchor="w")
        self.choice_row = ttk.Frame(self.choice_frame)
        self.choice_row.pack(fill="x")
        self.choice_buttons = []
        tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)
        self.log = self.make_text(tabs)
        self.chat = self.make_text(tabs)
        tabs.add(self.chat.master, text="Диалог")
        tabs.add(self.log.master, text="Диагностика")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(8, 0))
        self.entry = ttk.Entry(row, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True)
        ClipboardActions(self.entry, editable=True)
        self.entry.bind("<Return>", lambda _: self.submit_entry())
        self.send_button = ttk.Button(row, text="Отправить", command=self.submit_entry)
        self.send_button.pack(side="right", padx=(6, 0))
        ttk.Label(
            body,
            text=self.panel_footer,
        ).pack(anchor="w", pady=(6, 0))
        self.say(
            "Система",
            self.initial_memory_notice,
        )

    @staticmethod
    def make_text(parent):
        frame = ttk.Frame(parent)
        text = tk.Text(
            frame,
            bg="#191919",
            fg="#eeeeee",
            insertbackground="white",
            wrap="word",
            font=("Segoe UI", 11),
            height=8,
            relief="flat",
            state="disabled",
        )
        ClipboardActions(text)
        scrollbar = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        return text

    def append(self, widget, text):
        text = str(text)
        if self.secret:
            text = text.replace(self.secret, "[скрыто]")
        widget.configure(state="normal")
        widget.insert("end", text + "\n")
        if int(widget.index("end-1c").split(".")[0]) > 500:
            widget.delete("1.0", "100.0")
        widget.see("end")
        widget.configure(state="disabled")

    def write(self, text):
        self.append(self.log, text)

    def say(self, speaker, text):
        self.append(self.chat, speaker + ": " + str(text) + "\n")

    def record_phase(self, phase):
        if not self.phase_history or self.phase_history[-1] != phase:
            self.phase_history.append(phase)
            self.phase_history = self.phase_history[-7:]
        self.history_text.set("Последние этапы: " + " → ".join(self.phase_history))

    def show_error(self, code):
        self.error_code = safe_code(code)
        self.write("Ошибка: " + self.error_code)
        self.say("Система", error_message(self.error_code))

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
                    "Микрофоны недоступны. Проверьте подключение и доступ к записи.",
                )

        threading.Thread(target=work, daemon=True).start()

    def start_memory(self):
        self.restarting = False
        self.invalidate_game_context()
        self.memory_generation += 1
        generation = self.memory_generation
        self.mode = "starting"
        self.error_code = ""
        self.choice = None
        self.render_choices()
        self.memory = self.process_factory(
            "memory", lambda k, v: self.emit(("memory", generation), k, v)
        )
        self.memory.start()

    def apply_tts_engine(self):
        if not self.engine_idle():
            return
        index = self.tts_combo.current()
        if not 0 <= index < len(tts_engines.MODES):
            return
        mode = list(tts_engines.MODES)[index]
        if mode == self.tts_mode:
            return
        try:
            tts_engines.save(PROJECT, mode)
        except (HomeError, OSError):
            self.tts_combo.current(list(tts_engines.MODES).index(self.tts_mode))
            messagebox.showerror(
                "Озвучивание",
                "Silero недоступен. Проверьте отдельное CPU-окружение и модель.",
                parent=self.root,
            )
            return
        self.tts_mode = mode
        self.say(
            "Система",
            "Озвучивание: " + tts_engines.MODES[mode] + ". Переподключение памяти.",
        )
        self.reconnect()

    def reconnect(self):
        if self.closing or self.restarting:
            return
        self.restarting = True
        self.invalidate_game_context()
        self.mode = "stopping"
        self.admission.ready = False
        self.error_code = ""
        self.off()
        self.memory.stop()
        self.say(
            "Система",
            (
                "Переподключение запрошено. История сохранится; прошлый"
                " вопрос не повторяется."
            ),
        )

    def set_quality(self):
        if self.voice.active or self.starting or self.closing:
            self.quality_combo.current(list(PROFILES).index(self.quality_profile))
            return
        index = self.quality_combo.current()
        if not 0 <= index < len(PROFILES):
            return
        selected = list(PROFILES)[index]
        try:
            save_profile(profile_path(PROJECT), selected)
        except (HomeError, OSError):
            self.quality_combo.current(list(PROFILES).index(self.quality_profile))
            self.show_error("local_runtime_error")
            return
        self.quality_profile = selected
        self.say(
            "Система",
            "Режим STT: "
            + PROFILES[selected]
            + ". "
            + (
                "Опытный фильтр может пропускать тихие/короткие фразы. "
                "Речь телевизора всё ещё может распознаваться."
                if selected == "noise"
                else "Прежняя обработка русского голоса сохранена."
            ),
        )

    def on(self):
        if (
            self.voice.active
            or self.starting
            or self.closing
            or self.restarting
            or self.mode != "dialogue"
        ):
            return
        index = self.combo.current()
        if not 0 <= index < len(self.devices):
            self.say("Система", "Выберите доступный микрофон.")
            return
        self.saved = microphone_identity(self.devices[index])
        try:
            atomic_json(self.path, {"schema_version": 1, "microphone": self.saved})
        except OSError:
            self.show_error("local_runtime_error")
            return
        self.error_code = ""
        self.starting = True
        self.start_ticket += 1
        ticket = self.start_ticket
        self.stt_state = "starting"

        def check():
            try:
                self.emit("start", "conflict" if any_voice_gui() else "ok", ticket)
            except Exception:
                self.emit("start", "conflict", ticket)

        threading.Thread(target=check, daemon=True).start()

    def off(self):
        self.start_ticket += 1
        self.starting = False
        self.voice.stop()
        self.stt_state = "stopping" if self.voice.active else "off"

    def toggle_speech(self):
        if not self.send("/speech on" if self.speech_toggle.get() else "/speech off"):
            self.speech_toggle.set(self.speech_enabled)

    def submit_entry(self):
        if self.send(self.entry.get().strip()):
            self.entry.delete(0, "end")

    def send(self, text):
        if self.closing or self.restarting or self.mode != "dialogue":
            return False
        if self.memory.send(text):
            self.say("Вы", text)
            self.mode = "command" if text.startswith("/") else "busy"
            self.admission.ready = False
            self.error_code = ""
            return True
        self.show_error("transport_failed")
        return False

    def choose(self, value):
        if self.mode != "choice" or self.closing or self.choice is None:
            return False
        selected = next(
            (o for o in self.choice["options"] if o["value"] == value), None
        )
        if selected is None:
            return False
        if selected["confirm"] and not messagebox.askyesno(
            "Подтверждение",
            "Выполнить «"
            + selected["label"]
            + "»? Прежние данные сохраняются в архиве, вопрос не повторится.",
            parent=self.root,
        ):
            return False
        if not self.memory.send(value):
            self.show_error("transport_failed")
            return False
        self.say("Система", "Выбрано: " + selected["label"])
        self.mode = "starting"
        self.choice = None
        self.render_choices()
        return True

    def render_choices(self):
        for button in self.choice_buttons:
            button.destroy()
        self.choice_buttons = []
        self.choice_hint.set(self.choice["message"] if self.choice else "")
        if self.choice:
            for option in self.choice["options"]:
                button = ttk.Button(
                    self.choice_row,
                    text=option["label"],
                    command=lambda v=option["value"]: self.choose(v),
                )
                button.pack(side="left", padx=(0, 6), pady=(5, 0))
                self.choice_buttons.append(button)

    def invalidate_game_context(self):
        """Explicitly mark the last Bridge summary stale; never keep it 'fresh'."""
        self.game_context_status.set(
            "Состояние Bridge: недоступно / устарело (UNKNOWN)"
        )

    def apply_game_context(self, data):
        """Whitelist Bridge diagnostic; never show tokens, raw state or LOS claims."""
        allowed = {
            "available",
            "source",
            "observed_at_utc",
            "epoch",
            "telemetry",
            "selected_mode",
            "in_combat",
            "has_target",
            "target_name",
            "weapon_name",
            "controllers_active",
            "controllers_partial",
            "harvest_state",
            "resting",
            "sleeping",
            "rested",
        }
        if not isinstance(data, dict) or not set(data) <= allowed:
            return
        if data.get("available") is not True:
            self.invalidate_game_context()
            return
        unknown = "н/д"

        def flag(value):
            if value is True:
                return "да"
            if value is False:
                return "нет"
            return unknown

        observed = data.get("observed_at_utc")
        if not isinstance(observed, str) or len(observed) > 40:
            observed = unknown
        else:
            observed = observed[11:19] if len(observed) >= 19 else observed
        epoch = data.get("epoch")
        epoch_text = str(epoch) if type(epoch) is int else unknown
        telemetry = "есть" if data.get("telemetry") is True else "нет"
        mode = data.get("selected_mode")
        if not isinstance(mode, str) or not mode or len(mode) > 80:
            mode = unknown
        target = data.get("target_name")
        if data.get("has_target") is True and isinstance(target, str) and target:
            target_text = target[:80]
        elif data.get("has_target") is False:
            target_text = "нет цели"
        else:
            target_text = unknown
        controllers = data.get("controllers_active")
        partial = data.get("controllers_partial") is True
        if not isinstance(controllers, list):
            active = unknown
        elif controllers:
            names = ",".join(str(x)[:16] for x in controllers if isinstance(x, str))[
                :60
            ]
            active = (names + "+н/д") if names and partial else (names or unknown)
        elif partial:
            # "нет" is reserved for confirmed False across the whole tracked set.
            active = unknown + " (частично)"
        else:
            active = "нет"
        self.game_context_status.set(
            f"Bridge · {observed} · эпоха: {epoch_text} · телеметрия: {telemetry} · "
            f"бой: {flag(data.get('in_combat'))} · цель: {target_text} · "
            f"режим: {mode} · работа: {active} · "
            f"отдых: {flag(data.get('resting'))}"
        )

    def handle(self, source, kind, value):
        if isinstance(source, tuple) and source[0] == "memory":
            if source[1] != self.memory_generation:
                return
            source = "memory"
        if source == "kto" and kind == "cycle_result":
            if not self.closing:
                self.write(value)
            return
        if source == "memory":
            if kind == "engine_ready":
                if (
                    not self.closing
                    and not self.restarting
                    and value == self.engine_settings["mode"]
                ):
                    self.engine_rollback = None
                    if getattr(self, "engine_restore_pending", False):
                        self.engine_restore_pending = False
                        self.say("Система", "Прежний движок восстановлен.")
                        self.write("Движок: прежний режим снова готов.")
            elif kind == "prompt" and not self.closing and not self.restarting:
                self.mode = "dialogue"
                self.admission.ready = True
            elif kind == "choice" and not self.closing and not self.restarting:
                value = choice_for(value) if isinstance(value, str) else value
                if not valid_choice(value):
                    self.show_error("transport_failed")
                    return
                self.mode = "choice"
                self.admission.ready = False
                self.choice = value
                self.render_choices()
                self.say("Система", value["message"])
            elif kind == "phase" and value == "thinking":
                self.mode = "busy"
                self.admission.ready = False
                self.record_phase("Думаю")
            elif kind == "speech" and value in {
                "off",
                "idle",
                "loading",
                "synthesizing",
                "speaking",
                "canceled",
                "error",
            }:
                self.speech_state = value
                if value != "canceled":
                    self.cancel_reason = ""
                labels = {
                    "loading": "Загрузка голоса",
                    "synthesizing": "Синтез",
                    "speaking": "Говорю",
                    "canceled": "Речь остановлена",
                    "error": "Ошибка звука",
                    "idle": "Голос готов",
                    "off": "Голос выключен",
                }
                self.record_phase(labels[value])
            elif kind == "speech_reason" and value in {
                "input",
                "ptt",
                "session",
                "session_unavailable",
                "close",
            }:
                self.cancel_reason = value
            elif kind == "speech_enabled" and value in {"on", "off"}:
                self.speech_enabled = value == "on"
                self.speech_toggle.set(self.speech_enabled)
            elif kind == "answer":
                self.say("Мартин", value)
            elif kind == "notice":
                try:
                    data = json.loads(value)
                except ValueError:
                    data = None
                if isinstance(data, dict) and "key" in data:
                    if "value" in data:
                        value = (
                            data["key"]
                            + " = "
                            + json.dumps(data["value"], ensure_ascii=False)
                        )
                    else:
                        labels = {
                            "saved": "Сохранён факт",
                            "unchanged": "Факт уже сохранён",
                            "forgotten": "Факт удалён",
                        }
                        value = (
                            labels.get(data.get("status"), "Факт") + ": " + data["key"]
                        )
                elif isinstance(data, dict) and isinstance(data.get("facts"), list):
                    value = (
                        "\n".join(
                            item["key"]
                            + " = "
                            + json.dumps(item["value"], ensure_ascii=False)
                            for item in data["facts"]
                        )
                        or "Фактов пока нет."
                    )
                self.say("Память", value)
            elif kind == "game_context":
                # A stopping/closing process may still emit diagnostics; only a
                # new permitted start may replace the stale marker again.
                if (
                    isinstance(value, dict)
                    and not self.closing
                    and not self.restarting
                    and self.mode not in {"stopping", "stopped"}
                ):
                    self.apply_game_context(value)
            elif kind == "engine_start_error":
                if not self.closing and not self.restarting:
                    if self.rollback_engine_start(value):
                        return
                    self.engine_restore_pending = False
                    self.show_error(value)
            elif kind == "error":
                if value in CONTEXT_LOSS_CODES:
                    self.invalidate_game_context()
                self.show_error(value)
            elif kind == "stopped":
                if (
                    value != 0
                    and not self.error_code
                    and self.rollback_engine_start("backend_exited_see_private_logs")
                ):
                    return
                if not self.restarting:
                    self.engine_restore_pending = False
                self.invalidate_game_context()
                self.mode = "stopped"
                self.admission.ready = False
                self.off()
                if (
                    value != 0
                    and not self.closing
                    and not self.restarting
                    and not self.error_code
                ):
                    self.show_error("transport_failed")
            else:
                self.write(value)
        elif source == "engine_test":
            self.engine_testing = False
            if not self.closing:
                self.say("Система", value)
        elif source == "lora_engine":
            self.lora_preflight_result(kind, value)
        elif source == "lora_smoke":
            self.engine_testing = False
            if not self.closing:
                self.lora_smoke_result(kind, value)
        elif source == "devices":
            self.scanning = False
            if kind == "ok":
                self.devices = value
                self.combo["values"] = [microphone_label(d) for d in value]
                index = resolve_index(self.saved, value) if self.saved else None
                if index is not None:
                    self.combo.current(index)
                    self.write("Сохранённый микрофон восстановлен.")
                else:
                    self.combo.set("")
                    self.say(
                        "Система",
                        (
                            "Сохранённый микрофон не найден или неоднозначен. "
                            "Выберите устройство."
                        )
                        if self.saved
                        else "Выберите микрофон.",
                    )
            else:
                self.say("Система", value)
        elif source == "start":
            if value != self.start_ticket:
                return
            was_starting = self.starting
            self.starting = False
            if not was_starting or self.closing or self.restarting:
                return
            if kind == "conflict":
                self.stt_state = "off"
                self.show_error("voice_conflict")
                return
            self.generation += 1
            generation = self.generation
            self.admission = VoiceAdmission()
            self.admission.ready = self.mode == "dialogue"
            self.voice = self.process_factory(
                "stt", lambda k, v: self.emit(generation, k, v)
            )
            self.voice.start(self.saved)
        elif source == self.generation:
            if kind == "voice" and not self.voice.stopping.is_set():
                stage = value.get("stage")
                if stage == "recording_started":
                    self.phase_history = []
                    self.record_phase("Слушаю")
                    self.stt_state = "recording"
                elif stage == "recorded":
                    self.record_phase("Распознаю")
                    self.stt_state = "recognizing"
                elif stage in {"recognized", "recognition_empty"}:
                    self.stt_state = "ready"
                    if (
                        stage == "recognition_empty"
                        and value.get("utterance") != self.last_rejected_utterance
                    ):
                        self.say("Система", "Речь не распознана. Вопрос не отправлен.")
                elif stage in {"recognition_failed", "recording_error"}:
                    self.stt_state = "error"
                    self.show_error("stt_failed")
                if stage == "stt_quality":
                    self.write(
                        "STT качество: "
                        + str(
                            {
                                k: value.get(k)
                                for k in (
                                    "profile",
                                    "decision",
                                    "reason",
                                    "avg_logprob",
                                    "max_no_speech_prob",
                                    "max_compression_ratio",
                                    "wall_ms",
                                )
                            }
                        )
                    )
                    if value.get("decision") == "reject":
                        self.stt_state = "ready"
                        self.last_rejected_utterance = value.get("utterance")
                        reasons = {
                            "too_short": "запись слишком короткая",
                            "no_speech": "речь не обнаружена",
                            "low_probability": "сомнительное распознавание",
                            "speech_ambiguous": "возможен шум",
                            "repetitive": "обнаружено повторение",
                            "metrics_unavailable": "нет данных качества",
                        }
                        self.say(
                            "Система",
                            "Фраза не отправлена: "
                            + reasons.get(value.get("reason"), "сомнительный результат")
                            + ".",
                        )
                text = self.admission.event(value)
                if text is not None:
                    self.write(f"STT: ru, {value.get('stt_ms', 0):.0f} мс")
                    self.send(text)
                elif stage == "recognized":
                    self.say(
                        "Система",
                        (
                            "Фраза не отправлена: память занята, повтор, нет "
                            "обращения «Мартин» или неподдерживаемый язык."
                        ),
                    )
            elif kind == "stt_ready" and not self.voice.stopping.is_set():
                self.stt_state = "ready"
            elif kind == "stopped":
                self.stt_state = "off"
                if value != 0 and not self.closing and not self.restarting:
                    self.show_error("stt_failed")
            elif kind == "warning":
                self.stt_state = "error"
                self.show_error("stt_failed")

    def render(self):
        state = summary(
            self.mode,
            self.stt_state,
            self.speech_state if self.speech_enabled else "off",
            self.error_code,
            closing=self.closing,
            restarting=self.restarting,
        )
        if state.title != self.last_stage_title:
            self.last_stage_title = state.title
            self.stage_since = time.monotonic()
        self.stage.set(state.title)
        self.stage_label.configure(foreground=state.color)
        detail = state.detail
        if state.title in {
            "Загружаю память",
            "Загружаю распознавание",
            "Думаю",
            "Готовлю голос",
            "Переподключаюсь",
            "Завершаю работу",
        }:
            detail += f" Прошло {time.monotonic() - self.stage_since:.0f} с."
        if (
            self.cancel_reason
            and not self.error_code
            and self.mode == "dialogue"
            and self.stt_state in {"ready", "off"}
        ):
            reasons = {
                "input": "новый ввод",
                "ptt": "нажат PTT",
                "session": "сессия изменилась",
                "session_unavailable": "сессия недоступна",
                "close": "закрытие диалога",
            }
            detail = "Озвучивание остановлено: " + reasons[self.cancel_reason] + "."
        self.hint.set(detail)
        self.memory_status.set(
            "Память: "
            + {
                "starting": "запуск",
                "dialogue": "готова",
                "busy": "обработка",
                "command": "локальная команда",
                "choice": "ожидает решения",
                "stopped": "закрыта",
                "stopping": "завершение",
            }.get(self.mode, self.mode)
        )
        self.voice_status.set(
            "Микрофон: "
            + {
                "off": "выключен",
                "starting": "загрузка STT",
                "ready": "готов к PTT",
                "recording": "запись",
                "recognizing": "STT",
                "stopping": "освобождение",
                "error": "ошибка",
            }.get(self.stt_state, self.stt_state)
        )
        self.speech_status.set(
            "Голос: "
            + {
                "off": "выключен",
                "idle": "включён",
                "loading": "загрузка голоса",
                "synthesizing": "синтез",
                "speaking": "воспроизведение",
                "canceled": "остановлен",
                "error": "ошибка вывода",
            }.get(self.speech_state, self.speech_state)
            if self.speech_enabled
            else "Голос: выключен"
        )
        idle = not self.closing and not self.restarting
        ready = idle and self.mode == "dialogue"
        self.on_button.configure(
            state="normal"
            if ready and not self.voice.active and not self.starting
            else "disabled"
        )
        self.off_button.configure(
            state="normal" if self.voice.active or self.starting else "disabled"
        )
        self.combo.configure(
            state="disabled"
            if self.voice.active or self.starting or not idle
            else "readonly"
        )
        self.refresh_button.configure(
            state="normal"
            if idle
            and not self.voice.active
            and not self.scanning
            and not self.starting
            else "disabled"
        )
        self.quality_combo.configure(
            state="readonly"
            if idle and not self.voice.active and not self.starting
            else "disabled"
        )
        self.reconnect_button.configure(state="normal" if idle else "disabled")
        self.send_button.configure(state="normal" if ready else "disabled")
        self.entry.configure(state="normal" if ready else "disabled")
        engine_idle = self.engine_idle()
        self.tts_combo.configure(state="readonly" if engine_idle else "disabled")
        self.tts_apply.configure(state="normal" if engine_idle else "disabled")
        self.engine_combo.configure(state="readonly" if engine_idle else "disabled")
        self.engine_model_text.set(self.engine_model_label())
        for button in (self.engine_apply, self.engine_setup, self.engine_test):
            button.configure(state="normal" if engine_idle else "disabled")
        kto_button = getattr(self, "kto_button", None)
        if kto_button is not None:
            kto_button.configure(state="disabled" if self.closing else "normal")
        self.speech_button.configure(state="normal" if ready else "disabled")
        self.stop_button.configure(state="normal" if ready else "disabled")
        for button in self.choice_buttons:
            button.configure(
                state="normal" if idle and self.mode == "choice" else "disabled"
            )
        snapshot = {
            "schema_version": 1,
            "pid": os.getpid(),
            "mode": self.mode,
            "stt": self.stt_state,
            "speech": self.speech_state,
            "phases": list(self.phase_history),
            "cancel_reason": self.cancel_reason,
            "error": self.error_code,
            "closing": self.closing,
            "restarting": self.restarting,
        }
        if snapshot != self.last_snapshot and not self.snapshot_failed:
            try:
                atomic_json(
                    self.status_path,
                    dict(snapshot, updated_utc=datetime.now(UTC).isoformat()),
                )
                self.last_snapshot = snapshot
            except OSError:
                self.snapshot_failed = True
                self.write("Файл диагностики недоступен; диалог продолжает работать.")

    def poll(self):
        if self.overflow.is_set():
            while not self.events.empty():
                self.events.get_nowait()
            self.overflow.clear()
            self.admission.ready = False
            self.off()
            self.memory.stop()
            self.mode = "stopped"
            self.memory_generation += 1
            self.invalidate_game_context()
            self.show_error("queue_overflow")
        for _ in range(200):
            try:
                source, kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            self.handle(source, kind, value)
        if (
            self.restarting
            and not self.closing
            and not self.memory.active
            and not self.voice.active
            and not self.starting
        ):
            self.restarting = False
            self.start_memory()
        self.render()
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
        pending = getattr(self, "engine_rollback", None)
        if pending is not None:
            try:
                engines.save(PROJECT, pending["previous"])
                self.engine_rollback = None
            except (HomeError, OSError):
                self.write("Не удалось восстановить выбор движка при закрытии.")
        self.restarting = False
        self.starting = False
        self.start_ticket += 1
        self.admission.ready = False
        self.close_kto()
        self.voice.stop()
        self.memory.stop()


def main():
    root = panel = None
    try:
        with home_lock(state_root(PROJECT) / "voice-gui.lock"):
            root = tk.Tk()
            panel = Panel(root)
            try:
                root.mainloop()
            finally:
                panel.close()
                for process in (panel.voice, panel.memory):
                    # STAGE-A: bounded join + synchronous guaranteed release,
                    # so the GUI never becomes a zombie holding the mic/PTT
                    # hook and single-instance guard after the window closes.
                    if process.thread is not None:
                        process.thread.join(GUI_CHILD_JOIN_S)
                    child = getattr(process, "process", None)
                    if child is not None:
                        release_owned_child(child)
        return 0
    except (HomeError, OSError, ValueError):
        if root is None:
            root = tk.Tk()
            root.withdraw()
        messagebox.showerror(
            "Martin",
            "Панель уже открыта либо настройки недоступны. Данные не сброшены.",
            parent=root,
        )
        root.destroy()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
