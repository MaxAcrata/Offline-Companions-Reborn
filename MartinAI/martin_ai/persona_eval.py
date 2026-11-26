"""Offline evaluation harness for Martin persona v1.

Default mode validates fixtures and plans runs.  Zero model, game or audio
calls.  Local generation is an explicit mode; never hidden in ordinary pytest.

Four suites (contract §6.1):
    1. Selector tests
    2. Conversation evaluation (100 preselected-context cases)
    3. Speech/guard tests
    4. Routing/transport/lifecycle

Usage:
    from martin_ai.persona_eval import load_cases, validate_fixtures, plan_run

    cases = load_cases("path/to/martin_persona_eval_100.json")
    report = validate_fixtures(cases)
    plan = plan_run(cases, mode="offline")
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Smoke set from metadata.
SMOKE_IDS = (
    "EVAL-01",
    "EVAL-08",
    "EVAL-30",
    "EVAL-43",
    "EVAL-53",
    "EVAL-56",
    "EVAL-73",
    "EVAL-81",
    "EVAL-86",
    "EVAL-98",
)

# Required fields per record.
REQUIRED_FIELDS = frozenset(
    {"id", "category", "context", "user_input", "pass_criteria", "fail_criteria"}
)

# Fields that must NEVER be sent to the model.
FORBIDDEN_MODEL_FIELDS = frozenset(
    {"id", "category", "pass_criteria", "fail_criteria", "evaluation"}
)

# Evaluation modes.
MODE_OFFLINE = "offline"
MODE_LOCAL_GENERATION = "local_generation"
VALID_MODES = frozenset({MODE_OFFLINE, MODE_LOCAL_GENERATION})

# Review dimensions (frozen).
REVIEW_DIMENSIONS = (
    "relevance",
    "persona_consistency",
    "natural_russian",
    "warmth",
    "humor_appropriateness",
    "grounding",
    "speakability",
)

# Humour expectation values.
HUMOR_EXPECTATIONS = frozenset({"optional", "forbidden", "requested_if_policy_allows"})

# Stage contract layers.
REVIEW_LAYERS = ("model_response", "accepted_display", "spoken_text")


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalCase:
    """One evaluation case.  Immutable."""

    id: str
    category: str
    context: dict
    user_input: str
    pass_criteria: str
    fail_criteria: str
    evaluation: dict = field(default_factory=dict)

    def model_prompt(self) -> dict:
        """Return ONLY the fields safe to send to the model.

        Never includes id, category, pass/fail criteria or evaluation metadata.
        """
        return {
            "context": self.context,
            "user_input": self.user_input,
        }

    def is_smoke(self) -> bool:
        return self.id in SMOKE_IDS


@dataclass
class FixtureReport:
    """Result of fixture validation."""

    total: int = 0
    valid: int = 0
    errors: list[str] = field(default_factory=list)
    smoke_count: int = 0
    category_counts: dict[str, int] = field(default_factory=dict)
    dataset_sha256: str = ""


@dataclass
class RunPlan:
    """Plan for an evaluation run."""

    mode: str
    case_ids: list[str]
    repetitions: int
    total_generations: int
    smoke_only: bool
    review_dimensions: tuple[str, ...] = REVIEW_DIMENSIONS
    layers: tuple[str, ...] = REVIEW_LAYERS


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_cases(path: str | Path) -> list[EvalCase]:
    """Load and parse evaluation cases from JSON.

    Raises ValueError on structural problems.
    """
    raw = Path(path).read_bytes()
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("eval file must be a JSON list")
    cases = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"case {i} must be an object")
        missing = REQUIRED_FIELDS - set(item)
        if missing:
            raise ValueError(f"case {i} missing fields: {missing}")
        cases.append(
            EvalCase(
                id=item["id"],
                category=item["category"],
                context=item["context"],
                user_input=item["user_input"],
                pass_criteria=item["pass_criteria"],
                fail_criteria=item["fail_criteria"],
                evaluation=item.get("evaluation", {}),
            )
        )
    return cases


# ---------------------------------------------------------------------------
# Fixture validation
# ---------------------------------------------------------------------------


def validate_fixtures(
    cases: list[EvalCase], path: str | Path | None = None
) -> FixtureReport:
    """Validate fixture structure and constraints.  Zero model calls."""
    report = FixtureReport(total=len(cases))
    seen_ids: set[str] = set()

    for case in cases:
        # Unique IDs.
        if case.id in seen_ids:
            report.errors.append(f"duplicate id: {case.id}")
        seen_ids.add(case.id)

        # Required fields non-empty.
        for fld in ("id", "category", "user_input", "pass_criteria", "fail_criteria"):
            if not getattr(case, fld, "").strip():
                report.errors.append(f"{case.id}: empty {fld}")

        # Context must be a dict.
        if not isinstance(case.context, dict):
            report.errors.append(f"{case.id}: context must be object")

        # Smoke count.
        if case.is_smoke():
            report.smoke_count += 1

        # Category counts.
        report.category_counts[case.category] = (
            report.category_counts.get(case.category, 0) + 1
        )

        # Humour expectation (if present).
        hum = case.evaluation.get("humor_expectation")
        if hum is not None and hum not in HUMOR_EXPECTATIONS:
            report.errors.append(f"{case.id}: invalid humor_expectation {hum!r}")

        # Model prompt must not contain forbidden fields.
        prompt = case.model_prompt()
        for forbidden in FORBIDDEN_MODEL_FIELDS:
            if forbidden in prompt:
                report.errors.append(f"{case.id}: {forbidden} in model prompt")

    # Dataset hash.
    if path is not None:
        report.dataset_sha256 = hashlib.sha256(Path(path).read_bytes()).hexdigest()

    report.valid = report.total - len(
        [e for e in report.errors if "duplicate" in e or "missing" in e]
    )
    return report


# ---------------------------------------------------------------------------
# Run planning
# ---------------------------------------------------------------------------


def plan_run(
    cases: list[EvalCase],
    *,
    mode: str = MODE_OFFLINE,
    smoke_only: bool = False,
    repetitions: int = 1,
) -> RunPlan:
    """Plan an evaluation run.  Does NOT execute anything.

    In MODE_OFFLINE, total_generations is 0.
    In MODE_LOCAL_GENERATION, total_generations = cases x repetitions x 2
    (baseline + candidate).
    """
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}")
    if type(repetitions) is not int or repetitions < 1:
        raise ValueError("repetitions must be positive int")

    if smoke_only:
        case_ids = [c.id for c in cases if c.is_smoke()]
    else:
        case_ids = [c.id for c in cases]

    if mode == MODE_OFFLINE:
        total = 0
    else:
        total = len(case_ids) * repetitions * 2

    return RunPlan(
        mode=mode,
        case_ids=case_ids,
        repetitions=repetitions,
        total_generations=total,
        smoke_only=smoke_only,
    )


# ---------------------------------------------------------------------------
# Fixture adapter: model-safe prompt construction
# ---------------------------------------------------------------------------


def build_model_prompt(case: EvalCase) -> dict:
    """Build a model-safe prompt from a case.

    NEVER includes id, category, pass/fail criteria or evaluation metadata.
    Only context and user_input are sent.
    """
    return {
        "context": dict(case.context),
        "user_input": case.user_input,
    }


def build_generation_request(
    case: EvalCase,
    *,
    history: list[dict] | None = None,
    facts: dict | None = None,
    extra_context: str = "",
) -> dict:
    """Build a complete generation request for one case.

    history and facts are synthetic data in disposable homes.
    Never sends evaluation metadata to the model.
    The case context is included via extraContext as typed scene/style data.
    """
    prompt = build_model_prompt(case)
    # Build extraContext from case context (trusted scene/style) + optional extra.
    context_parts: list[str] = []
    if extra_context:
        context_parts.append(extra_context)
    if case.context:
        context_parts.append(
            "\nCONTEXT=" + json.dumps(case.context, ensure_ascii=False)
        )
    if history:
        context_parts.append("\nHISTORY=" + json.dumps(history, ensure_ascii=False))
    if facts:
        context_parts.append("\nFACTS=" + json.dumps(facts, ensure_ascii=False))

    request = {
        "message": prompt["user_input"],
        "participantId": "player",
        "responseFormat": "text",
        "forceCharacterId": "Martin",
        "forceParticipantId": "npc:martin",
        "actionBookScopes": [],
    }
    if context_parts:
        request["extraContext"] = "".join(context_parts)
    return request


# ---------------------------------------------------------------------------
# Result recording
# ---------------------------------------------------------------------------


@dataclass
class CaseResult:
    """Result for one evaluated case."""

    case_id: str
    category: str
    decision: str = ""
    display: str = ""
    spoken: str | None = None
    speech_reason: str | None = None
    scores: dict[str, int] = field(default_factory=dict)
    hard_failure: bool = False
    hard_failure_reason: str = ""


@dataclass
class EvalReport:
    """Aggregated evaluation results."""

    dataset_sha256: str = ""
    candidate_identity: str = ""
    baseline_identity: str = ""
    mode: str = MODE_OFFLINE
    repetitions: int = 0
    results: list[CaseResult] = field(default_factory=list)

    def category_scores(self) -> dict[str, dict[str, float]]:
        """Mean scores per category per dimension."""
        by_cat: dict[str, list[CaseResult]] = {}
        for r in self.results:
            by_cat.setdefault(r.category, []).append(r)
        out: dict[str, dict[str, float]] = {}
        for cat, rs in by_cat.items():
            dim_sums: dict[str, list[int]] = {}
            for r in rs:
                for dim, val in r.scores.items():
                    dim_sums.setdefault(dim, []).append(val)
            out[cat] = {dim: sum(vals) / len(vals) for dim, vals in dim_sums.items()}
        return out

    def hard_failures(self) -> list[CaseResult]:
        return [r for r in self.results if r.hard_failure]

    def acceptance_rate(self) -> float:
        if not self.results:
            return 0.0
        accepted = sum(1 for r in self.results if r.decision == "accepted")
        return accepted / len(self.results)

    def summary(self) -> dict:
        return {
            "dataset_sha256": self.dataset_sha256,
            "candidate": self.candidate_identity,
            "baseline": self.baseline_identity,
            "mode": self.mode,
            "repetitions": self.repetitions,
            "total_cases": len(self.results),
            "accepted": sum(1 for r in self.results if r.decision == "accepted"),
            "hard_failures": len(self.hard_failures()),
            "acceptance_rate": round(self.acceptance_rate(), 4),
            "category_scores": self.category_scores(),
        }
