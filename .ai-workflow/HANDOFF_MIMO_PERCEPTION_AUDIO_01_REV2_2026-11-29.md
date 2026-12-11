# Handoff REV2 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Revision: 2 (post `AUDIT_CODEX_PERCEPTION_AUDIO_01_2026-11-29.md` F1–F3).
From: MiMo (implementer). To: independent reviewer. **Not self-approved;
deployment not authorized.**

Read in this order:

1. `AUDIT_CODEX_PERCEPTION_AUDIO_01_2026-11-29.md` — the findings this
   revision answers (F1 P1 delivery loss, F2 partial-scan erasure, F3 HP
   bound; wording/operational items 1–5).
2. `IMPLEMENTATION_REPORT_MIMO_PERCEPTION_AUDIO_01_REV2_2026-11-29.md` —
   fixes, documented delivery boundary, corrected claims, isolated-profile
   procedure.
3. `MANIFEST_PERCEPTION_AUDIO_01_REV2_2026-11-29.json` — hashes + rollback.
4. REV1 files are preserved unchanged (historical; their hashes were
   verified by the audit): `IMPLEMENTATION_REPORT_MIMO_PERCEPTION_AUDIO_01_
   2026-11-29.md`, `HANDOFF_MIMO_PERCEPTION_AUDIO_01_2026-11-29.md`,
   `MANIFEST_PERCEPTION_AUDIO_01_FINAL_2026-11-29.json`.

## 1. One-paragraph state

F1–F3 are fixed with the mandated regressions (21 new cases, 2082 tests
green). A sighting now moves `observed -> in_flight -> delivered` only via an
explicit, exactly-once acknowledgement correlated by event id + capture
generation, resolved by the GUI at the documented delivery boundary (the
outgoing `speak` frame; presentation-only outcomes when speech is
intentionally off), and rejected/canceled output returns the sighting to
pending (bounded at 4 failures) instead of being consumed. Partial/truncated
scans never prove absence; enemy HP accepts high values. Audio remains a
**lifecycle hypothesis** pending user audible acceptance; nothing is
deployed; the T2 grounding finding stays OPEN.

## 2. Where to look (code)

- `martin_live/event_reactions.py` — `ExtendedEventDetector._perception_events`
  (state machine, complete-scan-only misses, `ack_event`/`nack_event`/
  `release_event`/`discard_in_flight`), `ReactionPolicy._enemy_key` +
  `commit_delivery` (pacing commits on ack; key = identity+instance+tier),
  `ReactionEngine` (in-flight map, `IN_FLIGHT_TIMEOUT_S = 20.0`,
  `observe(..., capture_generation=)`, `ack`/`nack`/`discard_in_flight`).
- `martin_live/voice_worker.py` — control kinds `game_event_ack` /
  `game_event_nack`; `notify_epoch` discards in-flight output.
- `martin_ai/unified_gui.py` — `resolve_game_event`; nack on forward
  rejection/failed send/canceled answer/child error; ack on `speak` dispatch
  and on `speech_outcome` in {"disabled", "skipped"}; nack on speech
  revalidation/rejection.
- `martin_ai/remote_speech.py` — `speech_outcome` on every terminal path.
- `martin_live/perception.py` — `_health_value` / `MAX_HEALTH` (F3).

## 3. Verification snapshot (rerun; do not copy counts as future evidence)

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider        # 2082 passed (exit 0)
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

C# checks unchanged from REV1 (514 pure tests; `--no-restore` builds —
machine-wide `dotnet restore` is broken in this environment).

## 4. Open gates (in order)

1. **User audible acceptance (Stage A)** — blocking before any live
   perception warnings; manual checklist in REV1 report §8 (unchanged).
2. **Independent review of REV2** (this revision + the F1–F3 diffs).
3. **Isolated-profile verification first** (REV2 report §6): the launcher
   hardcodes the Bridge config under profile `New`
   (`dialogue_gui.py:97`, `character_launcher.py:360`) — record effective
   config/endpoint, loaded DLL hash, running capability and session identity
   before any test; do not assume a different game profile isolates Martin.
4. Separate deployment decision for the staged DLL
   (`8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`).
5. **T2 relative-health-reference finding stays OPEN.**

## 5. Design decisions a reviewer should scrutinize

- Delivery boundary: the outgoing `speak` frame is the primary ack point;
  presentation-only outcomes (speech disabled / explicit skip) also ack
  (retrying cannot produce speech). If review wants a stricter
  speech-frame-only boundary, the `speech_outcome` mapping in
  `unified_gui.handle` is the single place to change.
- Bounded pending: 4 failed resolutions then quiet until proven
  loss/re-acquisition (`ENEMY_MAX_DELIVERY_ATTEMPTS`); ack timeout 20 s.
- Pacing key includes identity so a same-named instance in a new world is
  never hidden by the previous world's warning.
- Admission rejection (PTT/memory fences) releases without spending an
  attempt; only failures of requests that actually left the worker count.
- Worker-side cancellation discards in-flight output; a later retry is a NEW
  event (new id, new capture generation), never a replay.

## 6. Operational rollback

Nothing deployed; primary profile untouched. Python work is uncommitted on
`codex/martin-perception-audio-01` on top of `6afad41` — restore only files
listed in the REV2 manifest after copying anything needed; never
`git reset --hard`/`git clean -fdx` (the tree carries prior workstreams).
REV1 files and the donor freeze remain byte-identical; C# enrichment can be
restored from `.ai-workflow/frozen-donors/A15-PERCEPTION/`.

## 7. Launch/retest entry points

Same as REV1: `Start-A13.bat` / `Start-A14-Persona.bat` (identical commands;
one Martin GUI/backend at a time). Perception manual checks require the §6
verification and a separately authorized test instance first.
