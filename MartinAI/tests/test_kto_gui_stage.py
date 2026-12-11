"""KTO window + bridge: mock cycles on synthetic data, no real pipeline state."""

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import kto_bridge as bridge
from martin_ai import kto_gui
from martin_ai.chasm_memory_policy import HomeError


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "learning"
    root.mkdir()
    return tmp_path, root


def service(workspace, **kwargs):
    project, root = workspace
    return bridge.KtoService(
        project=project,
        config_path=project / "learning.gui.yaml",
        storage_root=root,
        **kwargs,
    )


def feedback(**changes):
    values = {
        "utterance_id": "u-1",
        "session_id": "s-1",
        "biome": "Meadows",
        "martin_health": "95",
        "player_health": "92",
        "original_prompt": "Что видно вокруг?",
        "assistant_response": "Луга. Тихо.",
        "feedback_text": "Хороший пример",
        "feedback_category": "POSITIVE",
    }
    values.update(changes)
    return values


def seed_feedback(kto):
    assert kto.submit_feedback(feedback())["created"] is True
    assert (
        kto.submit_feedback(
            feedback(
                utterance_id="u-2",
                original_prompt="Кто там в кустах?",
                assistant_response="Никого не вижу.",
                feedback_text="Неверно описал обстановку",
                feedback_category="NEGATIVE",
            )
        )["created"]
        is True
    )


# -- settings --------------------------------------------------------------
def test_first_run_enables_kto_without_writing_a_settings_file(workspace):
    project, _ = workspace
    assert bridge.load_enabled(project) is True
    assert not bridge.settings_path(project).exists()


def test_explicit_choice_is_persisted_and_a_broken_file_is_reported(workspace):
    project, _ = workspace
    bridge.save_enabled(False, project)
    assert bridge.load_enabled(project) is False
    bridge.save_enabled(True, project)
    assert bridge.load_enabled(project) is True
    path = bridge.settings_path(project)
    path.write_text(
        json.dumps({"schema_version": 1, "enabled": "yes"}), encoding="utf-8"
    )
    with pytest.raises(HomeError):
        bridge.load_enabled(project)


# -- configuration ---------------------------------------------------------
def test_broken_settings_file_is_reported_as_safe_text_without_the_path(workspace):
    project, _ = workspace
    bridge.save_enabled(True, project)
    bridge.settings_path(project).write_text(
        json.dumps({"schema_version": 1, "enabled": "yes"}), encoding="utf-8"
    )
    with pytest.raises(HomeError) as error:
        bridge.load_enabled(project)
    text = kto_gui._describe(error.value)
    assert "повреждён" in text
    assert str(project) not in text


def test_every_bridge_error_is_a_home_error_with_a_stable_code(workspace):
    project, root = workspace
    kto = service(workspace)
    calls = (
        (
            lambda: bridge.write_gui_config(
                training_scenario="live",
                config_path=project / "learning.gui.yaml",
                storage_root=root,
            ),
            "kto_invalid_input",
        ),
        (
            lambda: kto.submit_feedback(feedback(martin_health="много")),
            "kto_invalid_input",
        ),
        (
            lambda: kto.run_cycle(
                training_scenario="success",
                evaluation_scenario="quality_improved",
                enabled=False,
            ),
            "kto_disabled_by_user",
        ),
    )
    for call, code in calls:
        with pytest.raises(HomeError) as error:
            call()
        assert str(error.value) == code
        # The window's own renderer knows every code the bridge raises.
        assert not kto_gui._describe(error.value).startswith("KTO: ")


def test_derived_config_keeps_every_guardrail_and_the_single_database(workspace):
    project, root = workspace

    path = bridge.write_gui_config(
        config_path=project / "learning.gui.yaml", storage_root=root
    )
    modules = bridge.pipeline()
    config = modules.load_config(path)
    assert config.enabled is True
    assert config.execution_mode == "dry_run"
    assert config.training.backend == "mock"
    assert config.evaluation.backend == "mock"
    assert config.deployment.automatic_activation is False
    assert config.scheduler.enabled is False
    assert config.storage_path == root / "learning.sqlite3"
    shipped = modules.load_config(bridge.SHIPPED_CONFIG)
    assert shipped.enabled is False
    assert shipped.scheduler.enabled is False


def test_derived_config_rejects_unknown_mock_scenarios(workspace):
    project, root = workspace
    with pytest.raises(HomeError):
        bridge.write_gui_config(
            training_scenario="live",
            config_path=project / "learning.gui.yaml",
            storage_root=root,
        )


# -- feedback --------------------------------------------------------------
def test_manual_feedback_uses_the_current_contract(workspace):
    kto = service(workspace)
    result = kto.submit_feedback(feedback(model_version="", adapter_version=""))
    assert result["created"] is True
    assert result["category"] == "POSITIVE"
    assert result["validation_status"] == "PENDING"
    assert kto.submit_feedback(feedback())["created"] is False


def test_incomplete_manual_feedback_is_refused_with_a_code(workspace):
    kto = service(workspace)
    with pytest.raises(HomeError):
        kto.submit_feedback(feedback(martin_health="много"))
    with pytest.raises(HomeError):
        kto.submit_feedback(feedback(original_prompt=""))


def test_import_reads_a_synthetic_jsonl_file(workspace, tmp_path):
    kto = service(workspace)
    batch = tmp_path / "batch.jsonl"
    batch.write_text(
        "\n".join(
            json.dumps(
                {
                    "utterance_id": f"import-{index}",
                    "session_id": "s-2",
                    "model_version": "Qwen3.5-4B",
                    "adapter_version": "martin-v1.0",
                    "original_prompt": f"Вопрос импорта {index}",
                    "assistant_response": f"Ответ импорта {index}",
                    "game_context": {
                        "biome": "Swamp",
                        "martin_health": 70 + index,
                        "player_health": 80,
                    },
                    "feedback_text": "Хороший пример",
                    "feedback_category": "POSITIVE",
                }
            )
            for index in range(2)
        ),
        encoding="utf-8",
    )
    summary = kto.import_feedback(batch)
    assert summary == {
        "path": str(batch),
        "total": 2,
        "created": 2,
        "already_present": 0,
        "rejected": [],
    }


# -- cycles ----------------------------------------------------------------
def test_status_reports_the_interface_and_the_pipeline(workspace):
    kto = service(workspace)
    status = kto.status()
    assert status["enabled_by_user"] is True
    assert status["execution_mode"] == "dry_run"
    assert status["training_backend"] == "mock"
    assert status["evaluation_backend"] == "mock"
    assert status["scheduler_enabled"] is False
    assert status["automatic_activation"] is False
    assert status["cycles"] == 0
    assert status["active_cycle"] is None


def test_successful_mock_cycle_summary_and_report(workspace):
    kto = service(workspace)
    seed_feedback(kto)
    plan = kto.plan(training_scenario="success", evaluation_scenario="quality_improved")
    assert plan.can_start is True
    result = kto.run_cycle(
        training_scenario="success", evaluation_scenario="quality_improved"
    )
    assert result.started is True
    summary = result.summary
    assert summary.state == "COMPLETED"
    assert summary.accepted == 2
    assert summary.rejected == 0
    assert summary.verdict == "QUALITY_IMPROVED"
    assert Path(summary.report_path).is_file()
    assert Path(summary.report_path).name == "cycle_report.md"
    line = result.line
    assert line.startswith("KTO · " + summary.cycle_id + " · COMPLETED")
    assert "принято 2 / отклонено 0" in line
    assert "отчёт: " in line
    # No prompt/answer text may reach the log line.
    assert "Луга" not in line and "Мартин" not in line
    sidecar = Path(summary.report_path).parent / "kto_gui_summary.json"
    assert sidecar.is_file()


def test_failed_mock_cycle_reports_the_pipeline_reason(workspace):
    kto = service(workspace)
    seed_feedback(kto)
    result = kto.run_cycle(
        training_scenario="oom", evaluation_scenario="quality_improved"
    )
    assert result.started is True
    assert result.summary.state == "FAILED"
    assert result.summary.reason.startswith("TRAINING_FAILED:CUDA_OOM")
    assert "причина: TRAINING_FAILED:CUDA_OOM" in result.line
    assert Path(result.summary.report_path).is_file()


def test_degraded_evaluation_rejects_the_candidate(workspace):
    kto = service(workspace)
    seed_feedback(kto)
    result = kto.run_cycle(
        training_scenario="success", evaluation_scenario="quality_degraded"
    )
    assert result.summary.state == "REJECTED"
    assert result.summary.verdict == "QUALITY_DEGRADED"
    assert result.summary.candidate_version is not None


class GateBackend:
    """Training backend that waits, so a cancel can land mid-cycle."""

    #: Part of the backend protocol: the orchestrator records it on every job.
    name = "gate"

    def __init__(self, config, shared):
        bridge.pipeline()
        from martin_learning.backends.base import TrainingResult
        from martin_learning.backends.mock_training import MockTrainingBackend
        from martin_learning.schemas import isoformat, utc_now

        self.inner = MockTrainingBackend(config)
        self.shared, self.config = shared, config
        self._TrainingResult = TrainingResult
        self._isoformat, self._utc_now = isoformat, utc_now

    def check_requirements(self):
        return self.inner.check_requirements()

    def prepare(self, dataset, config=None):
        return self.inner.prepare(dataset, config)

    def train(self, job):
        self.shared["started"].set()
        self.shared["gate"].wait(20)
        if self.shared["cancel"]:
            return self._TrainingResult(
                job_id=job.job_id,
                status="CANCELLED",
                is_mock=True,
                loadable=False,
                error_code="CANCELLED",
                started_at=self._isoformat(self._utc_now()),
                finished_at=self._isoformat(self._utc_now()),
                notes="cancelled by the operator",
            )
        return self.inner.train(job)

    def get_status(self):
        return self.inner.get_status()

    def cancel(self):
        self.shared["cancel"] = True
        self.shared["gate"].set()
        return True


def test_cancelled_cycle_is_summarised_and_logged(workspace):
    shared = {"cancel": False, "gate": threading.Event(), "started": threading.Event()}
    modules = bridge.pipeline()

    def factory(config):
        return GateBackend(config, shared), modules.MockEvaluationBackend(config)

    kto = service(workspace, backend_factory=factory)
    seed_feedback(kto)
    outcome = {}

    def run():
        outcome["result"] = kto.run_cycle(
            training_scenario="success", evaluation_scenario="quality_improved"
        )

    worker = threading.Thread(target=run)
    worker.start()
    assert shared["started"].wait(20) is True
    assert kto.cancel()
    worker.join(30)
    assert not worker.is_alive()
    result = outcome["result"]
    assert result.summary.state == "FAILED"
    assert result.summary.reason == "TRAINING_CANCELLED:CANCELLED"
    assert "CANCELLED" in result.line


def test_cycle_is_refused_while_kto_is_switched_off(workspace):
    kto = service(workspace)
    seed_feedback(kto)
    with pytest.raises(HomeError) as error:
        kto.run_cycle(
            training_scenario="success",
            evaluation_scenario="quality_improved",
            enabled=False,
        )
    assert str(error.value) == "kto_disabled_by_user"
    assert kto.history() == []


def test_repeat_run_without_new_samples_is_refused(workspace):
    kto = service(workspace)
    seed_feedback(kto)
    first = kto.run_cycle(
        training_scenario="success", evaluation_scenario="quality_improved"
    )
    assert first.started is True
    second = kto.run_cycle(
        training_scenario="success", evaluation_scenario="quality_improved"
    )
    assert second.started is False
    assert second.summary is None
    assert "no new samples" in second.reason
    assert second.line.startswith("KTO · запуск отклонён · причина: ")


def test_history_restores_the_saved_summary_after_a_restart(workspace):
    first = service(workspace)
    seed_feedback(first)
    live = first.run_cycle(
        training_scenario="success", evaluation_scenario="quality_improved"
    )
    restored = service(workspace).history()
    assert len(restored) == 1
    assert restored[0].cycle_id == live.summary.cycle_id
    assert restored[0].line == live.line
    assert restored[0].accepted == live.summary.accepted
    assert restored[0].rejected == live.summary.rejected
    assert restored[0].report_path == live.summary.report_path


# -- window ----------------------------------------------------------------
class FakeService:
    def __init__(self, *, status=None, history=(), result=None, error=None):
        self.status_value = status or {
            "enabled_by_user": True,
            "execution_mode": "dry_run",
            "training_backend": "mock",
            "evaluation_backend": "mock",
            "scheduler_enabled": False,
            "automatic_activation": False,
            "feedback_total": 3,
            "feedback": {"valid": 3},
            "datasets": 1,
            "cycles": 1,
            "active_cycle": None,
            "last_cycle": {"cycle_id": "cyc-1", "state": "COMPLETED"},
            "registry": [{"version": "Martin-v1.0", "status": "ACTIVE"}],
            "storage_path": "memory.sqlite3",
        }
        self.history_value = list(history)
        self.result = result
        self.error = error
        self.calls = []

    def status(self):
        self.calls.append("status")
        if self.error is not None:
            raise self.error
        return self.status_value

    def history(self, limit=12):
        self.calls.append("history")
        return self.history_value

    def plan(self, **_kwargs):
        self.calls.append("plan")
        return bridge.PlanView(
            can_start=True,
            blockers=(),
            notes=(),
            availability={"new_samples": 2, "positive": 1, "negative": 1},
            active_cycle=None,
            trigger="MANUAL",
        )

    def run_cycle(self, **kwargs):
        self.calls.append("run_cycle")
        return self.result

    def cancel(self):
        self.calls.append("cancel")
        return "cyc-1"

    def recover(self, **_kwargs):
        self.calls.append("recover")
        return {"recovered": [], "skipped": []}

    def submit_feedback(self, values):
        self.calls.append("submit_feedback")
        return {
            "feedback_id": "fb-1",
            "created": True,
            "outcome": "CREATED",
            "validation_status": "PENDING",
            "category": values.get("feedback_category") or "POSITIVE",
        }

    def import_feedback(self, path):
        self.calls.append("import_feedback")
        return {
            "path": str(path),
            "total": 1,
            "created": 1,
            "already_present": 0,
            "rejected": [],
        }


def summary(state="COMPLETED", **changes):
    values = {
        "cycle_id": "cyc-20261206T170000-0001",
        "state": state,
        "created_at": "2026-12-06T17:00:00+00:00",
        "accepted": 4,
        "rejected": 1,
        "verdict": "QUALITY_IMPROVED",
        "reason": "",
        "report_path": r"C:\reports\cycle_report.md",
    }
    values.update(changes)
    return bridge.CycleSummary(**values)


@pytest.fixture(scope="module")
def root():
    import tkinter as tk

    window = tk.Tk()
    window.withdraw()
    yield window
    window.destroy()


def make_window(root, service=None, tmp_path=None):
    logged = []
    window = kto_gui.KtoWindow(root, write=logged.append, service=service)
    window.withdraw()
    return window, logged


def take(window, callback_name, timeout=5):
    """Wait for the concrete queued event, not for a race with the initial refresh.

    ``KtoWindow`` always starts its own refresh in ``__init__``, so a bare
    ``results.get()`` may return that unrelated event. Every queued error is
    surfaced instead of being skipped silently.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        kind, payload = window.results.get(timeout=timeout)
        if kind == "error":
            raise AssertionError("unexpected service error: " + payload)
        callback, value = payload
        if getattr(callback, "__name__", "") == callback_name:
            return callback, value
    raise AssertionError("event " + callback_name + " was not delivered")


def test_window_renders_status_and_history(root, tmp_path, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    fake = FakeService(history=[summary()])
    window, logged = make_window(root, fake)
    try:
        # The window's own initial refresh is asynchronous: wait for that event.
        callback, value = take(window, "_show_state")
        callback(value)
        assert "mock" in window.status_text.get("1.0", "end")
        window._show_state((fake.status(), fake.history()))
        text = window.status_text.get("1.0", "end")
        assert "автоактивация модели   : нет (запрещена)" in text
        assert "активный цикл          : нет" in text
        assert "cyc-20261206T170000-0001" in window.history_text.get("1.0", "end")
        assert window.summary is not None and window.summary.state == "COMPLETED"
    finally:
        window.close()


def test_toggle_off_disables_the_run_button_and_never_runs(root, monkeypatch):
    saved = []
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    monkeypatch.setattr(
        kto_gui.bridge, "save_enabled", lambda value, *_: saved.append(value)
    )
    fake = FakeService()
    window, _ = make_window(root, fake)
    try:
        window.enabled_var.set(False)
        window.toggle_enabled()
        assert saved == [False]
        assert str(window.run_button.cget("state")) == "disabled"
        window.enabled_var.set(True)
        window.toggle_enabled()
        assert saved == [False, True]
        assert str(window.run_button.cget("state")) == "normal"
        assert "run_cycle" not in fake.calls
    finally:
        window.close()


def test_run_result_is_logged_and_shown(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    result = bridge.RunResult(started=True, summary=summary(), state="COMPLETED")
    fake = FakeService(result=result)
    window, logged = make_window(root, fake)
    try:
        window._show_run(result)
        assert logged == [summary().line]
        window.show_summary()
        text = window.history_text.get("1.0", "end")
        assert "идентификатор : cyc-20261206T170000-0001" in text
        assert "принято       : 4" in text
        assert "отклонено     : 1" in text
    finally:
        window.close()


def test_refused_run_is_reported_without_a_summary(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    result = bridge.RunResult(started=False, reason="no new samples to learn from")
    fake = FakeService(result=result)
    window, logged = make_window(root, fake)
    try:
        window._show_run(result)
        assert logged == [
            "KTO · запуск отклонён · причина: no new samples to learn from"
        ]
        assert "Запуск отклонён" in window.message.get()
    finally:
        window.close()


def test_plan_and_recover_render_without_touching_disk(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    fake = FakeService()
    window, _ = make_window(root, fake)
    try:
        window._show_plan(fake.plan())
        assert "запуск возможен : True" in window.history_text.get("1.0", "end")
        window._show_recover({"recovered": [], "skipped": []})
        assert "Восстановлено циклов: 0" in window.history_text.get("1.0", "end")
    finally:
        window.close()


def test_submit_feedback_sends_the_form_values(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    fake = FakeService()
    window, logged = make_window(root, fake)
    try:
        # Drain the window's own initial refresh, then wait for the form event.
        callback, value = take(window, "_show_state")
        callback(value)
        for name, entry in window.fields.items():
            entry.delete(0, "end")
            entry.insert(0, "95" if name.endswith("_health") else "значение")
        window.fields["biome"].delete(0, "end")
        window.fields["biome"].insert(0, "Meadows")
        window.category_combo.current(
            [value for value, _ in window.categories].index("POSITIVE")
        )
        window.submit_feedback()
        callback, value = take(window, "_show_feedback")
        callback(value)
        assert "submit_feedback" in fake.calls
        submitted = fake.calls.count("submit_feedback")
        assert submitted == 1
        assert logged[0].startswith("KTO · оценка created · fb-1")
    finally:
        window.close()


def test_error_from_the_service_is_reported_not_raised(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    fake = FakeService(error=HomeError("kto_dependency_missing", "PyYAML"))
    window, _ = make_window(root, fake)
    try:
        window._background(fake.status, on_done=lambda _value: None)
        kind, payload = window.results.get(timeout=5)
        assert kind == "error"
        assert "PyYAML" in payload
    finally:
        window.close()


def test_opening_the_window_never_starts_a_cycle(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    fake = FakeService()
    window, logged = make_window(root, fake)
    try:
        callback, value = take(window, "_show_state")
        callback(value)
        assert "run_cycle" not in fake.calls
        assert "plan" not in fake.calls
        assert window.summary is None
        assert logged == []
        assert window.enabled_var.get() is True
    finally:
        window.close()


def test_window_close_calls_back_to_the_panel(root, monkeypatch):
    monkeypatch.setattr(kto_gui.bridge, "load_enabled", lambda *_: True)
    closed = []
    window = kto_gui.KtoWindow(
        root, write=lambda _text: None, service=FakeService(), on_close=closed.append
    )
    window.withdraw()
    window.close()
    assert closed == [window]


# -- panel wiring ----------------------------------------------------------
def fake_panel():
    from martin_ai import dialogue_gui

    panel = dialogue_gui.Panel.__new__(dialogue_gui.Panel)
    panel.closing = False
    panel.root = Mock()
    panel.written = []
    panel.write = panel.written.append
    panel.kto_state = Mock()
    panel.kto_window = None
    return panel


def test_panel_opens_one_kto_window_and_clears_it_on_close(monkeypatch):
    panel = fake_panel()
    created = []

    class FakeWindow:
        def __init__(self, master, **kwargs):
            self.master, self.kwargs = master, kwargs
            self.alive = True
            self.lifts = 0
            self.destroyed = False
            created.append(self)

        def winfo_exists(self):
            return self.alive

        def lift(self):
            self.lifts += 1

        def focus_set(self):
            pass

        def destroy(self):
            # The panel calls this in close_kto(); it must forget the window.
            self.alive = False
            self.destroyed = True
            self.kwargs["on_close"](self)

    monkeypatch.setattr(kto_gui, "KtoWindow", FakeWindow)
    first = panel.open_kto()
    second = panel.open_kto()
    assert first is second is created[0]
    assert len(created) == 1
    assert first.lifts == 2
    assert first.kwargs["write"] == panel.write
    assert first.kwargs["on_close"] == panel.kto_window_closed
    panel.kto_window_closed(first)
    assert panel.kto_window is None
    panel.open_kto()
    assert len(created) == 2
    panel.close_kto()
    assert panel.kto_window is None
    assert created[1].destroyed is True


def test_panel_refuses_to_open_kto_while_closing():
    panel = fake_panel()
    panel.closing = True
    assert panel.open_kto() is None


def test_kto_state_label_reflects_the_window_toggle():
    panel = fake_panel()
    panel.kto_state_changed(True)
    assert "включён" in panel.kto_state.set.call_args.args[0]
    panel.kto_state_changed(False)
    assert "выключен" in panel.kto_state.set.call_args.args[0]


RENDER_WIDGETS = (
    "stage",
    "stage_label",
    "hint",
    "memory_status",
    "speech_status",
    "voice_status",
    "game_context_status",
    "on_button",
    "off_button",
    "combo",
    "refresh_button",
    "quality_combo",
    "reconnect_button",
    "send_button",
    "entry",
    "tts_combo",
    "tts_apply",
    "engine_combo",
    "engine_model_text",
    "engine_apply",
    "engine_setup",
    "engine_test",
    "speech_button",
    "stop_button",
    "kto_button",
)


def panel_for_render(tmp_path, *, closing=False):
    """A panel with real ``render()`` logic and mocked widgets (no Tk needed)."""
    from martin_ai import dialogue_gui
    from martin_ai.engine_settings import defaults

    panel = dialogue_gui.Panel.__new__(dialogue_gui.Panel)
    for name in RENDER_WIDGETS:
        setattr(panel, name, Mock())
    panel.mode, panel.restarting, panel.starting = "dialogue", False, False
    panel.closing = closing
    panel.stt_state, panel.speech_state, panel.speech_enabled = "ready", "idle", True
    panel.error_code, panel.cancel_reason, panel.choice = "", "", None
    panel.quality_profile = "baseline"
    panel.engine_settings = defaults()
    panel.tts_mode = "piper"
    panel.engine_testing = False
    panel.choice_buttons = []
    panel.phase_history = []
    panel.last_stage_title = ""
    panel.stage_since = time.monotonic()
    panel.voice = SimpleNamespace(active=False)
    panel.scanning = False
    panel.last_snapshot = None
    panel.snapshot_failed = True  # no diagnostics file from this test
    panel.status_path = tmp_path / "status.json"
    return panel


def test_kto_button_is_available_and_disabled_only_while_closing(tmp_path):
    panel = panel_for_render(tmp_path)
    panel.render()
    assert panel.kto_button.configure.call_args.kwargs["state"] == "normal"
    panel.closing = True
    panel.render()
    assert panel.kto_button.configure.call_args.kwargs["state"] == "disabled"
