# Implementation Report REV3 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Revision: 3 (responds to `AUDIT_CODEX_PERCEPTION_AUDIO_01_REV2_2026-11-29.md`,
review cycle 2 of 3, verdict NOT READY).
Implementer: MiMo. **Not self-approved.** The next independent review is
cycle 3 under the task's three-cycle limit; unresolved HIGH findings at
cycle 3 require escalation rather than resetting the review count. REV1/REV2
files are preserved unchanged (their hashes were verified by the audits).

## 0. Findings addressed (R2-1 / R2-2 / R2-3)

| Finding | Fix | Regression evidence |
|---|---|---|
| **R2-1 (P1/HIGH)** the reaction's own `turn` frame discarded its in-flight admission (`forward -> Panel.send -> turn -> notify_epoch -> discard_in_flight`), so the later ack resolved nothing and the same enemy re-emitted every poll | Explicit correlated ownership: `Panel.send(..., reaction_event_id=...)` stamps the turn frame with the owned event id; the worker's `turn` handler passes it to `notify_epoch(keep_event_id=...)`, which spares exactly that admission while still cancelling every unrelated/obsolete in-flight event. All other cancellation points (bind/mic_off/cancel/unrelated turn) discard as before. | Full-protocol integration tests routing REAL GUI frames (including `turn`) through the real `Worker.control` + `LivePolicy` + `ReactionEngine`: one admitted reaction -> one `speak` -> one ack -> delivered, committed pacing, continuous sightings silent, exactly one queued speech job; unrelated turn / cancel / mic_off / bind / PTT supersession still cancel or release correctly |
| **R2-2 (P1/HIGH)** GUI admission rejections spent the four-failure bound and exhausted the warning | Every negative resolution is TYPED. `game_event_nack` carries `resolution: "release"` (admission rejection, failed send, GUI cancellation: no failed attempt spent) or `resolution: "failed"` (genuine child/speech failure / timeout: counts against the bounded budget). Engine API: `release()` vs `nack()`. | 6 consecutive GUI turn-pending rejections then idle -> exactly one delivery (not exhausted); failed-send release; supersession release; genuine `failed` nacks still bounded at `ENEMY_MAX_DELIVERY_ATTEMPTS` |
| **R2-3 (P2/MEDIUM)** ack generation validation failed open for missing/bool/string provenance | One strict `_resolve()` for ack/nack/release: exact nonnegative `int` capture generation equal to the stored sent generation is required; anything else fails closed and leaves the request resolvable. The worker's `resolve_reaction` drops malformed frames with a bounded diagnostic (the audio loop never crashes on a bad frame). | Through `Worker.control`: `None`/`True`/`"7"`/`-1`/`8` never commit and the request stays resolvable; exact `7` commits once; duplicate ack is a no-op; missing resolution / string generation / unknown resolution leave the nack unapplied until a valid one arrives |

The audit's methodology note was accepted: the REV2 helper `reaction_frames`
excluded `turn` frames and the GUI tests mocked the worker, which hid the
R2-1 interaction. The new integration section routes the FULL control stream
through `Worker.control`; `reaction_frames` remains only for focused GUI
assertions and its docstring now says so.

## 1. Status (delivery claim restored with tested scope)

With R2-1/R2-2 corrected and tested TOGETHER at the full-protocol level, the
pre-attack detection + delivery pipeline holds end to end at the documented
boundary for the tested protocol: detector lifecycle -> policy admission ->
GUI forwarding (its own turn preserved) -> child regeneration -> outgoing
`speak` frame -> exactly-once ack -> committed pacing. Vocabulary unchanged
from REV2 (observed / in-flight / acknowledged / exhausted; an emitted event
is never called delivered speech).

Still OPEN (unchanged): user audible acceptance (audio root cause remains a
supported lifecycle hypothesis), live perception/stars acceptance, isolated
profile verification, deployment authorization, and the carried T2
relative-health-reference finding. This report claims no audible or live
acceptance and authorizes no deployment.

## 2. Design notes for cycle-3 review

- Ownership is per event id: a turn frame may spare at most the one admission
  it owns. A crafted/replayed turn frame cannot shield unrelated work; a
  missing `reaction_event_id` keeps the old discard-everything behavior.
- The reaction's own turn still runs `policy.invalidate()` and
  `player.abort()` (capture-generation fences and stale-speech abort stay
  strict); only the in-flight admission is spared, and its ack must still
  carry the exact generation the request was sent with.
- Resolution typing is a GUI->worker protocol field; the engine enforces
  provenance independently (`_resolve`), so a malformed frame cannot commit,
  exhaust or strand a request: strand-free = the request stays in-flight and
  is resolved later by a valid frame or the 20 s timeout.
- Presentation-only delivery (speech disabled / explicit skip) still acks;
  the audit assessed that as the stated design and did not reject it.
- Bounded policy preserved: genuine failures/timeouts still exhaust after
  `ENEMY_MAX_DELIVERY_ATTEMPTS` (4); releases and cancellations do not.

## 3. Verification (rerun; do not copy counts as future evidence)

| Command | Exit | Result |
|---|---|---|
| `python -B -m pytest -q -p no:cacheprovider` | 0 | **2092 passed** (2082 + 10 new full-protocol regressions) |
| `python -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | clean |
| `python -B -m ruff format --check ...` | 0 | 135 files formatted |
| `python -B -m bandit -r martin_ai martin_live -q` | 0 | no findings |
| C# pure tests / builds | 0 | 514 passed; staged DLL hash unchanged (no C# change in REV3) |

Environment limits unchanged: machine-wide `dotnet restore` broken (NuGet
6.11 `XPlatMachineWideSetting` path1 NRE; builds use `--no-restore`).

## 4. Changed files in this revision

- `martin_live/event_reactions.py` — strict `_resolve` (ack/nack/release with
  mandatory sent-generation equality), `discard_in_flight(keep_event_id=)`.
- `martin_live/voice_worker.py` — `notify_epoch(keep_event_id=)`, turn frame
  ownership, `resolve_reaction` (typed resolutions, fail-closed malformed
  frames).
- `martin_ai/unified_gui.py` — `send(..., reaction_event_id=)`,
  `resolve_game_event(..., outcome=)` with `delivered`/`release`/`failed`.
- `tests/test_audit_perception_audio_01_regressions.py` — 10 new
  full-protocol regressions; strict-API updates to existing cases;
  `reaction_frames` docstring corrected.

## 5. What this report does not do

- No self-approval; cycle-3 independent review is required.
- No deployment authorization; REV2 report §6 isolated-profile procedure
  stands and must run before any live test.
- No waiver of T2; no overwrite of REV1/REV2 or earlier audits.
- No claim of audible or live acceptance on behalf of the user.
