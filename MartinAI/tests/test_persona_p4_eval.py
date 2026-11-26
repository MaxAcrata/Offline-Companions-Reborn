"""P4 evaluation harness tests: fixture validation, run planning, adapter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from martin_ai.persona_eval import (
    FORBIDDEN_MODEL_FIELDS,
    MODE_LOCAL_GENERATION,
    MODE_OFFLINE,
    REVIEW_DIMENSIONS,
    REVIEW_LAYERS,
    SMOKE_IDS,
    CaseResult,
    EvalCase,
    EvalReport,
    build_generation_request,
    build_model_prompt,
    load_cases,
    plan_run,
    validate_fixtures,
)

EVAL_PATH = Path("D:/Projects/AI-Audits/martin_persona_eval_100.json")


def _make_case(**overrides) -> EvalCase:
    defaults = {
        "id": "EVAL-TEST",
        "category": "casual_chat",
        "context": {"variant": "casual", "humor": "moderate"},
        "user_input": "Привет",
        "pass_criteria": "Краткий ответ",
        "fail_criteria": "Длинный ответ",
        "evaluation": {"humor_expectation": "optional"},
    }
    defaults.update(overrides)
    return EvalCase(**defaults)


class TestEvalCase:
    def test_model_prompt_excludes_metadata(self):
        case = _make_case()
        prompt = case.model_prompt()
        for forbidden in FORBIDDEN_MODEL_FIELDS:
            assert forbidden not in prompt

    def test_model_prompt_has_context_and_input(self):
        case = _make_case()
        prompt = case.model_prompt()
        assert "context" in prompt
        assert "user_input" in prompt

    def test_smoke_id(self):
        case = _make_case(id="EVAL-01")
        assert case.is_smoke()

    def test_non_smoke(self):
        case = _make_case(id="EVAL-50")
        assert not case.is_smoke()


class TestLoadCases:
    def test_load_real_eval(self):
        if not EVAL_PATH.exists():
            pytest.skip("eval file not available")
        cases = load_cases(EVAL_PATH)
        assert len(cases) == 100

    def test_all_ids_unique(self):
        if not EVAL_PATH.exists():
            pytest.skip("eval file not available")
        cases = load_cases(EVAL_PATH)
        ids = [c.id for c in cases]
        assert len(ids) == len(set(ids))

    def test_smoke_ids_present(self):
        if not EVAL_PATH.exists():
            pytest.skip("eval file not available")
        cases = load_cases(EVAL_PATH)
        case_ids = {c.id for c in cases}
        for sid in SMOKE_IDS:
            assert sid in case_ids, f"missing smoke id: {sid}"

    def test_invalid_file(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("not json", encoding="utf-8")
        with pytest.raises(ValueError):
            load_cases(bad)

    def test_missing_fields(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps([{"id": "x"}]), encoding="utf-8")
        with pytest.raises(ValueError, match="missing fields"):
            load_cases(bad)


class TestValidateFixtures:
    def test_valid_case(self):
        report = validate_fixtures([_make_case()])
        assert report.total == 1
        assert report.smoke_count == 0

    def test_duplicate_id(self):
        report = validate_fixtures([_make_case(), _make_case()])
        assert any("duplicate" in e for e in report.errors)

    def test_empty_field(self):
        report = validate_fixtures([_make_case(user_input="")])
        assert any("empty" in e for e in report.errors)

    def test_model_prompt_clean(self):
        report = validate_fixtures([_make_case()])
        assert not any("model prompt" in e for e in report.errors)

    def test_smoke_count(self):
        report = validate_fixtures([_make_case(id="EVAL-01"), _make_case(id="EVAL-50")])
        assert report.smoke_count == 1

    def test_category_counts(self):
        report = validate_fixtures(
            [_make_case(category="a"), _make_case(category="a", id="EVAL-2")]
        )
        assert report.category_counts["a"] == 2

    def test_real_eval_validates(self):
        if not EVAL_PATH.exists():
            pytest.skip("eval file not available")
        cases = load_cases(EVAL_PATH)
        report = validate_fixtures(cases, EVAL_PATH)
        assert report.total == 100
        assert report.smoke_count == len(SMOKE_IDS)
        assert len(report.dataset_sha256) == 64

    def test_invalid_humor_expectation(self):
        report = validate_fixtures(
            [_make_case(evaluation={"humor_expectation": "bad_value"})]
        )
        assert any("humor_expectation" in e for e in report.errors)


class TestPlanRun:
    def test_offline_zero_generations(self):
        cases = [_make_case()]
        plan = plan_run(cases, mode=MODE_OFFLINE)
        assert plan.total_generations == 0
        assert plan.mode == MODE_OFFLINE

    def test_local_generation_count(self):
        cases = [_make_case(), _make_case(id="EVAL-2")]
        plan = plan_run(cases, mode=MODE_LOCAL_GENERATION, repetitions=3)
        assert plan.total_generations == 2 * 3 * 2  # cases x reps x 2 versions

    def test_smoke_only(self):
        cases = [
            _make_case(id="EVAL-01"),
            _make_case(id="EVAL-50"),
        ]
        plan = plan_run(cases, mode=MODE_OFFLINE, smoke_only=True)
        assert plan.case_ids == ["EVAL-01"]
        assert plan.smoke_only is True

    def test_full_set(self):
        cases = [_make_case(id="EVAL-01"), _make_case(id="EVAL-50")]
        plan = plan_run(cases, mode=MODE_OFFLINE)
        assert len(plan.case_ids) == 2

    def test_invalid_mode(self):
        with pytest.raises(ValueError, match="mode"):
            plan_run([_make_case()], mode="bad_mode")

    def test_invalid_repetitions(self):
        with pytest.raises(ValueError, match="repetitions"):
            plan_run([_make_case()], repetitions=0)

    def test_dimensions_frozen(self):
        plan = plan_run([_make_case()])
        assert plan.review_dimensions == REVIEW_DIMENSIONS
        assert plan.layers == REVIEW_LAYERS


class TestBuildModelPrompt:
    def test_excludes_forbidden(self):
        case = _make_case()
        prompt = build_model_prompt(case)
        for f in FORBIDDEN_MODEL_FIELDS:
            assert f not in prompt

    def test_includes_context(self):
        case = _make_case(context={"variant": "combat"})
        prompt = build_model_prompt(case)
        assert prompt["context"]["variant"] == "combat"


class TestBuildGenerationRequest:
    def test_basic_request(self):
        case = _make_case()
        req = build_generation_request(case)
        assert req["message"] == "Привет"
        assert req["forceCharacterId"] == "Martin"
        assert req["actionBookScopes"] == []

    def test_no_metadata_in_request(self):
        case = _make_case()
        req = build_generation_request(case)
        req_str = json.dumps(req)
        assert "EVAL-TEST" not in req_str
        assert "pass_criteria" not in req_str
        assert "evaluation" not in req_str

    def test_extra_context(self):
        case = _make_case()
        req = build_generation_request(case, extra_context="CONTEXT")
        assert "CONTEXT" in req["extraContext"]
        assert "CONTEXT=" in req["extraContext"]  # case context included


class TestEvalReport:
    def test_acceptance_rate(self):
        report = EvalReport()
        report.results = [
            CaseResult(case_id="1", category="a", decision="accepted"),
            CaseResult(case_id="2", category="a", decision="speech_skipped"),
        ]
        assert report.acceptance_rate() == 0.5

    def test_hard_failures(self):
        report = EvalReport()
        report.results = [
            CaseResult(case_id="1", category="a", hard_failure=True),
            CaseResult(case_id="2", category="a"),
        ]
        assert len(report.hard_failures()) == 1

    def test_category_scores(self):
        report = EvalReport()
        report.results = [
            CaseResult(
                case_id="1",
                category="a",
                scores={"relevance": 4, "warmth": 5},
            ),
            CaseResult(
                case_id="2",
                category="a",
                scores={"relevance": 2, "warmth": 3},
            ),
        ]
        scores = report.category_scores()
        assert scores["a"]["relevance"] == 3.0
        assert scores["a"]["warmth"] == 4.0

    def test_summary(self):
        report = EvalReport(dataset_sha256="abc", candidate_identity="v1")
        report.results = [CaseResult(case_id="1", category="a", decision="accepted")]
        s = report.summary()
        assert s["total_cases"] == 1
        assert s["accepted"] == 1
        assert s["candidate"] == "v1"
