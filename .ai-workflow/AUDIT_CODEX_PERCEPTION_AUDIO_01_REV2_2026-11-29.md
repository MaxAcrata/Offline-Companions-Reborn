# Independent audit REV2 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius). Reviewer: Codex. Review cycle: **2 of 3** for this task.

**Verdict: NOT READY.** F2 (partial scans) and F3 (HP validation) are fixed in the reviewed source. F1 is only partially fixed: engine-level admission now preserves pending sightings, but normal GUI forwarding cancels the very delivery it must acknowledge, and repeated GUI admission rejections exhaust the warning. Passing tests do not establish the claimed complete delivery pipeline.

## 1. Reviewed snapshot and evidence

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`; branch `codex/martin-perception-audio-01`; HEAD `6afad4108b1e191520558cf19b99f4926739dd7b`. Dirty/untracked work remains part of the implementation identity.

Reviewed the REV2 report, handoff, manifest, actual runtime code and tests, alongside the previous audit and task. All **11** REV2 hash-bearing source/report entries match their size/hash. All **12** unchanged hash-bearing REV1 entries outside the superseded file set also match. The unchanged staged Bridge DLL matches its manifest before/after builds.

- REV2 manifest SHA-256: `45ea05e3c134fbfd6ae9d6b13f20ffd18f10b1bb37fde6f1f6bf1d9a7b33175a`.
- Python tree: **135 .py files**, fingerprint `d4fdf05875bb5af9089a885f78cf0e02129f155902adeab92bc766b919e1619f` (sorted repository-relative POSIX path, NUL, raw content, NUL).
- Staged DLL SHA-256: `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`.

The generic workflow STATE/config/TASK still describe the separate MARTIN-PERSONA-A14-INTEGRATION task. This audit follows the user's explicit request and the task-specific REV2 handoff; those unrelated workflow files were not rewritten.

Source was read-only. Hardware/game sessions, deployment, commit and push were not performed. This audit is a new file; previous artifacts were preserved.

## 2. Findings

### R2-1 — P1 / HIGH: normal reaction forwarding discards its own pending acknowledgement

Locations:

- `MartinAI/martin_ai/unified_gui.py:546` — Panel.send emits a new `turn` control frame for a forwarded reaction.
- `MartinAI/martin_live/voice_worker.py:595` — processing `turn` invalidates the generation and calls notify_epoch.
- `MartinAI/martin_live/voice_worker.py:276` — notify_epoch unconditionally discards every in-flight reaction.
- `MartinAI/martin_ai/unified_gui.py:852` onward — the later outgoing speak frame triggers an ack for the now-removed request.

The normal path is `ENEMY_SPOTTED -> forward_game_event -> Panel.send -> turn -> notify_epoch -> discard_in_flight`. It releases the same sighting before its own speech/ack returns. Thus a successful speech request cannot mark that sighting delivered or commit its cooldown. The next valid sample can emit another event for the same enemy, and the cycle repeats. A retry can also start a new turn and interrupt the previous queued speech.

Independent probe connected actual Panel control emissions to actual Worker.control, with actual ReactionEngine and LivePolicy. Hardware/model initialization was omitted; player and event output were mocked, the memory transport accepted the /react command, and a deterministic child answer/speech_request was supplied. Three successive fresh samples of the same visible hostile troll produced:

```text
Before each forward: event is in engine._in_flight
After forward's turn frame: event is absent from engine._in_flight
After outgoing speak + game_event_ack: sighting state = observed; cooldown = {}
Outgoing control types:
  turn, speak, game_event_ack,
  turn, speak, game_event_ack,
  turn, speak, game_event_ack
Worker speech queue: 3 jobs for the same continuously present instance
```

This is an integration defect, not a demand for audible completion as the ack boundary. It fails even at the implementer's documented outgoing-speak boundary.

Required correction: preserve the admitted reaction across establishment of its own speech turn using explicit correlated ownership. Keep cancellation of unrelated/obsolete work and the existing capture-generation fences strict. Do not remove notify_epoch cancellation globally or accept arbitrary generations as a shortcut. Make the engine's sent generation and acknowledgement contract agree with the reaction's authorized turn.

Required regression: route **all** actual GUI control frames through Worker.control, including `turn`, with a real LivePolicy/ReactionEngine. One admitted reaction, one outgoing speak, one valid ack must leave the sighting delivered with committed pacing; subsequent continuous sightings stay silent. Then prove PTT, unrelated new input, rebind and reconnect still cancel obsolete work. The current helper `reaction_frames` in `tests/test_audit_perception_audio_01_regressions.py:311` excludes turn frames, and its GUI tests mock the worker, which hides this interaction.

### R2-2 — P1 / HIGH: GUI admission rejection spends the four-failure bound and loses the warning

Locations:

- `MartinAI/martin_ai/unified_gui.py:649–659` — failed GUI admission emits game_event_nack without a rejection class.
- `MartinAI/martin_live/voice_worker.py:640–641` — every such frame calls ReactionEngine.nack.
- `MartinAI/martin_live/event_reactions.py:951–959`, `:501–526` — all nacks count as failed delivery attempts and eventually set exhausted.

Engine-local PTT/memory admission releases without a failed attempt, but GUI turn-pending/busy rejection takes the failed-attempt path. This contradicts REV2 section 3, whose table explicitly says GUI admission rejection and /react send failure return to observed with no attempt spent.

Independent probe held `Panel.pending_turn=True` and routed four successive fresh requests through actual forward_game_event -> Worker.control. No reaction was forwarded to the memory child. Results:

```text
After four GUI rejections: state = exhausted; failures = 4
After pending_turn=False with the same visible hostile still present:
  ReactionEngine.observe(...) == []
```

Impact: a user turn lasting a few polling intervals can permanently suppress that enemy's pre-attack warning until proven loss/reacquisition. New event ids and revalidation do not prevent this loss.

Required correction: carry a typed resolution reason and distinguish admission release/cancellation from a failed attempt after actual child/speech processing. GUI admission rejection must not exhaust the sighting. Preserve a bounded policy for genuine repeated failures/timeouts and correlate every resolution with its original event/generation.

Required regressions: more than four GUI turn-pending/busy rejections, followed by idle while the same enemy remains confirmed; exactly one successful later delivery. Add equivalent failed-send and GUI cancellation scenarios, not only one isolated nack assertion. Keep the existing engine-local fence tests.

### R2-3 — P2 / MEDIUM: generation acknowledgement validation fails open for missing or wrong types

Location: `MartinAI/martin_live/event_reactions.py:939–945` (ReactionEngine.ack); `MartinAI/martin_live/voice_worker.py:632–641` (control frame handling).

The mismatch check runs only when capture_generation is a non-None exact int and the sent generation is non-None. It therefore accepts missing, boolean and string generations for an event actually sent with generation 7. The nack control path ignores capture_generation entirely.

Independent probe created a fresh in-flight event with sent generation 7 before each acknowledgement:

| Supplied ack generation | Actual result |
| --- | --- |
| None / omitted | accepted; delivery committed |
| True | accepted; delivery committed |
| "7" (string) | accepted; delivery committed |
| -1 or 8 | rejected |
| 7 | accepted |

Impact: the advertised event-id **and capture-generation** correlation is not enforced at the runtime control boundary. Existing stale-generation regression checks only a different valid int and misses malformed/missing provenance.

Required correction: require an exact nonnegative integer generation and equality with the stored sent generation for runtime ack/nack frames, fail closed on missing or malformed provenance, and define any test-only uncorrelated helper separately. Rejected malformed resolutions must leave the valid request resolvable. Add wrong-type/missing/foreign/duplicate ack and nack coverage through Worker.control.

## 3. Previous audit disposition

| Previous item | REV2 audit result |
| --- | --- |
| F1: emission consumed undelivered sightings | **PARTIAL**. Observed/in-flight/delivered states and engine-local release exist; normal turn integration and GUI rejection remain broken (R2-1, R2-2). |
| F2: partial omissions erased announced instances | **FIXED in source and automated regressions**. Misses accumulate only on available/nontruncated scans; threshold now uses >= 3. |
| F3: HP above 100 discarded | **FIXED in source and automated regressions**. Separate health validation retains 600/600 and rejects invalid values; documented health bound is separate from distance. |
| Audio root-cause claim | Corrected to supported lifecycle hypothesis. Real controlled A/B and audible acceptance remain OPEN. |
| Staged vs deployed wording | Corrected; staged hash is not runtime evidence. |
| Isolated profile configuration | Documentation now explicitly identifies the hardcoded New config path and requires endpoint/token/DLL/capability/session verification. No isolation or deployment was performed. |
| Prior T2 relative-health grounding | **OPEN**, carried; not reassessed as fixed or waived here. |

The source-complete delivery claim in REV2 sections 1 and 5 must be downgraded until R2-1/R2-2 are corrected and tested together. The documented presentation-only acknowledgement boundary was assessed as the stated design; it does not remedy these findings.

## 4. Independent checks

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`; Python checks from the worktree's MartinAI directory.

| Check | Result |
| --- | --- |
| `-B -m pytest -q -p no:cacheprovider` | **2082 passed in 55.69 s**, exit 0 |
| Ruff check: martin_ai, martin_live, tests, martin_integration | PASS |
| Ruff format --check on the same roots | PASS, 135 files |
| Bandit: martin_ai, martin_live | PASS |
| MartinBridge.Tests Release build --no-restore | PASS, zero warnings/errors |
| MartinBridge.Tests executable against Bridge source directory | **514 passed, 0 failed** |
| MartinBridge Release/net472 build --no-restore | PASS, zero warnings/errors; DLL hash unchanged |
| Additional integrated behavioral probes | Reproduced R2-1, R2-2 and R2-3 |
| Audio/microphone/headphones, actual game perception/stars, deployment | NOT RUN; acceptance remains OPEN |

No Tk or loopback-test failure occurred in this review run. Existing .NET restore assets were used; no dependencies were installed.

## 5. Handoff for the next revision

Address R2-1/R2-2 together: a fix to only one lifecycle layer is insufficient. Add strict resolution provenance for R2-3. Keep F2/F3 fixes, deterministic text regeneration, output guard, PTT/cancellation fences, compact health wording, single audio owner and carried T2 status intact.

Publish a new report/handoff/immutable manifest without overwriting REV1/REV2. The next independent review is cycle 3 under the existing task's three-cycle limit; unresolved HIGH findings then require escalation rather than resetting the task's review count. Audible and live-game acceptance remain separate requirements even after source issues are resolved. This verdict does not authorize deployment.