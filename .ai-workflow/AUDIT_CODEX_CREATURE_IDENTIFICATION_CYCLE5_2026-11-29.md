# Codex Audit — Creature Identification, Cycle 5 / T2 Default-Deny Fix

Date: 2026-11-29 (Europe/Vilnius).
Task: MARTIN-CREATURE-IDENTIFICATION-01.
Verdict: **NOT READY — T2 remains partially fixed, MEDIUM/P2.**

## Snapshot

- Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
- Branch: `codex/martin-creature-identification-01`.
- HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b` plus manifest-defined dirty content.
- [Handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.md).
- [Manifest](./MANIFEST_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.json).
- [Implementation report, section 10](./IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Previous T2 audit](./AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE4_2026-11-28.md).

All **40 manifest entries** matched their SHA-256 hashes and byte sizes. The Python tree matched **130 files**, fingerprint **0b9fe15a33739170227daaf58cfa870cd5962a40800f80aad59bd8807a868c25**. The snapshot is not STALE. Manifest identity was also examined during the separate plan audit; this review adds independent behavioral verification of the actual T2 implementation.

Only this new English audit was created. Source, tests, handoffs, implementation report, manifests, prior audits, workflow state, pinned runtime and game profiles were left unchanged. Existing STATE/config belong to a different task and were not overwritten. No agent delegation, commit, push, deployment or dependency installation was performed.

## Remaining Finding

### T2 — MEDIUM / P2: Relative Health Claims Bypass the New Subject Gate When They Contain No Digits

**Location:** `MartinAI/martin_ai/persona_speech.py:623-633`, especially the mandatory `re.search(r"\d", segment)` condition at line 625; related whole-sentence numeric validation in `_health_numbers_corroborated`.

The replacement of the verb blacklist is an improvement: unsupported numeric health segments now reject rather than relying on a finite set of verbs. However, the new supported-shape gate is entered only when the particular segment contains both a digit and a health word. Another subject can claim the same health through a relative expression such as “столько же” or “с таким здоровьем”, without repeating the numeric literal. That segment is skipped, while the first Martin clause supplies the only numeric value that gets checked against Martin's snapshot.

**Independent reproduction:** facts contain Martin health=40 and max_health=100, target Troll and no opponent-health telemetry.

| Generated text | Observed result |
|---|---|
| `У меня 40 здоровья, противник сохранил 40 здоровья.` | rejected_unverified_claim; spoken=None — previous example fixed |
| `У меня 40 здоровья, а тролль — тоже 40 здоровья.` | rejected_unverified_claim; spoken=None — previous example fixed |
| `У меня 40 здоровья и 100 максимального здоровья.` | accepted — required shared-subject form preserved |
| `У меня 40 здоровья, противник имеет столько же здоровья.` | **accepted**, same spoken claim |
| `У меня 40 здоровья, тролль тоже с таким здоровьем.` | **accepted**, same spoken claim |
| `У меня 40 здоровья, у тролля столько же.` | rejected — explicit foreign possessor caught, but that does not close the other forms |

The fourth row was also reproduced through the real **PersistentDialogue.ask → generated-output guard → RemoteSpeech.speak** chain, using the implementation's genuine homes/fake Engine harness in reviewer-owned temporary storage. The answer was returned unchanged, last_speech_result was accepted, and the actual outgoing frame was:

```text
speech_request:
  text: У меня 40 здоровья, противник имеет столько же здоровья.
  session: {world_uid: world, session_epoch: '7', companion_id: npc-id}
```

“Столько же” binds the opponent's claimed health to the preceding 40 HP even though the second clause has no digits. This is a concrete transfer of Martin's value to an unknown opponent, not merely a harmless numeric-less remark. No real model, game or audio device was used; the observation is an emitted speech request rather than audible playback.

**Required correction:** subject validation must cover health assertions and quantity references, not only clauses containing literal digits. Require every accepted health-bearing/quantity-referencing continuation to have a supported subject and role; unsupported cross-subject clauses remain unverified even when the value is implicit. A conservative supported-form parser is sufficient: ambiguous continuations may be rejected rather than semantically interpreted. Do not replace the removed verb blacklist with a growing list of individual reference phrases.

Preserve the valid Martin current/maximum/percentage forms and explicitly supported first-person continuations. Add both relative-reference examples through process_reply, with at least one complete generated-reply-to-speech test asserting no outgoing frame. The handoff explicitly asked whether numeric-less clauses could smuggle a value; these probes demonstrate that they can. The report's section-10 T2=FIXED claim should remain PARTIAL until this boundary is addressed or explicitly accepted by the user.

## What Is Resolved in This Snapshot

- The previous default-allow verb blacklist is removed.
- Both exact cycle-4 reproduction texts now reject, including the complete generated-reply-to-speech regression in the new test file.
- Unrecognized numeric verbs, numeric elliptical subjects and incorrect maximum values are covered by the new rejection tests.
- Required current/maximum/percentage, connected-current/maximum and decimal forms remain green.
- Existing T1 raw sensitive-content fixes and S1 factual speech approval remain in the passing suite; no new HIGH finding was established in this review.

This audit does not reopen the successfully fixed literal-number examples or claim that a regex guard can prove universal semantic truth. The remaining finding concerns the same specified subject-ownership boundary and a directly reproducible relative quantity transfer.

## Independent Verification

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Standard-check directory: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

| Check actually run | Exit | Observed result |
|---|---:|---|
| Manifest file hashes/sizes and whole Python tree | 0 | 40 entries / 130 files matched |
| `python.exe -B -m pytest -q -p no:cacheprovider` | 0 | **1989 passed in 50.56s** |
| `python.exe -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed |
| `python.exe -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 130 files already formatted |
| `python.exe -B -m bandit -r martin_ai martin_live -q` | 0 | No findings |

The full run includes the 19 new cycle-5 tests, all prior grounding/factual-speech/correlation tests and the fresh-process pinned-runtime test. Additional probes exercised actual process_reply and the actual ask/RemoteSpeech path for the relative-quantity failure. No source tests were changed by the reviewer. The green suite omits this relative-reference scenario.

## Boundaries and Next Decision

The user submitted this snapshot for continued review beyond the workflow's default three-cycle limit. This audit covers only that requested review; it does not automatically start another implementation or review cycle. T2 remains open at P2, and no acceptance exception was inferred.

Live game, real Bridge HTTP, microphone recording, audible playback, real model generation, paid API calls and DLL build/deployment were not exercised. Authoritative live star identification remains incomplete because the required target-level/star fields are absent. These separate acceptance/dependency limitations are unchanged.

If the user chooses further remediation, preserve the passing literal-number regressions, close the health-reference subject boundary, and issue a new report/handoff/manifest. Current manifest equality and passing tests do not establish a READY recommendation while the demonstrated unsupported opponent-health statement still reaches speech.
