"""KTO window end to end: real Tk widgets, the real pipeline, synthetic feedback.

The other KTO test module drives the window with fakes. This one presses the
actual buttons: the manual feedback form, "Запустить mock-цикл", "Отменить",
"Обновить" and "Итог цикла", and reads the result from the panel's own log
window (``Panel.write`` → ``Panel.append``) and from the KTO history after a
restart. Every cycle here is a mock/dry run on synthetic records.
"""

from __future__ import annotations

import gc
import threading
import time
import tkinter as tk
from pathlib import Path

import pytest

from martin_ai import dialogue_gui, kto_gui
from martin_ai import kto_bridge as bridge

#: Two synthetic records that differ in content, so the validator keeps both.
RECORDS = (
    ("u-1", "POSITIVE", "Что видно вокруг?", "Луга. Тихо."),
    ("u-2", "NEGATIVE", "Кто там в кустах?", "Никого не вижу."),
)
PROMPTS = tuple((prompt, answer) for _, _, prompt, answer in RECORDS)


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError:  # pragma: no cover - a display-less runner
        pytest.skip("Tk is not available in this environment")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture(autouse=True)
def quiet_gui_settings(monkeypatch):
    """Never read or write the real project's KTO switch from a test."""
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    monkeypatch.setattr(kto_gui.bridge, "save_enabled", lambda *_args: None)


@pytest.fixture(autouse=True)
def collect_widgets():
    """Free Tk variables on this thread, not inside a finishing worker thread."""
    yield
    gc.collect()


@pytest.fixture
def workspace(tmp_path):
    storage = tmp_path / "learning"
    storage.mkdir()
    return tmp_path, storage


class DiagnosticsLog:
    """The panel's existing log window, without building the whole panel."""

    secret = None

    def __init__(self, widget):
        self.log = widget
        self.lines = []

    def append(self, widget, text):
        dialogue_gui.Panel.append(self, widget, text)

    def write(self, text):
        dialogue_gui.Panel.write(self, text)
        self.lines.append(str(text))

    def text(self):
        return self.log.get("1.0", "end")


class GateTrainingBackend:
    """A training backend that waits, so cancel and parallel start are testable."""

    name = "gate"

    def __init__(self, config, shared):
        from martin_learning.backends.base import TrainingResult
        from martin_learning.backends.mock_training import MockTrainingBackend
        from martin_learning.schemas import isoformat, utc_now

        self.inner = MockTrainingBackend(config)
        self.shared = shared
        self._TrainingResult = TrainingResult
        self._isoformat, self._utc_now = isoformat, utc_now

    def check_requirements(self):
        return self.inner.check_requirements()

    def prepare(self, dataset, config=None):
        return self.inner.prepare(dataset, config)

    def train(self, job):
        self.shared["runs"] = self.shared.get("runs", 0) + 1
        self.shared["started"].set()
        self.shared["gate"].wait(60)
        if self.shared["cancel"]:
            stamp = self._isoformat(self._utc_now())
            return self._TrainingResult(
                job_id=job.job_id,
                status="CANCELLED",
                is_mock=True,
                loadable=False,
                error_code="CANCELLED",
                started_at=stamp,
                finished_at=stamp,
                notes="cancelled by the operator",
            )
        return self.inner.train(job)

    def get_status(self):
        return self.inner.get_status()

    def cancel(self):
        self.shared["cancel"] = True
        self.shared["gate"].set()
        return True


def gated_service(workspace, shared):
    project, storage = workspace
    modules = bridge.pipeline()

    def factory(config):
        return (
            GateTrainingBackend(config, shared),
            modules.MockEvaluationBackend(config),
        )

    return bridge.KtoService(
        project=project,
        config_path=project / "learning.gui.yaml",
        storage_root=storage,
        backend_factory=factory,
    )


def pump(root, predicate, timeout=45.0):
    """Drive the Tk event loop until ``predicate`` holds (the window polls itself)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return True
        time.sleep(0.01)
    return False


def open_window(root, workspace, sink, service=None, *, on_cycle_result=None):
    project, storage = workspace
    window = kto_gui.KtoWindow(
        root,
        write=sink.write,
        on_cycle_result=on_cycle_result,
        service=service
        or bridge.KtoService(
            project=project,
            config_path=project / "learning.gui.yaml",
            storage_root=storage,
        ),
    )
    window.withdraw()
    return window


def ready(root, window):
    return pump(root, lambda: "mock" in window.status_text.get("1.0", "end"))


def press(root, button, name):
    """Press a real button once it is usable (the window disables it while busy)."""
    assert pump(root, lambda: str(button.cget("state")) == "normal"), (
        name + " stayed disabled"
    )
    button.invoke()


def settle(root, window, timeout=15.0):
    """Let every background operation finish before the window is destroyed."""
    assert pump(root, lambda: window.pending == 0, timeout), "work did not settle"
    root.update()


def submit_feedback(window, root, sink, utterance_id, category, prompt, answer):
    """Fill the real form and press "Добавить оценку"."""
    assert pump(root, lambda: str(window.submit_button.cget("state")) == "normal"), (
        "the form button stayed disabled"
    )
    values = {
        "utterance_id": utterance_id,
        "session_id": "s-1",
        "biome": "Meadows",
        "martin_health": "95",
        "player_health": "92",
        "original_prompt": prompt,
        "assistant_response": answer,
        "feedback_text": "Оценка " + utterance_id,
    }
    for name, value in values.items():
        entry = window.fields[name]
        entry.delete(0, "end")
        entry.insert(0, value)
    window.category_combo.current(
        [value for value, _ in window.categories].index(category)
    )
    before = sink.text().count("KTO · оценка created")
    window.submit_button.invoke()
    assert pump(
        root, lambda: sink.text().count("KTO · оценка created") == before + 1
    ), sink.text()


def seed_two_records(window, root, sink):
    for utterance_id, category, prompt, answer in RECORDS:
        submit_feedback(window, root, sink, utterance_id, category, prompt, answer)


def first_cycle_line(sink):
    return next(line for line in sink.lines if line.startswith("KTO · cyc-"))


def test_manual_mock_cycle_logs_into_diagnostics_with_a_report(tk_root, workspace):
    sink = DiagnosticsLog(tk.Text(tk_root))
    window = open_window(tk_root, workspace, sink)
    try:
        assert ready(tk_root, window)
        assert window.enabled_var.get() is True
        assert str(window.run_button.cget("state")) == "normal"

        seed_two_records(window, tk_root, sink)
        press(tk_root, window.run_button, "run")
        assert pump(
            tk_root, lambda: any(line.startswith("KTO · cyc-") for line in sink.lines)
        ), sink.text()

        line = first_cycle_line(sink)
        assert " COMPLETED " in line
        assert "принято 2 / отклонено 0" in line
        assert "mock: QUALITY_IMPROVED" in line
        summary = window.summary
        assert summary is not None and summary.state == "COMPLETED"
        assert Path(summary.report_path).is_file()
        assert Path(summary.report_path).name == "cycle_report.md"
        assert "отчёт: " + summary.report_path in line

        # The main log window never receives prompts or answers.
        for prompt, answer in PROMPTS:
            assert prompt not in sink.text()
            assert answer not in sink.text()
        assert "u-1" not in line

        press(tk_root, window.report_button, "report")
        text = window.history_text.get("1.0", "end")
        assert "идентификатор : " + summary.cycle_id in text
        assert "принято       : 2" in text
        assert "отклонено     : 0" in text
    finally:
        settle(tk_root, window)
        window.close()


def test_failed_cycle_reports_the_pipeline_reason(tk_root, workspace):
    sink = DiagnosticsLog(tk.Text(tk_root))
    window = open_window(tk_root, workspace, sink)
    try:
        assert ready(tk_root, window)
        seed_two_records(window, tk_root, sink)
        window.training_combo.current(list(bridge.TRAINING_SCENARIOS).index("oom"))
        press(tk_root, window.run_button, "run")
        assert pump(
            tk_root,
            lambda: any("TRAINING_FAILED:CUDA_OOM" in line for line in sink.lines),
        ), sink.text()
        line = first_cycle_line(sink)
        assert " FAILED " in line
        assert "причина: TRAINING_FAILED:CUDA_OOM" in line
        assert Path(window.summary.report_path).is_file()
    finally:
        settle(tk_root, window)
        window.close()


def test_second_start_is_refused_and_cancel_is_logged(tk_root, workspace):
    shared = {"cancel": False, "gate": threading.Event(), "started": threading.Event()}
    sink = DiagnosticsLog(tk.Text(tk_root))
    window = open_window(tk_root, workspace, sink, gated_service(workspace, shared))
    try:
        assert ready(tk_root, window)
        seed_two_records(window, tk_root, sink)
        press(tk_root, window.run_button, "run")
        assert shared["started"].wait(45) is True
        assert pump(tk_root, lambda: str(window.run_button.cget("state")) == "disabled")
        window.run_button.invoke()  # a disabled button must not start a second run
        assert pump(tk_root, lambda: str(window.run_button.cget("state")) == "disabled")
        assert shared.get("runs") == 1

        press(tk_root, window.cancel_button, "cancel")
        assert pump(
            tk_root, lambda: any("отмена запрошена" in line for line in sink.lines)
        )
        assert pump(
            tk_root,
            lambda: any("TRAINING_CANCELLED:CANCELLED" in line for line in sink.lines),
        ), sink.text()
        summary = window.summary
        assert summary.state == "FAILED"
        assert summary.reason == "TRAINING_CANCELLED:CANCELLED"
        assert Path(summary.report_path).is_file()
        assert shared.get("runs") == 1
    finally:
        shared["gate"].set()
        settle(tk_root, window)
        window.close()


def test_cancel_from_a_reopened_window_finishes_the_inherited_cycle(tk_root, workspace):
    """A cycle that outlives its window is still cancellable and stays in history."""
    _, storage = workspace
    shared = {"cancel": False, "gate": threading.Event(), "started": threading.Event()}
    first_sink = DiagnosticsLog(tk.Text(tk_root))
    first = open_window(
        tk_root, workspace, first_sink, gated_service(workspace, shared)
    )
    assert ready(tk_root, first)
    seed_two_records(first, tk_root, first_sink)
    press(tk_root, first.run_button, "run")
    assert shared["started"].wait(45) is True
    first.close()

    second_sink = DiagnosticsLog(tk.Text(tk_root))
    second = open_window(
        tk_root, workspace, second_sink, gated_service(workspace, shared)
    )
    try:
        assert ready(tk_root, second)
        text = second.status_text.get("1.0", "end")
        assert "активный цикл          : cyc-" in text
        press(tk_root, second.cancel_button, "cancel")
        assert pump(
            tk_root,
            lambda: any("отмена запрошена" in line for line in second_sink.lines),
        )

        summaries = lambda: sorted(  # noqa: E731 - a one-line probe
            (storage / "cycles").glob("*/kto_gui_summary.json")
        )
        assert pump(tk_root, lambda: bool(summaries())), second_sink.text()
        assert pump(
            tk_root,
            lambda: any(
                "TRAINING_CANCELLED:CANCELLED" in path.read_text(encoding="utf-8")
                for path in summaries()
            ),
        )
        press(tk_root, second.refresh_button, "refresh")
        assert pump(
            tk_root,
            lambda: (
                "TRAINING_CANCELLED:CANCELLED" in second.history_text.get("1.0", "end")
            ),
        ), second.history_text.get("1.0", "end")
        assert "FAILED" in second.history_text.get("1.0", "end")
    finally:
        shared["gate"].set()
        settle(tk_root, second)
        second.close()


def test_cycle_result_reaches_panel_after_kto_window_closes(tk_root, workspace):
    import queue

    _, storage = workspace
    shared = {"cancel": False, "gate": threading.Event(), "started": threading.Event()}
    sink = DiagnosticsLog(tk.Text(tk_root))
    panel = dialogue_gui.Panel.__new__(dialogue_gui.Panel)
    panel.closing = False
    panel.write = sink.write
    panel.events = queue.Queue()
    window = open_window(
        tk_root,
        workspace,
        sink,
        gated_service(workspace, shared),
        on_cycle_result=panel.kto_cycle_result,
    )

    assert ready(tk_root, window)
    seed_two_records(window, tk_root, sink)
    press(tk_root, window.run_button, "run")
    try:
        assert shared["started"].wait(5)
        window.close()
    finally:
        shared["gate"].set()

    event = panel.events.get(timeout=10)
    panel.handle(*event)
    assert " COMPLETED " in first_cycle_line(sink)
    assert list((storage / "cycles").glob("*/kto_gui_summary.json"))

    reopened = open_window(
        tk_root, workspace, sink, on_cycle_result=panel.kto_cycle_result
    )
    try:
        assert ready(tk_root, reopened)
        assert "COMPLETED" in reopened.history_text.get("1.0", "end")
        assert sum(line.startswith("KTO · cyc-") for line in sink.lines) == 1
        assert panel.events.empty()
    finally:
        reopened.close()
