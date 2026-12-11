# Implementation Report REV2 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Revision: 2 (responds to `AUDIT_CODEX_PERCEPTION_AUDIO_01_2026-11-29.md`,
review cycle 1, verdict NOT READY).
Implementer: MiMo. Independent review of this revision is NOT done — the
implementer must not self-approval; REV1 files are preserved unchanged as
historical snapshots (their hashes were verified by the audit).

All task documentation is in English; Russian phrases remain interface/test
fixtures and quoted product wording.

## 0. What changed since REV1 (audit findings F1–F3)

| Finding | Fix | Regression evidence |
|---|---|---|
| **F1 (P1)** an undelivered sighting was permanently consumed | Explicit per-sighting delivery lifecycle (`observed -> in_flight -> delivered/exhausted`); emission is no longer delivery. Admission-accepted requests go in-flight until one correlated acknowledgement (event id + capture generation); rejected/canceled output returns the sighting to pending; retries are NEW events built from the current sample. Cooldown pacing commits only on ack. Bounded pending: 4 failed resolutions -> quiet until proven loss/re-acquisition. | `tests/test_audit_perception_audio_01_regressions.py` (13 F1 cases incl. GUI-boundary ack/nack and outgoing speech frames) |
| **F2 (P2)** partial-scan omissions erased an announced enemy | Absence evidence now comes ONLY from complete scans (`status == "available"` and `truncated is False`); partial/truncated blocks never accumulate misses. Forget threshold aligned: deletion on the 3rd consecutive miss (`>= ENEMY_FORGET_AFTER`). | 4 F2 cases (partial omissions, reappearance, complete-scan loss, identity reset) |
| **F3 (P2)** valid enemy HP above 100 silently discarded | Health no longer uses the distance validator. New `_health_value` (finite, non-negative, `MAX_HEALTH = 1e6` bound matching the game-context precedent); bool/NaN/inf/negatives stay UNKNOWN. | 2 F3 cases (600/600 survives; invalid shapes rejected) |
| Report wording / operational items | REV1 text corrected here (§1, §5, §6); isolated-profile procedure rewritten (§6). | n/a |

## 1. Corrected status language (audit item 1)

Vocabulary used everywhere in this revision:

- **observed** — a confirmed sighting exists in the tracker;
- **in-flight** — an `ENEMY_SPOTTED` request was admitted and sent toward the
  GUI; **an emitted event is NOT delivered speech**;
- **acknowledged (delivered at the documented boundary)** — see §3;
- **exhausted** — the failed-delivery bound (4) is reached.

With F1–F3 fixed and the mandated regressions passing, the **pre-attack
detection and delivery pipeline** (detector -> policy -> GUI -> child ->
speech boundary -> ack) is source-complete and covered by behavioral tests.
It is still **not live-accepted**: that remains a separate gate (§5).
Audio remains a **supported lifecycle hypothesis**, not a proven causal fix
(§2).

## 2. Audio — corrected claim (audit items 2)

REV1 §3.1 stated a reproducible root cause connecting an orphaned worker to
Bluetooth echo. **Correction:** the supplied snapshot contains the shutdown
fixes and their tests, but no captured controlled A/B process/device evidence
proving that causal chain. The status of that explanation is therefore a
**supported lifecycle hypothesis**: a hung close was observed to leave a
zombie worker holding devices (2026-11-29), the fixes bound cleanup and force
release, and the symptoms are consistent with two live audio sessions on one
Bluetooth radio — but the A/B device/process capture needed to prove the
chain was not recorded in this snapshot. Real audible acceptance stays OPEN
and blocking. No code claim in this revision treats the audio symptom as
fixed.

## 3. Documented delivery boundary (F1)

The acknowledgement that commits a sighting (`delivered`) and its cooldown is
resolved in the worker engine (`ReactionEngine.ack/nack`) from GUI control
frames `game_event_ack` / `game_event_nack`, correlated by **event id + the
capture generation that was sent** (a stale/foreign generation never
commits). The GUI emits them as follows:

| Outcome | GUI action | Engine effect |
|---|---|---|
| Outgoing `speak` frame dispatched for the correlation (the documented primary boundary: the actual outgoing speech frame) | `game_event_ack` | sighting `delivered`, cooldown committed (exactly-once; duplicate acks ignored) |
| Approved answer presented with speech intentionally disabled, or an explicit speech skip (accepted content, nothing speakable) | `game_event_ack` (presentation-only delivery; retrying can never produce speech) | same |
| GUI admission rejected (turn pending / PTT hold / busy / stale capture), `/react` send failure | `game_event_nack` | sighting back to `observed` (no attempt spent) |
| Child error (`event_enemy_lost` etc.), answer superseded by a newer turn (canceled), speech-boundary revalidation kill (enemy no longer confirmed), rejected content | `game_event_nack` | one failed attempt; back to `observed` or `exhausted` at 4 |
| Worker-side cancellation (PTT start, turn, cancel, rebind, mic off) | `discard_in_flight` in the worker | in-flight output dies; any later emission is a NEW revalidated event, never a blind replay |
| No ack within 20 s | engine timeout sweep | negative resolution (bounded retries) |

**Rejected or canceled output never consumes the acknowledgement** and never
commits cooldown (task §5 B3). The F6 claim guard remains strict: generated
«Вижу …» text is still rejected; only the child's bound deterministic outcome
is speakable.

## 4. Perception contract and collector (unchanged scope, corrected wording)

- The **reviewed source / staged artifact** contract is `a15_v1`
  (`companion.perception`), advertised by the staged build's `/v1/health` as
  `perception_contract: "a15_v1"` alongside preserved `repeat_cancel_v1`.
  REV1's phrase "deployed Bridge capability" was wrong: the reviewed DLL is
  **staged, not deployed**. Before any live test the **running** Bridge
  capability and DLL hash must be recorded from the actual profile (§6) —
  source strings and hashes do not prove what is loaded.
- Collector enrichment (B-ii) unchanged from REV1: nullable `raw_level`,
  `stars`, `health`, `max_health`, `alerted`; `alerted` remains UNKNOWN (no
  verified API). HP values of 600+ now survive Python validation (F3).
- Visibility remains geometric LOS; the warning wording `Вижу врага "<вид>"`
  is user-approved (2026-11-29) with the LOS limitation stated.
- Raw 1/2/3 -> displayed 0/1/2 stars normalized exactly once at the
  catalog-aware Python boundary (unit-checked); live confirmation OPEN.

## 5. Status table

| Area | Status |
|---|---|
| Shutdown/lifecycle code + regressions | Automated checks PASS; audio symptom acceptance **OPEN (blocking)**; root cause a **hypothesis** (§2) |
| Pre-attack detection + delivery (F1 fixed) | Source-complete + behavioral coverage (21 audit regressions); **live acceptance OPEN** |
| Partial-scan tracking (F2 fixed) | Source-complete + regressions |
| HP enrichment (F3 fixed) | Source-complete + regressions |
| Raw level -> stars | Unit checks PASS; live acceptance OPEN |
| Compact health `Здоровье 98 из 98` | Covered by the passing suite; untouched |
| Prior T2 grounding (relative health reference) | **OPEN — carried, not waived** |
| Deployment / feature enablement | Not approved by this revision |

## 6. Isolated-profile procedure (audit item 4 — corrected)

**Critical fact (verified in source):** `martin_ai/dialogue_gui.py:97` and
`martin_ai/character_launcher.py:360` hardcode the Bridge configuration to

```text
%APPDATA%/r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg
```

Selecting another game profile and starting the unchanged launcher does
**not** point Martin at that profile's endpoint/token. Do not assume a test is
isolated because the game profile name changed.

Mandatory verification BEFORE any perception-warning test (record all four):

1. **Effective config/endpoint**: confirm which `Martin.Bridge.cfg` the
   launcher actually reads (the hardcoded `New` path above), and its port and
   token match the intended test Bridge instance. If the test instance must
   use a different profile, the config source must be changed deliberately
   and recorded — never silently.
2. **Loaded DLL hash**: read the hash of the MartinBridge DLL actually loaded
   by the game/BepInEx of the test instance (the staged hash
   `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d` is a
   build artifact identity, not proof of what is running).
3. **Running capability**: from that instance's `/v1/health`, record
   `perception_contract` and `legacy_toggle_contract`.
4. **Session identity**: record `world_uid`, `session_epoch`, `companion_id`
   from `/v1/state` (or the `speech_binding` event) and confirm they match the
   Martin binding.

Rollback stays a single-file restore into the test instance; the primary
profile is untouched (nothing was deployed).

## 7. Verification (rerun before any acceptance decision)

Interpreter `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe`
from `MartinAI/`; .NET SDK 8.0.427 with `--no-restore` (machine-wide
`dotnet restore` remains broken: NuGet 6.11 `XPlatMachineWideSetting`
`path1` NRE — environment limit, recorded in REV1).

| Command | Exit | Result |
|---|---|---|
| `python -B -m pytest -q -p no:cacheprovider` | 0 | **2082 passed** (2061 + 21 audit regressions) |
| `python -B -m ruff check ...` | 0 | clean |
| `python -B -m ruff format --check ...` | 0 | 135 files formatted |
| `python -B -m bandit -r martin_ai martin_live -q` | 0 | no findings |
| `dotnet build MartinBridge.Tests --no-restore` + exe | 0 | 514 passed (unchanged this revision) |
| `dotnet build MartinBridge --no-restore` | 0 | clean; staged DLL unchanged |

Harness/environment notes (not product regressions): one full-suite run hit
`_tkinter.TclError` in `test_gui_clipboard.py` setup; the module passes
standalone and the errors did not reproduce in subsequent runs (treated like
the audit's own loopback socket-denial note). The REV1 subprocess-encoding
fix stands.

## 8. Remaining unknowns and boundaries

- User audible acceptance (Stage A) — blocking; unchanged.
- Live perception / live stars acceptance — blocking for enablement; the
  isolated-profile procedure (§6) must be executed and recorded first.
- `alerted` stays UNKNOWN; instance ids are runtime-scoped; 50 m scan/16
  observations/soft 2 ms budget keep partial-scan lower-bound semantics.
- The 20 s ack timeout and the 4-attempt bound are documented policy
  constants (`ReactionEngine.IN_FLIGHT_TIMEOUT_S`,
  `ExtendedEventDetector.ENEMY_MAX_DELIVERY_ATTEMPTS`) — tunable if review
  wants different pacing.
- T2 relative-health-reference finding: OPEN, carried.

## 9. Deliverables of this revision

- `martin_live/event_reactions.py` — delivery lifecycle, identity-scoped
  pacing key, complete-scan-only loss evidence, engine ack/nack/timeout.
- `martin_live/voice_worker.py` — `game_event_ack`/`game_event_nack` control
  frames; `capture_generation` into `observe`; discard on epoch changes.
- `martin_ai/unified_gui.py` — `resolve_game_event` ack/nack feedback on
  every terminal path (forward rejection, failed send, canceled answer,
  child error, speech dispatch, speech outcomes).
- `martin_ai/remote_speech.py` — explicit `speech_outcome` on every terminal
  `speak()` path.
- `martin_live/perception.py` — health-specific validator (F3).
- `tests/test_audit_perception_audio_01_regressions.py` — 21 mandated
  regressions; updates to 6 existing tests for the new delivery contract.
- This report, the REV2 handoff and the REV2 manifest (new files; REV1
  files untouched).

## 10. What this report does not do

- No self-approval; a new independent review is required.
- No deployment authorization; §6 is a verification procedure, not a
  deployment.
- No waiver of T2; no overwrite of REV1 or any earlier audit/handoff.
- No claim of audible or live acceptance on behalf of the user.
