# Codex Audit — Creature Identification, Round 3 (S1/S2 Snapshot)

Date: 2026-11-28 (Europe/Vilnius).
Task: MARTIN-CREATURE-IDENTIFICATION-01.
Verdict: **NOT READY** — T1 HIGH/P1, T2 MEDIUM/P2.

## Snapshot and Review Scope

- Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
- Branch: `codex/martin-creature-identification-01`.
- HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b`, plus the manifest-defined dirty tree.
- [Round-3 handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_S1_S2_2026-11-28.md).
- [Implementation report, section 8](./IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Round-3 manifest](./MANIFEST_CREATURE_IDENTIFICATION_S1_S2_2026-11-28.json).
- [Previous audit, S1/S2](./AUDIT_CODEX_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.md).

All **33 manifest entries** matched their SHA-256 hashes and byte sizes. The whole Python tree matched the declared **129 files**, fingerprint **ef2198d0ed5b2541cc646eb3c3e3d124b1b15fbd517d922c60300479a2a80a56**. The preserved round-2 manifest is included in the new manifest and also matched. This review is not STALE.

The reviewer inspected the changed approval helper, both deterministic call sites, subject/field validation, the new routing-to-speech tests and the existing shared speech/secret checks. Source, tests, MiMo reports, manifests, earlier audits, workflow state, pinned runtime and game files were left unchanged. Only this new English audit was created. Existing STATE/config describe another task and were not rewritten. No second agent, commit, push, deployment or dependency installation was used.

## Findings

### T1 — HIGH / P1: Deterministic Approval Bypasses the Raw Sensitive-Content Gate

**Locations:** `MartinAI/martin_ai/persona_speech.py:1024-1060`, especially the direct call to prepare_speech; `MartinAI/martin_ai/chasm_dialogue.py:473-479`; the fallback target-name renderer in `MartinAI/martin_ai/creatures.py`.

The approved-result approach is suitable for distinguishing validated factual/reference content from untrusted model claims. However, the new helper skips more than the claim guard: unlike process_reply, it never runs detect_sensitive(text) or contains_known_secret(text) on the original rendered text. Deterministic renderers can include dynamic Bridge strings such as target or equipment names; deterministic construction does not make those string values exempt from sensitive-content filtering.

The remaining contains_known_secret check in spoken_for_display runs after prepare_speech has transformed the text. It performs exact matching, so markup cleanup can change a configured secret and make that post-transformation check ineffective. The report's claim that the same secret filtering applies is therefore incorrect.

**Independent end-to-end reproduction using only synthetic data:**

1. Reuse the implementation's genuine homes + fake Engine/Bridge harness.
2. Set the Bridge target_name to the synthetic string `api_key=REVIEW_ONLY_SYNTHETIC`.
3. Run the actual `ask('кто твоя цель')` → factual renderer → RemoteSpeech.speak chain.
4. process_reply on the rendered answer returns **rejected_sensitive**, but the new deterministic result is **accepted**, and RemoteSpeech emits a speech_request containing `apikey=REVIEWONLYSYNTHETIC` inside the target description.

A separate helper probe sets OPENAI_API_KEY to the subprocess-local fake value `REVIEW_ONLY_SYNTHETIC_SECRET`. For rendered text containing that fake value, process_reply returns rejected_sensitive, while approved_deterministic_result plus spoken_for_display returns speech containing `REVIEWONLYSYNTHETICSECRET`. Underscore removal defeats the exact post-cleanup match. No real credential was requested, printed, used or stored in these probes.

**Expected:** bypassing claim verification for a trusted renderer must not bypass raw known-secret and sensitive-pattern filtering. Dynamic names remain data subject to that policy.

**Fix:** apply the same raw sensitive-content gates before any speech transformation or approval. Return a non-sensitive rejection result and ensure deterministic consumers return/use its safe display rather than an unfiltered original string. Preserve the approved factual-speech path for valid content. Add real secret-filter assertions to the new tests, covering both a sensitive-looking dynamic Bridge field and a fake configured value changed by markup cleanup. The current test named `test_s1_approval_binds_exact_text_and_still_filters_secrets` checks exact-display behavior and empty input but supplies no secret and makes no secret-filter assertion.

This is an actual outgoing-frame regression introduced by the approval path, not a request to weaken factual speech or to move reference rules back through the model-claim guard.

### T2 — MEDIUM / P2: One Martin Possessor Still Corroborates Another Subject's Health

**Location:** `MartinAI/martin_ai/persona_speech.py:549-642`, particularly the sentence-wide possessor gate and numeric current-health fallback.

The S2 fix verifies that all explicit `у <word>` possessors are `у меня`. It does not establish that all health assertions in that sentence describe Martin. A second subject using a different grammatical shape inherits permission from the first Martin clause, and matching numbers are still checked against Martin's HP.

**Independent reproduction:** with Martin health=40, max_health=100, target Troll and no opponent-health field, the complete process_reply pipeline returns **accepted** with nonempty spoken text for:

- `У меня 40 здоровья, тролль имеет 40 здоровья.`
- `У меня 40 здоровья и противник имеет 40 здоровья.`

Only the first clause is supported. The opponent's HP remains unknown, but its identical number is validated as Martin's current health. The original isolated examples `У тролля 40 здоровья.` and `У меня максимум 40 здоровья.` now correctly reject; the remaining failure is mixed-subject scope.

**Expected:** every accepted health assertion has a supported subject and field. One explicit Martin possessor must not grant sentence-wide authority to a different subject.

**Fix:** validate the subject of each health assertion while retaining the necessary shared subject for supported connected current/maximum statements. Reject unrecognized subject changes rather than relying only on the absence of another `у ...` phrase. Add both examples through process_reply and preserve the valid connected `У меня 40 здоровья и 100 максимального здоровья.` case.

## S1/S2 Assessment and Approval Boundary

| Previous item | What now works | Remaining issue |
|---|---|---|
| S1 — factual answers silently dropped | Real ask-routing → renderer → RemoteSpeech.speak tests now produce speech_request frames for health, reference star rules and UNKNOWN target-star answers. Generated unverified opponent-health output still receives no speech. Exact-display matching prevents a different answer from reusing the prepared spoken text. | The approval helper also bypasses raw sensitive-content filtering: T1. |
| S2 — wrong subject/maximum field | The original opponent-possessor and `максимум 40` examples reject. Supported current/maximum/percentage/connected shapes pass. | A mixed-subject sentence still transfers Martin's HP to the opponent: T2. |

Approval as a property of the validated deterministic code path is a reasonable design boundary. It should exempt only the checks that the renderer's validated construction actually replaces. Raw data filtering, correct subject scope, session validity and stale-output cancellation remain independent requirements. Model-output guard logic was not broadly disabled in this snapshot; the defect is the new deterministic route's missing raw filtering and the remaining health subject-scope gap.

The R1–R8 regression suite remains green, including the fresh-process pinned-runtime catalog test and correlated outgoing speak-frame checks. This does not close the new T1/T2 cases.

## Independent Validation

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Working directory for standard checks: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

| Check actually run | Exit | Result |
|---|---:|---|
| Manifest entries and Python tree verification | 0 | 33 entries / 129 Python files matched |
| `python.exe -B -m pytest -q -p no:cacheprovider` | 0 | **1961 passed in 49.80s**, including the 17 new S1/S2 cases |
| `python.exe -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed |
| `python.exe -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 129 files already formatted |
| `python.exe -B -m bandit -r martin_ai martin_live -q` | 0 | No findings |

Additional probes used actual process_reply, approved_deterministic_result, spoken_for_display and the new test module's real routing/rendering/RemoteSpeech harness in reviewer-owned temporary storage. They reproduced T1/T2 without changing source/tests or installing dependencies. Synthetic credential values were confined to the probe subprocess.

## Readiness and Review-Cycle Limit

This is the requested **third review**, reaching the workflow's default three-cycle limit. No automatic fourth review is initiated and no HIGH finding is waived. The remaining findings are escalated to the user for a decision on further remediation/review or an explicit exception; this report does not recommend acceptance with T1/T2 open.

Live game, real Bridge HTTP, microphone capture, audible playback, model generation and paid API calls were not tested by the reviewer. No DLL was built or deployed. Authoritative live star recognition remains incomplete because the target-level/star contract is still absent. Same-name target instances cannot yet be distinguished; some Russian catalog names remain documentation-level. These existing limitations remain disclosed rather than being inferred away from test success.

If further remediation is authorized, preserve the existing green regressions, address T1/T2 with the specified behavioral coverage, and issue a new handoff/manifest. Any extension beyond the third review must be explicit; this audit itself does not authorize deployment or claim live readiness.
