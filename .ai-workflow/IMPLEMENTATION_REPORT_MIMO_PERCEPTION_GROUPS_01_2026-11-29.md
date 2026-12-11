# Implementation Report — MARTIN-PERCEPTION-GROUPS-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-GROUPS-01 (perception groups and factual enemy
answers). Implementer: MiMo. Independent reviewer: Codex; **not
self-approved**. Branch: `codex/martin-perception-groups-01` (carried from the
previous dirty worktree state via `git checkout -b`; nothing reset or
cleaned; no commit/push).

Documentation in English; Russian only for product wording and test fixtures.

## 1. Status table

| Area | Status |
|---|---|
| Same-species group warnings with plural/count wording | Source-complete + behavioral regressions; **live gameplay acceptance pending** |
| Explicit factual answers about nearby enemies (incl. during combat) | Source-complete + regressions; live acceptance pending |
| Occasional repeat-warning investigation | **OPEN, evidence-limited** (see §3.3); exactly-once delivery contract retained; no duplicate was reproduced here |
| Audio on the user's "Montif 2" headset | **Provisional user acceptance with known residual echo** (user statement, 2026-11-29); NOT "fixed" and NOT clean-audio acceptance; out of this task's scope; residual echo recorded, not solved by this work |
| Prior T2 relative-health-reference finding | **OPEN, carried** (not waived) |
| Deployment / feature enablement | Not performed; not authorized |

## 2. Runtime evidence and explicit evidence limits (task §3.A)

Captured from disk at implementation time (no secrets printed):

| Evidence | Value |
|---|---|
| Effective Bridge config (launcher-hardcoded path, `dialogue_gui.py:97`, `character_launcher.py:360`) | `%APPDATA%/r2modmanPlus-local/Valheim/profiles/New/BepInEx/config/Martin.Bridge.cfg` |
| Endpoint | `HttpEnabled = true`, `HttpHost = 127.0.0.1`, `HttpPort = 8765` (token present, redacted) |
| Sticky bound companion id in config | `6e7e0995e1594e47b4793ddc82224821` |
| **Loaded Bridge DLL in profile New** | `8bb5842bd9b1ff1e5c07f3bdc78d259cc6eea24428ac9f921f50d96d2448bc2c` (written 2026-11-27 19:44) |
| Staged REV1 enrichment DLL (NOT loaded) | `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d` (2026-11-29) |
| Live `/v1/health` + `/v1/state` probe | **UNREACHABLE** (connection refused; the game/Bridge is not running at implementation time) |

Evidence limits (stated plainly):

- The user's one/two-enemy observations were **not replayable** here: no live
  endpoint, no captured per-sample observation ids/flags/distances, no event/
  admission/resolution id log for those sessions. Whether the second enemy
  was missing in collection, validation or only in the SPOKEN WORDING cannot
  be assigned to a runtime stage from this snapshot. What the source proves
  is the representation gap (§3.2).
- The running profile's DLL predates the B-ii enrichment work; the enriched
  fields (raw_level/stars/health/alerted) are therefore likely absent in the
  user's session. All new behavior works with the base `a15_v1` fields only.

## 3. Root cause by pipeline stage

### 3.1 The quoted denial (`В текущем снимке нет подтверждённых врагов вокруг.`)

Trace result: **not deterministic source text** (exhaustive search of the
Python tree) — it is LLM free-dialogue output shaped by the
CURRENT_SNAPSHOT contract, which tells the model surrounding enemies are
unknown. Two source gaps made it possible during an explicit question:

1. The deterministic `enemies` intent answered a fixed, now-obsolete sentence
   ("Bridge не передаёт список окружающих врагов...") and never used the
   validated perception summary, even when current positive observations
   existed.
2. Ordinary question phrasings beyond the fixed phrase list (e.g. `Кто
   рядом?`) fell through to free dialogue, where UNKNOWN-first wording can
   become a denial.

### 3.2 A second same-species enemy is not represented

Source gap: warnings were per-instance with a singular name line
(`Вижу врага "<вид>"`) that carries **no count**; nothing in the pipeline
aggregated distinct instance ids of one species into a group representation.
Whether the second instance's own identical line also failed to fire in the
user's session is NOT captured (see §2). The fix addresses the proven gap:
counts come from distinct confirmed instance ids and the wording is plural.

### 3.3 Occasional repeat warnings (investigation, not a reproduced bug)

No duplicate was reproduced and no timing was captured (task directive
respected). Distinctions now explicit and tested: proven loss/reacquisition
(complete-scan misses + cooldown), new instance (group growth), severity
change (escalation), retry after nack/timeout (bounded) are all legitimate
repeats; a duplicate delivery of one event is prevented by the exactly-once
acknowledgement (a replayed/duplicate ack or speech frame commits nothing).

## 4. Design decisions

### 4.1 One validated enemy view shared by warnings and answers (§3.B)

`martin_live/perception.py` now exposes the single view:

- `enemy_groups(enemies)` — groups validated summary rows by CANONICAL
  species (exact catalog mapping), counting DISTINCT instance ids; duplicate
  rows never inflate a count; unknown/undeclinable species never group.
- `group_warning_text(species_code, count, *, lower_bound)` and
  `enemy_answer_text(enemies, *, lower_bound)` — deterministic Russian count
  wording from explicit catalog forms + a small numeral table (2..16; the
  perception contract caps observations at 16, so the table is complete).
  The LLM is never asked to inflect or count.
- `martin_ai/chasm_text.py` attaches BOTH `perception_enemies` (list) and
  `perception_status` (`available` / `partial` / `unavailable` /
  `unsupported` / `absent` / `stale_or_mismatched`): an empty list never
  erases WHY it is empty. Partial scans remain lower bounds; no all-clear is
  ever inferred from omissions. UNKNOWN stays UNKNOWN (no stars or HP are
  invented or reassigned; star/HP validation untouched).

### 4.2 Group aggregation and pacing (§3.C)

`ExtendedEventDetector` aggregates confirmed members per canonical species
(one ENEMY_SPOTTED group event, per-instance provenance in `instance_ids`/
`members`). Wording examples as specified: `Вижу тролля.` / `Вижу двух
троллей.` / `Вижу трёх троллей.` / `Вижу как минимум двух троллей.` (partial).

Aggregation/coalescing timing and bounded pending (documented):

- Per-instance confirmation: 2 consecutive fresh sightings; forget after 3
  consecutive misses on COMPLETE scans only (partial/truncated omissions
  never prove loss). Radius: enter 25 m, presence hysteresis to 30 m.
- At most ONE group event per poll across species (severity escalation first,
  then the largest pending group, then the nearest): multiple species never
  create parallel speech owners or a line flood (they coalesce over polls).
- Membership growth (a newly confirmed same-species instance) triggers ONE
  plural update; unchanged membership and departures stay silent. A
  replacement instance with the IDENTICAL count is paced by the per-key
  cooldown (identical line adds no information; documented).
- Pacing key: identity + species + count + max tier. Growth/escalation = a
  fresh key (important change is never hidden); cooldown (8 s) paces
  same-key repeats and only commits on delivery ack (REV3 contract kept:
  correlated ownership across the reaction's own turn, exact
  capture-generation matching, typed release/failed resolutions, bounded
  failure budget, timeout).
- An acknowledged group event marks **exactly its claimed member ids**
  delivered; an instance added after the event stays eligible and produces
  one update. One in-flight group event per species at a time.

### 4.3 Revalidation of the spoken count (§3.C)

The child regenerates the line from its OWN fresh summary: the spoken count
is the CURRENT confirmed same-species count in scope (a shrunken group is
regenerated smaller; zero left = `event_enemy_lost`). The freshest of the
two R7 renders is what ships. The speech-boundary guard re-checks
`current count >= spoken count` (never say two if only one remains) and
kills the line otherwise; the retry then re-emits the supported count.
Partial coverage keeps lower-bound wording at both boundaries.

### 4.4 Factual answers (§3.D)

`factual_queries.py`: the `enemies` intent renders from the same view, with
ordinary equivalents routed (`Кто рядом?`, `Какие враги рядом?`, `Сколько
врагов рядом`, `Кто рядом из врагов`, `Что за враги рядом`, `Сколько врагов
вокруг`, ...; exact-phrase matching only, so player/companion questions are
not intercepted). Answers:

- confirmed groups: supported plural count(s) (`Вижу двух троллей.` /
  joined forms for several species), usable **even when in_combat=True**
  (the automatic warning gate stays `in_combat is False` and is unchanged);
- partial coverage: `Вижу как минимум двух троллей.`; nothing confirmed in
  a partial scan: coverage is incomplete and absence is not proven;
- fresh complete scan, nothing confirmed: `В зоне наблюдения сейчас не
  подтверждено врагов.` (scoped; no world-wide safety claim);
- unavailable/stale/foreign data: `Сейчас у меня нет свежих данных об
  окружающих врагах...` (missing data, never an observed empty scene);
- combat TARGET only + surroundings unknown: the target is named as TARGET
  telemetry and explicitly not counted as an extra instance and not asserted
  hostile. The unconditional "Bridge never supplies surrounding creatures"
  statement is removed. Free dialogue stays UNKNOWN-first; output guards
  unchanged (a generated «Вижу …» is still rejected).

## 5. Change -> regression -> result

| Change | Regression | Result |
|---|---|---|
| Group counting from distinct ids, duplicate rows inert | `test_groups_duplicate_rows_never_inflate_counts` | PASS |
| One group event for 2 simultaneous same-species ids | `test_enemy_spotted_two_simultaneous_same_species_are_one_group` | PASS |
| Sequential addition updates once, then silence | `test_enemy_spotted_second_instance_updates_the_group_once`, `test_groups_sequential_addition_updates_once_not_per_poll` | PASS |
| Unchanged membership silent across fresh samples | `test_enemy_spotted_departures_stay_silent`, `test_groups_unchanged_membership_stays_silent_across_fresh_samples` | PASS |
| Plural/lower-bound/numerals/pluralia wording | `test_group_warning_count_wording`, `test_group_warning_lower_bound_wording`, `test_group_warning_pluralia_and_invalid_counts` | PASS |
| Count shrinks at child rendering -> smaller group | `test_enemy_group_count_shrinks_to_the_supported_smaller_group` | PASS |
| Count shrinks before speech -> line killed | `test_groups_speech_boundary_shrunk_count_never_speaks` | PASS |
| Multiple species coalesce, one line per poll | `test_f1_multiple_species_coalesce_one_line_per_poll` | PASS |
| Partial omissions never prove group loss | `test_groups_partial_omissions_do_not_prove_group_loss` | PASS |
| Neutral/unknown/stale/foreign never group | `test_groups_neutral_unknown_and_stale_never_group` | PASS |
| Factual answers: combat-positive, partial, empty, unavailable, target-only | `test_factual_enemies_answers_group_unavailable_empty_and_target`, `test_target_never_claims_los_enemy_count_or_safety` | PASS |
| Question routing incl. during combat; no interception of player/companion questions | `test_factual_enemy_questions_classify_to_the_grounded_route` | PASS |
| Delivery contract preserved (busy/PTT release, failed send, cancellation, malformed provenance, bounded genuine failure) | existing full-protocol suite (REV2/REV3 tests, re-run unchanged) | PASS |
| Guard/output rules intact (no LLM inflection, generated «Вижу …» still rejected, compact health wording untouched) | `test_free_generation_still_cannot_claim_vision`, health/factual suites | PASS |

## 6. Verification (rerun before acceptance; do not copy counts)

| Command | Exit | Result |
|---|---|---|
| `python -B -m pytest -q -p no:cacheprovider` | 0 | **2108 passed** |
| `python -B -m ruff check martin_ai martin_live tests martin_integration` | 0 | clean |
| `python -B -m ruff format --check ...` | 0 | 135 files formatted |
| `python -B -m bandit -r martin_ai martin_live -q` | 0 | no findings |

No C# change in this task (collector changes were not demonstrably
necessary: the base `a15_v1` fields carry everything the group view uses;
the running profile's older DLL therefore needs no rebuild for this work).
Staged DLL hash unchanged; nothing deployed.

## 7. Manual acceptance checklist (after review)

1. One troll: `Вижу тролля.` once; unchanged group stays quiet.
2. A second troll enters: ONE `Вижу двух троллей.` update; further polls
   silent; one troll leaves: no warning.
3. During combat ask `Кто рядом?` / `Сколько врагов рядом`: current supported
   enemies (plural count), or the honest unavailable/empty wording.
4. PTT interrupts safely; rebind/world change cancels queued group lines.
5. Record residual echo separately; this work does not claim to change it.

## 8. Deliverables and boundaries

- This report; `HANDOFF_MIMO_PERCEPTION_GROUPS_01_2026-11-29.md`;
  `MANIFEST_PERCEPTION_GROUPS_01_2026-11-29.json`.
- All prior artifacts (REV1/REV2/REV3 perception-audio files, donor freeze,
  earlier audits) preserved unchanged. Dirty work carried, nothing reset.
- No commit/push, no dependency changes, no deployment, no system-audio
  changes, no memory migration. Provisional audio acceptance recorded as the
  user stated it. T2 stays OPEN. Independent review required; unit tests are
  not user gameplay acceptance.
