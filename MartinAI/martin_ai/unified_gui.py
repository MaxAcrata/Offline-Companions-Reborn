"""A12 opt-in unified GUI. Existing standalone launchers remain available."""

import json
import os
import threading
import time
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
from .launcher import bridge_credentials, state_root
from .state_policy import HomeError, read_json
from .state_store import STATE_NAME
from .unified_process import UnifiedProcess
from .voice_dialogue import LocalProcess


class Panel(dialogue_gui.Panel):
    panel_subtitle = (
        "A14 + Persona · раздельные профили памяти · голосовые игровые команды"
    )
    # Class-level defaults so minimal panels (and headless tests that bypass
    # __init__) keep the AUDIT-REREMEDIATION fences defined.
    capture_floor = None
    speech_turn = None
    speech_correlation = None
    react_correlation = None
    # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): capture generation of the reaction
    # request currently in flight, echoed with its delivery ack/nack.
    react_generation = None
    speech_generation = None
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
        # The card/humour/voice preferences are read before the base panel runs,
        # so the state root (and its one-time legacy import) must exist first.
        state_root(dialogue_gui.PROJECT)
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
        # AUDIT-FIX (F5/F2) reaction lifecycle fences:
        # pending_turn — an actual unfinished generation (set on the memory
        # child's thinking phase, cleared on its terminal answer/error);
        # react_turn — the turn id of an in-flight /react, so a PTT-started
        # turn makes the old react answer stale and it is never displayed;
        # voice_hold/voice_hold_at — a PTT recording is in progress (with an
        # expiry so a lost stage can never block reactions forever).
        self.pending_turn = False
        self.react_turn = None
        self.voice_hold = False
        self.voice_hold_at = 0.0
        # AUDIT-REREMEDIATION (R2): cancellation/admission epoch floor. It
        # only ever rises within one audio process (worker generations) and
        # resets when a new audio process reports ready. Events captured
        # before the last known cancellation (PTT, reconnect, rebind) are
        # permanently inadmissible even inside the 120 s age window.
        self.capture_floor = None
        # AUDIT-REREMEDIATION (R3): correlation token of the currently
        # displayed generation; speech may only ever be stamped with the
        # ORIGINATING turn, never relabeled with the newest one.
        self.speech_turn = None
        self.react_correlation = None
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
            legacy_path = dialogue_gui.PROJECT / STATE_NAME / "speech-settings.json"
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

    def send(self, text, *, reaction_event_id=None):
        if self.closing or self.restarting or self.mode != "dialogue":
            return False
        if self.admitted is not None:
            self.turn = self.admitted
        else:
            self.turn = uuid.uuid4().hex
            turn_frame = {"type": "turn", "turn": self.turn}
            if isinstance(reaction_event_id, str) and reaction_event_id:
                # REV2 (R2-1): explicit correlated ownership — the worker
                # spares this reaction's in-flight admission across the
                # establishment of its OWN speech turn.
                turn_frame["reaction_event_id"] = reaction_event_id
            self.audio.control(turn_frame)
        self.admitted = None
        ok = super().send(text)
        # AUDIT-FIX (F5): a successful send is NOT a pending generation.
        # Local commands answer locally (notice/speech_enabled) and errors
        # terminal; pending_turn now tracks the memory child's real
        # generation lifecycle (phase "thinking" -> answer/error/stopped).
        self.sync_audio()
        return ok

    # AUDIT-FIX (F2): while a PTT utterance is unresolved, queued reactions
    # stay blocked; the expiry keeps a lost terminal stage from blocking
    # reactions forever (F5 anti-pattern).
    PTT_HOLD_MAX_S = 30.0

    def game_event_decision(self, value):
        """Return (ok, reason) for forwarding one game_event frame.

        Full identity and freshness validation (AUDIT-FIX F2): the event must
        carry a complete identity that matches the CURRENT GUI binding, a
        parseable UTC timestamp within the documented age window, and the
        panel must be idle: no unfinished generation, no admitted player
        utterance, no unresolved PTT recording.
        """
        from martin_live.event_reactions import (
            MAX_EVENT_AGE_S,
            MAX_EVENT_FUTURE_SKEW_S,
            event_age_seconds,
        )

        event = value.get("event") if isinstance(value, dict) else None
        digest = value.get("digest") if isinstance(value, dict) else None
        if not isinstance(event, dict) or not isinstance(digest, list):
            return False, "malformed"
        event_id = event.get("event_id")
        event_type = event.get("type")
        if (
            not isinstance(event_id, str)
            or not 1 <= len(event_id) <= 64
            or not isinstance(event_type, str)
            or not event_type
            or not isinstance(event.get("details"), dict)
        ):
            return False, "invalid_identity"
        binding = self.binding
        if not isinstance(binding, dict):
            return False, "unbound"
        if (
            event.get("world_uid") != binding.get("world_uid")
            or str(event.get("session_epoch")) != str(binding.get("session_epoch"))
            or event.get("companion_id") != binding.get("companion_id")
        ):
            return False, "identity_mismatch"
        age = event_age_seconds(event.get("observed_at_utc"))
        if age is None:
            return False, "invalid_timestamp"
        if not -MAX_EVENT_FUTURE_SKEW_S <= age <= MAX_EVENT_AGE_S:
            return False, "expired"
        # AUDIT-REREMEDIATION (R2): the capture epoch is enforced, not
        # decorative. Missing/invalid provenance fails closed, and a frame
        # captured before the last known cancellation (PTT/reconnect/rebind)
        # stays invalid even inside the age window.
        generation = value.get("capture_generation")
        if type(generation) is not int or generation < 0:
            return False, "invalid_capture_generation"
        captured_age = event_age_seconds(value.get("captured_at_utc"))
        if captured_age is None or captured_age > age + MAX_EVENT_FUTURE_SKEW_S:
            return False, "invalid_capture_stamp"
        if self.capture_floor is not None and generation < self.capture_floor:
            return False, "stale_capture"
        self.capture_floor = (
            generation
            if self.capture_floor is None
            else max(self.capture_floor, generation)
        )
        if self.mode != "dialogue":
            return False, "busy"
        if self.pending_turn or self.admitted is not None:
            return False, "turn_pending"
        if self.voice_hold and time.monotonic() - self.voice_hold_at <= (
            self.PTT_HOLD_MAX_S
        ):
            return False, "ptt_active"
        return True, ""

    def resolve_game_event(
        self, event_id, capture_generation, *, outcome, delivered=None
    ):
        """AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): delivery boundary feedback.

        One ack per delivered reaction (the worker engine commits its sighting
        and cooldown exactly once). REV2 (R2-2): every negative resolution is
        TYPED — ``release`` (admission rejection / cancellation: no failed
        attempt is spent, the sighting stays retryable) or ``failed`` (genuine
        child/speech failure: counts against the bounded retry budget).
        GROUPS-01 (G1): an ack carries the final approved group's
        member/tier evidence (``delivered``) so only the DELIVERED
        representation is committed, never the event's full original set.
        """
        if not isinstance(event_id, str) or not event_id:
            return
        if outcome == "delivered":
            frame = {
                "type": "game_event_ack",
                "event_id": event_id,
                "capture_generation": capture_generation,
            }
            if isinstance(delivered, list):
                frame["delivered_members"] = delivered
        else:
            frame = {
                "type": "game_event_nack",
                "event_id": event_id,
                "capture_generation": capture_generation,
                "resolution": outcome,
            }
        self.audio.control(frame)

    def forward_game_event(self, value):
        ok, reason = self.game_event_decision(value)
        if not ok:
            self.write("Событие не передано: " + reason)
            event = value.get("event") if isinstance(value, dict) else None
            if isinstance(event, dict):
                # R2-2: admission rejection RELEASES (no failed attempt) —
                # a busy GUI must never exhaust the warning budget.
                self.resolve_game_event(
                    event.get("event_id"),
                    value.get("capture_generation"),
                    outcome="release",
                )
            return False
        event = value["event"]
        # AUDIT-FIX (F2): event identity rides with the digest into the
        # memory child, which revalidates it against its own snapshot.
        payload = {
            "type": event["type"],
            "details": event["details"],
            "digest": value["digest"],
            "event_id": event["event_id"],
            "observed_at_utc": event["observed_at_utc"],
            "world_uid": event["world_uid"],
            "session_epoch": event["session_epoch"],
            "companion_id": event["companion_id"],
            # AUDIT-REREMEDIATION (R2/R3): provenance and correlation ride
            # end to end; the child revalidates them and echoes the
            # correlation token back with its speech request.
            "capture_generation": value["capture_generation"],
            "captured_at_utc": value["captured_at_utc"],
            "correlation": event["event_id"],
        }
        rendered = value.get("rendered")
        if isinstance(rendered, str) and 1 <= len(rendered) <= 400:
            # Deterministic TARGET_ACQUIRED line: the child validates the
            # identity and echoes it without any model generation.
            payload["rendered"] = rendered
        self.write("Событие: " + str(event["type"]))
        if self.send(
            "/react " + json.dumps(payload, ensure_ascii=True, separators=(",", ":")),
            reaction_event_id=event["event_id"],
        ):
            # /react does start a generation: arm the fence immediately so
            # the send -> "thinking" window cannot queue a second reaction.
            self.react_turn = self.turn
            self.react_correlation = event["event_id"]
            self.react_generation = value.get("capture_generation")
            self.speech_turn = None
            self.speech_correlation = None
            self.pending_turn = True
            return True
        self.resolve_game_event(
            event.get("event_id"),
            value.get("capture_generation"),
            outcome="release",
        )
        return False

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
            # An answer is the terminal event of the running generation:
            # the fence drops regardless of which turn it belongs to; a
            # follow-up queued turn re-arms it via its "thinking" phase.
            self.pending_turn = False
            if self.react_turn is not None and self.react_turn != self.turn:
                # AUDIT-FIX (F2) + AUDIT-REREMEDIATION (R3): an answer to a
                # reaction whose turn was superseded is never shown, and the
                # dead marker also kills its later speech_request: obsolete
                # text can never acquire a newer turn's authorization.
                # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): canceled reaction ->
                # typed release, so the sighting is not consumed by an output
                # that never reached the user (and no failed attempt is
                # spent: the cancel was not a delivery failure).
                self.resolve_game_event(
                    self.react_correlation,
                    self.react_generation,
                    outcome="release",
                )
                self.react_turn = None
                self.react_correlation = None
                self.react_generation = None
                self.speech_turn = ""
                self.speech_correlation = None
                self.write("Реакция отменена: новый ввод.")
                return
            # AUDIT-REREMEDIATION (R3): freeze the ORIGINATING turn and the
            # correlation token for this generation's speech phase.
            self.speech_turn = (
                self.react_turn if self.react_turn is not None else self.turn
            )
            self.speech_correlation = self.react_correlation
            self.speech_generation = self.react_generation
            self.react_turn = None
            self.react_correlation = None
        if is_memory and kind == "phase" and value == "thinking":
            # AUDIT-FIX (F5): an actual unfinished generation starts here,
            # not at every local command submission.
            self.pending_turn = True
            self.speech_turn = None
            self.speech_correlation = None
        if is_memory and kind == "prompt":
            # AUDIT-FIX (F5): the child reached its next input boundary — no
            # generation can still be running, even if a local command
            # answered without ever producing an answer event.
            self.pending_turn = False
            self.speech_turn = None
            self.speech_correlation = None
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
        if is_memory and kind == "speech_outcome":
            # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): explicit terminal outcome
            # of one speak() call. Approved-but-not-spoken outcomes (speech
            # disabled / explicit skip) count as presentation delivery; every
            # rejection/cancellation resolves the reaction negatively so the
            # warning is never silently consumed.
            correlation = value.get("correlation")
            if not isinstance(correlation, str) or not correlation:
                return
            outcome = (
                "delivered"
                if value.get("result") in {"disabled", "skipped"}
                else "failed"
            )
            generation = (
                self.speech_generation
                if correlation == self.speech_correlation
                else None
            )
            self.resolve_game_event(
                correlation,
                generation,
                outcome=outcome,
                delivered=value.get("delivered"),
            )
            return
        if is_memory and kind == "speech_request":
            # AUDIT-REREMEDIATION (R3): the speech frame is validated
            # against the correlation token and stamped with the ORIGINATING
            # turn frozen at answer time. It is never relabeled with the
            # mutable current turn, so an obsolete reaction's text cannot
            # borrow a newer turn's authorization. A frame with no token
            # falls back to the current turn only when no answer of a newer
            # generation has been displayed and nothing superseded it
            # (legacy non-react producers).
            correlation = value.get("correlation")
            if correlation is not None and correlation != self.speech_correlation:
                self.write("Реплика не озвучена: устаревшая реакция.")
                # The stale reaction's output was rejected at the speech
                # boundary (F1): resolve it negatively, never as delivered.
                self.resolve_game_event(
                    correlation, value.get("capture_generation"), outcome="failed"
                )
                return
            turn = self.speech_turn if self.speech_turn is not None else self.turn
            generation = self.speech_generation
            self.speech_turn = None
            self.speech_correlation = None
            if not turn or value.get("session") != self.binding:
                self.resolve_game_event(correlation, generation, outcome="failed")
                return
            self.audio.control(
                {
                    "type": "speak",
                    "text": value["text"],
                    "turn": turn,
                    "session": self.binding,
                }
            )
            # F1: the outgoing speak frame IS the documented delivery
            # boundary; exactly one ack per reaction request. G1: the ack
            # carries the final approved group representation.
            self.resolve_game_event(
                correlation,
                generation,
                outcome="delivered",
                delivered=value.get("delivered"),
            )
            return
        if is_memory and kind in {"error", "stopped"}:
            # AUDIT-FIX (F5): terminal paths release the generation fence, so
            # an errored turn can never block reactions permanently.
            # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): a child error rejects the
            # reaction output — nack before the markers are cleared.
            self.resolve_game_event(
                self.react_correlation, self.react_generation, outcome="failed"
            )
            self.pending_turn = False
            self.react_turn = None
            self.react_correlation = None
            self.react_generation = None
            self.voice_hold = False
            self.speech_turn = ""
            self.speech_correlation = None
            self.audio.control({"type": "cancel"})
        if source == "audio":
            if kind == "voice":
                stage = value.get("stage")
                if stage == "worker_ready":
                    self.audio_ready = True
                    # AUDIT-REREMEDIATION (R2): a new audio process restarts
                    # its generation counter; the floor re-primes from its
                    # first provenance-carrying frame.
                    self.capture_floor = None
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
                    # AUDIT-FIX (F2): a queued game_event must not slip into
                    # generation while this PTT turn is unresolved.
                    self.voice_hold = True
                    self.voice_hold_at = time.monotonic()
                    # AUDIT-REREMEDIATION (R2): permanent invalidation —
                    # everything captured before this PTT epoch stays
                    # inadmissible even after the temporary hold clears.
                    generation = value.get("capture_generation")
                    if type(generation) is int and generation >= 0:
                        self.capture_floor = (
                            generation
                            if self.capture_floor is None
                            else max(self.capture_floor, generation)
                        )
                if stage == "capture_epoch":
                    # AUDIT-REREMEDIATION (R2): worker-side cancellation
                    # (reconnect, rebind, turn, cancel) advanced the epoch.
                    generation = value.get("capture_generation")
                    if type(generation) is int and generation >= 0:
                        self.capture_floor = (
                            generation
                            if self.capture_floor is None
                            else max(self.capture_floor, generation)
                        )
                if stage == "reaction_error":
                    # AUDIT-REREMEDIATION (R1): bounded reaction diagnostics.
                    self.write(
                        "Событийные реакции приостановлены: " + str(value.get("reason"))
                    )
                if stage == "recorded":
                    self.write("PTT: запись завершена; ожидаю распознавание.")
                if stage == "speech":
                    super().handle("memory", "speech", value.get("value"))
                elif stage == "dialogue":
                    self.admitted = value["utterance"]
                    self.voice_hold = False
                    self.send(value["text"])
                elif stage == "game_event":
                    # TASK-2: contextual reaction. AUDIT-FIX (F2/F5): full
                    # identity/freshness validation before forwarding; an
                    # event queued before a PTT start or a pending turn is
                    # dropped (cooldowns make drops harmless).
                    self.forward_game_event(value)
                elif stage == "route":
                    if value.get("route") != "dialogue_candidate":
                        # dialogue_candidate keeps the hold until the
                        # "dialogue" stage admits the utterance.
                        self.voice_hold = False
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
                    "recording_error",
                    "stt_quality",
                }:
                    if stage in {
                        "recognition_empty",
                        "recognition_failed",
                        "recording_error",
                    }:
                        self.voice_hold = False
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
        # AUDIT-FIX (F5): a reconnect is a generation boundary; stale
        # generation fences must not survive it.
        self.pending_turn = False
        self.react_turn = None
        self.voice_hold = False
        # AUDIT-REREMEDIATION (R3): speech correlation dies with the turn.
        self.react_correlation = None
        self.speech_turn = None
        self.speech_correlation = None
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
