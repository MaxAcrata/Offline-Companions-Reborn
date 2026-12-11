# Handoff REV2 — MARTIN-PERCEPTION-GROUPS-01

Date: 2026-11-29 (Europe/Vilnius). Task ID: MARTIN-PERCEPTION-GROUPS-01.
Revision 2 (post `AUDIT_CODEX_PERCEPTION_GROUPS_01_2026-11-29.md`
G1/G2/G3). From: MiMo (implementer). To: independent reviewer (cycle 2 of
3). **Not self-approved; nothing deployed.** REV1 report/handoff/manifest
preserved unchanged as the reviewed snapshot.

## 1. One-paragraph state

G1 fixed: delivery accounting is bound to the FINAL approved group
representation (the members that actually support the child's regenerated
line, with admitted-tier evidence), carried end to end through the speech and
ack frames, so a shrunk child rendering can never mark the missing members
delivered and its fuller update fires; in-flight severity rises are never
silently committed by an earlier delivery. G2 fixed: confirmed enemies of
unknown species are reported as present-but-unnameable (never a false
empty-scene answer). G3 fixed: the claimed coverage rides the guard, so an
exact-count line is killed if coverage weakens to partial or data goes
missing, while lower-bound wording stays valid under stronger coverage.
Evidence labels corrected (on-disk DLL, free-dialogue attribution as
inference). Plural grammar, combat-time answers, distinct-id counting,
partial-scan loss protection, strict delivery provenance, single speech
owner and compact health wording are unchanged. Audio stays provisionally
accepted with residual echo; the repeat investigation and T2 stay OPEN.

## 2. Code map (this revision)

- `martin_live/event_reactions.py` — `in_flight_tiers` (admitted evidence),
  `ack_event(event_id, delivered)` commits only the delivered
  representation (fallback: admitted members/tiers); `commit_delivery`/
  `_enemy_key` pace the SPOKEN representation's key.
- `martin_ai/chasm_dialogue.py` — guard = `{species_id, count, lower_bound,
  members:[{id, stars}]}` (tier = event tier where claimed, else fresh tier).
- `martin_ai/remote_speech.py` — coverage-aware guard check (G3);
  `delivered` rides speech_request / speech_outcome frames.
- `martin_ai/unified_gui.py` — ack frame carries `delivered_members`.
- `martin_live/voice_worker.py` — `resolve_reaction` forwards the
  representation to `engine.ack`.
- `martin_ai/chasm_text.py` — summary rows gain `stars` (tier evidence).
- `martin_live/perception.py` — `unclassified_count` (G2).
- `martin_ai/factual_queries.py` — unknown-only / mixed answers (G2).

## 3. Verification snapshot (rerun; do not copy counts)

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider        # 2118 passed (exit 0)
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

## 4. Open gates

1. Independent review cycle 2 of 3 (unresolved HIGH findings at cycle 3
   escalate, not reset).
2. Manual acceptance checklist (REV1 report §7) in the user's game session.
3. Repeat-warning evidence capture on recurrence (observation/event/
   resolution ids).
4. Runtime verification before any live enablement: the on-disk DLL under
   profile New is `8bb5842b…` (2026-11-27); capture the running instance's
   config/endpoint/loaded-DLL/capability/session identity before use.
5. Audio A/B capture still owed for the residual echo root cause.
6. T2 remains OPEN.

## 5. Design points to scrutinize

- Delivered-representation fallback (no `delivered` in the ack): commits the
  event's admitted members/tiers — used by legacy/direct engine tests; the
  runtime GUI/child path always carries the representation.
- Pacing key = the SPOKEN representation: a membership replacement at an
  unchanged count is paced by the delivered key and its update fires after
  the 8 s window (at most one identical-count line, then silence).
- Coverage rule at the speech boundary: exact claims need `available`
  coverage; lower-bound claims survive `available` (conservative) and
  `partial`; any missing/stale/unavailable data kills the line.
- Unknown species remain unannounced automatically (by design); only the
  explicit answers acknowledge their existence, with counts from distinct
  instance ids and no species guessing.

## 6. Rollback

Nothing committed/deployed. Work uncommitted on
`codex/martin-perception-groups-01`; restore only the manifest-listed files
after copying anything needed; never `git reset --hard` / `git clean -fdx`.
REV1 artifacts and prior snapshots stay byte-identical.

## 7. Launch/retest entry points

Unchanged (REV1 handoff §7): `Start-A13.bat` / `Start-A14-Persona.bat`;
Bridge config is the hardcoded profile-`New` path; one Martin GUI/backend at
a time; runtime verification (gate 4) first.
