# Codex Re-Review — Creature Identification Re-Remediation

Date: 2026-11-28 (Europe/Vilnius).
Task: MARTIN-CREATURE-IDENTIFICATION-01.
Review: second review of MiMo's creature-identification implementation (R1–R8 remediation).
Verdict: **NOT READY** — one HIGH/P1 regression and one MEDIUM/P2 residual grounding defect.

## Reviewed Snapshot

- Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
- Branch: `codex/martin-creature-identification-01`.
- HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b` plus the manifest-defined dirty files.
- [Re-remediation handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.md).
- [Implementation report, corrected section 2 and new section 7](./IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Manifest](./MANIFEST_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.json).
- [Previous review, R1–R8](./AUDIT_CODEX_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Task specification](./TASK_MIMO_CREATURE_IDENTIFICATION_AND_AUDIT_FIXES_2026-11-28.md).

All **29 manifest entries** matched their declared byte lengths and SHA-256 hashes before verification. The whole-tree fingerprint also matched: **128 Python files**, SHA-256 **197f168470bf70d3fdc3159d071fe9caf20a045d6500c8321990df7fe3adef33**. This establishes equality with the supplied handoff snapshot; the review is not STALE.

The reviewer inspected actual code, the new behavioral regressions and the relevant producer/consumer paths. Existing workflow STATE/config still describe a different Persona integration task; they were not overwritten or used as authorization for a role transition. No source code, tests, MiMo reports, manifest, prior audit, pinned runtime or game profile was changed. This new English audit is the only reviewer-created artifact. No agents were dispatched and no commit/push/deployment or dependency installation was performed.

## New / Remaining Findings

### S1 — HIGH / P1: Correct Factual Health and Star Answers Are Silently Dropped Before Speech

**Locations:** `MartinAI/martin_ai/persona_speech.py:770-777`; `MartinAI/martin_ai/remote_speech.py:82-86`; `MartinAI/martin_ai/chasm_dialogue.py:234` and the factual-return path.

The R4 remediation adds a generic numeric-health detector, even when a clause does not contain “у меня”. Without a facts dictionary, it rejects every such clause. The factual answer path deliberately leaves `last_speech_result=None`; `RemoteSpeech.speak` then calls `spoken_for_display(answer, None)`, which runs `process_reply(answer)` without the verified facts or reference-data provenance. Consequently, correct deterministic answers are displayed but receive `spoken=None` and no outgoing speech_request. The new numeric detector also treats standard star-rule multipliers as unsupported live health claims.

**Independent reproduction:** render each of the following actual factual routes, then pass the result through the actual RemoteSpeech.speak implementation with enabled speech, a valid same-session bridge stamp and last_speech_result=None:

| Factual intent | Actual rendered content / behavior | Observed result |
|---|---|---|
| `health` | `По снимку здоровья: 40 из 100. Источник: Bridge, проверка ... UTC.` | process_reply returns rejected_unverified_claim; no speech_request |
| `star_rules_any` | Standard `1★` / `2★` maximum-health and damage rules from the local catalog | rejected_unverified_claim; no speech_request |
| `target_stars` with a known current target | Honest UNKNOWN-star answer followed by the standard star rules | rejected_unverified_claim; no speech_request |

`target_species` still produces a spoken form, so this is a selective regression rather than disabled speech or a broken session fixture. The reproduction uses the real renderer and speech proxy, with only Bridge transport faked; it does not assert that audio playback was attempted.

**Expected:** authoritative deterministic health answers and explicitly labeled reference rules retain their supported spoken form. Generated unverified health claims must still be rejected.

**Fix:** carry a turn-bound approved speech result and its source/validation context from the factual route through the shared speech pipeline, or otherwise preserve the distinction between validated live facts, reference knowledge and untrusted model output. Do not remove the numeric guard globally or introduce an unrestricted speech bypass. Add tests from factual routing/rendering through RemoteSpeech.speak that assert outgoing speech_request content, alongside negative model-output tests.

### S2 — MEDIUM / P2: Numeric Equality Still Confirms the Wrong Health Subject or Field

**Locations:** `MartinAI/martin_ai/persona_speech.py:550-614`, especially the current-health fallback at `:607-613`, and its unconditional numeric-health use at `:770-775`.

The revised validator binds health numbers to Martin's snapshot without first establishing whose health the sentence asserts. Its maximum-field recognition also misses the ordinary “максимум N здоровья” shape and falls back to treating N as current health. Matching a number is still being used to corroborate a different assertion.

**Independent reproduction:** provide facts with Martin health=40, max_health=100, current target named Troll, and no opponent-health telemetry. The full process_reply pipeline accepts and prepares spoken output for:

- `У тролля 40 здоровья.`
- `У противника 40 здоровья.`
- `У меня максимум 40 здоровья.`

The first two claims transfer Martin's HP to the opponent even though its health is unknown. The third contradicts Martin's known maximum of 100. A supported `У меня 40 здоровья.` remains accepted as expected. These failures do not depend on changed fixtures, unusual number formats or fabricated capture metadata.

The original R4 examples are now rejected; this is a remaining semantic gap in the stated role-bound validation, not evidence that those exact fixes failed.

**Expected:** corroboration is tied to both the subject and the asserted field. Missing opponent-health telemetry remains UNKNOWN. Ambiguous/unrecognized maximum-health phrasing must not be accepted as current health merely because its number happens to match.

**Fix:** require a recognized Martin-health subject and a complete supported field shape before using Martin's snapshot to corroborate a number. Reject unsupported opponent-health assertions. Recognize maximum/current/percentage roles conservatively and validate them against their own fields. Add end-to-end process_reply regressions for these cases and preserve the valid current/maximum/percentage examples.

## Assessment of Previous Findings

| Prior finding | Re-review result |
|---|---|
| R1 — pinned worker catalog import | Original failure resolved. The fresh-process regression runs the real bootstrap against the available pinned runtime, preserves package isolation and exercises target transition plus rendering. It passed without a skip. The bounded failure diagnostic is implemented. |
| R2 — unenforced capture generation | Original stale-event-after-PTT and same-binding epoch scenarios now reject; missing/invalid provenance is rejected. The worker captures the epoch before observe, announces epoch changes, and GUI/child paths consume the forwarded provenance. Reviewed cases pass. |
| R3 — old reaction relabeled as a new turn | Original suppressed-answer/speech_request interleaving now emits no speak frame. Accepted reaction speech retains its originating turn, and foreign correlation tokens are rejected. Reviewed outgoing-frame tests pass. |
| R4 — health polarity and connected values | All four original audit examples now reject; supported 40/100 and percentage examples remain accepted in the test suite. Full closure is not justified: S1 is a new speech regression and S2 remains a subject/field-binding defect. |
| R5 — coordinated player claims | The original “и”-joined injury assertions now reject through process_reply; supported embedded questions remain covered. Original finding resolved in the reviewed cases. |
| R6 — positive “вижу только” exemption | The exemption was removed; original and mixed perception cases reject. Original finding resolved. |
| R7 — obsolete deterministic target warning | The child regenerates from fresh target state rather than echoing producer text. Target loss/replacement rejects; the speech proxy rechecks target state. Reviewed cases pass. Same-name instance identity remains unavailable and explicitly disclosed. |
| R8 — destructive/ineffective rollback advice | The destructive recommendation was withdrawn. Branch-switch limitations and lack of a pre-MiMo snapshot are stated explicitly. Operational fallback uses the untouched previous worktree; no source rollback was executed. Original documentation finding resolved. A hash manifest identifies content but does not itself recreate the missing pre-task content. |

The new regression file contains 35 collected cases and meaningfully covers the previous audit's principal scenarios. The fresh-process R1 test and R3 outgoing-frame assertions improve coverage materially. A few source-text assertions are supplemental; the behavioral tests are the stronger evidence. The green suite does not cover S1/S2.

## Independent Checks Actually Run

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Working directory for standard checks: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

| Command / check | Exit | Observed result |
|---|---:|---|
| Manifest per-file verification | 0 | 29 entries matched; no hash/size mismatches |
| Whole-tree Python fingerprint | 0 | 128 files; matched the manifest hash |
| `python.exe -B -m pytest -q -p no:cacheprovider` | 0 | **1944 passed in 49.56s**, including the 35 new regression cases |
| `python.exe -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed |
| `python.exe -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 128 files already formatted |
| `python.exe -B -m bandit -r martin_ai martin_live -q` | 0 | No findings |

Additional stdin Python probes used actual process_reply, factual_queries.render, spoken_for_display and RemoteSpeech.speak calls, with a valid fake Bridge session. They reproduced S1/S2 without modifying source or test files. A headless repeat of the suppressed correlated reaction confirmed that no outgoing speak frame is forwarded in the original R3 case.

## Acceptance and Remaining Boundaries

Live game, real Bridge HTTP, microphone capture, audible playback, model generation and paid APIs were not exercised by the reviewer. No DLL was built or deployed. Live star identification remains incomplete because the authoritative target-level/star field is absent; the implementer's disclosure of that dependency is retained. Exact display-name aliases remain a fallback and do not establish instance identity or hostility.

Resolve S1/S2, preserve the now-passing R1–R8 regressions, rerun the required checks, and provide an updated report/handoff with a newly generated manifest. Re-review the new snapshot before isolated live acceptance. Do not treat this audit, test success or the catalog's injected-star path as approval for deployment or proof of actual in-game star recognition.
