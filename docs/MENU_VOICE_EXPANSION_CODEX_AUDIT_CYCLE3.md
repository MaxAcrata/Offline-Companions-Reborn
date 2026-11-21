# Codex audit — Menu Voice Expansion, cycle 3

Date: 2026-11-21 (Europe/Vilnius)
Verdict: **READY for source integration; live deployment/acceptance is not approved by this review.**

## Reviewed identity

- App: `D:/Projects/Ai-character-A13-menu`, `codex/menu-voice-expansion`, HEAD `844234a`.
  This delivery includes `26140a8` and the earlier app series based on `c7406a2`.
- Backend: `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01`,
  HEAD `7f32453ff8b875789700e302ccd982aab8bc8653`, based on `2b44935`.
- Fix compared independently against audited backend `9890520`.
- Both source worktrees were clean before this report. No production source was edited.
- Handoff and spec additions were checked against the actual diff. Inherited A13.2
  workflow metadata remains historical, not a current approval or agent identity.

## Findings and resolution

No new actionable findings in the reviewed cycle-3 diff.

- F1: CLOSED. The connect/post-send distinction and ambiguous toggle POST protection
  remain unchanged by this fix. Existing transport/client regressions pass.
- F3: CLOSED. Old-Bridge invalid_command remains a known refusal with the explanatory
  message; no command fallback or speech confirmation is introduced.
- F2/F2-R: CLOSED. `CommandDispatcher._maybe_confirm.on_done` retains the played/error/
  cancelled checks and now also evaluates the existing `valid()` predicate before emit.
  This includes dispatcher closure, input generation, and fresh session/binding checks.
  The predicate runs from the completion callback outside the arbiter cv-lock and
  outside pynput callbacks. No second audio owner or compensating game command was added.

The new regression tests use actual PlaybackArbiter threads with synchronized fake
output. Three confirmation families (toggle activation/cancellation and stance)
cover valid completion, changed epoch, lost binding, failed freshness lookup, new
input, closed dispatcher, output error, cancellation and invalidation before start.
Bounded waits and cleanup are present. Fake output is not proof of audible playback.

## Independent red/green evidence

The old `9890520` _maybe_confirm method was loaded from Git and substituted only
inside an isolated test process. Files and Git refs were not modified.

- Old method + new tests: **15 failed / 12 passed / 68 deselected**, expected pytest exit 1.
  Failures were exactly epoch/binding/freshness/new-input/closed × three families.
- Current `7f32453` + the same tests: **27 passed / 68 deselected**, exit 0.

An initial red-probe harness used a copied globals dictionary and therefore failed
to receive pytest's emit monkeypatch (3 valid-success failures). That harness result
was discarded; rerunning with the actual module globals produced the meaningful
15/12 evidence above. No application correction was made for the harness mistake.

## Independent checks

| Check | Result |
|---|---|
| App pytest, from MartinAI, `-q -m "not hardware" -p no:cacheprovider` | 1240 passed, 40.79 s, exit 0 |
| Backend pytest for MartinVoice/tests and MartinAI/tests, with both PYTHONPATH roots | 886 passed, 6 hardware deselected, 21.76 s, exit 0 |
| Focused current F2-R real-arbiter regressions | 27 passed, 68 deselected, exit 0 |
| Ruff check / format app | PASS; 90 files formatted |
| Ruff check / format backend | PASS; 86 files formatted |
| Bandit production packages, both sides | PASS |
| A7_COMBAT_COMPAT | commit matches 7f32453; exact Python file set and all 48 SHA256 values match backend |
| Backend git diff --check | PASS |

C# source/transport code did not change in the cycle-3 correction. C# tests/builds
were not rerun by Codex in this cycle; their previous results and developer's fresh
runs are not represented here as independent new executions.

Hardware, audible output, Valheim actions, live Bridge, Piper/Silero together in
actual gameplay, and final combined A13 application: **NOT TESTED in this audit**.

## Integration boundary

This READY verdict recommends the reviewed source for the next integration step;
it is not authorization to merge, commit, push, change runtime paths or install DLLs.
The current feature pin still expects the new backend, while shared COMBAT-VOICE-01
remains the old control runtime. Its bootstrap refusal is the documented delivery
boundary; integrity verification must remain enabled.

Use the preparation map in `D:/Projects/Ai-character-A13-integration/docs/A13_MENU_INTEGRATION_PREP.md`.
Start from the latest accepted A13 source, preserve its uncommitted dialogue/audio/
OpenAI/humor/factual changes, and reconcile intersecting GUI/status tests carefully.
Do not replace that A13 with this older app base wholesale. The integrated combination
requires its own regressions and separately authorized live acceptance/deployment.

No user GUI/runtime was started or stopped. No source edits, commits, merge, push,
profile migration, model/dependency installation or game deployment were performed.
Previous audit reports remain unchanged.
