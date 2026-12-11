# Independent Codex Audit — MiMo Creature Identification and Grounding Fixes

Date: 2026-11-28 (Europe/Vilnius).
Task: MARTIN-CREATURE-IDENTIFICATION-01.
Verdict: **NOT READY** — 3 HIGH/P1 and 5 MEDIUM/P2 findings.

## Reviewed Material and Scope

- [Implementation report](./IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md).
- [Task specification](./TASK_MIMO_CREATURE_IDENTIFICATION_AND_AUDIT_FIXES_2026-11-28.md).
- [Previous grounding audit](./AUDIT_CODEX_CONTEXT_GROUNDING_2026-11-28.md).
- Actual tracked diff, new source/test files, process bootstrap, GUI/memory/speech consumers and relevant existing tests.

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
Branch: `codex/martin-creature-identification-01`.
HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b` plus the current uncommitted changes.

The branch, HEAD and file inventory agree with the handoff. The handoff does not contain a content fingerprint of the dirty files, so exact retrospective equality with the handoff snapshot cannot be established from those documents alone. No observed change justifies a STALE verdict; this audit evaluates the current snapshot.

Current Python snapshot fingerprint: **71938684c1bd7ecc39e2c942d3a10ba77e4f0e1503317fa77c20afafc1fca0aa** for 127 `.py` files below `MartinAI`. Algorithm: sort file paths, then SHA-256 of each repository-relative POSIX path encoded UTF-8, NUL, raw file bytes, NUL, concatenated in that order. `__pycache__` excluded.

Codex acted as an independent source reviewer at the user's explicit request. No second agent was dispatched. Existing workflow STATE/TASK/config belong to MARTIN-PERSONA-A14-INTEGRATION and were not rewritten or used to claim approval of this task. Source code, MiMo reports, runtime packages, game profiles and existing audit files were not modified. Only this new audit report was created. No commit, push, deployment, dependency installation or destructive rollback was performed.

## Findings

### R1 — HIGH / P1: The Voice Worker Cannot Import the New Creature Catalog

**Locations:** `MartinAI/martin_live/event_reactions.py:236` and `:537`; `MartinAI/martin_live/voice_worker.py:45` and `:218`.

The audio worker deliberately bootstraps `martin_ai` from the pinned COMBAT runtime before the current worktree. The new catalog exists only in the current worktree's `martin_ai/creatures.py`. Both `_target_events()` and the TARGET_ACQUIRED renderer import `martin_ai.creatures`, which is absent from the pinned package. Having the current project later in sys.path does not extend an already imported regular package's search path.

**Reproduction:** execute the actual `voice_worker.py` `bootstrap()` in a fresh Python process with `MARTIN_VOICE_RUNTIME=D:/Projects/Ai-character-A13-runtime-v3`. Compatibility checks pass. `martin_ai.__file__` resolves to that pinned runtime; importing `martin_ai.creatures` raises `ModuleNotFoundError: No module named 'martin_ai.creatures'`. With the identical import ordering, consume a no-target baseline and then a Troll target through `ExtendedEventDetector`: acquisition raises the same exception. The worker callback catches all exceptions and silently returns, so the new warning is lost rather than becoming a visible startup failure.

**Expected:** the real isolated audio process can identify a target and emit its warning without modifying the pinned runtime or mixing incompatible packages.

**Fix:** move shared catalog/reference logic to a namespace accessible to both process import layouts, or pass the raw validated event to a process that owns the catalog. Keep pinned package isolation intact. Add a fresh-process test using the actual bootstrap and a target transition, not only an in-process test that imports the current `martin_ai` first. Surface bounded diagnostics for reaction failures.

### R2 — HIGH / P1: capture_generation Is Produced but Never Enforced

**Locations:** `MartinAI/martin_live/voice_worker.py:226`; `MartinAI/martin_ai/unified_gui.py:540-591` and `:600-615`.

The worker attaches `capture_generation` and `captured_at_utc`, but GUI admission never reads them and forwarding drops them. The child cannot check them either. `voice_hold` blocks admission only while the PTT utterance is unresolved; clearing the hold does not permanently invalidate events captured before that PTT. Session identity checks also cannot distinguish a reconnect to the same world/epoch/companion.

**Reproduction:** using the implementation's headless `panel()` and `game_frame()` fixtures, create an event, set `capture_generation=-100`, deliver recording_started followed by a terminal blocked route, then call `game_event_decision(old_frame)`. Result: **`(True, '')`**. The old event is admitted after the newer PTT, despite its obsolete cancellation generation. Missing or arbitrary generations are equally unchecked.

**Expected:** an event invalidated by new PTT/reconnect/rebind remains invalid after the temporary busy state ends, even when its wall-clock timestamp is still inside the 120-second age bound.

**Fix:** define an enforceable cancellation/admission epoch and preserve it end to end, with process-aware comparison at every required boundary. Advance it on PTT and reconnect/rebind. Add a regression where the stale event is delivered after PTT completion, plus a same-binding reconnect case. The current test only rejects while voice_hold is active and therefore does not demonstrate permanent invalidation.

### R3 — HIGH / P1: A Suppressed Reaction Can Still Be Spoken as the New Turn

**Locations:** `MartinAI/martin_ai/unified_gui.py:657-668` and `:700-708`; the memory speech protocol in `MartinAI/martin_ai/remote_speech.py`.

The new answer handler suppresses an obsolete reaction's display when react_turn differs from the current turn, but immediately clears react_turn. The separate speech_request frame carries only text and session. Its handler then stamps it with the mutable current `self.turn` rather than the originating reaction turn. Consequently, the old text can be forwarded under a new valid turn ID; the worker's existing turn check sees the new ID and cannot identify the text as obsolete. Memory and audio producer events can interleave; suppressing answer alone does not suppress its later speech request.

**Reproduction:** set react_turn to `reaction-old` and current turn to `ptt-new`; deliver the old reaction's answer (display is suppressed), then its speech_request with the same bound session. The actual handler emits:

```text
{'type': 'speak', 'text': 'Old reaction text', 'turn': 'ptt-new', 'session': <current binding>}
```

This is a headless reproduction of the actual handler, without opening an audio device. It proves incorrect forwarding, not an observed audible playback.

**Expected:** display, speech requests and terminal events remain correlated to their originating turn; obsolete text must not acquire a newer turn's authorization.

**Fix:** carry a correlation token through the memory request, answer, speech_request and terminal phases. Validate that token rather than relabeling responses with the latest GUI turn. Add an interleaving test that checks outgoing speak frames after a suppressed answer, not only absence from the displayed transcript.

### R4 — MEDIUM / P2: F3 Still Validates Numbers Without Validating Their Assertion

**Locations:** `MartinAI/martin_ai/persona_speech.py:544-585`, `:352-369` and `:710-732`.

The new helper validates numeric equality but ignores negation and comparison semantics. It also validates individual split clauses, allowing later asserted values to escape the health-claim detector. Therefore F3 is only partially fixed.

**Reproduction:** with health=40 and max_health=100, `process_reply(..., facts=facts)` returns **accepted** with nonempty spoken text for all of:

- `У меня не 40 здоровья.`
- `У меня больше 40 здоровья.`
- `У меня меньше 40 здоровья.`
- `У меня 40 здоровья и 999 максимального здоровья.`

The first three contradict the actual current value. In the fourth, the false maximum survives because the sentence is split and the second clause is not treated as a health assertion requiring validation.

**Expected:** the full assertion, including polarity, comparisons and every stated value, must agree with the snapshot or remain unverified.

**Fix:** recognize only fully supported health-assertion shapes, reject ambiguous operators, and retain subject/field scope across connected clauses. Add these cases through the complete process_reply pipeline, alongside the original 40/100 and percentage examples.

### R5 — MEDIUM / P2: F4 Still Exempts Independent Player Claims Joined by “и”

**Locations:** `MartinAI/martin_ai/persona_speech.py:237` and `:280-292`.

The new player-specific clause splitter handles commas, semicolons, colons, spaced dashes, “но” and “а”, but not “и”. A safe marker in a separate coordinated assertion can therefore continue to exempt a player injury claim. This is the original scope problem under another common clause connector.

**Reproduction:** both `Ты ранен и я не могу помочь.` and `Сейчас ты ранен и мне неизвестно, где враг.` return **accepted** with nonempty spoken text from process_reply, without any player-state telemetry. `Не знаю где враг и ты ранен.` also passes. “I cannot help” or uncertainty about enemy location does not establish uncertainty about the player's asserted injury.

**Expected:** uncertainty governs only the claim it qualifies, across coordinated and subordinate clauses.

**Fix:** split or parse coordinated assertions while preserving the scope of genuine embedded questions and decimal numbers. Do not simply grant whole-clause immunity for any safe substring. Add these complete-pipeline regressions and retain the existing genuine-question cases.

### R6 — MEDIUM / P2: F6 Retains a Positive-Perception Whitelist

**Location:** `MartinAI/martin_ai/persona_speech.py:716-727`, especially `:724`.

Although `_state_corroborated` no longer derives sight from combat flags, `has_unverified_state_claim` still treats `вижу только` as a safe negative/uncertainty phrase and skips validation. “I see only” is a positive perception claim, including any unsupported location that follows it.

**Reproduction:** `process_reply('Я вижу только врага за горой.', facts=facts, evidence=evidence_from_facts(facts))` returns **accepted** and the same spoken claim. There is no authoritative visibility/location field. The original `Я вижу врага за горой.` example is now rejected, but adding `только` bypasses the fix.

**Expected:** restricting the scope of a positive perception statement does not supply missing evidence for that perception.

**Fix:** remove the blanket positive-phrase exemption or restrict it to explicitly supported metadata descriptions. Add the minimally changed original example and mixed perception clauses to F6 regressions.

### R7 — MEDIUM / P2: A Deterministic Target Warning Is Echoed After the Target Is Lost

**Locations:** `MartinAI/martin_ai/chasm_memory_a4.py:298-304`; `MartinAI/martin_ai/chasm_dialogue.py:246-279`.

The deterministic rendered-warning branch checks only event age and world/epoch/companion, then echoes the producer's text. It does not verify that the currently selected target still matches the warning, or even that has_target remains True. A target switch/loss within the same session is therefore not caught. The renderer says “Моя цель — …”, which is a current-state claim, not a historical event description.

**Reproduction:** create a fresh TARGET_ACQUIRED event/rendered line for Troll. Give the child a current snapshot with the same session identity but has_target=False and target_name=None. `validate_event(event)` succeeds and the branch is set to echo `Моя цель — тролль. Количество звёзд мне не передано.`. GUI admission also accepts that fresh event because it has no target-state check.

**Expected:** a lost/replaced target invalidates a queued current-target warning. Where instance identity is not yet available, that limitation must be explicit and no stronger claim should be made.

**Fix:** regenerate the deterministic description from the child's fresh validated combat state and require the available target identity/name to match the event. Once authoritative instance IDs arrive, compare those as well. Recheck before speech; otherwise use explicitly historical wording. Add same-session target loss and Troll→Neck replacement tests through the child-to-speech path.

### R8 — MEDIUM / P2: The Documented Rollback Does Not Restore the Pre-Task State

**Location:** `.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md:158-165`.

The recommended branch checkout carries the dirty diff along and therefore does not undo this implementation. The alternative `git checkout -- <file>` restores tracked files to HEAD, discarding both MiMo's edits and the pre-existing uncommitted grounding work that the task explicitly required preserving. No pre-MiMo dirty snapshot or selective reverse patch is supplied to make that alternative safe. Manual deletion of new files is also not a reproducible rollback plan.

**Expected:** rollback preserves the carried grounding changes and user data, or the report explicitly states that a selective rollback cannot currently be reproduced.

**Fix:** remove the destructive file-checkout recommendation. For operational rollback, provide the verified previous launcher/worktree without changing this dirty checkout. For source rollback, first preserve the current state and require an actual pre-task content snapshot or a reviewed selective patch; do not claim that a branch switch restores dirty content. No rollback command was executed during this audit.

## Previous Findings: What Was Actually Verified

| Original finding | Independent assessment |
|---|---|
| F1 — activity vs completion | The original kill/weapon examples now reject with spoken=None, while the suite retains supported ongoing gathering. Selected original regressions verified; this is finite coverage, not a universal semantic proof. |
| F2 — event identity/freshness | World/epoch/companion and timestamp checks were added and tested. Cancellation generation and speech correlation remain incomplete: R2/R3. |
| F3 — health validation | The original max-as-current and false second-number examples now reject. Polarity/comparison and connected-value cases remain: R4. |
| F4 — player-claim scope | The original comma/“но” examples now reject. Coordinated-assertion bypass remains: R5. |
| F5 — pending_turn latch | Local-command/error/prompt reset tests pass; the original permanently-set latch was addressed. This does not resolve the response-correlation defects in R2/R3. |
| F6 — perception vs combat | The original visual claim now rejects. The positive “вижу только” bypass remains: R6. |

The reports' blanket claim that all six findings are fixed is not supported by the actual behavior. Update that table after addressing the residual cases.

## Stage B Boundaries

The implementer correctly discloses that authoritative current-target prefab/instance/level fields are absent, no Bridge/DLL change was deployed, and live star identification remains incomplete. This is an allowed dependency boundary from the task, not a hidden implementation failure. It does mean the user-facing goal of recognizing actual stars in the game has not been achieved.

Catalog rendering, reference multiplier text and injected-star tests do not verify the installed game's internal-level-to-stars mapping. Keep that mapping explicitly unverified until the agreed Bridge contract and installed-game checks exist. Exact display-name alias matching remains a fallback with documented uncertainty, not equivalent to authoritative prefab identification. Same-name target instances cannot yet be distinguished. R1 additionally prevents the currently claimed automatic target warnings from working in the pinned worker layout.

## Independent Validation

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Working directory for standard checks: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

| Check actually run | Exit | Observed result |
|---|---:|---|
| `python.exe -B -m pytest -q -p no:cacheprovider` | 0 | **1909 passed in 49.16s** |
| `python.exe -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed |
| `python.exe -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 127 files already formatted |
| `python.exe -B -m bandit -r martin_ai martin_live -q` | 0 | No findings |

Additional checks actually run:

- Actual fresh-process voice_worker.bootstrap with the configured pinned runtime; observed package origin and missing catalog import (R1).
- ExtendedEventDetector target transition with pinned-first imports; observed ModuleNotFoundError (R1).
- Actual headless Panel handlers/admission, using the implementation's test fixtures, for completed-PTT stale-event admission and old speech_request forwarding (R2/R3).
- Actual process_reply calls for the original rejection examples and residual health/player/perception cases, recording decision and spoken output (R4/R5/R6).
- Child validate_event with a current same-session no-target snapshot, compared with the deterministic echo branch (R7).
- Read-only examination of rollback commands; no destructive command executed (R8).

The existing suite is green because the demonstrated cases and pinned-worker target transition are not covered by its current assertions. No source tests were modified by the reviewer to make these checks pass or fail.

## Omitted Checks and Acceptance

No live game session, real Bridge HTTP request, microphone recording, audible playback, model generation or paid API call was performed by the reviewer. No DLL was built, installed or deployed. The audit demonstrates incorrect code behavior and forwarding with fake data; it does not claim that audible stale playback was observed.

Resolve R1–R8, add behavioral regressions covering the actual process layout and interleavings, correct the implementation report and provide a new handoff with an immutable dirty-file manifest. Re-review the new snapshot before isolated live acceptance. Live species/star/PTT acceptance remains outstanding and must not be inferred from the test count.
