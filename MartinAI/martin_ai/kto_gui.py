"""Separate KTO window: mock/dry learning cycles on top of the shipped pipeline.

The window is a *view*: every decision, artifact and record comes from
``kto_bridge`` → ``learning_kto06``. Disk and cycle work always happens in a
worker thread; the Tk thread only renders the results it receives back through
a queue. One window per panel, one cycle at a time.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import kto_bridge as bridge
from .state_policy import HomeError

TITLE = "Martin · KTO (mock / dry-run)"
BUSY_TEXT = "Выполняется…"


class KtoWindow(tk.Toplevel):
    """Mode-less KTO window owned by one panel."""

    def __init__(
        self,
        master,
        *,
        write=None,
        service=None,
        on_close=None,
        on_state=None,
        on_cycle_result=None,
    ):
        super().__init__(master)
        self.title(TITLE)
        self.minsize(720, 560)
        self.write = write or (lambda _text: None)
        self.service = service or bridge.KtoService()
        self.on_close = on_close
        self.on_state = on_state
        self.on_cycle_result = on_cycle_result
        self.results: queue.Queue = queue.Queue(maxsize=200)
        self.busy = False
        self.pending = 0
        self.error = ""
        self.summary = None
        self.enabled = True
        self.history_items = []
        self.protocol("WM_DELETE_WINDOW", self.close)
        try:
            self.enabled = bridge.load_enabled()
        except (HomeError, OSError) as error:
            self.error = _describe(error)
        self._build()
        self._notify_state()
        self.refresh()
        self.after(120, self.poll)

    # -- layout ------------------------------------------------------------
    def _build(self):
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        header = ttk.Frame(body)
        header.pack(fill="x")
        ttk.Label(
            header,
            text="KTO · обучение на оценках (mock / dry-run)",
            font=("Segoe UI", 14, "bold"),
        ).pack(side="left")
        self.enabled_var = tk.BooleanVar(value=self.enabled)
        self.enabled_check = ttk.Checkbutton(
            header,
            text="KTO включён",
            variable=self.enabled_var,
            command=self.toggle_enabled,
        )
        self.enabled_check.pack(side="right")
        ttk.Label(
            body,
            wraplength=780,
            text=(
                "Включение интерфейса ничего не запускает: нет фонового обучения, "
                "нет планировщика и нет активации кандидатов. Цикл стартует только "
                "по кнопке и остаётся mock/dry-run."
            ),
        ).pack(anchor="w", pady=(4, 6))

        status_box = ttk.LabelFrame(body, text="Состояние", padding=8)
        status_box.pack(fill="x")
        self.status_text = tk.Text(
            status_box, height=6, wrap="word", relief="flat", state="disabled"
        )
        self.status_text.pack(fill="x")
        actions = ttk.Frame(status_box)
        actions.pack(fill="x", pady=(6, 0))
        self.refresh_button = ttk.Button(actions, text="Обновить", command=self.refresh)
        self.refresh_button.pack(side="left")
        self.recover_button = ttk.Button(
            actions, text="Восстановить прерванный цикл", command=self.recover
        )
        self.recover_button.pack(side="left", padx=6)

        feedback_box = ttk.LabelFrame(body, text="Оценка вручную / импорт", padding=8)
        feedback_box.pack(fill="x", pady=(8, 0))
        self.fields = {}
        entries = (
            ("utterance_id", "Реплика (id)", ""),
            ("session_id", "Сессия", ""),
            ("biome", "Биом", ""),
            ("martin_health", "Здоровье Martin", ""),
            ("player_health", "Здоровье игрока", ""),
            ("original_prompt", "Вопрос", ""),
            ("assistant_response", "Ответ", ""),
            ("feedback_text", "Оценка словами", ""),
        )
        for row, (name, label, default) in enumerate(entries):
            ttk.Label(feedback_box, text=label + ":").grid(
                row=row, column=0, sticky="w", pady=1
            )
            entry = ttk.Entry(feedback_box, width=76)
            entry.insert(0, default)
            entry.grid(row=row, column=1, sticky="ew", pady=1)
            self.fields[name] = entry
        ttk.Label(feedback_box, text="Категория:").grid(
            row=len(entries), column=0, sticky="w", pady=1
        )
        self.categories = bridge.feedback_categories()
        self.category_combo = ttk.Combobox(
            feedback_box,
            state="readonly",
            width=42,
            values=[f"{value} · {text}" for value, text in self.categories],
        )
        if self.categories:
            self.category_combo.current(0)
        self.category_combo.grid(row=len(entries), column=1, sticky="w", pady=1)
        feedback_box.columnconfigure(1, weight=1)
        row = ttk.Frame(feedback_box)
        row.grid(row=len(entries) + 1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.submit_button = ttk.Button(
            row, text="Добавить оценку", command=self.submit_feedback
        )
        self.submit_button.pack(side="left")
        self.import_button = ttk.Button(
            row, text="Импорт файла…", command=self.import_feedback
        )
        self.import_button.pack(side="left", padx=6)

        cycle_box = ttk.LabelFrame(body, text="Цикл", padding=8)
        cycle_box.pack(fill="x", pady=(8, 0))
        ttk.Label(cycle_box, text="Сценарий обучения:").grid(
            row=0, column=0, sticky="w"
        )
        self.training_combo = ttk.Combobox(
            cycle_box,
            state="readonly",
            width=34,
            values=[
                f"{key} · {text}" for key, text in bridge.TRAINING_SCENARIOS.items()
            ],
        )
        self.training_combo.current(0)
        self.training_combo.grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(cycle_box, text="Сценарий оценки:").grid(row=1, column=0, sticky="w")
        self.evaluation_combo = ttk.Combobox(
            cycle_box,
            state="readonly",
            width=34,
            values=[
                f"{key} · {text}" for key, text in bridge.EVALUATION_SCENARIOS.items()
            ],
        )
        self.evaluation_combo.current(0)
        self.evaluation_combo.grid(row=1, column=1, sticky="w", padx=6)
        buttons = ttk.Frame(cycle_box)
        buttons.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.plan_button = ttk.Button(buttons, text="План", command=self.plan)
        self.plan_button.pack(side="left")
        self.run_button = ttk.Button(
            buttons, text="Запустить mock-цикл", command=self.run_cycle
        )
        self.run_button.pack(side="left", padx=6)
        self.cancel_button = ttk.Button(buttons, text="Отменить", command=self.cancel)
        self.cancel_button.pack(side="left")
        self.report_button = ttk.Button(
            buttons, text="Итог цикла", command=self.show_summary
        )
        self.report_button.pack(side="left", padx=6)

        history_box = ttk.LabelFrame(body, text="История и итог", padding=8)
        history_box.pack(fill="both", expand=True, pady=(8, 0))
        self.history_text = tk.Text(
            history_box, height=9, wrap="none", relief="flat", state="disabled"
        )
        self.history_text.pack(fill="both", expand=True)
        self.message = tk.StringVar(value="")
        ttk.Label(body, textvariable=self.message, wraplength=780).pack(
            anchor="w", pady=(6, 0)
        )

    # -- helpers -----------------------------------------------------------
    def _append(self, widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", text)
        widget.configure(state="disabled")

    def _say(self, text):
        self.message.set(text)

    def _log(self, text):
        """Summary lines also go to the application's existing log window."""
        self.write(text)

    def _scenario(self, combo, mapping, default):
        index = combo.current()
        keys = list(mapping)
        return keys[index] if 0 <= index < len(keys) else default

    def _category(self):
        index = self.category_combo.current()
        return self.categories[index][0] if 0 <= index < len(self.categories) else ""

    def _set_busy(self, busy):
        self.busy = busy
        for button in (
            self.refresh_button,
            self.plan_button,
            self.report_button,
            self.recover_button,
            self.submit_button,
            self.import_button,
        ):
            button.configure(state="disabled" if busy else "normal")
        # Cancel stays available on purpose: the only moment it is useful is while
        # a cycle is running (here or inherited from a window that was closed).
        self.cancel_button.configure(state="normal")
        self.run_button.configure(
            state="normal" if not busy and self.enabled_var.get() else "disabled"
        )
        if busy:
            self._say(BUSY_TEXT)

    def _background(self, work, *, on_done):
        """Run ``work`` off the Tk thread; ``on_done`` receives (ok, value)."""
        self.pending += 1

        def runner():
            try:
                value = work()
            except Exception as error:  # noqa: BLE001 - surfaced as a UI message
                try:
                    self.results.put_nowait(("error", _describe(error)))
                except queue.Full:
                    pass
                return
            try:
                self.results.put_nowait(("ok", (on_done, value)))
            except queue.Full:
                pass

        threading.Thread(target=runner, daemon=True).start()

    def _settle(self):
        """One queued operation finished: stay busy only while others are running."""
        self.pending = max(0, self.pending - 1)
        self._set_busy(self.pending > 0)

    def poll(self):
        try:
            while True:
                kind, payload = self.results.get_nowait()
                if kind == "ok":
                    callback, value = payload
                    self._settle()
                    callback(value)
                else:
                    self._settle()
                    self.error = payload
                    self._say("Ошибка: " + payload)
                    self._log("KTO · ошибка · " + payload)
        except queue.Empty:
            pass
        try:
            if self.winfo_exists():
                self.after(120, self.poll)
        except tk.TclError:  # window destroyed while the queue was drained
            return

    # -- actions -----------------------------------------------------------
    def _notify_state(self):
        if self.on_state is not None:
            try:
                self.on_state(bool(self.enabled_var.get()))
            except tk.TclError:
                pass

    def toggle_enabled(self):
        """Persist the explicit choice; toggling never starts or plans anything."""
        enabled = bool(self.enabled_var.get())
        try:
            bridge.save_enabled(enabled)
        except (HomeError, OSError) as error:
            self.enabled_var.set(not enabled)
            self._say("Не удалось сохранить выбор: " + _describe(error))
            return
        self.enabled = enabled
        self._notify_state()
        self._say(
            "KTO включён: доступен ручной mock-цикл."
            if enabled
            else "KTO выключен: запуск цикла недоступен, фоновых задач нет."
        )
        self._log("KTO · интерфейс " + ("включён" if enabled else "выключен"))
        self._set_busy(False)

    def refresh(self):
        if self.busy:
            return
        self._set_busy(True)
        self._background(self._load_state, on_done=self._show_state)

    def _load_state(self):
        status = self.service.status()
        history = self.service.history()
        return status, history

    def _show_state(self, payload):
        status, history = payload
        self.history_items = history
        self._append(self.status_text, _status_block(status, self.enabled))
        self._append(self.history_text, "\n".join(bridge.history_lines(history)))
        if history:
            self.summary = history[0]
        self._say("Состояние обновлено.")

    def plan(self):
        if self.busy:
            return
        self._set_busy(True)
        scenarios = self._scenarios()
        self._background(
            lambda: self.service.plan(**scenarios), on_done=self._show_plan
        )

    def _show_plan(self, plan):
        self._append(self.history_text, plan.text)
        self._say(
            "План получен: " + ("можно запускать" if plan.can_start else "есть блокеры")
        )

    def _scenarios(self):
        return {
            "training_scenario": self._scenario(
                self.training_combo, bridge.TRAINING_SCENARIOS, "success"
            ),
            "evaluation_scenario": self._scenario(
                self.evaluation_combo, bridge.EVALUATION_SCENARIOS, "quality_improved"
            ),
        }

    def run_cycle(self):
        if self.busy or not self.enabled_var.get():
            return
        scenarios = self._scenarios()
        self._set_busy(True)
        service = self.service
        on_cycle_result = self.on_cycle_result

        def run():
            result = service.run_cycle(enabled=True, **scenarios)
            if on_cycle_result is not None:
                on_cycle_result(result.line)
            return result

        self._background(run, on_done=self._show_run)

    def _show_run(self, result):
        if result.summary is not None:
            self.summary = result.summary
        if self.on_cycle_result is None:
            self._log(result.line)
        self._append(
            self.history_text,
            result.line
            + (
                "\n\nИтог: кандидат не активируется, активация не реализована."
                if result.started
                else ""
            ),
        )
        self._say(
            "Цикл завершён: " + (result.state or "-")
            if result.started
            else "Запуск отклонён: " + result.reason
        )
        self.refresh()

    def cancel(self):
        """Ask the pipeline to stop the active cycle, whoever started it."""
        self._background(self.service.cancel, on_done=self._show_cancel)

    def _show_cancel(self, cycle_id):
        self._say("Отмена запрошена для " + cycle_id + ".")
        self._log("KTO · отмена запрошена · " + cycle_id)

    def show_summary(self):
        if self.summary is None:
            self._say("Итога пока нет: цикл не запускался.")
            return
        summary = self.summary
        lines = [
            summary.line,
            "",
            "идентификатор : " + summary.cycle_id,
            "состояние     : " + summary.state,
            "принято       : " + _value(summary.accepted),
            "отклонено     : " + _value(summary.rejected),
            "mock-вердикт  : " + (summary.verdict or "-"),
            "причина       : " + (summary.reason or "-"),
            "отчёт         : " + (summary.report_path or "-"),
        ]
        self._append(self.history_text, "\n".join(lines))
        self._say("Итог показан.")

    def recover(self):
        if self.busy:
            return
        self._set_busy(True)
        self._background(self.service.recover, on_done=self._show_recover)

    def _show_recover(self, result):
        recovered = result.get("recovered") or []
        skipped = result.get("skipped") or []
        text = (
            f"Восстановлено циклов: {len(recovered)}; "
            f"оставлено без изменений: {len(skipped)}"
        )
        for item in recovered:
            text += "\n  " + str(item.get("cycle_id")) + " -> " + str(item.get("state"))
        for item in skipped:
            text += (
                "\n  "
                + str(item.get("cycle_id"))
                + " "
                + str(item.get("state"))
                + " ("
                + str(item.get("reason"))
                + ")"
            )
        self._append(self.history_text, text)
        self._say("Восстановление завершено.")
        self.refresh()

    def submit_feedback(self):
        values = {name: entry.get() for name, entry in self.fields.items()}
        values["feedback_category"] = self._category()
        if not values.get("feedback_text", "").strip():
            self._say("Добавьте текст оценки или выберите категорию.")
            values["feedback_text"] = self._category()
        self._set_busy(True)
        self._background(
            lambda: self.service.submit_feedback(values), on_done=self._show_feedback
        )

    def _show_feedback(self, result):
        self._say(
            "Оценка "
            + ("сохранена" if result["created"] else "уже была сохранена")
            + ": "
            + result["feedback_id"]
            + " · "
            + result["category"]
        )
        self._log(
            "KTO · оценка "
            + result["outcome"].lower()
            + " · "
            + result["feedback_id"]
            + " · "
            + result["validation_status"]
        )
        self.refresh()

    def import_feedback(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Файл оценок (JSON / JSONL)",
            filetypes=[("JSON", "*.json"), ("JSONL", "*.jsonl"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        self._set_busy(True)
        self._background(
            lambda: self.service.import_feedback(path), on_done=self._show_import
        )

    def _show_import(self, result):
        text = (
            f"Импорт: {result['total']} записей, новых {result['created']}, "
            f"уже было {result['already_present']}, отклонено {len(result['rejected'])}"
        )
        self._say(text)
        self._log("KTO · " + text)
        self.refresh()

    def close(self):
        self.busy = False
        if self.on_close is not None:
            self.on_close(self)
        self.destroy()


def _value(value):
    return "-" if value is None else str(value)


def _status_block(status, enabled):
    def flag(value):
        return "да" if value else "нет"

    scheduler = "включён" if status.get("scheduler_enabled") else "выключен"
    lines = [
        f"интерфейс KTO          : {'включён' if enabled else 'выключен'}",
        f"режим выполнения       : {status.get('execution_mode')}",
        f"обучение / оценка      : {status.get('training_backend')}"
        f" / {status.get('evaluation_backend')}",
        f"планировщик            : {scheduler}",
        f"автоактивация модели   : {flag(status.get('automatic_activation'))} "
        f"(запрещена)",
        f"оценок в базе          : {status.get('feedback_total')} "
        f"{status.get('feedback')}",
        f"снимков датасета       : {status.get('datasets')}",
        f"циклов                 : {status.get('cycles')} (последний: {_last(status)})",
    ]
    active = status.get("active_cycle")
    if active:
        lines.append(
            "активный цикл          : "
            f"{active.get('cycle_id')} {active.get('state')} "
            f"(владелец {active.get('owner_id') or '-'}, "
            f"аренда истекла: {active.get('lease_expired')})"
        )
    else:
        lines.append("активный цикл          : нет")
    lines.append("база                   : " + str(status.get("storage_path")))
    versions = status.get("registry") or []
    if versions:
        lines.append(
            "реестр версий          : "
            + ", ".join(f"{item['version']}={item['status']}" for item in versions)
        )
    return "\n".join(lines)


def _last(status):
    last = status.get("last_cycle")
    if not last:
        return "-"
    return f"{last.get('cycle_id')} {last.get('state')}"


def _describe(error):
    """One contract for every failure that reaches the window.

    ``HomeError`` (and therefore ``KtoError``) carries a stable code as its first
    argument and, optionally, a user-safe detail as the second. Anything else
    falls back to its own text.
    """
    if isinstance(error, HomeError):
        arguments = getattr(error, "args", ())
        code = str(arguments[0]) if arguments else str(error)
        detail = str(arguments[1]) if len(arguments) > 1 else ""
        return code_message(code, detail)
    return str(error)


def code_message(code, detail=""):
    """User-facing text for an adapter error code (no secrets, no prompts)."""
    messages = {
        "kto_pipeline_missing": (
            "Пакет обучения learning_kto06 не найден рядом с MartinAI. "
            "Окно KTO работает только в рабочей копии проекта."
        ),
        "kto_dependency_missing": (
            "Для KTO не хватает зависимости Python (например PyYAML). "
            "Установите её в окружение GUI; автоматической установки нет."
        ),
        "kto_invalid_settings": (
            "Файл настроек KTO повреждён. Выбор интерфейса не изменён."
        ),
        "invalid_json": "Файл настроек KTO повреждён. Выбор интерфейса не изменён.",
        "invalid_engine_settings": (
            "Файл настроек движка повреждён; значения не изменены."
        ),
        "kto_invalid_input": "Проверьте поля оценки: "
        + (detail or "значения не приняты."),
        "kto_config_error": "Конфигурация обучения отклонена: " + (detail or "-"),
        "kto_storage_error": "База обучения недоступна: " + (detail or "-"),
        "kto_cycle_error": "Цикл не выполнен: " + (detail or "-"),
        "kto_no_active_cycle": (
            "Нет активного цикла для отмены: цикл уже завершён или не начинался."
        ),
        "kto_disabled_by_user": "KTO выключен переключателем: цикл не запускается.",
    }
    return messages.get(code, "KTO: " + (detail or code))


def open_window(master, *, write=None, service=None, on_close=None):
    """Create the window (kept for tests and for panels without Tk state)."""
    return KtoWindow(master, write=write, service=service, on_close=on_close)


def summary_line_for(path: Path) -> str:
    """Read a saved cycle summary without opening the pipeline."""
    stored = bridge.read_summary(Path(path))
    if stored is None:
        return ""
    return bridge.CycleSummary(
        cycle_id=str(stored.get("cycle_id")),
        state=str(stored.get("state")),
        created_at=str(stored.get("created_at") or ""),
        accepted=stored.get("accepted"),
        rejected=stored.get("rejected"),
        verdict=str(stored.get("verdict") or "-"),
        reason=str(stored.get("reason") or ""),
        report_path=stored.get("report_path"),
    ).line
