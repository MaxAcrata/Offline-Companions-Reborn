# MiMo Task — Audio Output Regression and Pre-Attack Enemy Perception

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Implementer: MiMo. Independent reviewer: separate handoff; no self-approval.
Documentation: write all tasks, reports, findings and handoffs in English. Keep Russian phrases as interface/test fixtures.

## 1. User Request and Execution Order

The user reports:

1. Most live dialogue/PTT/factual checks work.
2. Health presentation must remain exactly in the compact whole-number form, for example `Здоровье 98 из 98`; this was implemented by Codex and must be preserved.
3. An enemy is currently announced when a combat target is acquired/attack begins, rather than when it first becomes perceptible before combat.
4. With `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/Start-A13.bat`, enabling the microphone does NOT produce interference in the headphones. With `Start-A14-Persona.bat` in the SAME directory, enabling it produces additional echo and distorts game audio.

Work sequentially:

- **Stage 0:** preserve and identify the actual source/runtime baseline.
- **Stage A, highest priority:** reproduce, diagnose and fix the microphone-ON audio regression without degrading game sound.
- Verify Stage A, including real audible acceptance, before enabling new automatic Perception warnings.
- **Stage B:** add authoritative pre-attack perception and deterministic warnings using the selective integration plan.
- **Stage C:** regression verification, isolated live acceptance and a new reproducible handoff.

This task authorizes work within the stated application/Bridge source scope and preparation of an isolated build. It does not authorize replacing primary game-profile DLLs, changing protected mod behavior, committing, pushing or deploying an experimental build. Prepare reviewable artifacts first; any deployment outside already authorized test scope remains a separate user decision.

## 2. Baseline, Existing Work and Required Reading

Source worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
Current branch when this task was prepared: `codex/martin-health-response-01`.
HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b` plus substantial dirty/untracked content. HEAD alone does not identify the implementation.

Read:

- Repository `AGENTS.md` and applicable directory instructions.
- [Health presentation handoff](./HANDOFF_CODEX_HEALTH_RESPONSE_2026-11-29.md).
- [Perception/threat integration plan audit](./AUDIT_PLAN_PERCEPTION_THREAT_INTEGRATION_2026-11-29.md).
- [Latest Creature Identification handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.md).
- [Latest Creature Identification snapshot manifest](./MANIFEST_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.json).
- [Latest independent T2 audit](./AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE5_2026-11-29.md).
- Prior audits/reports when tracing preserved behavior and open findings.

The latest Creature Identification manifest predates the compact-health edit. Preserve it as historical evidence; do not overwrite it or claim it describes the entire current dirty tree. Include the health handoff and current actual content when freezing this new task's baseline. The prior T2 relative-health-reference finding remains open and is NOT waived by the user's functional smoke test or by starting this task.

Use an isolated branch, for example `codex/martin-perception-audio-01`, and an isolated worktree if needed. Preserve all required carried changes and untracked files. Do not reset/clean/stash away unrelated work or restore whole shared files to HEAD. Existing workflow STATE/TASK/config describe another Persona task; do not overwrite those documents or silently change roles/cycle counts. Create distinct task-specific reports/handoffs/manifests and preserve prior review history.

## 3. Stage 0 — Establish the Actual Launch and Device Baseline

### Verified launcher fact

At preparation time both files execute the SAME commands:

```text
Python: D:/Projects/Offline-Companions-Reborn/MartinVoice/.venv/Scripts/pythonw.exe
Working directory: <launcher directory>/MartinAI
PYTHONPATH: that MartinAI directory
PYTHONIOENCODING: utf-8
Entry point: pythonw.exe -m martin_ai.unified_gui
```

Their normalized command lines are identical; byte lengths differ (440 vs 442), consistent with formatting rather than different runtime selection. Reference SHA-256 values:

- Start-A13.bat: `24c6b39481f4808449b909c8b1405e09a0ce6c7ddbebf3d222a9f55c1333e00e`.
- Start-A14-Persona.bat: `281da3b12584505dc1d54c19756dd0dd077b0259d51693c2b6acf63c63275fd5d`.

**Do not assume that the filenames currently select distinct audio implementations or distinct Persona profiles.** Treat the user's A/B result as valid symptom evidence whose cause still needs isolation. Verify the actual launched path/shortcut target, source fingerprint, interpreter, environment, effective selected profile, settings, loaded package paths and process tree for each run.

Only one Martin GUI/backend/audio owner may run at a time. Close each owned application normally and verify its child workers have released devices before starting the other launcher. Do not broadly kill unrelated Python, Valheim or audio processes.

Capture bounded, nonsecret baseline diagnostics: selected AND actually opened input/output identities, host APIs, sample rates/channels, requested profile/TTS mode, process ownership and the stages at which streams open/close. Avoid raw credential values, full environment dumps or always-on audio recording.

## 4. Stage A — Remove Echo and Game-Audio Distortion When the Microphone Is Enabled

### A1. Controlled reproduction

Reproduce both launchers with the same physical microphone/headphones, same game/profile, same application settings, selected Persona profile, TTS settings and equivalent background game audio. Record actual differences, not filename assumptions.

For EACH launcher check:

1. Game/headphone sound before launching Martin.
2. Martin started, microphone OFF, no TTS playing.
3. Microphone ON, PTT NOT held, no TTS playing.
4. PTT held and released, first without a spoken reply if practical.
5. A normal spoken Martin reply.
6. PTT interruption of speech.
7. Microphone OFF again and normal app shutdown.

Identify whether the symptom starts when an input device is prepared/opened, capture starts, playback opens, TTS synthesizes, or a second process/device session appears. User confirmation of audible behavior is required; a log saying “opened” is not proof of clean audio.

### A2. Diagnose before choosing the fix

Trace the effective application path, especially:

- `MartinAI/martin_live/voice_worker.py`: Worker construction/install, BorrowedPlayer, PlaybackArbiter, mic/run_mic_runtime/control/close.
- `MartinAI/martin_ai/unified_process.py`: owned process and mic/output control frames.
- `MartinAI/martin_live/audio_identity.py`: actual device identity checks.
- `MartinAI/martin_ai/audio_devices.py` and saved app audio settings.
- Pinned `martin_voice` audio input/output/runtime code as read-only dependency evidence.

Investigate these as hypotheses, NOT established diagnoses:

- Two GUI/audio workers, duplicated output streams or overlapping stale device sessions.
- Accidental microphone monitoring/sidetone/loopback, stereo-mix capture, or feedback through speaker/headphone routing.
- Input/output device identities, host APIs or default-device resolution changing between runs.
- Bluetooth headset hands-free/profile switching when its microphone opens; verify the actual device/profile before blaming this.
- Shared/exclusive device mode, global audio defaults or sample-rate/channel changes that affect game playback.
- Stream ownership/cleanup, cancellation, or resampling behavior that differs only because previous process state/settings differ.

If no functional launcher difference exists, report that clearly and fix the actual reproducible state/device/session cause. Do not manufacture separate A13/A14 code paths merely to fit the filenames.

### A3. Required audio behavior

- Microphone ON must not add audible monitoring, echo, duplicated game sound, game-output ducking caused by app code, or distortion introduced by the app's routing.
- Keep one output owner/arbiter. Microphone startup borrows the existing output path; it must not create a second independent playback session.
- Only intended TTS/cue jobs may reach playback. Raw microphone PCM must never be routed into headphones by the app.
- The selected actual output identity remains stable across OFF → ON → PTT → TTS → OFF. Device mismatch is reported; do not silently switch to a default device.
- Keep capture format 16 kHz mono PCM int16 where required by the existing recording/STT contract. Do not force that capture format onto game/headphone playback or overwrite process-global defaults without a demonstrated need.
- Preserve existing PTT semantics: the device is prepared in advance, active capture only while PTT is held, no keyboard suppression, tail handling, WAV finalization and proper release.
- Preserve one speech owner, HIGH combat-cue priority, normal dialogue, deterministic factual speech, stale-turn cancellation and correct shutdown.
- Do not change system-wide playback defaults, driver effects, communications settings or OS monitoring options as an unreported “fix”. If a necessary system/device change is established, document a reversible, concrete change and obtain user agreement before making it.
- If the same Bluetooth device cannot support the requested simultaneous mic/output quality under its actual driver/profile, state the proven hardware constraint and a verified compatible setup. Do not claim a software fix from silently selecting a different mic or degrading the headphones.

Stage A is not complete until the user can repeat microphone ON and PTT with clean game audio on the declared device configuration. Unit tests alone cannot prove this.

## 5. Stage B — Pre-Attack Enemy Detection Through Perception

### B1. Reuse selectively

Current Creature Identification emits TARGET_ACQUIRED from combat.has_target/target_name changes. That is not a surrounding-visible-enemy detector. Do not rename that event or move its trigger earlier without authoritative observations.

Donor sources:

- C#: `D:/Projects/Offline-Companions-Reborn/A15-PERCEPTION/MartinBridge/PerceptionProbe.cs` and its PerceptionValues, HTTP publication, serializer and test dependencies.
- Python: `D:/Projects/Ai-character-A15-danger/MartinAI/martin_ai/game_context.py`, `danger_auto.py`, and selected validation/delivery behavior.
- Catalog, raw filtering, capture provenance, speech correlation and approved deterministic results: current Creature Identification code, preserving the compact-health edit.

Freeze the actual dirty source of each donor with hashes. Do not whole-merge older A15 copies of shared GUI/speech/factual modules over newer fixes. Keep the pinned runtime unchanged and preserve the fresh-process catalog-loading solution.

Inspected A15 source already advertises repeat_cancel_v1 alongside a15_v1. Verify the source/build being used rather than assuming that either capability is missing or deployed. Resolve donor test/source inconsistencies before citing historical test counts.

### B2. One versioned observation contract

Preserve/add a versioned Perception envelope with observer_companion_id, world_uid, session_epoch, observed_at_utc, status, truncated, scan_radius_m and visibility method.

Required observation identity/facts for this workstream:

```text
instance_id
canonical species_id / prefab_id
alive
hostile: true | false | unknown
visible/los_clear: true | false | unknown
visibility_method
distance_m + documented horizontal/3D meaning
```

If including level/HP fields in the isolated Bridge change, make them explicit and nullable:

```text
raw_level
stars
health
max_health
alerted
```

Normalize verified raw levels 1/2/3 to displayed 0/1/2 stars exactly once. The old stars_from_level helper interprets 0/1/2 directly; do not pass a raw game level into it unchanged. Verify the installed build's mapping. Missing or nonstandard modded levels stay UNKNOWN; no clamping. Keep Martin/player/opponent HP separate.

A15 uses greydwarf_elite while the catalog uses greydwarf_brute. Reconcile species IDs and extend exact mappings for required Skeleton/Rancid Remains cases; unknown/modded species remain unknown. Display names are data, not sole authoritative IDs or instructions.

Current A15 parameters are a 50 m scan, 16-observation cap and a SOFT 2 ms budget, not guaranteed completeness. Its CanSee is geometric LOS, not FOV/night-aware AI detection. Select a warning policy radius (initially 25 m is acceptable) separately from scan radius. Keep partial/unknown semantics; no safety claim or exact total from an incomplete scan.

Collect Unity data on the main thread and publish a coherent snapshot. Include required serializer/HTTP/capability changes with the collector, not just a copied .cs file. Preserve repeat_cancel_v1 actions and compatibility with older Bridge payloads.

### B3. Detection and delivery

- ENEMY_SPOTTED is based on a fresh, living, confirmed-hostile observation with compatible visibility and range before combat starts. Unknown in_combat must not be coerced to False.
- Use identity-scoped instance IDs, stable transition detection and bounded hysteresis; do not deduplicate by display name alone.
- Define initial-baseline behavior so a nearby visible hostile on startup is neither silently lost nor announced from stale history.
- Use one event/announcement owner and one speech pipeline. Do not run A15 AutoAnnouncer and the current ReactionEngine independently for the same warning.
- Add cooldown/change policy without hiding a new dangerous instance or severity escalation solely because a same-species warning was recent.
- Revalidate before delivery; preserve capture epoch and originating speech correlation. Rejected/canceled output must not count as successfully delivered speech or consume a delivery acknowledgement.
- Maintain cancellation on PTT, reconnect, rebind, world change and target replacement. Keep higher-priority cues intact.
- Start with deterministic short warnings such as `Замечен грейдворф примерно в 20 метрах.` only when the declared sensor semantics support that wording. Never claim direct noticing beyond geometric LOS if the actual contract does not support it.

### B4. Exclusions and guard boundaries

- Do not implement the rejected health-only “win probability” formula or promise victory. A future threat policy must be labeled a qualitative estimate, versioned and separately calibrated.
- COMBAT_ENDED does not prove victory or kill credit. Do not invent kills, defeated counts or exact battle damage from missing observations or HP endpoint differences.
- Do not globally relax guard words based on a recent event. Validate the specific claim/instance/source. Keep raw secret filtering and supported-shape grounding.
- Do not change protected `src/Companions/` or `tools/`, NPC combat tactics, accepted game DLLs, the primary profile, personal memory or model weights.
- C# changes may be limited to read-only MartinBridge observation/API code and relevant tests in an isolated branch. Build to an isolated output with deployment disabled; no automatic copy into a game profile. Supply the reviewed DLL/hash and exact test-profile staging plan before any separate deployment decision.

## 6. Acceptance Matrix

### Audio (blocking before Perception auto warnings)

- [ ] A/B evidence identifies actual launcher/process/config/device states; identical command lines are acknowledged.
- [ ] Microphone ON without PTT does not introduce echo or game-audio distortion on the declared hardware configuration.
- [ ] PTT capture, TTS playback and interruption preserve clean game sound.
- [ ] Input and output identities/host APIs are independently verified; no silent fallback or accidental monitoring.
- [ ] Exactly one output owner; no second playback stream on mic startup; normal shutdown releases owned resources.
- [ ] Existing 16 kHz capture, PTT-only recording, WAV finalization and HIGH cue behavior remain intact.
- [ ] If a hardware/profile limitation is proven, the report identifies it explicitly and provides a user-verified compatible setup rather than an unverified code-fix claim.
- [ ] Actual user audible confirmation is recorded; test output and observed sound are distinguished.

### Perception

- [ ] A hostile entering the declared visible/range zone can trigger a warning while combat is still confirmed False, without requiring an attack.
- [ ] Known non-hostile/tamed creatures do not become enemies from species alone; unknown hostility/visibility stays UNKNOWN.
- [ ] Obstruction, partial scan, dense-scene truncation and missing fields preserve uncertainty.
- [ ] New instances with identical names remain distinct; loss/reacquisition and cooldown behavior avoid spam without suppressing important changes.
- [ ] New PTT, same-binding reconnect, world changes and rebind discard obsolete warnings at both display and speech boundaries.
- [ ] Any raw-level/star mapping is tested as 1→0★, 2→1★, 3→2★ on the installed build; no double health scaling or cross-subject HP transfer.
- [ ] repeat_cancel_v1, ordinary dialogue, factual speech, compact `Здоровье 98 из 98` and raw sensitive-content rejection remain intact.
- [ ] Actual isolated-profile observation and speech are checked; no claim of live readiness from source strings, a hash or a passing unit test alone.

## 7. Verification Requirements

Use the existing verified Python environment. No dependency changes without an explanation of necessity. At minimum, from MartinAI:

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

The health handoff records the previous observed 1989-test run. Rerun checks on the new implementation; do not copy historical counts as current evidence. One existing pinned-worker subprocess test decodes child output using its default code page: record any encoding override and distinguish harness encoding failures from actual runtime failures.

Add behavioral coverage that checks stream ownership/open-close sequencing, explicit device identity, no microphone-to-output PCM path, and cancellation. Keep tests meaningful; mock tests cannot establish audible quality or Bluetooth profile behavior. If MartinVoice is changed outside the pinned runtime, run its required unit/static checks and explicit hardware tests as applicable. The pinned runtime remains read-only unless separately authorized.

For Perception add C# collector/contract/serialization tests, Python validation/detection tests, fresh-process import-layout coverage and end-to-end outgoing speech-frame assertions. Build Bridge with deployment disabled and the accepted Companions assembly reference; do not rebuild/deploy the mod as a side effect.

## 8. Final Report, Handoff and Manifest

Create NEW English files for this task. Do not overwrite earlier audits/reports/manifests or the unrelated GUI-managed workflow task.

Deliver:

1. Actual branch/HEAD and before/after dirty snapshot identity, including untracked source. Preserve source copies with hashes; a manifest alone cannot reconstruct removed content.
2. Audio root-cause evidence, controlled A/B table, exact change, effective input/output configuration and real audible acceptance. If not reproducible, say so; do not mark fixed from code inspection.
3. Perception source mapping, versioned contract, exact capabilities, normalized species/levels and remaining unknowns.
4. Commands, exit codes, passed/failed/skipped counts, omitted checks and manual/user evidence separately.
5. Distinct status for Audio / Pre-attack Perception / Live stars / Existing T2 grounding. Do not silently waive a prior finding or reset its review history.
6. New task-specific handoff and immutable manifest of final source/report files, component donor hashes, built isolated DLL hash if any and a documented operational rollback that preserves all carried dirty work.
7. Exact launch/manual retest instructions. Deployment and independent review are separate steps; the implementer must not self-approve.

Completion requires both user-visible problems addressed on the declared supported setup, with limitations stated plainly. If a dependency, hardware limitation or missing deployment authorization prevents a live check, report the specific unresolved boundary instead of presenting partial work as complete.
