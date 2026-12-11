# Independent audit REV2 — MARTIN-PERCEPTION-GROUPS-01

Review date: 2026-11-30 (Europe/Vilnius). Submitted report date: 2026-11-29. Reviewer: Codex. Review cycle: **2 of 3 for GROUPS-01**.

**Verdict: NOT READY.** Original G2 (unknown-species denial) and G3 (coverage downgrade) are fixed in the reviewed source. G1 is PARTIAL: the child's final member representation now travels to acknowledgement, but it is not revalidated by identity at the last speech boundary, and missing/malformed representation still commits the original group.

## 1. Snapshot and scope

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`. Branch: `codex/martin-perception-groups-01`. HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b`. Dirty/untracked source is part of the reviewed implementation.

Reviewed the REV2 report/handoff/manifest, actual source and regressions against the first GROUPS audit. Overlaying the hash-bearing entries of PERCEPTION-AUDIO REV1/REV2/REV3 and GROUPS REV1/REV2 produces **32 effective source/test/report entries; all match size and SHA-256**.

REV2 GROUPS manifest SHA-256: `60f6fb652d9c2773033597b1b1a09524c10c9eaff2c783270d11bddea4761189`.

Staged MartinBridge DLL remains `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`. No C# delta is claimed or reviewed in this revision. The unrelated generic workflow STATE/config/TASK were read and preserved; task-specific user authorization and the REV2 handoff govern this review.

No implementation files were edited. No upstream integration, dependency installation, game/audio session, deployment, commit or push was performed. This audit is a new file.

## 2. Findings

### R2-G1 — P1 / HIGH: equal-count membership replacement after child rendering still acknowledges the wrong enemies

Location: `MartinAI/martin_ai/remote_speech.py:116–146`; acknowledgement path in `martin_ai/unified_gui.py:895` and `martin_live/event_reactions.py:524` onward.

The child now freezes members in enemy_warning_guard, and that representation reaches the GUI acknowledgement. However, RemoteSpeech revalidates only same-species count and coverage. It never verifies that those frozen member IDs still support the line. If B disappears and C replaces it after the child rendered A+B, the current count remains two, so the speech frame still carries delivered=[A,B] although the fresh evidence supports A+C.

Independent reproduction connected the actual PersistentDialogue, RemoteSpeech, Panel handlers, Worker.control, LivePolicy and ReactionEngine. Memory transport/player were mocked; Bridge snapshots were controlled, with the same event/correlation/identity/generation end to end:

1. Producer confirms A+B and admits the group event.
2. Child renders `Вижу двух троллей.` with members A+B.
3. Before speak, the producer and the speech-boundary snapshot confirm A+C. B has only two complete-scan misses, so it remains tracked without a proven full loss.
4. RemoteSpeech dispatches the old line with delivered members A+B; GUI/worker acknowledge that representation.
5. Tracker states become A=delivered, B=delivered, C=observed. Returning A+B at the next sample yields no new event.

```text
child members: [c:1, c:2]
fresh speech-boundary members: [c:1, c:3]
speech_request.delivered: [c:1, c:2]
ack.delivered_members: [c:1, c:2]
tracker: c:1=delivered, c:2=delivered, c:3=observed
next A+B sample: []
```

Impact: the original G1 accounting defect remains reachable at the later boundary. An absent member is marked delivered, while the actual replacement is not covered by the acknowledgement. This can suppress a subsequent instance warning or cause an unnecessary repeated group update. The count statement itself remains numerically supported; it is the member-specific delivery accounting that is wrong.

Required correction: validate the frozen member IDs against fresh same-species evidence as well as count/coverage. If a claimed member no longer qualifies, either release/discard and regenerate a new event or rebind the approved representation and its acknowledgement consistently. Do not acknowledge an old member set solely because another set has the same count. Growth that leaves the claimed members valid should preserve added-instance eligibility.

Required regression: actual child rendering A+B -> same-count replacement A+C at the final RemoteSpeech boundary -> GUI/worker resolution -> next A+B/C samples. Assert outgoing frames, delivered IDs, tracker states and cooldowns together. Keep strict generation/owned-turn/PTT fences.

### R2-G2 — P2 / MEDIUM: missing or malformed delivered members fail open to the original group

Locations: `MartinAI/martin_live/voice_worker.py:308`; `martin_live/event_reactions.py:524–567`, `:1062` onward.

The new representation is optional. ack_event falls back to the original admitted members whenever delivered is absent, empty or invalid. The engine consumes the in-flight request and commits pacing before a valid final representation is established. In particular, after a child shrink, there is no basis to assume that the original group was delivered just because this metadata is missing.

Independent fault-injection probe admitted two confirmed enemies and sent exact-generation acknowledgements with each of these delivered values:

```text
None   -> accepted=True; A=delivered, B=delivered
[]     -> accepted=True; A=delivered, B=delivered
[None] -> accepted=True; A=delivered, B=delivered
```

This is the fallback documented in REV2, not an unexpected serialization exception. Its behavior is unsafe for the task's new group protocol: it recreates original-group acknowledgement precisely when final delivery evidence is unavailable. Capture-generation validation alone does not validate the group representation.

Required correction: require a valid final representation for runtime group acknowledgements; fail closed or issue an explicit typed release when it is absent/malformed. Validate nonempty bounded distinct member IDs, species ownership and allowed tier evidence before changing tracker state or pacing, and use one validated representation for both. If a legacy non-group helper is needed, separate/version it rather than implicitly applying its fallback to group runtime frames. A malformed frame must leave the valid request resolvable by a subsequent correct acknowledgement.

Required regressions: through Worker.control, exercise missing/empty/wrong-type entries, duplicate IDs, foreign-species IDs and invalid tiers after a shrunk child rendering. None may commit unspoken members or cooldown; the subsequent valid final representation must resolve once.

## 3. Disposition of the first GROUPS audit

| Original finding | Result in REV2 |
| --- | --- |
| G1: original group/tier committed after a smaller child line | **PARTIAL.** Normal child-shrink/member/tier propagation is improved and its regressions pass; final-boundary replacement and metadata fallback remain (R2-G1/R2-G2). |
| G2: unknown species yielded false absence | **FIXED in reviewed source/regressions.** Confirmed unclassified instances are distinguished from an empty scene; mixed answers disclose them. |
| G3: available -> partial lost lower-bound semantics | **FIXED in reviewed source/regressions.** Coverage rides the guard and exact claims are rejected when evidence weakens; conservative lower-bound claims survive stronger coverage. |
| Evidence labels | Corrected: on-disk DLL identity and free-dialogue attribution as an inference. |
| Occasional-repeat investigation | OPEN, evidence-limited; not declared solved by passing tests. |
| Audio / T2 | Provisional audio acceptance with residual echo; T2 remains OPEN. Neither is waived. |

The report's G1 source-complete claim should be downgraded until the final speech/ack evidence is consistent across the remaining cases. This review does not reopen the already closed PERCEPTION-AUDIO review cycle or alter its history.

## 4. Independent checks

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`; Python checks from the worktree's MartinAI directory.

| Check | Result |
| --- | --- |
| `-B -m pytest -q -p no:cacheprovider` | **2118 passed in 56.38 s**, exit 0 |
| Ruff check --no-cache: martin_ai, martin_live, tests, martin_integration | PASS |
| Ruff format --check --no-cache on the same roots | PASS, 135 files |
| Bandit: martin_ai, martin_live | PASS |
| Effective manifest chain / staged DLL | Verified |
| Additional integrated membership-replacement probe | Reproduced R2-G1 |
| Additional malformed-representation probes | Reproduced R2-G2 |
| C# build/tests | Not rerun; no C# delta and staged hash unchanged |
| Actual game, headset/microphone, running child/model, deployment | NOT RUN |

Initial Ruff invocations failed while trying to write cache files outside the permitted write area; repeating with --no-cache completed successfully. This was an execution-environment limitation, not a source failure. Probes used temporary memory homes and controlled Bridge replies; they do not establish real audible/gameplay acceptance.

## 5. Next handoff

Address R2-G1/R2-G2 without weakening raw-content guards, UNKNOWN semantics, exact capture-generation matching, typed admission release, owned-turn cancellation or the single output owner. Keep the fixed unknown-species answers and coverage handling, compact health wording and preserved dirty work.

Publish a new English report/handoff/immutable manifest; preserve REV1/REV2. The next GROUPS review is cycle 3 of 3; unresolved HIGH findings then require explicit escalation, not a cycle reset. Manual gameplay acceptance and the separately carried T2 issue remain independent requirements. No update from upstream or deployment is authorized by this audit.