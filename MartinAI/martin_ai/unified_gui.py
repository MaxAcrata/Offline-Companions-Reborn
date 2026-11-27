"""A12 opt-in unified GUI. Existing standalone launchers remain available."""

import json
import os
import threading
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import messagebox, ttk

from . import (
    audio_devices,
    character_humor,
    dialogue_gui,
    factual_queries,
    panel_status,
    persona_profile,
    speech_engine,
    speech_styles,
)
from .character_launcher import bridge_credentials
from .chasm_memory_policy import HomeError, read_json
from .unified_process import UnifiedProcess
from .voice_dialogue import LocalProcess


class Panel(dialogue_gui.Panel):
    panel_subtitle = (
        "A14 + Persona · раздельные профили памяти · голосовые игровые команды"
    )
    initial_memory_notice = (
        "Загружается память выбранной карточки. Профили разделены; "
        "история из A14 и прежнего Persona автоматически не переносится. "
        "Голосовые вопросы доступны после ON и готовности STT."
    )
    panel_footer = (
        "PTT: левый CTRL · без имени — разговор; «Мартин» + точная команда — действие. "
        "Микрофон и вывод голоса выбираются независимо."
    )

    def __init__(self, root):
        self.persona_mode = persona_profile.load(dialogue_gui.PROJECT)["mode"]
        self.humor_mode = character_humor.load(dialogue_gui.PROJECT)["mode"]
        self.tts_profile = speech_engine.load(dialogue_gui.PROJECT).get(
            "profile", "neutral"
        )
        self.audio_ready = False
        self.sound_test_pending = False
        self.audio_generation = 0
        self.output_devices = []
        self.output_scanning = False
        self.audio = None
        self.binding = None
        self.turn = None
        self.admitted = None
        self.last_status = None
        self.audio_port = 8765
        self.restart_audio = False
        self.audio_restart_waiting = False
        super().__init__(root)
        self.audio.token = self.secret
        self.audio.port = self.audio_port
        self.audio.launch()

    def process_factory(self, kind, emit):
        if kind == "memory":
            return LocalProcess(
                kind,
                emit,
                environment={
                    "MARTIN_A12_REMOTE_SPEECH": "1",
                    persona_profile.ENVIRONMENT_KEY: getattr(
                        self, "persona_mode", "persona"
                    ),
                },
            )
        if self.audio is None:
            self.audio = self.create_audio(None)
        return self.audio

    def persona_idle(self):
        return (
            self.engine_idle()
            and not self.sound_test_pending
            and self.mode in {"dialogue", "error"}
            and self.speech_state not in {"loading", "synthesizing", "speaking"}
        )

    def apply_persona(self):
        if not self.persona_idle():
            return False
        index = self.persona_combo.current()
        if not 0 <= index < len(persona_profile.MODES):
            return False
        mode = list(persona_profile.MODES)[index]
        if mode == self.persona_mode:
            return False
        if not messagebox.askyesno(
            "Профиль Martin",
            "Переключить карточку и отдельную память? История текущего профиля "
            "сохранится; перенос истории и повтор прошлого вопроса не выполняются.",
            parent=self.root,
        ):
            self.persona_combo.current(
                list(persona_profile.MODES).index(self.persona_mode)
            )
            return False
        try:
            persona_profile.save(dialogue_gui.PROJECT, mode)
        except (HomeError, OSError):
            self.persona_combo.current(
                list(persona_profile.MODES).index(self.persona_mode)
            )
            self.show_error("invalid_persona_profile_settings")
            return False
        self.persona_mode = mode
        self.say(
            "Система",
            "Выбран профиль: "
            + persona_profile.MODES[mode]
            + ". Память переподключается без переноса истории.",
        )
        self.reconnect()
        return True

    def create_audio(self, token):
        self.sound_test_pending = False
        self.audio_ready = False
        self.audio_generation += 1
        instance = self.audio_generation
        return UnifiedProcess(
            lambda k, v: self.emit(("audio", instance), k, v), token, self.audio_port
        )

    def build(self):
        super().build()
        self.root.title("Martin — A14 + Persona · диалог и команды")
        profile_row = ttk.Frame(self.tts_combo.master.master)
        profile_row.pack(fill="x", before=self.tts_combo.master, pady=(0, 6))
        ttk.Label(profile_row, text="Карточка персонажа:").pack(
            side="left", padx=(0, 6)
        )
        self.persona_combo = ttk.Combobox(
            profile_row,
            state="readonly",
            width=31,
            values=list(persona_profile.MODES.values()),
        )
        self.persona_combo.current(list(persona_profile.MODES).index(self.persona_mode))
        self.persona_combo.pack(side="left")
        self.persona_apply = ttk.Button(
            profile_row,
            text="Применить профиль",
            command=self.apply_persona,
        )
        self.persona_apply.pack(side="left", padx=6)
        ttk.Label(profile_row, text="Раздельная память · тестовая версия").pack(
            side="left"
        )
        self.build_output_controls()
        ttk.Label(self.tts_combo.master, text="Стиль Silero:").pack(
            side="left", padx=(10, 4)
        )
        self.tts_profile_combo = ttk.Combobox(
            self.tts_combo.master,
            state="readonly",
            width=17,
            values=list(speech_styles.PROFILES.values()),
        )
        self.tts_profile_combo.current(
            list(speech_styles.PROFILES).index(self.tts_profile)
        )
        self.tts_profile_combo.pack(side="left")
        row = ttk.Frame(self.on_button.master.master)
        row.pack(fill="x", before=self.on_button.master, pady=(0, 5))
        self.commands = tk.BooleanVar(value=True)
        self.cue = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            row,
            text="Игровые команды (14 действий)",
            variable=self.commands,
            command=self.sync_audio,
        ).pack(side="left")
        ttk.Checkbutton(
            row,
            text="Локальный боевой сигнал",
            variable=self.cue,
            command=self.sync_audio,
        ).pack(side="left", padx=10)
        self.commands_status = tk.StringVar()
        ttk.Label(self.on_button.master.master, textvariable=self.commands_status).pack(
            anchor="w", before=self.on_button.master
        )
        self.model_status = tk.StringVar()
        ttk.Label(self.on_button.master.master, textvariable=self.model_status).pack(
            anchor="w", before=self.on_button.master
        )
        self.sound_test_button = ttk.Button(
            row, text="Тест звука", command=self.test_sound
        )
        self.sound_test_button.pack(side="right")
        self.stop_button.configure(command=self.stop_sound)
        tabs = self.chat.master.master
        help_text = self.make_text(tabs)
        tabs.add(help_text.master, text="Команды и помощь")
        self.append(
            help_text,
            panel_status.command_help() + "\n\n" + factual_queries.question_help(),
        )
        self.build_character_controls(tabs)
        cfg = (
            Path(os.environ["APPDATA"])
            / "r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg"
        )
        try:
            _, self.audio_port = bridge_credentials(cfg)
        except Exception:
            self.audio_port = 8765

    def build_character_controls(self, tabs):
        frame = ttk.Frame(tabs, padding=14)
        tabs.add(frame, text="Характер")
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Label(row, text="Юмор Martin:").pack(side="left", padx=(0, 8))
        self.humor_combo = ttk.Combobox(
            row, state="readonly", width=18, values=list(character_humor.MODES.values())
        )
        self.humor_combo.current(list(character_humor.MODES).index(self.humor_mode))
        self.humor_combo.pack(side="left")
        self.humor_apply = ttk.Button(row, text="Применить", command=self.apply_humor)
        self.humor_apply.pack(side="left", padx=8)
        ttk.Label(
            frame,
            wraplength=780,
            text=(
                "Лёгкий сухой юмор только в обычном диалоге. "
                "Игровые подтверждения и ответы Bridge остаются точными. "
                "Режим применяется к следующему вопросу без перезапуска. "
                "Стиль Silero меняет звучание отдельно от содержания."
            ),
        ).pack(anchor="w", pady=12)

    def apply_humor(self):
        if not self.engine_idle() or self.sound_test_pending:
            return False
        index = self.humor_combo.current()
        if not 0 <= index < len(character_humor.MODES):
            return False
        mode = list(character_humor.MODES)[index]
        try:
            character_humor.save(dialogue_gui.PROJECT, mode)
        except (dialogue_gui.HomeError, OSError):
            self.say(
                "Система", "Не удалось сохранить режим юмора; прежний выбор сохранён."
            )
            return False
        self.humor_mode = mode
        self.say(
            "Система",
            "Юмор: " + character_humor.MODES[mode] + ". Со следующего вопроса.",
        )
        return True

    def build_output_controls(self):
        output_row = ttk.Frame(self.on_button.master.master)
        output_row.pack(fill="x", before=self.on_button.master, pady=(0, 6))
        ttk.Label(output_row, text="Вывод голоса:").pack(side="left")
        self.output_combo = ttk.Combobox(output_row, state="readonly", width=45)
        self.output_combo.pack(side="left", fill="x", expand=True, padx=6)
        self.output_apply = ttk.Button(
            output_row, text="Применить вывод", command=self.apply_output
        )
        self.output_apply.pack(side="left")
        self.output_status = tk.StringVar(value="Получаю устройства вывода…")
        ttk.Label(self.on_button.master.master, textvariable=self.output_status).pack(
            anchor="w", before=self.on_button.master
        )

    def refresh(self):
        super().refresh()
        if self.output_scanning or self.closing:
            return
        self.output_scanning = True

        def work():
            try:
                self.emit("outputs", "ok", audio_devices.probe_outputs())
            except Exception:
                self.emit("outputs", "error", None)

        threading.Thread(target=work, daemon=True).start()

    def show_outputs(self, devices):
        self.output_devices = devices
        self.output_combo["values"] = ["Системное устройство Windows"] + [
            f"{d['name']} · {d['hostapi']}" for d in devices
        ]
        try:
            legacy_path = dialogue_gui.PROJECT / ".chasm-memory-a7/speech-settings.json"
            legacy = (
                read_json(legacy_path).get("output_device")
                if legacy_path.exists()
                else None
            )
            saved = audio_devices.load(dialogue_gui.PROJECT, legacy_device=legacy)
            selected = audio_devices.resolve(saved, devices)
            index = 0 if selected is None else devices.index(selected) + 1
            self.output_combo.current(index)
            self.output_status.set(
                "Вывод восстановлен; применяется только к голосу Martin."
            )
        except Exception:
            self.output_combo.set("")
            self.output_status.set("Выберите доступное устройство вывода; подмены нет.")

    def apply_output(self):
        if not self.engine_idle() or self.output_scanning:
            return
        index = self.output_combo.current()
        if not 0 <= index <= len(self.output_devices):
            return
        selected = None if index == 0 else self.output_devices[index - 1]
        mode = "piper" if self.tts_mode == "piper" else "silero"
        if selected is not None and selected.get(mode) is not True:
            self.output_status.set(
                "Устройство не поддерживает формат выбранного голоса."
            )
            return
        try:
            audio_devices.save(
                dialogue_gui.PROJECT,
                None if selected is None else audio_devices.identity(selected),
            )
        except Exception:
            self.output_status.set("Не удалось сохранить выбор вывода.")
            return
        self.output_status.set("Вывод сохранён. Переподключение без сброса истории.")
        self.restart_audio = True
        self.audio.shutdown(expected=True)
        self.reconnect()

    def render(self):
        super().render()
        if hasattr(self, "persona_combo"):
            profile_idle = self.persona_idle()
            self.persona_combo.configure(
                state="readonly" if profile_idle else "disabled"
            )
            self.persona_apply.configure(state="normal" if profile_idle else "disabled")
        if self.stage.get() == "Думаю":
            self.stage.set("Жду ответ")
        idle = (
            self.engine_idle()
            and not self.output_scanning
            and not self.sound_test_pending
        )
        self.tts_profile_combo.configure(
            state="readonly" if idle and self.tts_mode != "piper" else "disabled"
        )
        self.humor_combo.configure(state="readonly" if idle else "disabled")
        self.humor_apply.configure(state="normal" if idle else "disabled")
        self.output_combo.configure(state="readonly" if idle else "disabled")
        self.output_apply.configure(state="normal" if idle else "disabled")
        self.commands_status.set(
            panel_status.command_status(
                self.commands.get(),
                self.binding is not None,
                closing=self.closing,
                restarting=self.restarting,
            )
        )
        self.model_status.set(
            panel_status.model_status(
                self.mode, self.engine_settings["mode"], self.engine_settings["model"]
            )
        )
        self.sound_test_button.configure(
            state="normal" if self.can_test_sound() else "disabled"
        )
        if self.sound_test_pending:
            self.on_button.configure(state="disabled")
            self.stop_button.configure(state="normal")

    def can_test_sound(self):
        applied = self.tts_combo.current() == list(speech_engine.MODES).index(
            self.tts_mode
        ) and self.tts_profile_combo.current() == list(speech_styles.PROFILES).index(
            self.tts_profile
        )
        return (
            applied
            and self.audio is not None
            and self.audio_ready
            and not self.audio.closed.is_set()
            and not self.closing
            and not self.restarting
            and not self.starting
            and not self.audio.active
            and not self.sound_test_pending
            and self.mode not in {"busy", "command"}
            and self.speech_enabled
            and self.speech_state
            not in {"loading", "synthesizing", "speaking", "error"}
        )

    def test_sound(self):
        if not self.can_test_sound():
            return False
        if not self.audio.control({"type": "test_speech"}):
            self.say("Система", "Тест звука не запущен: аудиопроцесс недоступен.")
            return False
        self.sound_test_pending = True
        self.say(
            "Система", "Тест выбранного голоса и выхода. Модель и игра не вызываются."
        )
        return True

    def stop_sound(self):
        self.audio.control({"type": "cancel"})
        # Keep single-flight until the owned worker acknowledges completion.
        self.cancel_reason = "input"

    def sync_audio(self):
        if self.audio is None:
            return
        data = {
            "type": "status",
            "commands": self.commands.get()
            and self.binding is not None
            and not self.closing
            and not self.restarting,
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
        if not self.engine_idle() or self.sound_test_pending:
            return
        index, style_index = self.tts_combo.current(), self.tts_profile_combo.current()
        if not 0 <= index < len(speech_engine.MODES) or not 0 <= style_index < len(
            speech_styles.PROFILES
        ):
            return
        mode = list(speech_engine.MODES)[index]
        profile = list(speech_styles.PROFILES)[style_index]
        if (mode, profile) == (self.tts_mode, self.tts_profile):
            return
        try:
            speech_engine.save(dialogue_gui.PROJECT, mode, profile)
        except (dialogue_gui.HomeError, OSError):
            self.say(
                "Система",
                "Не удалось применить голос/стиль. Прежняя настройка сохранена.",
            )
            return
        self.tts_mode, self.tts_profile = mode, profile
        self.say(
            "Система", "Применён голос и стиль. История сохраняется; переподключаюсь."
        )
        self.restart_audio = True
        self.audio.shutdown(expected=True)
        self.reconnect()

    def start_memory(self):
        if self.restart_audio:
            if self.audio.thread is not None and self.audio.thread.is_alive():
                if not self.audio_restart_waiting:
                    self.audio_restart_waiting = True

                    def resume():
                        self.audio_restart_waiting = False
                        if not self.closing and self.restarting:
                            self.start_memory()

                    self.root.after(100, resume)
                return
            if self.closing:
                return
            self.audio = self.create_audio(self.secret)
            self.voice = self.audio
            self.audio.launch()
            self.restart_audio = False
            self.last_status = None
        super().start_memory()

    def on(self):
        if self.sound_test_pending:
            return
        if self.audio.closed.is_set():
            self.show_error("audio_worker_failed")
            return
        self.audio.profile = self.quality_profile
        self.last_status = None
        self.sync_audio()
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
        if ok:
            self.pending_turn = True
        self.sync_audio()
        return ok

    def handle(self, source, kind, value):
        if isinstance(source, tuple) and source and source[0] == "audio":
            if (
                len(source) != 2
                or type(source[1]) is not int
                or source[1] != self.audio_generation
            ):
                return
            source = "audio"
        elif source == "audio":
            return  # Untagged/stale producer is never admitted.
        if source == "outputs":
            self.output_scanning = False
            if not self.closing:
                if kind == "ok":
                    self.show_outputs(value)
                else:
                    self.output_status.set(
                        "Устройства вывода недоступны. Нажмите «Обновить» при OFF."
                    )
            return
        if (
            isinstance(source, tuple)
            and source[0] == "memory"
            and source[1] != self.memory_generation
        ):
            return
        is_memory = (
            source == "memory" or isinstance(source, tuple) and source[0] == "memory"
        )
        if is_memory and kind == "answer":
            self.pending_turn = False
        if is_memory and kind == "turn_stage_metrics":
            self.write("Стадии диалога, мс: " + str(value))
            return
        if is_memory and kind == "turn_metrics":
            if isinstance(value, dict):
                self.write(
                    "Задержка диалога: "
                    + str(
                        {
                            key: value[key]
                            for key in ("source", "total_ms", "generation_ms")
                            if key in value
                        }
                    )
                )
            return
        if is_memory and kind == "speech_binding":
            self.binding = dict(value)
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
                if stage == "worker_ready":
                    self.audio_ready = True
                    self.last_status = None
                    self.sync_audio()
                if stage == "sound_test_done":
                    self.sound_test_pending = False
                    outcome = value.get("outcome")
                    self.say(
                        "Система",
                        {
                            "completed": (
                                "Тест звука: вывод завершён. "
                                "Проверьте звук выбранного устройства."
                            ),
                            "canceled": "Тест звука остановлен.",
                            "error": (
                                "Тест звука: ошибка синтеза или вывода. "
                                "Проверьте выбранное устройство."
                            ),
                        }.get(outcome, "Тест звука не завершён."),
                    )
                if stage == "speech_metrics":
                    self.write("Синтез речи, мс: " + str(value.get("synthesis_ms")))
                if stage == "recording_started":
                    self.write("PTT: запись начата.")
                    self.turn = None
                if stage == "recorded":
                    self.write("PTT: запись завершена; ожидаю распознавание.")
                if stage == "speech":
                    super().handle("memory", "speech", value.get("value"))
                elif stage == "dialogue":
                    self.admitted = value["utterance"]
                    self.send(value["text"])
                elif stage == "game_event":
                    # TASK-2: contextual reaction. Never preempt a pending
                    # player turn; dropped reactions are fine (cooldowns).
                    event, digest = value.get("event"), value.get("digest")
                    if (
                        isinstance(event, dict)
                        and isinstance(digest, list)
                        and not getattr(self, "pending_turn", False)
                        and self.admitted is None
                    ):
                        self.write("Событие: " + str(event.get("type")))
                        self.send(
                            "/react "
                            + json.dumps(
                                {
                                    "type": event.get("type"),
                                    "details": event.get("details") or {},
                                    "digest": digest,
                                },
                                ensure_ascii=True,
                            )
                        )
                elif stage == "route":
                    if value.get("route") in {"blocked", "rejected"}:
                        self.say(
                            "Система",
                            "Фраза не отправлена: "
                            + panel_status.refusal(value.get("reason"))
                            + ".",
                        )
                    self.write(
                        "Маршрут: "
                        + str(value.get("route"))
                        + " · "
                        + str(value.get("reason"))
                    )
                elif stage == "recognized":
                    self.stt_state = "ready"
                    self.write("Распознано (RU): " + str(value.get("text", "")))
                elif stage == "speech_error":
                    self.say("Система", dialogue_gui.error_message(value.get("reason")))
                elif stage == "output_error":
                    self.say(
                        "Система",
                        (
                            "Ошибка выбранного выхода звука. "
                            "При OFF проверьте устройство вывода."
                        ),
                    )
                    self.output_status.set(
                        "Ошибка вывода. Проверьте выбранное устройство при OFF."
                    )
                elif stage == "microphone_opened":
                    self.write(
                        "Микрофон открыт: "
                        + " ".join(value["microphone"]["name"].split())
                        + " · "
                        + value["microphone"]["hostapi"]
                    )
                elif stage == "output_opened":
                    self.output_status.set(
                        "Устройство вывода открыто: "
                        + " ".join(value["device"]["name"].split())
                        + " · "
                        + value["device"]["hostapi"]
                    )
                elif stage == "stt_load_error":
                    self.audio.stop()
                    self.stt_state = "stopping"
                    self.show_error("stt_model_unavailable")
                elif stage == "mic_off":
                    self.stt_state = "off"
                elif (
                    stage == "worker_error"
                    and value.get("reason") == "microphone_release_failed"
                ):
                    self.audio.shutdown()
                    self.stt_state = "stopping"
                    self.show_error("microphone_release_failed")
                elif stage in {"worker_error", "recording_error"}:
                    self.show_error(
                        "microphone_identity_mismatch"
                        if value.get("reason") == "microphone_identity_mismatch"
                        else "audio_worker_failed"
                        if stage == "worker_error"
                        else "stt_failed"
                    )
                elif stage in {
                    "sending",
                    "sent",
                    "accepted",
                    "mode_confirmed",
                    "target_confirmed",
                    "stance_confirmed",
                    "toggle_confirmed",
                    "unverified",
                    "observation_timeout",
                    "observation_error",
                    "stopped",
                    "not_sent",
                    "unknown",
                }:
                    labels = {
                        "sending": "Отправка",
                        "sent": "Отправлено",
                        "accepted": "Принято Bridge",
                        "stance_confirmed": "Подтверждение стойки озвучено",
                        "mode_confirmed": "Режим подтверждён",
                        "target_confirmed": "Цель Follow подтверждена",
                        "unverified": "Фактическое действие не проверено",
                        "observation_error": (
                            "Наблюдение недоступно; действие не проверено"
                        ),
                        "stopped": (
                            "Наблюдение остановлено; отправленная команда не отменена"
                        ),
                        "observation_timeout": (
                            "Окно наблюдения завершено; действие не проверено"
                        ),
                    }
                    label = labels.get(
                        stage,
                        "Команда не отправлена"
                        if stage == "not_sent"
                        else "Результат команды неизвестен",
                    )
                    if stage == "toggle_confirmed":
                        # Отмена режима подписана явно — это не отмена озвучки.
                        label = (
                            "Подтверждение отмены режима озвучено"
                            if value.get("mode_effect") == "cancelled"
                            else "Подтверждение режима озвучено"
                        )
                    self.say(
                        "Команды",
                        label
                        + " · "
                        + str(value.get("command", ""))
                        + " · "
                        + (
                            panel_status.refusal(value.get("reason"))
                            if value.get("reason")
                            else ""
                        ),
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
                self.last_status = None
                self.sync_audio()
                self.write(
                    "STT: готов к первой голосовой реплике; "
                    "текстовый ввод не требуется."
                )
            elif kind in {"warning", "stopped"}:
                self.audio_ready = False
                self.sound_test_pending = False
                self.stt_state = "off"
                if not self.closing and not self.restart_audio:
                    allowed = {
                        "microphone_identity_mismatch",
                        "output_device_unavailable",
                        "output_selection_required",
                        "invalid_output_selection",
                    }
                    self.show_error(
                        value
                        if isinstance(value, str) and value in allowed
                        else "audio_worker_failed"
                    )
            return
        # Preserve instance/conflict check while reusing the single owned process.
        super().handle(source, kind, value)
        if is_memory:
            self.sync_audio()

    def reconnect(self):
        if self.audio.closed.is_set() or self.speech_state == "error":
            self.restart_audio = True
            self.audio.shutdown(expected=True)
        self.audio.control({"type": "cancel"})
        self.binding = None
        super().reconnect()
        self.sync_audio()

    def close(self):
        super().close()
        if self.audio is not None:
            self.audio.shutdown(expected=True)


def main():
    original = dialogue_gui.Panel
    dialogue_gui.Panel = Panel
    try:
        return dialogue_gui.main()
    finally:
        dialogue_gui.Panel = original


if __name__ == "__main__":
    raise SystemExit(main())
