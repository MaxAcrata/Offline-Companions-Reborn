# Independent audit — MARTIN-PERCEPTION-GROUPS-01

Date: 2026-11-29 (Europe/Vilnius). Reviewer: Codex. Review cycle: **1 of 3 for GROUPS-01** (a new user-requested scope; PERCEPTION-AUDIO's third-cycle history is preserved).

**Verdict: NOT READY.** Basic plural warnings and grounded combat-time answers work in the submitted regressions. Three additional scenarios expose delivery-accounting and factual-answer defects not covered by that suite.

## 1. Scope and snapshot

Reviewed the GROUPS implementation report, handoff, task and manifest; actual Python source and tests; and the carried PERCEPTION-AUDIO delivery contract.

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`. Branch: `codex/martin-perception-groups-01`. HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b`. Dirty/untracked work remains part of the implementation identity; HEAD alone is insufficient.

The effective hash-bearing file set was reconstructed by overlaying PERCEPTION-AUDIO REV1/REV2/REV3 and GROUPS manifest entries. **All 30 effective source/test/report entries match their recorded size/hash.** GROUPS manifest SHA-256: `9df22a82dca39273f901a760ef2adf7e42c14f640f4e32232223145af3008c0c`. The staged DLL remains `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`; no C# change is claimed for GROUPS.

The generic workflow STATE/config/TASK still identify the unrelated MARTIN-PERSONA-A14-INTEGRATION task. They were left untouched; the explicit user review request and task-specific handoff govern this audit.

No source was edited. No game/microphone session, deployment, commit, push or dependency installation was performed. This audit is a new file and does not overwrite earlier artifacts.

## 2. Findings

### G1 — P1 / HIGH: acknowledgement commits the original group even when the child spoke a smaller group

Locations: `MartinAI/martin_ai/chasm_dialogue.py:425` onward; `MartinAI/martin_live/event_reactions.py:516–534`; original in-flight membership stored at `:513`.

The child correctly regenerates the current same-species count from its own fresh data. However, the acknowledgement carries only event/generation and the detector marks every original in_flight_id delivered. It never learns which members/count actually supported the final regenerated line.

Independent reproduction used real ReactionEngine and PersistentDialogue with matching world/session/companion identity, the same event id and correlation, and a temporary memory home:

1. The producer confirms A and B, emitting a two-troll event.
2. The child's fresh snapshot contains only A, so react_rendered returns `Вижу тролля.`.
3. A valid acknowledgement resolves the original event.
4. The tracker marks BOTH A and B delivered.
5. The next fresh producer sample contains A and B again; observe returns no update.

```text
child answer: Вижу тролля.
member states after ack: {'c:1': 'delivered', 'c:2': 'delivered'}
both visible next sample: []
```

Impact: the second enemy is silently accounted for although no plural warning was delivered, reproducing the user's missing-group-update symptom under changing snapshots. This violates the task's requirement that acknowledgement reflect the claimed member set.

The same routine copies each member's CURRENT high-water stars at ack time instead of its admitted/acknowledged tier. A separate probe admitted raw level 1 (0 stars), observed raw level 3 (2 stars) while in flight, and then acknowledged the original event: delivered_stars became 2 and the subsequent severity update was suppressed. A later observation must not be silently committed by an earlier delivery.

Required correction: bind resolution to the final approved group representation and its actual member/tier evidence, or discard/release an event whose membership changes and emit a new supported event. Commit only the delivered representation; do not read mutable current tier state as delivery evidence. Preserve strict generation matching and typed release/failure behavior.

Required regressions: two-member admission -> one-member child rendering -> valid speech/ack -> second member present again without three complete misses; membership replacement at unchanged count; added members during child rendering; severity increase while in flight. Route actual child result and speech/resolution frames together, checking tracker state and subsequent events, rather than testing shrink rendering and acknowledgement separately.

### G2 — P2 / MEDIUM: confirmed enemies with unknown species become a false empty-scene answer

Locations: `MartinAI/martin_live/perception.py`, enemy_groups / enemy_answer_text; `MartinAI/martin_ai/factual_queries.py:266–282`.

The validated enemy summary can contain a confirmed hostile, visible, living instance whose species code is not in the catalog. enemy_groups deliberately omits unnameable species. _enemies_answer then interprets the lack of nameable groups as a lack of confirmed enemies and returns an empty-scene statement for available coverage.

Independent call to the actual factual-answer helper:

```text
perception_status = available
perception_enemies = [{id: mod:1, species_code: modded_beast, distance_m: 10}]
answer = В зоне наблюдения сейчас не подтверждено врагов.
```

Impact: the exact category of misleading denial this task addresses remains reachable despite current positive hostility evidence. In a mixed known/unknown group, the answer silently omits the unclassified enemy. Unknown species is not unknown enemy presence.

Required correction: preserve the distinction between no confirmed instances and confirmed instances that cannot be named. Keep automatic unknown-species warnings disabled as specified, but explicit answers must acknowledge confirmed unclassified enemies or clearly qualify that only identified species are listed. Do not guess their species or infer hostility from catalog knowledge. Add unknown-only and mixed known/unknown factual-answer regressions using a real validated perception block.

### G3 — P2 / MEDIUM: complete-to-partial transition loses the lower-bound qualifier at the speech boundary

Locations: `MartinAI/martin_ai/chasm_dialogue.py:462–469`; `MartinAI/martin_ai/remote_speech.py:108–130`.

The child renders lower-bound wording based on its perception_status, but enemy_warning_guard stores only species_id and count. The final speech-boundary check verifies count and ignores coverage status. If coverage turns partial after child rendering while two observations remain, the old exact-count line is dispatched without `как минимум`.

Independent RemoteSpeech probe with an approved `Вижу двух троллей.` result, a two-member guard, and fresh partial evidence for two trolls emitted:

```text
speech_request.text = Вижу двух троллей.
```

Expected under task section 3.C and report section 4.3: preserve lower-bound wording at BOTH boundaries, e.g. `Вижу как минимум двух троллей.`, or discard/release and regenerate a supported line. The current count-shrink test does not cover a coverage-status change without count change.

Required correction: carry the claimed coverage semantics in the deterministic guard and compare against fresh evidence. A transition to weaker coverage must regenerate through the approved deterministic path or negatively resolve the obsolete line. Do not mutate approved text without rebinding its speech result. Test available -> partial with unchanged count, partial -> available, and unavailable transitions.

## 3. Documentation and evidence qualifications

- The report explicitly says the live endpoint was unreachable. A DLL hash read from profile New proves the on-disk file inspected, not which assembly a running game loaded. Rename the report/manifest's loaded-DLL assertion accordingly until an actual running-instance identity is captured.
- The quoted user sentence being absent from the inspected Python source supports an inference that free dialogue produced it; without a captured intent/turn/runtime trace, it does not conclusively establish the producing process/path. Label that attribution as an inference.
- Occasional-repeat investigation remains appropriately OPEN/evidence-limited. Passing duplicate-ack tests do not explain the user's intermittent observations. Capture observation/event/resolution evidence on recurrence.
- The user's audio acceptance is provisional with known residual echo; it is not a code finding or an audio fix in this task. T2 remains OPEN and is not waived here.

## 4. Independent verification

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`; Python checks from the worktree's MartinAI directory.

| Check | Result |
| --- | --- |
| `-B -m pytest -q -p no:cacheprovider` | **2108 passed in 54.40 s**, exit 0 |
| Ruff check: martin_ai, martin_live, tests, martin_integration | PASS |
| Ruff format --check on the same roots | PASS, 135 files |
| Bandit: martin_ai, martin_live | PASS |
| Additional behavioral probes | Reproduced G1, G2 and G3 |
| Manifest chain and staged DLL hash | Verified |
| C# builds/tests | Not rerun: no C# delta; staged hash unchanged |
| Actual game, endpoint capture, headset/microphone, deployment | NOT RUN |

The temporary memory home and mocks in the probes isolate file/hardware dependencies. They establish Python protocol behavior, not actual audio playback or live collector completeness.

## 5. Next revision

Keep the implemented plural grammar, combat-time explicit answers, distinct-ID counting, partial-scan loss protection, strict delivery provenance, single speech owner and health formatting. Correct G1–G3 and add combined regressions that connect final child representation to acknowledgement state. Correct the evidence labels above. Publish a new English report/handoff/immutable manifest without overwriting the reviewed snapshot.

A successful source review will still require the user's game-session acceptance of one enemy -> second enemy -> one plural update, unchanged-group silence, explicit combat-time questions and safe PTT interruption. No deployment is authorized by this audit.