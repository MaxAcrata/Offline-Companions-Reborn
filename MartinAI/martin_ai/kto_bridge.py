"""Adapter between the Martin GUI and the MARTIN-KTO-06 learning pipeline.

There is exactly one pipeline and one database: this module only *drives* the
shipped ``learning_kto06/martin_learning`` package (feedback intake, storage,
scheduler, orchestrator, reporting) from the GUI process. Nothing here trains a
model, activates a candidate, schedules background work or loads an LLM: every
cycle stays a mock/dry run, and a run starts only when the user presses the
button.

The package is imported from the worktree (``learning_kto06`` next to
``MartinAI``) instead of being installed, so the GUI and the CLI share the same
code and the same SQLite file.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .state_policy import HomeError

PROJECT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT.parent
PIPELINE_DIR = REPO_ROOT / "learning_kto06"
SHIPPED_CONFIG = PIPELINE_DIR / "configs" / "learning.yaml"
GUI_CONFIG = PIPELINE_DIR / "outputs" / "gui" / "learning.gui.yaml"
SUMMARY_TAG = "kto_gui_summary"

SETTINGS_NAME = "kto-settings.json"
SETTINGS_SCHEMA_VERSION = 1

#: Mock scenarios offered by the window (the values the pipeline itself accepts).
TRAINING_SCENARIOS: dict[str, str] = {
    "success": "успешное mock-обучение",
    "oom": "ошибка: нехватка памяти (OOM)",
    "interrupted": "ошибка: прерывание обучения",
    "adapter_load_failure": "ошибка: адаптер не загрузился",
}
EVALUATION_SCENARIOS: dict[str, str] = {
    "quality_improved": "качество улучшилось",
    "quality_unchanged": "качество не изменилось",
    "quality_degraded": "качество ухудшилось (кандидат отклоняется)",
    "evaluation_failed": "ошибка оценки",
}

_MISSING = "-"


class KtoError(HomeError):
    """Adapter failure carrying a stable code and an optional user-safe detail.

    Subclasses :class:`HomeError` because the GUI boundary of this application
    reports diagnostics as codes only (``chasm_memory_policy``). ``str()`` is the
    code so a bare ``HomeError`` from the storage policy and a bridge error are
    handled by one contract; the human-readable ``detail`` stays an attribute and
    is rendered by :func:`kto_gui._describe`.
    """

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# -- pipeline import -------------------------------------------------------
_MODULES: SimpleNamespace | None = None


def pipeline() -> SimpleNamespace:
    """Import ``martin_learning`` from the worktree (no installation, no download)."""
    global _MODULES
    if _MODULES is not None:
        return _MODULES
    if not (PIPELINE_DIR / "martin_learning" / "__init__.py").is_file():
        raise KtoError("kto_pipeline_missing", str(PIPELINE_DIR))
    if str(PIPELINE_DIR) not in sys.path:
        sys.path.insert(0, str(PIPELINE_DIR))
    try:
        from martin_learning.applog import configure_logging
        from martin_learning.backends.mock_evaluation import MockEvaluationBackend
        from martin_learning.backends.mock_training import MockTrainingBackend
        from martin_learning.config import ConfigError, load_config
        from martin_learning.feedback import (
            FeedbackCollector,
            FeedbackError,
            FeedbackSubmission,
        )
        from martin_learning.orchestrator import (
            CycleRefused,
            LearningOrchestrator,
            OrchestrationError,
        )
        from martin_learning.reporting import status_summary
        from martin_learning.schemas import (
            CATEGORY_RULES,
            FeedbackCategory,
            TriggerKind,
        )
        from martin_learning.storage import LearningStore, StorageError
    except ImportError as error:  # pragma: no cover - depends on the GUI venv
        raise KtoError("kto_dependency_missing", str(error)) from None
    _MODULES = SimpleNamespace(
        configure_logging=configure_logging,
        MockEvaluationBackend=MockEvaluationBackend,
        MockTrainingBackend=MockTrainingBackend,
        ConfigError=ConfigError,
        load_config=load_config,
        FeedbackCollector=FeedbackCollector,
        FeedbackError=FeedbackError,
        FeedbackSubmission=FeedbackSubmission,
        CycleRefused=CycleRefused,
        LearningOrchestrator=LearningOrchestrator,
        OrchestrationError=OrchestrationError,
        status_summary=status_summary,
        CATEGORY_RULES=CATEGORY_RULES,
        FeedbackCategory=FeedbackCategory,
        TriggerKind=TriggerKind,
        LearningStore=LearningStore,
        StorageError=StorageError,
    )
    return _MODULES


def feedback_categories() -> list[tuple[str, str]]:
    """(category value, human description) pairs of the current contract."""
    modules = pipeline()
    return [
        (str(key), rule.description) for key, rule in modules.CATEGORY_RULES.items()
    ]


# -- settings --------------------------------------------------------------
def state_dir(project: Path = PROJECT) -> Path:
    from .launcher import state_root

    return state_root(project)


def settings_path(project: Path = PROJECT) -> Path:
    return state_dir(project) / SETTINGS_NAME


def load_enabled(project: Path = PROJECT) -> bool:
    """GUI flag. First run means enabled; a later explicit choice is persisted."""
    path = settings_path(project)
    if not path.exists():
        return True
    from .state_policy import read_json

    data = read_json(path)
    if (
        not isinstance(data, dict)
        or set(data) != {"schema_version", "enabled"}
        or type(data.get("schema_version")) is not int
        or data["schema_version"] != SETTINGS_SCHEMA_VERSION
        or type(data.get("enabled")) is not bool
    ):
        raise KtoError("kto_invalid_settings", str(path))
    return data["enabled"]


def save_enabled(enabled: bool, project: Path = PROJECT) -> None:
    from .state_store import atomic_json

    path = settings_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(
        path,
        {"schema_version": SETTINGS_SCHEMA_VERSION, "enabled": bool(enabled)},
    )


# -- working configuration -------------------------------------------------
def write_gui_config(
    *,
    training_scenario: str = "success",
    evaluation_scenario: str = "quality_improved",
    config_path: Path = GUI_CONFIG,
    storage_root: Path | None = None,
) -> Path:
    """Derive the GUI working copy of the shipped configuration.

    The shipped ``configs/learning.yaml`` keeps ``enabled: false`` and stays the
    default for automatic runs. The copy written here enables a *manual*
    dry run only: scheduler stays disabled, backends stay mock, automatic
    activation stays forbidden, and the storage/dataset paths point at the one
    shared pipeline state (unless ``storage_root`` redirects them, as tests do).
    """
    if training_scenario not in TRAINING_SCENARIOS:
        raise KtoError("kto_invalid_input", f"training scenario: {training_scenario}")
    if evaluation_scenario not in EVALUATION_SCENARIOS:
        raise KtoError(
            "kto_invalid_input", f"evaluation scenario: {evaluation_scenario}"
        )
    modules = pipeline()
    try:
        base = modules.load_config(SHIPPED_CONFIG)
    except modules.ConfigError as error:
        raise KtoError("kto_config_error", str(error)) from None
    try:
        import yaml
    except ImportError as error:  # pragma: no cover - PyYAML is a pipeline dependency
        raise KtoError("kto_dependency_missing", str(error)) from None
    if storage_root is None:
        storage = base.storage_path
        outputs = base.outputs_dir
        datasets = base.datasets_dir
    else:
        root = Path(storage_root)
        storage = root / "learning.sqlite3"
        outputs = root
        datasets = root / "datasets"
    document = {
        "learning": {
            "enabled": True,
            "execution_mode": base.execution_mode,
            "storage_path": str(storage),
            "outputs_dir": str(outputs),
            "datasets_dir": str(datasets),
            "eval_control_set": None
            if base.eval_control_set is None
            else str(base.eval_control_set),
            "feedback": {
                "expected_model_version": base.feedback.expected_model_version,
                "known_adapter_versions": list(base.feedback.known_adapter_versions),
                "response_length_limit": base.feedback.response_length_limit,
            },
            "scheduler": {
                "enabled": False,
                "interval_days": base.scheduler.interval_days,
                "minimum_new_samples": base.scheduler.minimum_new_samples,
                "minimum_positive_samples": base.scheduler.minimum_positive_samples,
                "minimum_negative_samples": base.scheduler.minimum_negative_samples,
                "require_game_closed": base.scheduler.require_game_closed,
                "game_running_marker": None
                if base.scheduler.game_running_marker is None
                else str(base.scheduler.game_running_marker),
            },
            "dataset": {
                "validation_ratio": base.dataset.validation_ratio,
                "accept_unreviewed": base.dataset.accept_unreviewed,
                "deduplication": base.dataset.deduplication,
                "similarity_threshold": base.dataset.similarity_threshold,
                "split_seed": base.dataset.split_seed,
                "max_class_ratio": base.dataset.max_class_ratio,
                "replay_ratio": base.dataset.replay_ratio,
            },
            "training": {
                "backend": base.training.backend,
                "method": base.training.method,
                "epochs": base.training.epochs,
                "quantization": base.training.quantization,
                "mock_scenario": training_scenario,
            },
            "evaluation": {
                "backend": base.evaluation.backend,
                "regression_check": base.evaluation.regression_check,
                "mock_scenario": evaluation_scenario,
            },
            "deployment": {
                "automatic_activation": base.deployment.automatic_activation,
                "require_user_approval": base.deployment.require_user_approval,
                "rollback_enabled": base.deployment.rollback_enabled,
            },
        }
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        "# Generated by the Martin GUI (KTO window). Manual mock/dry run only.\n"
        + yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return config_path


# -- summaries -------------------------------------------------------------
@dataclass(frozen=True)
class CycleSummary:
    """One line of truth about a cycle, available live and after a restart."""

    cycle_id: str
    state: str
    created_at: str = ""
    accepted: int | None = None
    rejected: int | None = None
    verdict: str = _MISSING
    reason: str = ""
    report_path: str | None = None
    dataset_id: str | None = None
    candidate_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "cycle_id": self.cycle_id,
            "state": self.state,
            "created_at": self.created_at,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "verdict": self.verdict,
            "reason": self.reason,
            "report_path": self.report_path,
            "dataset_id": self.dataset_id,
            "candidate_version": self.candidate_version,
        }

    @property
    def line(self) -> str:
        """Single log line: identifiers and counts, never prompts or answers."""
        accepted = _MISSING if self.accepted is None else str(self.accepted)
        rejected = _MISSING if self.rejected is None else str(self.rejected)
        parts = [
            "KTO",
            self.cycle_id,
            self.state,
            f"принято {accepted} / отклонено {rejected}",
            f"mock: {self.verdict or _MISSING}",
        ]
        if self.reason:
            parts.append(f"причина: {self.reason}")
        parts.append("отчёт: " + (self.report_path or _MISSING))
        return " · ".join(parts)


def _counts(validation: Mapping[str, Any] | None) -> tuple[int | None, int | None]:
    if not isinstance(validation, Mapping):
        return None, None
    accepted = validation.get("valid")
    if type(accepted) is not int:
        return None, None
    rejected = sum(
        validation.get(key) or 0 for key in ("invalid", "quarantined", "duplicates")
    )
    return accepted, int(rejected)


def _summary_file(cycle_dir: Path | None) -> Path | None:
    if cycle_dir is None:
        return None
    return cycle_dir / f"{SUMMARY_TAG}.json"


def read_summary(cycle_dir: Path | None) -> dict[str, Any] | None:
    path = _summary_file(cycle_dir)
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return None
    return data


def _write_summary(cycle_dir: Path | None, summary: CycleSummary) -> None:
    path = _summary_file(cycle_dir)
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(summary.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        # Bookkeeping only: the pipeline's own report is authoritative.
        pass


# -- service ---------------------------------------------------------------
@dataclass(frozen=True)
class PlanView:
    can_start: bool
    blockers: tuple[str, ...]
    notes: tuple[str, ...]
    availability: dict[str, int]
    active_cycle: str | None
    trigger: str

    @property
    def text(self) -> str:
        lines = [
            "План mock-цикла",
            f"  запуск возможен : {self.can_start}",
            f"  новых записей   : {self.availability.get('new_samples', 0)}"
            f" (положительных {self.availability.get('positive', 0)},"
            f" отрицательных {self.availability.get('negative', 0)})",
            f"  активный цикл   : {self.active_cycle or '-'}",
            "  блокеры         : "
            + (", ".join(self.blockers) if self.blockers else "-"),
        ]
        if self.notes:
            lines.append("  примечания      : " + "; ".join(self.notes))
        return "\n".join(lines)


@dataclass(frozen=True)
class RunResult:
    started: bool
    summary: CycleSummary | None = None
    reason: str = ""
    state: str = ""
    outcome: dict[str, Any] | None = None

    @property
    def line(self) -> str:
        if self.summary is not None:
            return self.summary.line
        return "KTO · запуск отклонён · причина: " + (self.reason or _MISSING)


class KtoService:
    """Synchronous, thread-safe service: every call owns its own SQLite handle."""

    def __init__(
        self,
        *,
        project: Path = PROJECT,
        config_path: Path = GUI_CONFIG,
        storage_root: Path | None = None,
        backend_factory: Any = None,
    ) -> None:
        self.project = project
        self.config_path = config_path
        self.storage_root = storage_root
        self._backend_factory = backend_factory

    # -- helpers -----------------------------------------------------------
    def _config(self, **scenarios: str) -> Any:
        modules = pipeline()
        path = write_gui_config(
            config_path=self.config_path, storage_root=self.storage_root, **scenarios
        )
        try:
            return modules.load_config(path)
        except modules.ConfigError as error:
            raise KtoError("kto_config_error", str(error)) from None

    def _orchestrator(self, store: Any, config: Any) -> Any:
        modules = pipeline()
        if self._backend_factory is None:
            training = modules.MockTrainingBackend(config)
            evaluation = modules.MockEvaluationBackend(config)
        else:
            training, evaluation = self._backend_factory(config)
        return modules.LearningOrchestrator(
            store,
            config,
            training_backend=training,
            evaluation_backend=evaluation,
        )

    # -- reads -------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        modules = pipeline()
        config = self._config()
        modules.configure_logging(config.outputs_dir / "logs")
        try:
            enabled_by_user = load_enabled(self.project)
        except (HomeError, OSError):
            enabled_by_user = True
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                summary = modules.status_summary(store, config)
                summary["datasets"] = len(store.list_snapshots())
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        summary["enabled_by_user"] = enabled_by_user
        summary["config_path"] = str(self.config_path)
        return summary

    def history(self, limit: int = 12) -> list[CycleSummary]:
        modules = pipeline()
        store = modules.LearningStore(self._config().storage_path)
        try:
            with store:
                cycles = store.list_cycles(limit=limit)
                return [self._summary_for(cycle, store) for cycle in cycles]
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None

    def _summary_for(self, cycle: Any, store: Any) -> CycleSummary:
        cycle_dir = Path(cycle.cycle_dir) if cycle.cycle_dir else None
        stored = read_summary(cycle_dir)
        report = None if cycle_dir is None else cycle_dir / "cycle_report.md"
        report_path = str(report) if report is not None and report.is_file() else None
        verdict = _MISSING
        reason = cycle.failure_reason or ""
        accepted = rejected = None
        if stored is not None:
            accepted = (
                stored.get("accepted") if type(stored.get("accepted")) is int else None
            )
            rejected = (
                stored.get("rejected") if type(stored.get("rejected")) is int else None
            )
            verdict = str(stored.get("verdict") or _MISSING)
            reason = reason or str(stored.get("reason") or "")
        if verdict == _MISSING:
            evaluations = store.list_evaluations(cycle.cycle_id)
            if evaluations:
                verdict = str(evaluations[0].get("outcome") or _MISSING)
        if verdict == _MISSING:
            jobs = store.list_training_jobs(cycle.cycle_id)
            if jobs:
                verdict = str(jobs[0].get("status") or _MISSING)
        if accepted is None and cycle.dataset_id:
            snapshot = store.get_snapshot(cycle.dataset_id)
            if snapshot is not None:
                accepted = snapshot.train_examples + snapshot.validation_examples
        return CycleSummary(
            cycle_id=cycle.cycle_id,
            state=str(cycle.state),
            created_at=cycle.created_at,
            accepted=accepted,
            rejected=rejected,
            verdict=verdict,
            reason=reason,
            report_path=report_path,
            dataset_id=cycle.dataset_id,
            candidate_version=cycle.candidate_version,
        )

    def plan(self, *, training_scenario: str, evaluation_scenario: str) -> PlanView:
        modules = pipeline()
        config = self._config(
            training_scenario=training_scenario, evaluation_scenario=evaluation_scenario
        )
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                orchestrator = self._orchestrator(store, config)
                plan = orchestrator.plan(modules.TriggerKind.MANUAL).to_dict()
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        return PlanView(
            can_start=bool(plan.get("can_start")),
            blockers=tuple(plan.get("blockers") or ()),
            notes=tuple(plan.get("notes") or ()),
            availability=dict(plan.get("dataset_estimate") or {}),
            active_cycle=plan.get("active_cycle"),
            trigger=str(plan.get("trigger")),
        )

    # -- feedback ----------------------------------------------------------
    def submit_feedback(self, values: Mapping[str, Any]) -> dict[str, Any]:
        modules = pipeline()
        config = self._config()
        modules.configure_logging(config.outputs_dir / "logs")
        try:
            submission = modules.FeedbackSubmission.from_mapping(
                _feedback_mapping(values, config)
            )
        except modules.FeedbackError as error:
            raise KtoError("kto_invalid_input", str(error)) from None
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                collector = modules.FeedbackCollector(store, config)
                result = collector.submit(submission)
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        return {
            "feedback_id": result.record.feedback_id,
            "created": result.created,
            "outcome": result.outcome,
            "validation_status": str(result.record.validation_status),
            "category": str(result.record.feedback_category),
        }

    def import_feedback(self, path: str | Path) -> dict[str, Any]:
        modules = pipeline()
        config = self._config()
        modules.configure_logging(config.outputs_dir / "logs")
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                collector = modules.FeedbackCollector(store, config)
                summary = collector.import_file(path)
        except modules.FeedbackError as error:
            raise KtoError("kto_invalid_input", str(error)) from None
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        return {
            "path": summary.path,
            "total": summary.total,
            "created": summary.created,
            "already_present": summary.already_present,
            "rejected": [reason for _, reason in summary.rejected],
        }

    # -- cycle -------------------------------------------------------------
    def run_cycle(
        self,
        *,
        training_scenario: str,
        evaluation_scenario: str,
        enabled: bool = True,
    ) -> RunResult:
        """Run one mock/dry cycle. Blocking: call it from a worker thread."""
        if not enabled:
            raise KtoError(
                "kto_disabled_by_user",
                "KTO выключен переключателем: цикл не запускается",
            )
        modules = pipeline()
        config = self._config(
            training_scenario=training_scenario, evaluation_scenario=evaluation_scenario
        )
        modules.configure_logging(config.outputs_dir / "logs")
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                orchestrator = self._orchestrator(store, config)
                try:
                    outcome = orchestrator.run(modules.TriggerKind.MANUAL, dry_run=True)
                except modules.CycleRefused as error:
                    return RunResult(started=False, reason=str(error))
                payload = outcome.to_dict()
                summary = self._summary_from_outcome(outcome, payload)
                return RunResult(
                    started=True,
                    summary=summary,
                    state=str(outcome.state),
                    outcome=payload,
                )
        except modules.OrchestrationError as error:
            raise KtoError("kto_cycle_error", str(error)) from None
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None

    def _summary_from_outcome(
        self, outcome: Any, payload: Mapping[str, Any]
    ) -> CycleSummary:
        accepted, rejected = _counts(payload.get("validation"))
        verdict = (
            payload.get("evaluation_outcome")
            or payload.get("training_status")
            or _MISSING
        )
        reasons = list(payload.get("reasons") or [])
        reason = reasons[0] if reasons else ""
        cycle_dir = Path(outcome.cycle.cycle_dir) if outcome.cycle.cycle_dir else None
        summary = CycleSummary(
            cycle_id=str(payload.get("cycle_id")),
            state=str(payload.get("state")),
            created_at=outcome.cycle.created_at,
            accepted=accepted,
            rejected=rejected,
            verdict=str(verdict),
            reason=reason,
            report_path=payload.get("report_path"),
            dataset_id=payload.get("dataset_id"),
            candidate_version=payload.get("candidate_version"),
        )
        _write_summary(cycle_dir, summary)
        return summary

    def cancel(self) -> str:
        modules = pipeline()
        config = self._config()
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                orchestrator = self._orchestrator(store, config)
                record = orchestrator.request_cancel()
        except modules.OrchestrationError as error:
            raise KtoError("kto_no_active_cycle", str(error)) from None
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        return str(record.cycle_id)

    def recover(self, *, force: bool = False) -> dict[str, Any]:
        """Close provably dead cycles; a live owner is always left alone."""
        modules = pipeline()
        config = self._config()
        store = modules.LearningStore(config.storage_path)
        try:
            with store:
                orchestrator = self._orchestrator(store, config)
                result = orchestrator.recover(force=force)
                for closed in result.recovered:
                    summary = self._summary_for(closed, store)
                    if closed.cycle_dir:
                        _write_summary(Path(closed.cycle_dir), summary)
        except modules.OrchestrationError as error:
            raise KtoError("kto_cycle_error", str(error)) from None
        except modules.StorageError as error:
            raise KtoError("kto_storage_error", str(error)) from None
        return result.to_dict()


def _feedback_mapping(values: Mapping[str, Any], config: Any) -> dict[str, Any]:
    """Build the pipeline's feedback contract from the window's fields."""

    def text(name: str) -> str:
        value = values.get(name)
        if not isinstance(value, str):
            raise KtoError("kto_invalid_input", f"поле «{name}» обязательно")
        return value.strip()

    def number(name: str) -> float:
        raw = values.get(name)
        if isinstance(raw, str):
            raw = raw.strip().replace(",", ".")
        try:
            result = float(raw)
        except (TypeError, ValueError):
            raise KtoError(
                "kto_invalid_input", f"поле «{name}» должно быть числом"
            ) from None
        return result

    category = values.get("feedback_category")
    mapping: dict[str, Any] = {
        "utterance_id": text("utterance_id"),
        "session_id": text("session_id"),
        "model_version": (values.get("model_version") or "").strip()
        or config.feedback.expected_model_version,
        "adapter_version": (values.get("adapter_version") or "").strip()
        or config.feedback.known_adapter_versions[0],
        "original_prompt": text("original_prompt"),
        "assistant_response": text("assistant_response"),
        "game_context": {
            "biome": text("biome"),
            "martin_health": number("martin_health"),
            "player_health": number("player_health"),
        },
        "source": "gui",
    }
    feedback_text = (values.get("feedback_text") or "").strip()
    if feedback_text:
        mapping["feedback_text"] = feedback_text
    if isinstance(category, str) and category.strip():
        mapping["feedback_category"] = category.strip()
    return mapping


def scenario_label(mapping: Mapping[str, str], key: str) -> str:
    return mapping.get(key, key)


def history_lines(items: Sequence[CycleSummary]) -> list[str]:
    if not items:
        return ["История пуста: сохранённых циклов нет."]
    return [f"{item.created_at[:19]}  {item.line}" for item in items]
