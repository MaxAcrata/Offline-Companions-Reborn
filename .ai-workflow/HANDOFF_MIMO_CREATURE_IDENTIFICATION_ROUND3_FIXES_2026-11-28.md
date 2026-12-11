# MARTIN-CREATURE-IDENTIFICATION-01 — round-3-fixes handoff (MiMo → independent reviewer, cycle 4)

Date: 2026-11-28 (Europe/Vilnius).
Addressed review:
`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_ROUND3_2026-11-28.md`
(NOT READY: T1 HIGH/P1, T2 MEDIUM/P2; S1/S2 confirmed working in their
reviewed cases; three-cycle limit reached — this remediation cycle was
explicitly authorized by the user).
Resolution record: §9 of
`.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`
(with the §8 secret-filter correction).

## Snapshot for the reviewer

- Worktree `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`, branch
  `codex/martin-creature-identification-01`, HEAD `6afad41` + dirty tree.
  No commit/push/merge; pinned runtime, game profile and all earlier audit
  documents untouched.
- Immutable dirty-file manifest regenerated for THIS snapshot:
  `MANIFEST_CREATURE_IDENTIFICATION_ROUND3_FIXES_2026-11-28.json`
  (round-2 and round-3 manifests retained unchanged; the new manifest
  lists them).

## Files changed since the round-3 snapshot

- `MartinAI/martin_ai/persona_speech.py`
  - T1: `approved_deterministic_result` applies `detect_sensitive` and
    `contains_known_secret` to the RAW rendered text before
    `prepare_speech`; on a hit it returns `REJECTED_SENSITIVE` with the
    safe notice and no spoken payload.
  - T2: `_health_numbers_corroborated` gained a per-segment subject-shift
    check (finite verb list; first-person forms excluded); the connected
    shared-subject shape required by the audit still corroborates.
- `MartinAI/martin_ai/chasm_dialogue.py`
  - `_factual_answer` and `react_rendered` now return the SAFE NOTICE (not
    the raw rendered string) when the approved helper rejects sensitive
    content; `react_rendered` also clears `target_warning_guard` in that
    case so no speech can follow.
- `MartinAI/tests/test_audit_rerereview_creature_identification_s1_s2.py`
  - +9 behavioral tests: the two audit T1 reproductions on the real
    routing → render → `RemoteSpeech.speak` chain (sensitive-looking
    dynamic Bridge name; configured fake secret in underscore form with
    assertions over raw AND cleanup-mutated spellings in outgoing frames),
    the helper-level raw-gate test, the second call site
    (`react_rendered` safe notice), both audit T2 texts + a third variant
    reject, and the two shapes the audit required to keep working.

## Verification actually run

Interpreter `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe`,
cwd `D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI`:

| Command | Result |
|---|---|
| `-B -m pytest -q -p no:cacheprovider` | exit 0, **1970 passed** (1961 previous + 9 new; fresh-process R1 test runs without skip) |
| `-B -m ruff check martin_ai martin_live tests martin_integration` | exit 0 |
| `-B -m ruff format` + `--check` | exit 0, 129 files formatted |
| `-B -m bandit -r martin_ai martin_live -q` | exit 0, no findings |
| Independent chain probe (audit form): synthetic `api_key=REVIEW_ONLY_SYNTHETIC` target name through real ask→render→RemoteSpeech.speak | `answer='Ответ не может быть показан.'`, `decision=rejected_sensitive`, `speech_requests=[]` |

Probes used only synthetic credential-shaped strings inside local
processes; no real credential was read, printed, transmitted or stored.

## Suggested review focus

1. T1: is raw-before-transform gating at the helper + safe-notice returns
   at both deterministic call sites the right closure, or should the
   renderers themselves refuse to embed sensitive dynamic names (defense
   could be pushed further upstream)? Current boundary: filtering runs on
   the FINAL rendered string, so any embedding path is covered.
2. T2: the shift-verb list is finite (`имеет/имеют/имеется/получил*/
   получает/набирают`-class). Propose additional non-Martin assertion
   shapes; the fallback direction is reject (uncorroborated).
3. Everything from rounds 1–3 remains covered by green behavioral tests;
   live species/star/PTT acceptance is still OUTSTANDING and the
   three-cycle workflow limit means any further cycle needs explicit
   user authorization.

Not self-approval; no deployment or readiness claim.
