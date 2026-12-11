# MARTIN-CREATURE-IDENTIFICATION-01 — S1/S2 handoff (MiMo → independent reviewer, round 3)

Date: 2026-11-28 (Europe/Vilnius).
Addressed review:
`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.md`
(NOT READY: S1 HIGH/P1, S2 MEDIUM/P2; R1–R8 confirmed resolved).
Resolution record: §8 of
`.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`.

## Snapshot for the reviewer

- Worktree `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`, branch
  `codex/martin-creature-identification-01`, HEAD `6afad41` + dirty tree.
  No commit/push/deploy; pinned runtime and game profile untouched.
- Immutable dirty-file manifest regenerated for THIS snapshot:
  `MANIFEST_CREATURE_IDENTIFICATION_S1_S2_2026-11-28.json` (the previous
  REREMEDIATION manifest describes the audited round-2 snapshot and is kept
  unchanged for equality with that review).

## Files changed since the reviewed snapshot

- `MartinAI/martin_ai/persona_speech.py` — S1: new
  `approved_deterministic_result()` (turn-bound accepted outcome for exact
  deterministic text; shared spoken preparation and secret filter; NOT a
  bypass: `spoken_for_display` honors it only on exact display match).
  S2: `_health_numbers_corroborated` subject gate (only exclusively-Martin
  `у …` possessors corroborate; mixed possessors reject), "максимум N"
  role, unrecognized maximum wording never validated as current health.
- `MartinAI/martin_ai/chasm_dialogue.py` — `_factual_answer` and
  `react_rendered` bind `last_speech_result` to the exact rendered line.
- `MartinAI/tests/test_audit_rerereview_creature_identification_s1_s2.py` —
  NEW: 17 tests. S1 cases run the real
  ask()-routing → `factual_queries.render` → `RemoteSpeech.speak` chain on
  the genuine homes + fake-Engine harness (reusing its `Engine`) and assert
  OUTGOING `speech_request` content; the negative twin proves generated
  "У тролля 40 здоровья." still receives no speech; S2 covers all three
  audit texts plus supported current/maximum/percentage/connected shapes.

## What did NOT change (deliberate)

- `process_reply` guard semantics for model output: no guard was weakened
  or removed. A direct `process_reply(rendered_text)` probe (without the
  validating code-path context) still rejects the factual texts — approval
  is a property of the deterministic code path, bound to the exact text.
- All R1–R8 remediation (first-round audit) is untouched; its 35
  regressions still pass, including the fresh-process pinned-runtime R1
  test (runs without skip on this machine).

## Reproduce the checks

```powershell
$pythonExe = "C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe"
cd D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI
& $pythonExe -B -m pytest -q -p no:cacheprovider          # exit 0, 1961 passed
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
& $pythonExe -B -m pytest -q -p no:cacheprovider tests\test_audit_rerereview_creature_identification_s1_s2.py
```

## Suggested review focus

1. S1 fix shape: is a turn-bound approved result from the deterministic
   code path the right boundary, or do you require per-shape whitelist
   knowledge inside the guard itself? (The guard was intentionally left
  strict; only the exact text rendered by the validated route is approved.)
2. S2 subject gate is conservative: any `у <other>` possessor in the
   sentence, or a mixed-possessor sentence, stays unverified — propose
   shapes you consider wrongly rejected (fallback direction is reject).
3. Outstanding boundaries unchanged: live game/PTT/star acceptance NOT
   performed; instance identity unavailable; RU names partly
   documentation-level (`ru_verified=False`).

Not self-approval; independent re-review precedes any readiness claim.
