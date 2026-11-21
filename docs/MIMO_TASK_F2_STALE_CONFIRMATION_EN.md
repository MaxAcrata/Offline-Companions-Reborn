# MiMo Task — Fix F2-R: stale speech-confirmation completion callbacks

Date: 2026-11-21 (Europe/Vilnius)
Priority: MEDIUM / P2
Role: MiMo implements; Codex performs the subsequent independent audit.
Status: Task prepared. This document does not launch or notify MiMo.

## 1. Goal

Finish the remaining F2 correction from the Menu Voice Expansion audit.
A successful playback completion must not publish `toggle_confirmed` or
`stance_confirmed` if its input generation, dispatcher lifetime, game session,
or NPC binding is no longer current.

This is a narrow completion-event correctness fix. Do not redesign command
routing, audio ownership, or work-mode semantics.

## 2. Read first and verify the actual checkout

- `docs/MENU_VOICE_EXPANSION_CODEX_REAUDIT.md` — authoritative remaining finding F2-R.
- `docs/MENU_VOICE_EXPANSION_HANDOFF.md`.
- `docs/compose/spec/menu-voice-expansion.md`.
- Applicable `AGENTS.md` and `.ai-workflow` instructions in each worktree.

Expected audited identities (verify them; do not reset to them):

| Side | Worktree | Branch | Audited HEAD |
|---|---|---|---|
| App | `D:/Projects/Ai-character-A13-menu` | `codex/menu-voice-expansion` | `11f8dafed3c50d3793c527ec03ad25247ea1a95b` |
| Backend/runtime | `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01` | `codex/menu-voice-expansion-backend` | `98905201176f03917289fc30c6f5796dbeae211c` |

Inspect status and relevant diffs before editing. Preserve unrelated changes.
Inherited workflow metadata currently describes A13.2 and another worktree; do not
interpret it as a current review verdict. Identify this task explicitly in your
handoff. Do not overwrite previous Codex audit reports.

## 3. Root cause and evidence

Backend file: `MartinVoice/martin_voice/command_dispatch.py`, `_maybe_confirm`,
local `on_done` callback, audited lines 397–409.

The first F2 fix correctly moved the successful speech event from `offer()` to
playback completion. However, `on_done` currently checks only:

- `finished.played`;
- `finished.error is None`;
- `not finished.cancelled.is_set()`.

It does not recheck the existing `valid()` predicate before `emit`.
That predicate already incorporates dispatcher closure, input generation and
current session/binding validation. Playback may complete after these conditions
have changed, so a previously valid job can publish an obsolete success event.

Codex reproduced this using the actual `PlaybackArbiter` and a fake audio device:

1. Create a valid cancellation receipt for `toggle_forage`, session epoch 7.
2. Submit the confirmation through `_maybe_confirm` and the real arbiter thread.
3. Inside fake `play_blocking`, change the fake client's state to epoch 8, then
   return normally without setting an audio error or cancellation flag.
4. Await job completion and join/close the arbiter.

Observed: `played=True`, `valid_after_epoch_change=False`,
`toggle_confirmed_emitted=True`.

Deferred-callback probes also emitted success after `note_new_input()` and after
`dispatcher.close()`. This finding does not establish duplicate game execution;
it concerns stale GUI/protocol confirmation events.

## 4. Required implementation

- Keep the existing successful-playback checks.
- Immediately before publishing the completion event, revalidate current context
  using the existing `valid()` predicate or an equivalent single shared predicate.
- If context is stale or freshness cannot be verified, suppress successful speech
  confirmation. Do not resend a command, retry synthesis or queue replacement speech.
- Apply the same rule to toggle activation, toggle cancellation, and combat stance
  confirmations. Preserve the separate activation/cancellation phrases.
- Keep `execution_verified=False`; playback proves neither NPC work nor combat.
- Preserve one successful confirmation per receipt.
- Keep freshness I/O outside the arbiter condition lock and outside pynput callbacks.
  The current `on_done` invocation occurs outside `self.cv`; preserve that property.
- Do not add a second worker, output queue, player or TTS instance.

Expected primary production edit: `command_dispatch.py`. Change
`playback_arbiter.py` only if the actual fix requires it and explain why.
The prior F1 ambiguous-POST protection and F3 old-Bridge refusal behavior must remain intact.

## 5. Mandatory regression tests

Use the **real `PlaybackArbiter`** with fake output and deterministic synchronization
such as `threading.Event`. Do not rely solely on the existing FakePlayer that
finishes synchronously inside `offer()`: it cannot exercise this timing window.
Use bounded waits and guaranteed cleanup; avoid sleep-based race tests and leaked threads.
No actual microphone, speaker, Bridge, Valheim, model or cloud API is needed.

Cover each confirmation family: toggle activation, toggle cancellation, stance.

| Condition between playback start and completion callback | Expected successful completion events |
|---|---|
| Context remains valid, playback succeeds | Exactly one, correct command/phrase/effect |
| Session epoch changes | Zero |
| Binding becomes unavailable or differs according to the production validity fence | Zero |
| Freshness lookup fails | Zero |
| A new input generation supersedes the job | Zero |
| Dispatcher closes | Zero |
| Audio output fails or is cancelled | Zero |
| Job is removed before playback starts | Zero |

Verify that no successful speech event is emitted merely because `offer()` accepted
the job. Verify normal completion still works. Demonstrate that a new stale-context
regression fails on the audited implementation and passes with the fix.
Do not claim a fake-device test proves audible output or gameplay behavior.

## 6. Checks and source pin

Use the existing environment; install no dependencies:
`D:/Projects/Offline-Companions-Reborn/MartinVoice/.venv/Scripts/python.exe`
and the sibling `ruff.exe` / `bandit.exe`.

Backend root: set PYTHONPATH to that worktree's `MartinAI` and `MartinVoice`, then run:

```text
python -m pytest MartinVoice/tests MartinAI/tests -q -m "not hardware" -p no:cacheprovider
ruff check MartinAI/martin_ai MartinAI/tests MartinVoice/martin_voice MartinVoice/tests
ruff format --check MartinAI/martin_ai MartinAI/tests MartinVoice/martin_voice MartinVoice/tests
bandit -r MartinAI/martin_ai MartinVoice/martin_voice
```

App workdir `Ai-character-A13-menu/MartinAI`:

```text
python -m pytest tests -q -m "not hardware" -p no:cacheprovider
ruff check martin_ai martin_integration martin_live tests
ruff format --check martin_ai martin_integration martin_live tests
bandit -r martin_ai martin_integration martin_live
```

Use the explicit environment executable paths, not bare Windows `python`.
Previous independent results: backend 859 passed / 6 hardware deselected; app
1240 passed. Record fresh counts, exit codes, and omitted checks honestly.

Changing runtime source invalidates `MartinAI/chasm/A7_COMBAT_COMPAT.json` in the
app. Recompute the affected raw-byte hashes against the reviewed MENU-VOICE-01
source; keep the full manifest strict and check every entry. Do not disable the
pin, silently normalize line endings, or repoint the production runtime.

Do not claim an old commit contains uncommitted fixes. If a backend commit is not
explicitly authorized, report HEAD plus the actual diff/source hashes and mark the
final commit pin as pending; do not fabricate a new `combat_commit`. If commits are
separately authorized, record their exact SHAs and update the app pin consistently.
C# source and DLLs need no change for this task. If C# checks are not rerun, label
previous results as previous evidence, not fresh results.

## 7. Boundaries

- Work only in the two menu-expansion worktrees named above.
- Do not modify the running/control `Ai-character-A13`, its profiles or settings.
- Do not modify `Ai-character-A13-integration`; it is a separate preparation snapshot.
- Do not modify shared `COMBAT-VOICE-01`, OCRS logic, MartinBridge C# or game DLLs.
- Do not run forced checkout, cleanup, history/profile migration or WAV deletion.
- Do not launch/stop user GUI, microphone, model or game processes.
- No dependency/model downloads, cloud requests, deployment, merge, push or
  commit without separate explicit authorization.

## 8. Handoff and acceptance

Update the developer handoff and relevant specification section. Include:

1. Actual branch/HEAD/diff identity for both worktrees.
2. Exact production/test files changed and why.
3. F2-R reproduction before the fix and passing regression afterward.
4. Fresh pytest/Ruff/format/Bandit results and any NOT TESTED scenarios.
5. Pin/hash verification and any pending commit-identity step.
6. Explicit confirmation that F1/F3 and command semantics remain unchanged.

Stop and hand the result to Codex for independent re-audit. Do not self-declare
integration or deployment approved. Acceptance requires that stale contexts
produce no successful speech-completion event while valid playback still emits
exactly one. A13 integration remains gated on that evidence.
