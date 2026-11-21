# Codex audit — Menu Voice Expansion, cycle 4 / S2.8

Date: 2026-11-21 (Europe/Kiev)
Verdict: **NOT READY**. One blocking build defect (P1), one compatibility defect (P2),
and inconsistent delivery documentation (P2). No production source or live runtime was modified.

## Scope and identity

- App worktree: `D:/Projects/Ai-character-A13-menu`, branch `codex/menu-voice-expansion`,
  HEAD `05ab172` (S2.8 implementation `5bfe5db`, based on earlier delivery `844234a`).
- Backend: `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01`, HEAD
  `a7b9f353d96783b2723ffebfd21eb39da4a7674f`, compared against reviewed `7f32453`.
- Both worktrees were clean before adding this report.
- Reviewed handoff and S2.8 specification against actual diffs, including Follow facade,
  plugin dispatch/read-back, client retries, runtime confirmations, phrase catalog and tests.
- Cycle-3 READY applies to pre-S2.8 `7f32453` / `844234a`; it is not approval of S2.8.
- Inherited `.ai-workflow` remains historical A13.2 metadata. This report is the separate
  user-requested audit of newly added S2.8, not a silent reset of the previous F2 review cycles.
- The running integration GUI, its isolated runtime, user history, New and test profiles,
  loaded game DLLs and the pending live acceptance matrix were not changed by this audit.

## Findings

### S28-1 — P1 / BLOCKING: MartinBridge does not compile against actual Companions.dll

Backend `MartinBridge/MartinBridgePlugin.cs:737` calls `setup.GetFollow()` from
`TickFollowToggle`. The real declaration is `internal bool GetFollow()` in
`src/Companions/Companion/CompanionSetup.cs:343`. MartinBridge is a separate assembly.
The successful facade tests use a different test compilation context; transport tests
mostly inspect source boundaries and do not establish that the plugin compiles.

Independent reproduction:

```text
dotnet build src/Companions/Companions.csproj -c Release --no-restore
  -p:ValheimDir=D:\Steam\steamapps\common\Valheim -p:DeployDir=
# PASS, 0 errors

dotnet build MartinBridge/MartinBridge.csproj -c Release --no-restore
  -p:ValheimDir=D:\Steam\steamapps\common\Valheim -p:DeployDir=
# FAIL, exit 1
MartinBridgePlugin.cs(737,27): error CS1061:
CompanionSetup does not contain an accessible definition for GetFollow.
```

This contradicts the handoff's fresh successful MartinBridge build claim.
Existing files in bin must not be represented as binaries built from this revision;
a failed build may leave an older DLL there.

Fix: expose/read the follow flag through a supported public facade or an equivalent
validated main-thread read-back, preserving the real default-value semantics and
refusing unavailable ZDO. Do not broaden CompanionSetup's internal surface merely
to bypass this error without reviewing the boundary. Build both real assemblies
in order with autodeploy disabled, check each exit code, and identify the resulting
binaries. Add a check that actually compiles the bridge against the just-built
Companions assembly; source-string assertions are insufficient.

### S28-2 — P2: pre-S2.8 Bridge silently accepts the same IDs with old SET semantics

Backend/app `MartinAI/martin_ai/client.py:398–411` does not require a semantics capability
in health before POST. Receipt validation at lines 264–307 still accepts completed
`mode_confirmed` receipts without mode facts. `MartinBridgePlugin.PluginVersion`
remains `0.2.0-a` (line 28), so the existing version string does not distinguish
pre-S2.8 SET from the new toggle semantics.

S2.8 changes Follow/Wood/Stone/Repair behavior but reuses the same command IDs.
Unlike the seven new toggle IDs, an old Bridge will not return invalid_command:
it already knows follow_player/gather_wood/gather_stone/repair_restock. For example,
with the previously accepted 7f32453 DLL, repeating gather_wood leaves mode 1 active
rather than cancelling it. F3's invalid_command message cannot catch this mismatch.
A pin on Python files does not attest to the assembly already loaded in Valheim.

Independent isolated client probe, no network/game action:

- Present the existing health format `api_version=1`, `bridge_version=0.2.0-a`.
- Return a pre-S2.8 completed gather_wood receipt with mode_1, mode_confirmed and
  all three mode facts null.
- Call command(gather_wood) twice with the actual new client.
- Both POSTs are issued and both legacy SET receipts are accepted without a
  semantic-capability refusal. These are distinct user intentions, not retries.

Fix: distinguish support for legacy-toggle semantics using a capability/contract
revision checked before dispatch, or distinct supported command IDs. Fail closed
with a clear compatibility message when that guarantee is absent. Do not guess
from the GUI version, local source SHA, or unchanged plugin version. Preserve F1's
no-retry policy and do not send a compensating toggle. Add tests for pre-S2.8 health
and receipts for all four IDs, plus a supported-new-server positive path.

Catalog note: CATALOG_VERSION is still 2 although its phrases and operation semantics
changed from the already reviewed/live-tested v2. Version/fingerprint this revised
contract explicitly when implementing compatibility; changing only a version label
would not itself prove server capabilities.

### S28-3 — P2: handoff/spec still describe mutually exclusive active contracts

`docs/MENU_VOICE_EXPANSION_HANDOFF.md`:

- line 66: 14 actions / 21 phrases;
- lines 89–90: old four commands keep SET and repetition does not cancel;
- line 92: mode facts null for old commands;
- lines 150–151: repeat cancellation only for seven new commands.

These contradict S2.8's 14 phrases, legacy-toggle behavior and mode facts for
Wood/Stone/Repair. The broad statement at line 58 that command semantics did not
change is valid only for the earlier F2-R round but is not clearly separated from
the current delivery description. The spec likewise keeps older active requirements
in S2.2/S2.3/S2.5 and T5 alongside the new S2.8 requirements.

Fix: make the current command table, supported phrases, receipt facts, semantics,
version/capability and acceptance matrix consistent throughout both documents.
Move superseded descriptions into explicitly historical sections. Include the
four legacy toggles in the current table. Correct the build results after S28-1;
retain exact commands/paths and limitations. Do not present past runs as current.

## Independent checks

| Check | Result |
|---|---|
| App pytest, tests, non-hardware, no cacheprovider | 1220 passed, 41.82 s, exit 0 |
| Backend Python, MartinVoice/tests + MartinAI/tests, both PYTHONPATH roots | 917 passed, 6 hardware deselected, 21.73 s, exit 0 |
| Actual CompanionOrders test project | 115 passed / 0 failed |
| Transport tests, absolute MartinBridge source directory, local test loopback | 423 passed / 0 failed |
| Ruff check and format app | PASS, 90 files formatted |
| Ruff check and format backend | PASS, 86 files formatted |
| Bandit production packages, both worktrees | PASS |
| Companions Release build, no restore/autodeploy | PASS, 0 errors; NU1900 warning |
| MartinBridge Release build, same settings | FAIL, CS1061 at line 737; repeated independently |
| A7_COMBAT_COMPAT source pin | a7b9f35, exact Python source file set, 48/48 SHA256 match |
| Pre-S2.8 semantic-compatibility probe | New client accepts old SET health/receipt and sends both POSTs |

Passing tests and a correct Python pin do not override the real compilation failure.
NU1900 reports unavailable NuGet vulnerability metadata; it is not the cause of CS1061.
No dependencies were installed and no build copied files into a game profile.
Hardware, actual new Follow cancellation, F9 behavior with the new DLL, and live
S2.8 gameplay remain NOT TESTED.

## Handoff recommendation

Fix S28-1 and S28-2, add their real-boundary regressions, align documentation and
refresh the audited SHA/pin identities. Then request another independent audit
of this new S2.8 contract. Do not replace the working 7f32453 integration/runtime
or its loaded test-profile DLLs with this candidate yet.

No source edits, commits, pushes, merges, profile migration, process control or
runtime deployment were performed. Only this independent report was added.
