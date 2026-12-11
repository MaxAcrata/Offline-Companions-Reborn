# Handoff — MARTIN-PERCEPTION-AUDIO-01 (Stage A audio / Stage B pre-attack perception)

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
From: MiMo (implementer of the continuation).
To: independent reviewer / next implementer. **The implementer has not
self-approved; deployment is not authorized by this handoff.**

Companion documents (read in this order):

1. `TASK_MIMO_PERCEPTION_AND_AUDIO_OUTPUT_2026-11-29.md` — the task contract.
2. `IMPLEMENTATION_REPORT_MIMO_PERCEPTION_AUDIO_01_2026-11-29.md` — full
   evidence, verification table, boundaries (this handoff summarizes it).
3. `MANIFEST_PERCEPTION_AUDIO_01_FINAL_2026-11-29.json` — file hashes,
   donor hashes, DLL hash, rollback entry.
4. `MANIFEST_PERCEPTION_AUDIO_DONORS_2026-11-29.json` — the pre-change donor
   freeze (historical evidence; do not overwrite).
5. Prior audits stay authoritative for their findings:
   `AUDIT_PLAN_PERCEPTION_THREAT_INTEGRATION_2026-11-29.md`,
   `AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE5_2026-11-29.md`,
   `HANDOFF_CODEX_HEALTH_RESPONSE_2026-11-29.md`.

## 1. One-paragraph state

The Python pre-attack perception pipeline is complete and verified end to end:
a validated `a15_v1` `companion.perception` block drives instance-scoped
`ENEMY_SPOTTED` warnings (user-approved deterministic line
`Вижу врага "<вид>"`, no distance) strictly before combat
(`in_combat is False` authoritative), delivered through the single existing
speech owner with producer-text-never-echoed regeneration and a fresh-state
recheck at the speech boundary. The collector contract was extended with
nullable `raw_level`/`stars`/`health`/`max_health`/`alerted` and an isolated
`MartinBridge.dll` was built (not deployed). Audio Stage A fixes (bounded
worker shutdown, no zombie device holders) are code-complete; **user audible
acceptance is still owed** and remains the blocking gate before enabling
perception warnings live.

## 2. Where implementation continued from (do not re-do)

Already present at the interrupted state (verified, kept unchanged):
`martin_live/perception.py` (+27 tests), `martin_ai/creatures.py`, Stage A
bounded-shutdown changes and `tests/test_stage_a_audio_shutdown.py`,
TARGET_ACQUIRED wiring, donor freeze manifest.

Completed in this continuation:

- `martin_live/event_reactions.py`: `ENEMY_SPOTTED` emission
  (`ExtendedEventDetector._perception_events`) — 2-sample confirmation,
  3-miss forget, radius hysteresis 25/30 m, strict `in_combat is False` gate,
  escalation re-announce, one line per poll, instance-scoped baseline.
  `ReactionPolicy` per-`(instance_id, stars)` cooldown key (new instance /
  escalation never hidden; global interval bypass documented for this type).
  `ReactionEngine.observe` attaches the deterministic `rendered` line.
- `martin_ai/chasm_text.py`: `snapshot_facts` attaches validated
  `facts["perception_enemies"]` **after** the LLM context JSON is built —
  the `CURRENT_SNAPSHOT` generation contract is byte-identical to before.
- `martin_ai/chasm_dialogue.py`: `react_rendered` dispatches
  TARGET_ACQUIRED / ENEMY_SPOTTED; `_render_enemy_warning` regenerates from the
  child's fresh summary and sets `enemy_warning_guard` (R7 double-check kept).
- `martin_ai/remote_speech.py`: enemy guard rechecked against fresh perception
  immediately before speech.
- `martin_ai/chasm_memory_a4.py`: event `type` propagated into the child's
  validated event dict.
- `tests/test_perception_stage_b_delivery.py` (29 tests) and a harness
  encoding fix in `tests/test_audit_reremediation_creature_identification.py`.
- `A15-PERCEPTION`: `PerceptionValues.cs`/`PerceptionProbe.cs` enrichment,
  `TransportTests.cs` reconciled (2 stale donor assertions) + extended;
  `MartinBridge.Tests` 514/514; isolated DLL built.
- Pre-change donor copies preserved under `.ai-workflow/frozen-donors/`.

## 3. Verification snapshot (rerun before any acceptance decision)

From `MartinAI/` with the verified interpreter:

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider        # 2060 passed (exit 0)
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

From `A15-PERCEPTION/` (note: `dotnet restore` is broken machine-wide —
NuGet 6.11 `ConfigurationDefaults`/`XPlatMachineWideSetting` `path1` NRE;
use existing restore assets):

```powershell
dotnet build MartinBridge.Tests\MartinBridge.Tests.csproj -c Release --no-restore
& MartinBridge.Tests\bin\Release\net8.0\MartinBridge.Tests.exe (Resolve-Path MartinBridge)
dotnet build MartinBridge\MartinBridge.csproj -c Release --no-restore
```

Do not copy the counts in this handoff as future evidence; rerun them.

## 4. Open gates (in order)

1. **User audible acceptance (Stage A)** — blocking; manual checklist in the
   report §8. Until recorded, do not mark the audio regression fixed and do
   not enable new automatic perception warnings live.
2. **Independent review** of this dirty tree + the C# delta (no self-approval).
3. **Separate deployment decision** for the isolated test profile using the
   staged DLL (report §7: hash `8783607f…`, rollback = one-file restore; the
   primary profile is untouched).
4. **Live perception/stars acceptance** on the isolated profile (report §8).
5. The prior **T2 relative-health-reference finding remains OPEN** and must
   stay in the review queue; nothing here waives it.

## 5. Design decisions a reviewer should scrutinize

- The `in_combat is False` gate is strict (UNKNOWN never announces) per the
  task and the module contract; a confirmed sighting during combat stays
  pending and announces after combat is confirmed over.
- `GLOBAL_MIN_INTERVAL` bypass for `ENEMY_SPOTTED` (new instance/escalation)
  trades speech pacing for "never hide a new dangerous instance"; the GUI
  one-reaction-at-a-time fence still bounds interleaving. Reversing this is a
  one-line policy change if review disagrees.
- Enemy data is deliberately kept out of the LLM context; only the
  deterministic warning path consumes it. The F6 guard still rejects generated
  «Вижу …» claims (tested).
- The collector emits a mirrored `stars` field (raw 1/2/3 → 0/1/2 once in C#),
  but the decision path normalizes from `raw_level` at the catalog-aware
  Python boundary (never-starred conflicts). No value is double-shifted.
- Wording `Вижу врага "<вид>"` is user-approved (2026-11-29) even though the
  sensor is geometric LOS; the report states this limitation explicitly.

## 6. Operational rollback

Nothing was deployed; the primary game profile is untouched. For the Python
tree, all work is uncommitted on `codex/martin-perception-audio-01` on top of
`6afad41` — rollback is `git restore`/`git clean` **only for files listed in
the manifest's `continuation_edits`**, and only after copying anything needed;
never `git reset --hard`/`git clean -fdx` wholesale (the tree carries the whole
task's dirty work and prior workstreams). For the C# worktree the same rule:
the donor freeze copies under `.ai-workflow/frozen-donors/A15-PERCEPTION/` are
the pre-change source of truth (hashes match the donor manifest), so
`PerceptionValues.cs`/`PerceptionProbe.cs`/`TransportTests.cs` can be restored
byte-exactly from there if the enrichment is rejected.

## 7. Exact launch/retest entry points

- Launchers (identical commands; filenames are NOT different code paths):
  `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/Start-A13.bat`,
  `Start-A14-Persona.bat` — entry `pythonw.exe -m martin_ai.unified_gui`,
  interpreter `D:/Projects/Offline-Companions-Reborn/MartinVoice/.venv/Scripts/pythonw.exe`,
  `PYTHONPATH=<launcher dir>/MartinAI`, `PYTHONIOENCODING=utf-8`.
- Only one Martin GUI/backend may run at a time; close normally and verify the
  child workers released devices before switching launchers.
- Perception manual checks need an isolated test profile with the reviewed DLL
  first (report §7/§8) — never the primary profile.
