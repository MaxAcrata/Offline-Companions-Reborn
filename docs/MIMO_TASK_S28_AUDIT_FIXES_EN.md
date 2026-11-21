# MiMo Task — Resolve S2.8 Audit Findings S28-1, S28-2 and S28-3

Date: 2026-11-21 (Europe/Kiev)
Role: MiMo implements; Codex performs the subsequent independent audit.
Status: Task prepared; this document does not launch or notify MiMo.
Current verdict: NOT READY. Do not deploy the candidate before fixes and review.

## 1. Inputs and verified starting points

Read `docs/MENU_VOICE_EXPANSION_CODEX_AUDIT_CYCLE4.md` first, followed by
`docs/MENU_VOICE_EXPANSION_HANDOFF.md` and
`docs/compose/spec/menu-voice-expansion.md`, including S2.8.
Read applicable AGENTS.md/workflow rules; inspect actual branch, HEAD and dirty files.
Do not reset to the identities below or overwrite concurrent changes.

| Side | Worktree | Branch | Audited HEAD |
|---|---|---|---|
| App | `D:/Projects/Ai-character-A13-menu` | `codex/menu-voice-expansion` | `05ab1725f8f6fea3b946f2a0f9c9256a5844f477` |
| Backend | `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01` | `codex/menu-voice-expansion-backend` | `a7b9f353d96783b2723ffebfd21eb39da4a7674f` |

Scope: fix the three cycle-4 findings only. Keep the agreed S2.8 short phrases,
legacy-toggle behavior and the three unchanged SET combat stances. Do not add aliases,
new actions, fuzzy matching, LLM routing or gameplay behavior.
Inherited workflow files still identify an older A13.2 task; do not treat them as a
current review verdict or silently reset previous audit-cycle history.

## 2. S28-1 — P1: fix the real assembly build boundary

`MartinBridge/MartinBridgePlugin.cs:737` calls `setup.GetFollow()`.
The real method is `internal bool GetFollow()` in
`src/Companions/Companion/CompanionSetup.cs:343`; MartinBridge is a different assembly.
Independent build: Companions PASS, MartinBridge FAIL with CS1061.
Passing facade/source-scan tests do not establish plugin compilation.

Required fix:

- Read follow through a small supported public facade or an equivalent safe read-back.
  A narrow `TryReadFollow`-style facade in CompanionOrders is preferred over making
  CompanionSetup internals public or adding broad friend-assembly access.
- Preserve the real follow-flag semantics and its default for a loaded ZDO.
  Null/unloaded/replaced NPC or missing ZDO must not fabricate a successful read-back.
- Keep Unity/ZDO operations on the main thread and preserve ownership/session guards.
- Keep the existing toggle body and job-controller notification behavior unchanged.
- Update tests for successful on/off reads and unavailable instances.
- Actually compile MartinBridge against the Companions.dll just built from this
  worktree. Do not accidentally reference a deployed/control/stale binary.

Use existing restored dependencies, with autodeploy explicitly disabled:

```powershell
dotnet build src/Companions/Companions.csproj -c Release --no-restore `
  -p:ValheimDir=D:\Steam\steamapps\common\Valheim -p:DeployDir=
# Check LASTEXITCODE immediately; stop on failure.
dotnet build MartinBridge/MartinBridge.csproj -c Release --no-restore `
  -p:ValheimDir=D:\Steam\steamapps\common\Valheim -p:DeployDir=
# Check LASTEXITCODE immediately; stop on failure.
```

Add a repeatable compile-boundary check that propagates either failure. If using
PowerShell pipelines, do not lose the native command's exit code. Identify output
DLL paths and SHA256 after successful builds. A pre-existing DLL in bin is not
proof of this revision: failed builds may leave old output in place. Do not delete
unrelated files or install an SDK/package to work around this source-level error.

## 3. S28-2 — P2: fail closed on incompatible legacy SET semantics

S2.8 reuses follow_player/gather_wood/gather_stone/repair_restock but changes them
from SET to toggle. Pre-S2.8 Bridge already accepts these IDs, so it will not return
invalid_command. For example, repeating gather_wood against the accepted 7f32453
server keeps mode 1 active instead of cancelling it.

Current client accepts that old completed/mode_confirmed receipt with null mode
facts. Both server generations advertise bridge_version=0.2.0-a. Python source
pins do not identify the DLL currently loaded in Valheim.

Required fix:

- Introduce an explicit server-advertised contract/capability identifying the new
  semantics of these four IDs. An additive health field with a bounded known
  contract value is a suitable minimal approach. Document its exact schema.
- Check that contract before every possible POST of these four commands, including
  the health recheck before a retry attempt. Missing, malformed, unknown or older
  semantics must produce a clear compatibility refusal with **zero POSTs**.
- Keep command IDs/phrases unchanged if using the capability approach. Do not
  silently invent extra public commands. A version-label change alone is not a
  capability check; neither GUI version nor local source hashes are sufficient.
- Update both copies of martin_ai/client.py and their fixtures/tests consistently.
- Give the GUI a finite, explanatory message: the loaded Bridge does not support
  repeat-to-cancel for this command; a compatible test build is required.
- Keep unaffected commands' compatibility behavior intact. Do not disable working
  stances merely because an old server lacks the new legacy-toggle contract.
- Preserve F1: ambiguous timeout/reset/disconnect never re-POSTs; safe pre-send retry
  may retain the same UUID, but must recheck session and semantic support.
- Do not use compensating toggles, fallback to another command, or LLM confirmation.
- If a server advertises support but returns an incompatible success receipt,
  report the protocol/compatibility problem without success speech or another POST.
  Queued/refused receipts legitimately need not contain application facts.
- Preserve expected receipt meaning: work toggles carry consistent mode facts and
  matching read-back; Follow uses follow_on/follow_off and follow_confirmed. Do not
  require work-mode facts on Follow or claim execution_verified=true.
- Explicitly version/fingerprint the revised catalog contract: old reviewed v2 had
  21 phrases and SET legacy commands; S2.8 has 14 phrases and legacy toggles. Update
  protocol examples/tests consistently. This complements server validation; it does
  not replace it.

Mandatory tests, for all four legacy IDs:

1. Old 7f32453-style health without the capability: refusal, zero POSTs, no success speech.
2. Malformed/unknown capability: same fail-closed result.
3. Advertised supported semantics: normal dispatch and correct confirmation.
4. Pre-send failure followed by session/capability change: no second POST under stale support.
5. Advertised support followed by a legacy/inconsistent terminal receipt: no successful
   confirmation, retry or compensation.
6. Unchanged stances and seven existing work toggles retain their agreed behavior.

Use actual client/dispatcher/GUI presentation boundaries with fakes, not only constant
membership/source-string assertions. No real game or cloud request is needed.

## 4. S28-3 — P2: make the delivery documentation internally consistent

Update the current handoff/spec/command table/acceptance checklist as one contract.
The handoff still says 21 phrases, legacy SET behavior, null facts for every old
command, and cancellation only for seven new commands, despite its S2.8 section.

Required current description:

- 14 actions / 14 exact normalized phrases, unless the user separately changes scope.
- Follow/Wood/Stone/Repair toggle; all eleven non-stance commands support cancellation.
- Three combat stances remain SET/no-op on repeat.
- All four legacy short phrases and activation/cancellation acknowledgments listed.
- Wood/Stone/Repair mode facts distinguished from Follow flag read-back.
- Exact new capability/catalog contract and old-server failure behavior documented.
- Old long phrases intentionally removed, not accidentally described as supported.
- F9 toggle behavior described consistently with the accepted S2.8 decision.
- Superseded requirements moved into clearly historical sections, not left as
  contradictory active S2.2/S2.3/S2.5/T5 acceptance statements.
- Correct the MartinBridge build claim using fresh actual results after S28-1.

Do not rewrite previous independent Codex audit reports or represent developer
self-review as independent approval.

## 5. Verification and pin

Use only the existing environment:
`D:/Projects/Offline-Companions-Reborn/MartinVoice/.venv/Scripts/`
with explicit python.exe, ruff.exe and bandit.exe paths; no new dependencies.

Run:

- Actual ordered Companions + MartinBridge builds above; collect individual exit codes.
- `dotnet run --no-restore --project tests/Companions.CompanionOrders.Tests -c Release`.
- `dotnet run --no-restore --project MartinBridge.Tests -c Release -- <absolute MartinBridge source path>`.
- Backend pytest for MartinVoice/tests and MartinAI/tests with both worktree folders
  on PYTHONPATH: `-q -m "not hardware" -p no:cacheprovider`.
- App pytest from Ai-character-A13-menu/MartinAI with the same options.
- Ruff check, Ruff format --check and Bandit over affected production packages/tests
  on both sides, following project rules.

Independent cycle-4 baseline: 1220 app tests, 917 runtime tests, 6 hardware deselected,
115 facade checks, 423 transport checks PASS. Companions builds; MartinBridge does not.
Fresh counts may differ after new regressions. Report failures/omissions honestly.

Refresh A7_COMBAT_COMPAT only against the actual verified backend source. Retain strict
file-set and raw-byte SHA256 validation; do not weaken integrity or normalize hashes
blindly. Record real HEAD plus source diff identity if fixes remain uncommitted.
Do not put an old commit into the handoff as though it contains new fixes. Commits
require separate explicit authorization; if unavailable, mark the final commit pin
pending instead of fabricating identity.

## 6. Isolation and delivery

Work only in the two menu-expansion worktrees above. Do not modify, restart or deploy to:

- `D:/Projects/Ai-character-A13`;
- `D:/Projects/Ai-character-A13-integration`;
- `D:/Projects/Ai-character-A13-runtime` (working 7f32453 live-test runtime);
- shared `COMBAT-VOICE-01`;
- game profiles New or Martin-A13-Menu-Test, their DLLs, settings, history or WAV files.

No GUI/microphone/game/model process control, dependencies/downloads, forced checkout,
cleanup, profile migration, merge, push or deployment. Do not send game commands.
The earlier live-tested integration remains separate from this unaccepted S2.8 candidate.

Deliver updated HANDOFF with exact identities, changed files, response to S28-1/2/3,
failing-before/passing-after evidence, build output hashes, fresh test results,
capability schema and compatibility matrix, pin verification and NOT TESTED scenarios.
Then stop for independent Codex review. Passing unit tests alone is not acceptance;
the actual bridge build and old-server zero-POST gate are mandatory.
