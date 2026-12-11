# Implementation Report REV2 — MARTIN-PERCEPTION-GROUPS-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-GROUPS-01. Revision: 2 (responds to
`AUDIT_CODEX_PERCEPTION_GROUPS_01_2026-11-29.md`, review cycle 1 of 3, NOT
READY). Implementer: MiMo. **Not self-approved.** REV1 artifacts (report/
handoff/manifest) are preserved unchanged as the reviewed snapshot.

## 0. Findings addressed

| Finding | Fix | Regression evidence |
|---|---|---|
| **G1 (P1/HIGH)** ack committed the ORIGINAL group even when the child spoke a smaller one; ack copied mutable current tier state as delivery evidence | Delivery is now bound to the FINAL approved representation. The child's guard carries `members` (the ids that actually support the spoken line) with tier evidence (the event's ADMITTED tier where the member was claimed, else the fresh summary tier); the representation rides the speech frames -> GUI ack frame -> worker -> `engine.ack(..., delivered=)`. `ack_event` commits ONLY that representation (fallback: the event's admitted members with their emission-time tiers). The pacing key also commits the SPOKEN representation, so a shrunk delivery can never suppress the fuller update it did not speak. | `test_g1_shrunk_child_rendering_commits_only_the_spoken_members` (two-member admission -> one-member child line -> ack -> second member still pending -> plural update fires), `test_g1_membership_replacement_leaves_unrendered_member_pending`, `test_g1_added_member_during_child_rendering_is_committed`, `test_g1_severity_increase_while_in_flight_is_not_committed_by_the_ack`, `test_g1_delivered_members_ride_the_ack_frame_end_to_end` (actual child result + speech/resolution frames + tracker state together) |
| **G2 (P2/MEDIUM)** confirmed enemies of unknown species produced a false empty-scene answer | `perception.unclassified_count()` distinguishes "no confirmed instances" from "confirmed but unnameable". Unknown-only scenes answer `В зоне наблюдения подтверждены враги, чей вид мне неизвестен: N. Я не могу их назвать или опознать.`; mixed scenes append `Также подтверждены враги неизвестного вида: N.` to the named-groups line. Unknown species are still never announced or named automatically. | `test_g2_unknown_only_scene_is_not_an_empty_scene`, `test_g2_mixed_known_unknown_answer_qualifies` |
| **G3 (P2/MEDIUM)** complete-to-partial transition lost the lower-bound qualifier at the speech boundary | The guard now carries `lower_bound` (claimed coverage). The speech-boundary check compares coverage: exact-count claims are killed when coverage weakens to partial or data becomes unavailable/absent/stale; lower-bound claims remain valid under complete coverage (conservative wording). Killed lines resolve negatively and retry with supported wording. | `test_g3_exact_line_killed_when_coverage_becomes_partial`, `test_g3_lower_bound_line_stays_valid_under_complete_coverage`, `test_g3_unavailable_data_kills_the_line` |

## 1. Evidence-label corrections (audit §3)

- The DLL identity recorded in REV1 (`8bb5842b…`) is the **on-disk MartinBridge
  DLL under profile New** at implementation time. It is NOT proof of which
  assembly a running game loaded; the live endpoint was unreachable, so no
  running-instance identity/capability was captured. Corrected wording is used
  throughout this revision.
- The attribution of the user's quoted denial to free dialogue is an
  **inference** supported by exhaustive source search (the sentence is absent
  from the inspected Python source and the deterministic routes never produce
  it); no captured intent/turn/runtime trace exists, so the producing process
  is not conclusively established.
- Occasional-repeat investigation stays OPEN/evidence-limited (unchanged).
- Audio: provisional user acceptance with known residual echo (Montif 2);
  not a code finding and not claimed fixed. T2 remains OPEN.

## 2. Status table

| Area | Status |
|---|---|
| Same-species group warnings (plural/count wording) | Source-complete; G1 delivery accounting corrected; **live gameplay acceptance pending** |
| Explicit factual answers (incl. combat; unknown-species honesty) | Source-complete + G2 regressions; live acceptance pending |
| Speech-boundary coverage semantics | G3 corrected (lower-bound preserved at both boundaries) |
| Occasional repeat-warning investigation | **OPEN, evidence-limited**; exactly-once contract retained; no duplicate reproduced |
| Audio (Montif 2) | Provisional user acceptance with residual echo; out of scope; residual echo recorded |
| Prior T2 finding | **OPEN, carried** |
| Deployment | Not performed; not authorized |

## 3. Design notes for cycle-2 review

- Delivered representation travels end to end as `members: [{"id", "stars"}]`
  (child guard -> speech frames -> ack frame -> engine). Malformed
  `delivered` falls back to the event's admitted members/tiers (still never
  the mutable tracker state); strict capture-generation matching and typed
  release/failed resolutions are unchanged.
- Tier evidence rule: the event's admitted tier where the member was claimed,
  else the final rendering's fresh tier; never `rec["stars"]` read at ack
  time. A severity observed while in flight therefore yields an escalation
  update instead of being silently committed.
- Pacing commits the SPOKEN representation's key (identity+species+count+
  tier). Consequences (tested): a shrunk delivery leaves the fuller update
  free to fire immediately; a membership replacement at an unchanged count is
  paced by the delivered key and its update fires after the 8 s window (one
  identical-count line at most, then silence once the member is covered).
- The one-in-flight-group-per-species, one-line-per-poll, confirmation (2),
  complete-scan-only loss evidence (3 misses), radius hysteresis (25/30 m)
  and the in_combat-is-False warning gate are unchanged.

## 4. Verification (rerun; do not copy counts)

| Command | Exit | Result |
|---|---|---|
| `python -B -m pytest -q -p no:cacheprovider` | 0 | **2118 passed** |
| `python -B -m ruff check ...` | 0 | clean |
| `python -B -m ruff format --check ...` | 0 | 135 files formatted |
| `python -B -m bandit -r martin_ai martin_live -q` | 0 | no findings |

No C# change; staged DLL unchanged; machine-wide `dotnet restore` remains
broken (use `--no-restore`).

## 5. Change -> regression -> result

| Change | Regression | Result |
|---|---|---|
| Ack commits only the child-rendered members | `test_g1_shrunk_child_rendering_commits_only_the_spoken_members` | PASS |
| Unrendered member stays pending under membership replacement | `test_g1_membership_replacement_leaves_unrendered_member_pending` | PASS |
| Members added at child rendering are covered by the spoken line | `test_g1_added_member_during_child_rendering_is_committed` | PASS |
| In-flight severity rise not committed by the ack | `test_g1_severity_increase_while_in_flight_is_not_committed_by_the_ack` | PASS |
| Delivered representation rides speech/ack frames end to end | `test_g1_delivered_members_ride_the_ack_frame_end_to_end` | PASS |
| Unknown-only scene is not an empty scene | `test_g2_unknown_only_scene_is_not_an_empty_scene` | PASS |
| Mixed known/unknown answer qualifies | `test_g2_mixed_known_unknown_answer_qualifies` | PASS |
| Exact line killed on available->partial | `test_g3_exact_line_killed_when_coverage_becomes_partial` | PASS |
| Lower-bound line valid on partial->available | `test_g3_lower_bound_line_stays_valid_under_complete_coverage` | PASS |
| Unavailable data kills the line | `test_g3_unavailable_data_kills_the_line` | PASS |
| Prior delivery/wording/factual suites intact | full pytest run | PASS (2118) |

## 6. Deliverables and boundaries

- This revision's report/handoff/manifest (new files; REV1 untouched).
- No commit/push/deployment/dependency changes; dirty work carried on
  `codex/martin-perception-groups-01`; nothing reset or cleaned.
- Manual acceptance checklist unchanged (REV1 report §7): one troll -> second
  troll -> one plural update; unchanged group quiet; combat-time explicit
  questions; safe PTT. Independent review required; unit tests are not user
  gameplay acceptance. T2 stays OPEN.
