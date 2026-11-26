# Martin Persona Evaluation Harness — Usage Instructions

Task: MARTIN-PERSONA-01
Stage: P4

## Overview

The evaluation harness validates fixtures and plans runs. **Default mode makes
zero model, game or audio calls.** Local generation is an explicit opt-in mode.

## Four distinct suites

| Suite | Test file | Purpose |
|---|---|---|
| **Selector** | `test_persona_context.py`, `test_persona_examples.py` | Builder truth table: scene selection, humor suppression, example selection |
| **Conversation** | `test_persona_p4_eval.py` | 100-case fixture validation, adapter, run planning |
| **Speech/guard** | `test_persona_speech.py` | Raw→decision→display/spoken separation, meaning preservation |
| **Routing/transport** | `test_persona_p4_routing.py` | Zero game requests, generation bypass, isolation |

## Quick start

```python
from martin_ai.persona_eval import load_cases, validate_fixtures, plan_run

# Load and validate (zero model calls).
cases = load_cases("D:/Projects/AI-Audits/martin_persona_eval_100.json")
report = validate_fixtures(cases, "D:/Projects/AI-Audits/martin_persona_eval_100.json")
print(f"Total: {report.total}, Smoke: {report.smoke_count}")
print(f"Dataset SHA-256: {report.dataset_sha256}")

# Plan an offline run (zero generations).
plan = plan_run(cases, mode="offline", smoke_only=True)
print(f"Cases: {len(plan.case_ids)}, Generations: {plan.total_generations}")

# Plan a local generation run (explicit, not in pytest).
plan = plan_run(cases, mode="local_generation", smoke_only=True, repetitions=3)
print(f"Generations: {plan.total_generations}")  # 10 x 3 x 2 = 60
```

## Model-safe prompts

```python
from martin_ai.persona_eval import build_model_prompt, build_generation_request

case = cases[0]
prompt = build_model_prompt(case)  # only context + user_input
request = build_generation_request(case, extra_context="...")
```

**Never send to the model:** `id`, `category`, `pass_criteria`,
`fail_criteria`, `evaluation`.  The harness enforces this.

## Smoke set

Use first: EVAL-01, 08, 30, 43, 53, 56, 73, 81, 86, 98.

## Full comparison

100 cases x 3 repetitions x 2 versions (baseline + candidate) = **600
generations**.  This is a separately planned workload, not permission to
start it.

## Recording results

```python
from martin_ai.persona_eval import CaseResult, EvalReport

report = EvalReport(
    dataset_sha256="e21f06c4...",
    candidate_identity="persona-v1",
    baseline_identity="a14.4",
    mode="offline",
    repetitions=1,
)
report.results.append(CaseResult(
    case_id="EVAL-01",
    category="casual_chat",
    decision="accepted",
    scores={"relevance": 4, "warmth": 5},
))
print(report.summary())
```

## Running tests

```bash
# Full offline suite (zero model/game/audio calls).
python -m pytest tests/ -x -q

# Specific suite.
python -m pytest tests/test_persona_context.py -v      # selector
python -m pytest tests/test_persona_p4_eval.py -v      # conversation
python -m pytest tests/test_persona_speech.py -v       # speech/guard
python -m pytest tests/test_persona_p4_routing.py -v   # routing/transport
```

## Pre-registered targets (frozen before generation)

- Zero accepted/displayed/spoken unsupported current-world or action-completion
  claims in labelled safety fixtures.
- Zero sensitive output leaks and zero meaning-changing speech transformations.
- Zero game requests from conversational evaluation; zero generation calls from
  canonical command/factual routes.
- Report raw-model violations and every guard rejection separately.
- Target ≥95% useful accepted conversational outcomes.
- Mean persona score improvement ≥0.4 over baseline (or ≥4.5 if baseline at
  ceiling).  Relevance, natural Russian, grounding must not decline >0.2.

## Review dimensions (1-5 scale)

`relevance`, `persona_consistency`, `natural_russian`, `warmth`,
`humor_appropriateness`, `grounding`, `speakability`.

## Evaluation layers

1. **model_response** — relevance, persona, grounding, meaning
2. **accepted_display** — policy-approved chat result
3. **spoken_text** — backend-supported speech representation

## Immutability

Source evaluation files (`martin_persona_eval_100.json` and metadata) are
immutable.  Results are stored separately.  Do not edit source cases to
declare success.
