# Codex audit — Menu Voice Expansion, cycle 5 / S28 fixes

Date: 2026-11-21 (Europe/Kiev)
Verdict: **READY for source integration of the reviewed S2.8 delivery.**
This is not deployment authorization or proof of live gameplay correctness.

## Reviewed identity

- App: `D:/Projects/Ai-character-A13-menu`, branch `codex/menu-voice-expansion`,
  HEAD `c0fdc03` (fixes compared against `05ab172`).
- Backend: `D:/Projects/Offline-Companions-Reborn/MENU-VOICE-01`,
  HEAD `ca3828775d5a54761b8d351cf5533c2f42ce6970`, compared against `a7b9f35`.
- Both worktrees were clean before this report. Existing audit reports remain unchanged.
- Scope: actual cycle-4 fixes, handoff/spec alignment, client/health compatibility,
  real compilation boundary, and regression checks. Earlier review verdicts are not
  substituted for fresh checks.

## Findings and closure

No blocking or medium-severity findings in the reviewed fixes.

### S28-1 — CLOSED

Companions exposes narrow public `CompanionOrders.TryReadFollow`.
MartinBridge no longer calls internal CompanionSetup.GetFollow directly.
Null NPC/missing ZDO produce a failed read; a loaded ZDO retains the real follow
flag's default true. Read-back stays on Unity main thread.

Independently ran `tools/check-compile-boundary.ps1`: it built Companions first,
then MartinBridge against that worktree's just-built DLL, with DeployDir empty.
Both actual assemblies compile successfully. CS1061 is resolved.

Fresh output hashes from this audit:

- `src/Companions/bin/Release/net472/Companions.dll`:
  `69415d0c818f06f3964e17f75eddedfbcede8c759aafde452a396569326e188b`.
- `MartinBridge/bin/Release/net472/MartinBridge.dll`:
  `a7674207fc7dec810f3ee26c04de0b9c0ecf56526fb0fbd30cb83004113b955c`.

These identify this audit's build outputs. They differ from the developer's earlier
handoff build hashes; do not conflate separate build artifacts or use the handoff
hashes as an attestation of files built later. No DLL was installed by this audit.

### S28-2 — CLOSED

`GET /v1/health` now advertises:

```json
"legacy_toggle_contract": "repeat_cancel_v1"
```

The new client requires this exact known value before every POST attempt for
Follow/Wood/Stone/Repair, including health revalidation after a safe pre-send
failure. Missing/malformed/unknown values fail closed with
`legacy_toggle_unsupported`; no fallback command or compensating toggle is sent.
The GUI/runtime expose a finite compatibility refusal. Stances remain independent
of this legacy contract. Ambiguous timeout/reset retry protection remains enabled.

Completed mode_confirmed work receipts without application facts now raise
ProtocolError. Follow remains separate: follow_on/follow_off, no work-mode facts.
Catalog version is now 3, distinguishing the 14-phrase legacy-toggle contract
from the previously reviewed v2. Both client copies are identical by AST.

Independent old-server probe using the actual new BridgeClient and fake transport:
all four IDs refused with `legacy_toggle_unsupported`, **zero POSTs**. This required
neither actual Bridge requests nor gameplay actions. Full tests additionally cover
supported-server behavior, malformed capability, pre-send capability changes,
inconsistent receipts and unchanged stances.

### S28-3 — CLOSED for the active contract

The command table now includes all eleven toggles and their distinct acknowledgments.
Current semantics consistently distinguish work facts from follow read-back and the
three SET/no-op stances. Current catalog is described as v3 / 14 actions / 14 phrases;
older v2 content is explicitly historical. Compile/capability fixes and test commands
are recorded.

Minor editorial remnants are not release blockers: one review-history paragraph
still says cycle 4 is pending although the introduction correctly requests cycle 5;
the repair cancellation phrase in the table has a grammatical typo. Align these in
normal documentation cleanup without changing the approved command semantics.

## Fresh independent checks

| Check | Result |
|---|---|
| App pytest, from MartinAI, non-hardware, no cacheprovider | 1233 passed, 54.99 s, exit 0 |
| Runtime pytest, both test roots and PYTHONPATH roots | 930 passed, 6 hardware deselected, 24.11 s, exit 0 |
| CompanionOrders C# tests | 120 passed / 0 failed |
| Transport tests, absolute MartinBridge source directory | 426 passed / 0 failed |
| Ordered real compile-boundary script | PASS; both assemblies built, exit 0 |
| Ruff check / format app | PASS; 90 files formatted |
| Ruff check / format backend | PASS; 86 files formatted |
| Bandit production packages, both sides | PASS |
| Pin to ca38287 | Exact Python source file set, 48/48 SHA256 match |
| New client against pre-S2.8 health | 4/4 legacy commands refused, zero POSTs |

NU1900 warns that NuGet vulnerability metadata was unavailable; no dependency
installation was performed. It does not prevent successful compilation.

## Integration and live-test boundary

The working integration/runtime still targets the previous accepted 7f32453 delivery.
This audit did not modify, restart or replace that GUI/runtime, its memory, New or
Martin-A13-Menu-Test profiles, or loaded game DLLs.

After explicit integration authorization, apply this delivery to the **current**
Ai-character-A13-integration sources, preserving its newer runtime-selection,
device-probe and missing-STT-cache recovery changes, plus explicit load-error
reporting, alongside the existing dialogue/audio/OpenAI/humor/factual features.
Do not replace that integrated tree wholesale with the older menu app base.

A subsequent deployment must update the matched DLL pair and runtime source pin
together, retain strict hashes and approved Whisper/Piper/Silero assets, and verify
the actual server advertises the new contract before testing legacy toggles.
New S2.8 gameplay, real Follow/F9 cancellation, audible legacy acknowledgments,
and final combined release behavior remain **NOT TESTED in this audit**.

No source edits, commits, merge, push, process control, GUI/model/microphone launch,
profile migration or runtime/game deployment were performed. Only this report added.
