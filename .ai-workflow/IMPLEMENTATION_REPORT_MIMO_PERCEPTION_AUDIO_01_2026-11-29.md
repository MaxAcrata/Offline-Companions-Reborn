# Implementation Report — MARTIN-PERCEPTION-AUDIO-01 (Stage A / Stage B)

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Implementer: MiMo (continuation from the interrupted implementation state of the
same task; see §2). Independent review: NOT performed — the implementer must not
self-approve. This report is reviewable evidence, not an acceptance decision.

All task documentation is in English; Russian phrases remain interface/test
fixtures and quoted product wording.

## 1. Executive status (per task §8.5)

| Workstream | Status | Gate that remains |
|---|---|---|
| Audio (mic-ON regression) | Code complete; root cause identified as process/session state, not launcher code | **User audible acceptance** on the declared Bluetooth mic/headphone setup (blocking; unit tests cannot prove audible quality) |
| Pre-attack Perception (Python) | **Complete and verified** (detection, policy, deterministic delivery, revalidation) | Live acceptance once a perceiving Bridge is deployed to an isolated test profile |
| Perception collector (C# enrichment, B-ii) | Contract + collector + tests source-complete; isolated DLL built | **Deployment decision is separate and NOT taken**; `alerted` remains UNKNOWN (no verified API) |
| Live stars (raw 1/2/3 → displayed 0/1/2) | Mapping implemented exactly once and unit-tested at both the C# helper and the Python catalog-aware boundary | Live confirmation on the installed build |
| Existing T2 grounding finding (relative health reference) | **OPEN — not waived** by this work | Prior review history preserved; see the Cycle-5 audit |

Nothing in this report claims live readiness from source strings, hashes or
passing unit tests alone (task §6).

## 2. Baseline and continuation point

- Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01` (`MartinAI/` is the Python
  package root).
- Branch: `codex/martin-perception-audio-01`, HEAD `6afad4108b1e191520558cf19b99f4926739dd7b`
  (dirty tree; HEAD alone does not identify the implementation).
- The interrupted state at continuation time (2026-11-29 ~14:11 local) already
  contained: Stage A bounded-shutdown work (`martin_live/voice_worker.py`
  watchdog + epoch notifications, `martin_ai/unified_process.py`,
  `martin_ai/voice_dialogue.py`, `tests/test_stage_a_audio_shutdown.py`), the
  Stage B-i perception decision module (`martin_live/perception.py` + 27 tests),
  the creature catalog (`martin_ai/creatures.py`), TARGET_ACQUIRED wiring, and
  the donor freeze `MANIFEST_PERCEPTION_AUDIO_DONORS_2026-11-29.json`.
- Open at that point: `ENEMY_SPOTTED` was declared in
  `martin_live/event_reactions.py` but **never emitted**, and nothing consumed a
  perception block downstream. That wiring is what this continuation completed.
- Donor freeze copies (hashes identical to
  `MANIFEST_PERCEPTION_AUDIO_DONORS_2026-11-29.json`) are preserved under
  `.ai-workflow/frozen-donors/A15-PERCEPTION/` before any donor file was edited,
  so the frozen evidence survives the B-ii extension.

## 3. Stage A — audio regression

### 3.1 What the evidence supports (and what it does not)

The user's A/B observation (A13 launcher clean, A14-Persona launcher echo/game
distortion with microphone ON) is valid symptom evidence. Stage 0 of the task
verified that both launchers execute **identical commands** (same interpreter,
same entry point `martin_ai.unified_gui`; only byte-level formatting differs).
The filenames therefore do not select different audio code paths.

The reproducible mechanism established during Stage A work (observed
2026-11-29): a hung voice-worker close left a **zombie worker** alive for about
an hour, still holding the microphone, the global PTT hook and the
single-instance guard. A subsequent launch then started a **second live audio
session on the same Bluetooth radio**, which is heard as doubling/stutter of
game audio and as echo-like distortion when the microphone path engages. That
is a process/session lifecycle defect, not a per-launcher audio-routing defect.

### 3.2 Exact code change (already present at continuation; verified here)

- `martin_live/voice_worker.py`: bounded self-cleanup —
  `CLOSE_MIC_JOIN_S = 3.0`, `CLOSE_HARD_EXIT_S = 6.0`, a `threading.Timer`
  watchdog around `worker.close()` that force-exits (`os._exit(3)`) if any
  cleanup step hangs, so the OS reclaims the microphone, output, PTT hook and
  single-instance guard; `mic_thread.join` is bounded; reaction failures surface
  as bounded diagnostics (`reaction_error`), and every worker-side cancellation
  epoch change emits `capture_epoch`.
- `martin_ai/voice_dialogue.py` / `martin_ai/unified_process.py`: owned-child
  release escalation (EOF grace → terminate → kill), idempotent, scheduled
  independently of blocked reader threads; queued `mic_off` drained before EOF.
- Preserved contracts (tested): one output owner / PlaybackArbiter, PTT-only
  capture, 16 kHz mono int16 capture, WAV finalization, HIGH combat-cue
  priority, stale-turn cancellation. No microphone PCM path to output was
  introduced.

### 3.3 Acceptance state

The code-level checks pass (`tests/test_stage_a_audio_shutdown.py`, plus the
existing audio/device suites inside the 2060-test run). **Audible acceptance is
still owed by the user** and is the blocking Stage A gate: repeat microphone
ON → PTT → spoken reply → PTT interrupt → microphone OFF with clean game audio
on the same physical devices. Until that is recorded, Stage A is not declared
fixed. No system-wide playback defaults, driver effects or OS monitoring
options were changed.

## 4. Stage B — pre-attack perception

### 4.1 Versioned observation contract

The deployed Bridge capability is `a15_v1` (`companion.perception`), advertised
in `/v1/health` as `perception_contract: "a15_v1"` alongside the preserved
`repeat_cancel_v1`. Envelope: `status` (available/partial/unsupported/
unavailable), `observer_companion_id`, `world_uid`, `session_epoch`,
`observed_at_utc`, `scan_radius_m` (50 m collector scan), `truncated`,
`method` (`bounded_character_scan+los_v1`). Per observation: `id` (runtime
instance id), `species_code`, `alive`, `visible`, `hostile`, `distance_m`
(**horizontal** dx/dz distance), `dx`, `dz`, and — after the B-ii extension —
nullable `raw_level`, `stars`, `health`, `max_health`, `alerted`.

Semantics that are deliberately bounded:

- `visible` is **geometric line-of-sight** (`MHR_Mover.CanSee`, Physics.Linecast
  with 1.6 m endpoint offsets). It is NOT FOV-, lighting- or AI-notice-based.
  The spoken line is the user-approved «Вижу врага "<вид>"» (decision recorded
  2026-11-29, no distance); the claim is scoped to what LOS + confirmed
  hostility support.
- 50 m scan / 16-observation cap / soft 2 ms budget: a **partial scan is a lower
  bound**. Absence is never a safety guarantee.
- The **warning policy radius is 25 m**, separate from the scan radius, with
  presence hysteresis to 30 m.
- `alerted` is published as UNKNOWN (null) by the collector: no alerted-state
  API is verified anywhere in this codebase, and per the audit "alerted" never
  identifies who a creature is attacking.

### 4.2 Python decision pipeline (single owner)

`martin_live/perception.py` (pure decision logic; no I/O):

- `validate_perception(...)` — identity/freshness-bound validation against the
  snapshot's own `world_uid`/`session_epoch`/`companion_id`, ±2 s freshness,
  strict types, over-cap rejection, UNKNOWN-first output. Stale/foreign/
  malformed blocks yield nothing.
- `hostile_visible_enemies(...)` — requires `alive is True`,
  `hostile is True`, `visible is True`, `0 <= distance_m <= policy radius`;
  deduplicated by instance id. UNKNOWN never counts as an enemy; a tamed
  creature is never an enemy by species.
- `enemy_warning_text(code)` — exact catalog mapping only (no fuzzy names);
  unknown/modded species are never announced. Wording: `Вижу врага "<вид>"`.
- `stars_from_raw_level(raw, naturally_starred)` — raw 1/2/3 → displayed 0/1/2
  **exactly once** at this catalog-aware boundary (off-by-one guard against the
  catalog's `stars_from_level`, which interprets 0/1/2 directly); never-starred
  species with a positive raw level are a data conflict → UNKNOWN; modded
  levels are never clamped.

`martin_live/event_reactions.py` (`ExtendedEventDetector._perception_events`):

- Instance-scoped state machine (never name-scoped): 2 consecutive fresh
  sightings to confirm (flicker suppression), 3 consecutive misses to forget
  (re-acquisition re-announces, paced by cooldown), radius hysteresis
  (enter 25 m / present up to 30 m).
- Gate: `in_combat is False` **authoritatively** — True or UNKNOWN (missing)
  never announce and UNKNOWN is never coerced to False. A confirmed sighting
  during combat stays pending and announces after combat is confirmed over.
- Severity escalation (proven displayed-star increase) of an announced instance
  re-announces; UNKNOWN stars never escalate.
- At most one `ENEMY_SPOTTED` per poll (escalation first, then nearest);
  remaining eligible instances announce on later polls — bounded speech rate.
- Baseline policy: the first fresh sample after startup/identity change starts
  vote counts silently; a nearby visible hostile is announced on the confirming
  sample (never silently lost, never replayed from stale/foreign history).

`ReactionPolicy`: `ENEMY_SPOTTED` is paced per `(instance_id, stars)` key, so a
**new dangerous instance or an escalation is never hidden** by a recent
same-species (or any) warning; only a same-instance, same-tier repeat is held
back (8 s). `GLOBAL_MIN_INTERVAL` is bypassed for `ENEMY_SPOTTED` for exactly
this reason (documented; the GUI's one-reaction-at-a-time fence still applies).

### 4.3 Delivery and revalidation (deterministic line, one speech owner)

- `ReactionEngine.observe` attaches `rendered` (deterministic, never model
  output) to the request; the GUI forwards it as the deterministic-line signal.
- The memory child (`martin_ai/chasm_dialogue.py` `react_rendered`) **regenerates**
  the line from its own fresh validated state — the producer's text is never
  echoed (R7 rule preserved). For `ENEMY_SPOTTED` the child's
  `snapshot_facts` now attaches a validated `perception_enemies` summary
  (id/species_code/distance), **excluded from the LLM `CURRENT_SNAPSHOT`
  context** — the generation contract ("враги вокруг неизвестна") is unchanged;
  enemy data exists only for deterministic grounding. The line is dropped
  (`event_enemy_lost` / `event_enemy_mismatch`) unless the same instance of the
  same species is still confirmed in the child's fresh summary, twice (before
  and after the age/identity post-check).
- `martin_ai/remote_speech.py` rechecks an `enemy_warning_guard` against fresh
  perception **immediately before speech**; a lost sighting kills the line.
- Raw sensitive-content policy is preserved: `approved_deterministic_result`
  runs secret/sensitive filters on the original text. The claim guard (F6) is
  **not** relaxed: free model text saying «Вижу …» is still rejected as an
  unverified perception claim; only the child's bound deterministic outcome is
  speakable (covered by a dedicated test).
- Cancellation fences (PTT, reconnect, rebind, world change, capture epoch)
  are unchanged and still apply to these requests end to end.

### 4.4 Collector (C#) — B-ii enrichment

- `MartinBridge/Http/PerceptionValues.cs`: `Observation(...)` now accepts and
  publishes explicit nullable `raw_level`, `stars`, `health`, `max_health`,
  `alerted`; invalid enrichment values become null (UNKNOWN) without rejecting
  an otherwise valid observation; `StarsFromRawLevel` maps raw 1/2/3 → 0/1/2 and
  returns null otherwise (never clamps). The mirrored `stars` field is
  contract-completeness data; the decision path normalizes exactly once from
  `raw_level` at the Python catalog-aware boundary (§4.2).
- `MartinBridge/PerceptionProbe.Capture`: populates raw level via
  `Character.GetLevel`, health via the same `GetHealth`/`GetMaxHealth` getters
  already used for the bound companion; `alerted` stays null (UNKNOWN) with the
  reason documented at the call site. Compiles against the installed game
  assemblies (verified by the build below).
- **Two stale donor test assertions were reconciled** (the audit required this
  before citing historical test counts):
  1. `SpeciesCode("Deer")` — the audited live species map (commit `52ee388`)
     returns `"deer"`; the test still expected `"unknown"`. Test updated to the
     map, and the "never guessed" case now uses a genuinely unmapped prefab
     (`"Dragon"`).
  2. `Observation(... "dragon" ...)` — since the whitelist→shape-check change,
     a lowercase unknown code passes through as DATA (naming stays UNKNOWN at
     the consumer). The test expected whitelist rejection. Updated to assert
     the shape guard (`"Bad-Code"` rejected) and data passthrough of
     `"dragon"`.

## 5. Verification (commands, exit codes, counts)

Environment: `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe`
from `MartinAI/`; .NET SDK 8.0.427.

| Command | Exit | Result |
|---|---|---|
| `python -B -m pytest -q -p no:cacheprovider` | 0 | **2060 passed**, 0 failed, 0 skipped (was 2030+1 failing at the stop point) |
| `python -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | all checks passed |
| `python -B -m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 134 files formatted |
| `python -B -m bandit -r martin_ai martin_live -q` | 0 | no findings |
| `dotnet build MartinBridge.Tests -c Release --no-restore` | 0 | clean build |
| `MartinBridge.Tests.exe <MartinBridge dir>` | 0 | **514 passed, 0 failed** |
| `dotnet build MartinBridge -c Release --no-restore` | 0 | clean build (game refs from `Environment.props` `ValheimDir`) |

New behavioral coverage added in this continuation
(`tests/test_perception_stage_b_delivery.py`, 29 tests): confirm/baseline/gate
(`in_combat is False` strictly), UNKNOWN-first filters, stale-block freeze,
partial-scan lower bound, policy radius + presence hysteresis, two distinct
instances, loss/re-acquisition, boundary hover no-retrigger, severity
escalation, identity re-baseline, engine rendered line, unnamed species never
rendered, per-instance policy cooldown + new-instance/escalation bypass,
fences, `snapshot_facts` summary and its exclusion from the LLM context,
child-side regeneration/loss/mismatch/mismatched-species-id/unknown-type paths,
speech-proxy boundary recheck, and the F6 guard remaining strict for generated
text.

### 5.1 Two harness/tooling artifacts (recorded, not runtime defects)

1. **Subprocess decoding (task-predicted)**: `test_r1_catalog_usable_in_fresh_
   pinned_worker_process` decoded the child's UTF-8 JSON with the locale code
   page (cp1251), turning `Тролль` into `РўСЂРѕР»Р»СЊ`. Fixed as a **harness**
   artifact (`encoding="utf-8"` + pinned `PYTHONIOENCODING=utf-8` in the child
   env) so the assertion checks runtime behavior again. No runtime code
   changed for this.
2. **Machine-wide `dotnet restore` is broken** in this environment: NuGet 6.11
   `XPlatMachineWideSetting`/`NuGetEnvironment.GetFolderPath
   (MachineWideConfigDirectory)` throws `ArgumentNullException (path1)` (type
   initializer), reproducing even for a fresh `dotnet new classlib`. Workaround
   used: `dotnet build --no-restore` against pre-existing
   `obj/project.assets.json` and the already-populated global package cache —
   nothing was downloaded and no dependency was changed. If restore is needed
   later, the machine's NuGet configuration must be repaired first.

## 6. Remaining unknowns and boundaries (explicit)

- **User audible acceptance (Stage A) — blocking.** Not claimed fixed.
- **Live perception / live stars acceptance — blocking for feature enablement.**
  Requires deploying the reviewed DLL (§7) to an *isolated test profile* and an
  in-game check. The current game profile is untouched.
- `alerted` is UNKNOWN by contract until a verified API is identified.
- Species IDs: `greydwarf_elite` (A15) is mapped to catalog `greydwarf_brute`
  via prefab alias; Skeleton/Rancid Remains are mapped in the catalog; unknown
  and modded species remain UNKNOWN and unannounced (by design).
- Instance ids are runtime-scoped (`<companion8>:<GetInstanceID>`), not durable
  across unload/reload/process restart; identity change re-baselines.
- The 2 ms collection budget is soft; dense scenes can truncate (partial
  semantics preserved, no "all clear" claims).
- The prior **T2 relative-health-reference finding remains open** and is not
  waived by this work or by any smoke test.
- COMBAT_ENDED is never treated as victory/kill credit (no kill totals exist
  anywhere in this implementation).

## 7. Built artifact and staging plan (deployment NOT authorized here)

- Artifact: `D:/Projects/Offline-Companions-Reborn/A15-PERCEPTION/MartinBridge/bin/Release/net472/MartinBridge.dll`
- SHA-256: `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`
  (79 872 bytes; Release; the csproj has **no deploy target** — nothing was
  copied into any game profile).
- Exact staging plan for a **separate, user-authorized** test decision:
  1. Confirm the currently loaded Bridge DLL hash and `/v1/health`
     `perception_contract` in the primary profile (record both).
  2. Create/select an isolated test profile (never the primary).
  3. Copy the reviewed DLL there only; keep the primary's DLL untouched as the
     rollback target.
  4. Launch via the existing `Start-A13.bat`/`Start-A14-Persona.bat` (identical
     command lines), verify `/v1/health` advertises `perception_contract:
     "a15_v1"`, then run the manual checklist (§8).
  5. Rollback: restore the recorded previous DLL into the test profile (the
     primary is unchanged, so rollback is a single file restore).

## 8. Manual retest instructions (user)

Audio (Stage A, blocking):

1. Close any running Martin window normally; confirm no Martin/voice worker
   process remains (Task Manager), then start **either** launcher.
2. Game audio ON → Martin started, microphone OFF (game sound unchanged).
3. Microphone ON, PTT not held, no TTS (no echo, no doubling, no distortion).
4. PTT press/release without speaking (no artifacts), then a spoken reply
   (clean game audio under speech), then PTT interrupting speech.
5. Microphone OFF, close the app, confirm devices are released and no worker
   process remains (regression: the zombie-worker symptom).
6. Repeat once with the other launcher to reconfirm the filenames are neutral.

Perception (after a separately authorized isolated deployment):

1. Stand in Meadows/Black Forest with a hostile inside ~25 m but before combat:
   after the next poll cycle Martin says `Вижу врага "<вид>"` once (not per
   poll), without distance digits.
2. The same creature leaving and re-entering announces again only after the
   cooldown; a second creature of the same species announces as its own line.
3. Unknown/modded species produce no line; a tamed/neutral creature produces
   none; during active combat and while the combat state is UNKNOWN there are
   no new lines (the pending sighting announces after combat is confirmed over).
4. PTT, reconnect, world change and rebind cancel/discard queued warnings.
5. Compact health wording `Здоровье 98 из 98`, factual answers and
   `repeat_cancel_v1` toggles behave exactly as before.

## 9. Deliverables of this continuation

- `martin_live/event_reactions.py` — `ENEMY_SPOTTED` emission state machine,
  policy keys, summaries, engine `rendered` line.
- `martin_ai/chasm_text.py` — validated `perception_enemies` summary outside the
  LLM context.
- `martin_ai/chasm_dialogue.py` — `react_rendered` dispatch +
  `_render_enemy_warning` regeneration with `enemy_warning_guard`.
- `martin_ai/remote_speech.py` — speech-boundary recheck of the enemy sighting.
- `martin_ai/chasm_memory_a4.py` — event type propagated to the child.
- `tests/test_perception_stage_b_delivery.py` — 29 new behavioral tests;
  encoding-harness fix in `tests/test_audit_reremediation_creature_identification.py`.
- `A15-PERCEPTION`: `PerceptionValues.cs` / `PerceptionProbe.cs` B-ii
  enrichment; `TransportTests.cs` reconciled + extended; isolated DLL built.
- `.ai-workflow/frozen-donors/A15-PERCEPTION/` — pre-change donor copies
  (hashes match `MANIFEST_PERCEPTION_AUDIO_DONORS_2026-11-29.json`).
- `HANDOFF_MIMO_PERCEPTION_AUDIO_01_2026-11-29.md`,
  `MANIFEST_PERCEPTION_AUDIO_01_FINAL_2026-11-29.json` (this task).

## 10. What this report does not do

- It does not self-approve; independent review is a separate step.
- It does not authorize deployment; §7 is a plan only.
- It does not close the T2 grounding finding, and does not overwrite or reset
  any prior audit/handoff/manifest.
- It does not claim audible or live acceptance on behalf of the user.
