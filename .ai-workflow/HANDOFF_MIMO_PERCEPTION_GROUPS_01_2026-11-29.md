# Handoff — MARTIN-PERCEPTION-GROUPS-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-GROUPS-01. From: MiMo (implementer). To:
independent reviewer (Codex). **Not self-approved; nothing deployed.**

Read first:

1. `TASK_MIMO_PERCEPTION_GROUPS_AND_FACTUAL_ANSWERS_2026-11-29.md` (contract).
2. `IMPLEMENTATION_REPORT_MIMO_PERCEPTION_GROUPS_01_2026-11-29.md` (runtime
   evidence + limits, root cause by stage, pacing design, regression table).
3. `MANIFEST_PERCEPTION_GROUPS_01_2026-11-29.json` (hashes + rollback).
4. Carry-over context: the PERCEPTION-AUDIO REV3 report/handoff/manifest and
   `AUDIT_CODEX_PERCEPTION_AUDIO_01_REV2_2026-11-29.md` (delivery contract
   that this task preserves).

## 1. One-paragraph state

Same-species confirmed enemies are now aggregated into ONE deterministic
group warning with Russian count wording (explicit catalog inflections + a
bounded numeral table; no LLM inflection), counts come from distinct
instance ids, partial coverage speaks lower bounds, and explicit questions
about nearby enemies route to the same validated view with grounded answers
that work during combat. The user's quoted denial is gone from the
deterministic path (it was LLM free-dialogue output; source trace in the
report), and unavailable data is reported as missing data rather than an
empty scene. The REV3 delivery contract (correlated ownership, strict
generation matching, typed release/failed, exactly-once ack, bounded
failures) is intact; an ack marks exactly the event's claimed members
delivered and a later added instance produces one update. Audio is
user-provisionally accepted with known residual echo (Montif 2) and is not
claimed fixed; the occasional-repeat investigation stays OPEN with stated
evidence limits; T2 stays OPEN.

## 2. Code map

- `martin_ai/creatures.py` — `RU_COUNT_FORMS` (explicit acc-one /
  one-lower / gen-pl per species; pluralia forms for rancid_remains).
- `martin_live/perception.py` — `_NUMERALS`, `group_warning_text`,
  `enemy_groups`, `enemy_answer_text` (the shared validated view).
- `martin_ai/chasm_text.py` — `perception_status` addendum alongside
  `perception_enemies` (empty list never erases the data status).
- `martin_live/event_reactions.py` — per-species group bookkeeping
  (`_groups`), group event (`count`/`instance_ids`/`members`/`lower_bound`),
  one group per poll, group-level in-flight + ack marks claimed members
  delivered; pacing key identity+species+count+tier.
- `martin_ai/chasm_dialogue.py` — `_render_enemy_warning` re-derives the
  CURRENT group count from the child's fresh summary (shrink -> smaller
  group; zero -> lost); the freshest render is what ships.
- `martin_ai/remote_speech.py` — count-based speech guard (never say two if
  only one remains confirmed).
- `martin_ai/factual_queries.py` — `enemies` intent from the same view;
  extended ordinary phrases; target-only fallback; obsolete unconditional
  denial removed.

## 3. Verification snapshot (rerun; do not copy counts)

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider        # 2108 passed (exit 0)
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

No C# change; staged DLL unchanged; `dotnet restore` remains broken
machine-wide (use `--no-restore` if C# checks are needed).

## 4. Open gates

1. Independent review of GROUPS-01 (no self-approval).
2. Manual acceptance checklist (report §7) in the user's game session.
3. Occasional-repeat investigation: capture observation ids / event ids /
   admission+resolution ids if a repeat is seen again (report §3.3).
4. Provisional audio acceptance stands with residual echo recorded; a real
   A/B capture is still owed for the echo root cause.
5. Runtime verification before any live enablement (report §2): the loaded
   DLL under profile New is `8bb5842b…` (2026-11-27), NOT the staged
   `8783607f…`; record the effective config/endpoint/DLL/capability/session
   identity from the running instance.
6. T2 relative-health-reference finding stays OPEN.

## 5. Design points to scrutinize

- Replacement instance with identical count is paced by the cooldown
  (identical line adds no information); growth and escalation always pass.
- One group event per species in flight at a time; one line per poll across
  species (escalation first, then largest pending, then nearest).
- The spoken count is re-derived at the child AND re-checked at the speech
  boundary (lower-bound wording kept for partial coverage).
- `Кто рядом?` is the one ambiguous phrase routed to enemies (task example);
  its answer is scoped to confirmed enemies so a friend-oriented reading is
  not falsely answered with absence claims.
- Factual answers ignore the in_combat warning gate (explicit questions are
  always answerable); the automatic warning gate is unchanged.

## 6. Rollback

Nothing committed/deployed. Work is uncommitted on
`codex/martin-perception-groups-01` (carried dirty tree; no reset was run).
Restore only the files listed in the manifest after copying anything needed;
never `git reset --hard` / `git clean -fdx`. All prior artifacts and the
donor freeze stay byte-identical.

## 7. Launch/retest entry points

Unchanged: `Start-A13.bat` / `Start-A14-Persona.bat` (identical commands;
one Martin GUI/backend at a time; the Bridge config is the hardcoded
profile-`New` path). Manual checks need the report §2 runtime verification
first.
