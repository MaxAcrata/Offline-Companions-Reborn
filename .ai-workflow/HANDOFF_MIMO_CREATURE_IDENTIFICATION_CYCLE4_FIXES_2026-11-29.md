# MARTIN-CREATURE-IDENTIFICATION-01 — cycle-4-fixes handoff (MiMo → independent reviewer, cycle 5)

Date: 2026-11-29 (Europe/Vilnius).
Addressed review:
`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE4_2026-11-28.md`
(NOT READY: T1 resolved and closed; T2 open MEDIUM/P2 — default-allow
subject-shift blacklist; the audit states further work is the user's
decision — the user explicitly directed this remediation).
Resolution record: §10 of
`.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`
(the §9 T2 row is corrected to PARTIAL and points to §10).

## Snapshot for the reviewer

- Worktree `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`, branch
  `codex/martin-creature-identification-01`, HEAD `6afad41` + dirty tree.
  No commit/push/merge; pinned runtime, game profile and all earlier audit
  documents untouched.
- Immutable dirty-file manifest regenerated for THIS snapshot:
  `MANIFEST_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.json`
  (all earlier manifests retained unchanged and listed inside it).

## Files changed since the cycle-4 (round-3-fixes) snapshot

- `MartinAI/martin_ai/persona_speech.py`
  - T2: `_HEALTH_SUBJECT_SHIFT` verb blacklist REMOVED. New default-deny
    subject gate in `_health_numbers_corroborated`: every sentence segment
    carrying a number + health word (`здоров`/`жизн`/`хп`) must either
    contain its own `у меня`, or pass `_subjectless_health_continuation` —
    every word in the segment must be health role vocabulary
    (`здоров*`, `жизн*`, `максимальн*`/`максимум*`/`максимума*`,
    `процент*`, `из`, `хп`). Unknown subjects, verbs (`сохранил`,
    `восстановил`, …), elliptical noun clauses (`а тролль — тоже 40
    здоровья`) and even subjectless finite verbs (`получил 40 здоровья`)
    now reject the whole sentence. Numeric field binding, decimal
    tolerance, ambiguous-op rejection, the possessor check and the
    whole-sentence scope are unchanged.
- `MartinAI/tests/test_audit_cycle5_creature_identification_t2.py` (new)
  - +19 behavioral tests: both audit repro texts plus unknown-verb,
    verbless-elliptical and subjectless-verb variants reject through the
    complete `process_reply` pipeline; all supported Martin shapes
    (current, `из`, `%`, `максимум`, connected current+maximum, decimals,
    first-person non-numeric continuation, subjectless percentage
    continuation) stay accepted; the audit's exact chain reproduction
    (`У меня 40 здоровья, противник сохранил 40 здоровья.`) through the
    REAL `PersistentDialogue.ask → generated-output guard →
    RemoteSpeech.speak` harness (genuine homes + fake Engine) asserts
    `rejected_unverified_claim`, `spoken is None` and ZERO outgoing
    `speech_request` frames; helper-level default-deny boundary test.

## Verification actually run

Interpreter `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe`,
cwd `D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI`:

| Command | Result |
|---|---|
| `-B -m pytest -q -p no:cacheprovider` | exit 0, **1989 passed** (1970 previous + 19 new; no skips) |
| `-B -m ruff check martin_ai martin_live tests martin_integration` | exit 0 |
| `-B -m ruff format` + `--check` | exit 0, 130 files formatted |
| `-B -m bandit -r martin_ai martin_live -q` | exit 0, no findings |

No live game, real Bridge HTTP, microphone, audible playback, real model
generation, paid API request, DLL build or deployment. All test telemetry
values are synthetic snapshot fixtures (health=40, max_health=100).

## Suggested review focus

1. Is the role-vocabulary whitelist for subjectless continuations the
   right narrow shape, or are there legitimate connected forms it now
   rejects (direction of error is reject = unverified, per the audit)?
2. Segments WITHOUT a number (e.g. `я набираю здоровье`) are outside the
   gate, matching the audit's scope ("health assertion" = number + health
   word); confirm no numeric-less clause can smuggle a value in.
3. The §9 T2 entry is corrected to PARTIAL with a pointer to §10, as the
   cycle-4 audit required.
4. Live species/star/PTT acceptance remains OUTSTANDING (separate from
   this code defect); the three-cycle limit means any further cycle needs
   explicit user authorization.

Not self-approval; no deployment or readiness claim.
