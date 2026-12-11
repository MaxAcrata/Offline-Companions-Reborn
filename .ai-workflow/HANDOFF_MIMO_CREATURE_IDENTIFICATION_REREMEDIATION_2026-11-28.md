# MARTIN-CREATURE-IDENTIFICATION-01 — re-remediation handoff (MiMo → independent reviewer)

Date: 2026-11-28 (Europe/Vilnius). Second review cycle.
Reviewed audit being addressed:
`.ai-workflow/AUDIT_CODEX_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`
(NOT READY: R1–R3 HIGH/P1, R4–R8 MEDIUM/P2).
Resolution record: §7 of
`.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`
(with the §2 table correction and the R8 rollback rewrite).

## Snapshot for the reviewer

- Worktree `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`, branch
  `codex/martin-creature-identification-01`, HEAD `6afad41` plus the current
  dirty working tree. Still no commit/push/merge/deploy (task boundary).
- The previous handoff
  (`HANDOFF_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`) described the
  audited snapshot; it was not edited. THIS file describes the current one.
- Immutable dirty-file manifest:
  `MANIFEST_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.json` —
  SHA-256 + byte size for every dirty/untracked content file, plus the
  whole-tree `.py` fingerprint using the audit's exact algorithm
  (repo-relative POSIX path, NUL, raw bytes, NUL, sorted; `__pycache__`
  excluded). Recompute with the script embedded in the manifest header
  fields; any equality claim about this snapshot must be made against it.

## What changed since the audited snapshot (files)

Source:
- `MartinAI/martin_live/event_reactions.py` — R1 `_creatures()` catalog
  loader (package import, else file-path load anchored at `__file__`).
- `MartinAI/martin_live/voice_worker.py` — R2 epoch at detection time
  (read BEFORE `observe`), epoch carried by `recording_started`,
  `capture_epoch` on bind/cancel/turn/mic_off, R1 bounded `reaction_error`.
- `MartinAI/martin_ai/unified_gui.py` — R2 `capture_floor` enforcement +
  provenance fail-closed in `game_event_decision`, epoch sync handlers;
  R3 frozen `speech_turn`/`speech_correlation`, dead markers on
  suppression/error/reconnect, token-validated `speech_request`,
  correlation + provenance forwarded into `/react`.
- `MartinAI/martin_ai/chasm_dialogue.py` — R2 capture-provenance checks +
  per-identity monotonic floor in `validate_event`; R3 `react(correlation=)`
  + boundary clearing in `ask`; R7 `react_rendered()` regenerating the
  deterministic line from fresh validated telemetry with pre/post checks
  and `target_warning_guard`.
- `MartinAI/martin_ai/chasm_memory_a4.py` — `/react` payload now requires
  `capture_generation`/`captured_at_utc`/`correlation`; rendered route uses
  `react_rendered` (producer text never echoed); speech echoes the token.
- `MartinAI/martin_ai/remote_speech.py` — `speak(answer, correlation)`
  carries the token; R7 target recheck immediately before speech.
- `MartinAI/martin_ai/persona_speech.py` — R4 role-/polarity-/sentence-scoped
  health validation; R5 `"и"` coordinated-clause split; R6 removal of the
  `"вижу только"` positive-perception exemption.

Tests:
- NEW `MartinAI/tests/test_audit_reremediation_creature_identification.py`
  (35 tests; each R finding is reproduced in its audit form, including a
  fresh subprocess running the real `voice_worker.bootstrap()` against the
  pinned `Ai-character-A13-runtime-v3` when present on the machine).
- Updated for intentional contract changes: `game_frame()` fixtures and the
  warning-frame fixture now carry capture provenance (the real worker
  always attached it; the audit found it ignored); the forwarded `/react`
  payload assertions include the new fields.

Docs: §2 correction, §5 rollback rewrite (R8), new §7 in the
implementation report; this handoff; the manifest.

## Reproduce the checks

```powershell
$pythonExe = "C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe"
cd D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI
& $pythonExe -B -m pytest -q -p no:cacheprovider          # exit 0, 1944 passed
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
# R1 fresh-process layout (deterministic, no game):
& $pythonExe -B -m pytest -q -p no:cacheprovider tests\test_audit_reremediation_creature_identification.py -k r1
```

## Suggested review order

1. R1 subprocess test: confirm the pinned package stays untouched
   (`martin_ai.creatures` still absent there) and the file-path catalog
   load is acceptable as the "namespace accessible to both layouts".
2. R2: challenge the floor semantics — it is monotonic per audio process
   and re-primed at `worker_ready`; check the interleavings you require for
   reconnect/rebind with an identical binding.
3. R3: verify the outgoing speak frames in the interleaving tests, not the
   transcript display (as demanded).
4. R4/R5/R6: these are finite-shape guards; propose additional assertion
   shapes you consider unsafe — the fallback direction is reject.
5. R7: the wording remains present-tense ("Моя цель — …") because the line
   is now REGENERATED from the child's fresh snapshot and rechecked before
   speech; instance-identity limits are unchanged and disclosed.
6. Stage B boundaries from the previous handoff still stand: no Bridge/DLL
   change, no live star field, live species/star/PTT acceptance remains
   OUTSTANDING and must not be inferred from test counts.

Nothing here is self-approval; live isolated-profile smoke still precedes
any readiness claim.
