# Codex Audit — Creature Identification, Snapshot Cycle 4

Date: 2026-11-28 (Europe/Vilnius).
Task: MARTIN-CREATURE-IDENTIFICATION-01.
Verdict: **NOT READY — T1 resolved; T2 remains open, MEDIUM/P2.**

## Snapshot and Scope

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
Branch: `codex/martin-creature-identification-01`.
HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b` plus the manifest-defined dirty files.

Reviewed:

- [Cycle-4 handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_ROUND3_FIXES_2026-11-28.md).
- [Implementation report, section 9 and section 8 correction](./IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Cycle-4 manifest](./MANIFEST_CREATURE_IDENTIFICATION_ROUND3_FIXES_2026-11-28.json).
- [Prior audit, T1/T2](./AUDIT_CODEX_CREATURE_IDENTIFICATION_ROUND3_2026-11-28.md).
- Actual changed helpers, deterministic consumers, complete generated-reply speech path and behavioral tests.

All **36 manifest entries** matched their SHA-256 hashes and byte sizes. The whole Python tree also matched: **129 files**, fingerprint **c61bf9f073fc756524b52ac00a0045b9076a2b0bdb78a3f7bf0cedfa2e167fe1**. Earlier manifests are included in the new manifest and matched their preserved content. The review is not STALE.

The user's submission of the new cycle-4 snapshot was treated as continuation of the requested independent audit beyond the default cycle limit. Existing workflow STATE/config describe another task and were not changed. No source, tests, implementer reports, manifest, earlier audit, pinned runtime or game profile was modified. Only this new English audit was created. No additional agent was dispatched; no commit/push/deployment or dependency installation was performed.

## Remaining Finding

### T2 — MEDIUM / P2: Unrecognized Health-Subject Changes Still Inherit Martin's Snapshot

**Locations:** `MartinAI/martin_ai/persona_speech.py:551-553` (`_HEALTH_SUBJECT_SHIFT`) and the per-segment check in `_health_numbers_corroborated` at `:597-609`.

The remediation rejects a health-assertion segment only when its verb matches a short list such as имеет/получил/набрал. The validator then falls back to the sentence-wide Martin possessor and matching numbers. Unknown subject/verb shapes therefore succeed rather than remaining unverified. This is the same T2 subject-scope defect, not a new feature request or a requirement for unlimited natural-language understanding.

**Independent reproduction:** Martin's snapshot has health=40 and max_health=100, with a target named Troll and no opponent-health telemetry.

| Generated reply | Observed process_reply result |
|---|---|
| `У меня 40 здоровья, тролль имеет 40 здоровья.` | rejected_unverified_claim, spoken=None — original example fixed |
| `У меня 40 здоровья и противник имеет 40 здоровья.` | rejected_unverified_claim, spoken=None — original example fixed |
| `У меня 40 здоровья, противник сохранил 40 здоровья.` | **accepted**, same spoken text |
| `У меня 40 здоровья, а тролль — тоже 40 здоровья.` | **accepted**, same spoken text |
| `У меня 40 здоровья и 100 максимального здоровья.` | accepted — supported shared-subject form preserved |

The third example was also reproduced through the actual **PersistentDialogue.ask → generated-output guard → RemoteSpeech.speak** chain using the existing genuine homes/fake Engine harness in reviewer-owned temporary storage. The result was accepted and produced this outgoing frame:

```text
speech_request:
  text: У меня 40 здоровья, противник сохранил 40 здоровья.
  session: {world_uid: world, session_epoch: '7', companion_id: npc-id}
```

The opponent's HP is unknown. Equality with Martin's own HP does not corroborate the second assertion. No model or audio device was used; the observation is an actual outgoing speech-request frame, not an assertion that audible playback occurred.

**Required correction:** replace the default-allow subject-shift blacklist with a narrow supported-shape check. Each health assertion must either explicitly describe Martin, or be a recognized subjectless current/maximum/percentage continuation of a Martin-health assertion. If another subject or an unsupported health clause appears, reject the sentence. Preserve decimal handling and the required connected current/maximum form. This can remain a small conservative parser; it does not require broad NLP or a larger model.

Adding “сохранил” and more individual verbs to `_HEALTH_SUBJECT_SHIFT` would patch these examples but retain the same defect. A no-verb elliptical target assertion demonstrates why a verb blacklist cannot establish subject ownership. Add behavioral tests for unsupported clauses and subject changes, including a case through the generated-reply-to-speech chain.

The report's T2=FIXED entry should be corrected to partial until this default-allow behavior is removed or the user explicitly accepts the limitation.

## T1 Verification

T1 is resolved in the reviewed paths:

- `approved_deterministic_result` now applies detect_sensitive and contains_known_secret to raw rendered text before prepare_speech.
- Both deterministic consumers return the safe rejection display rather than the unfiltered original; react_rendered also clears its target guard on sensitive rejection.
- Independent repeats of the sensitive-looking Bridge target name and the fake configured underscore-containing secret produced `Ответ не может быть показан.`, decision rejected_sensitive and **zero outgoing speech_request frames**.
- Valid factual health/star speech tests remain green; the approval path still exempts only claim verification, not raw sensitive-content filtering.

All credential-shaped values used for verification were synthetic. The fake OPENAI_API_KEY value was set only inside the probe subprocess. No real credential was requested, printed, stored or sent.

## Independent Validation

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Standard-check working directory: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

| Check actually run | Exit | Result |
|---|---:|---|
| Manifest file hashes/sizes and whole Python tree | 0 | 36 entries / 129 Python files matched |
| `python.exe -B -m pytest -q -p no:cacheprovider` | 0 | **1970 passed in 50.55s** |
| `python.exe -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed |
| `python.exe -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 129 files already formatted |
| `python.exe -B -m bandit -r martin_ai martin_live -q` | 0 | No findings |

The full suite includes the nine new T1/T2 cases and previous fresh-process/import, event-cancellation, speech-correlation and factual-speech regressions. The passing assertions cover the listed blacklist verbs; they do not exercise the default-allow cases above. Additional actual pipeline probes reproduced both the repaired original examples and the residual T2 failure. No source tests were changed by the reviewer.

## Acceptance Boundaries

This cycle closes the previously open HIGH/P1 finding T1. No HIGH finding is waived. T2 remains a grounded-response correctness defect with a demonstrated outgoing speech request, so a READY recommendation is not supported for this snapshot.

The default three-cycle limit had already been reached; this review covers the user-submitted cycle-4 snapshot and does not automatically start another remediation/review cycle. Further work or an exception remains the user's decision. If work continues, focus on the T2 validation boundary rather than expanding a blacklist and regenerate the handoff/manifest after changes.

No live game, real Bridge HTTP, microphone recording, audible playback, real model generation or paid API request was exercised. No DLL was built or installed. Live star recognition is still incomplete because the authoritative target-level/star fields are absent; same-name target instances and some catalog-localization details remain unverified. These disclosed limitations are separate from the remaining T2 code defect and are not resolved by unit-test counts.

