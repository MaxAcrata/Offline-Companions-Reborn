# MARTIN-CREATURE-IDENTIFICATION-01 — handoff (MiMo → independent reviewer)

Task: `.ai-workflow/TASK_MIMO_CREATURE_IDENTIFICATION_AND_AUDIT_FIXES_2026-11-28.md`
Audit reference: `.ai-workflow/AUDIT_CODEX_CONTEXT_GROUNDING_2026-11-28.md`
Implementation report (details, evidence, exit codes):
`.ai-workflow/IMPLEMENTATION_REPORT_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`

## Snapshot for the reviewer

- Branch `codex/martin-creature-identification-01` at HEAD `6afad41` + dirty
  working tree (this task and the carried CONTEXT-GROUNDING-01 diff are
  uncommitted by design). No commit/push/deploy was made.
- Inspect everything with `git status` / `git diff HEAD` in
  `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`; new files:
  `MartinAI/martin_ai/creatures.py`,
  `MartinAI/tests/test_audit_fixes_creature_identification.py`,
  `MartinAI/tests/test_creature_identification_stage_b.py`.
- Reproduce checks (verified interpreter, no network, no game):
  ```powershell
  $pythonExe = "C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe"
  cd D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI
  & $pythonExe -m pytest -q -p no:cacheprovider          # exit 0, 1909 passed
  & $pythonExe -m ruff check martin_ai martin_live tests martin_integration   # exit 0
  & $pythonExe -m ruff format --check martin_ai martin_live tests martin_integration  # exit 0
  & $pythonExe -m bandit -r martin_ai martin_live -q      # exit 0, no findings
  ```

## Stage A (audit fixes) — what to review first

F1..F6 are all marked FIXED in the report's response table with named tests.
Key design decisions to challenge:
1. F1 exemption is aspect-based (imperfective/onset verb × corroborated topic)
   — check the stem lists for coverage gaps you consider important; the
   fallback direction is reject.
2. F2 age bound `MAX_EVENT_AGE_S = 120 s` + GUI `voice_hold` 30 s expiry —
   confirm the values suit the poll cadence and turn durations.
3. F2 react suppression keeps `pending_turn = False` on any answer (terminal
   event of the running generation); the queued next turn re-arms it via its
   own `thinking` phase. Trace the interleavings in
   `test_f2_event_queued_before_ptt_never_produces_reply_or_speech`.
4. F6 fully removes "вижу" corroboration (no authoritative visibility field in
   this contract). If a future Bridge adds one, `_state_corroborated` is the
   single place to re-admit it.

## Stage B — what is real vs. prepared

- Real today: catalog + exact-alias identification of `target_name`;
  deterministic routes for «Кто твоя цель?», «Что это за противник?»,
  «Сколько у него звёзд?» (stars honestly UNKNOWN), general star-rules route
  requiring no target; deterministic TARGET_ACQUIRED warning line
  (one short line, per-transition, 25 s per-type + 12 s global cooldown,
  catalog-known species only, PTT/memory/speech fences respected,
  no second audio owner — echoed through the existing child→GUI→worker
  speech path).
- Prepared but inert until an agreed Bridge change ships real
  `target_level`/prefab/instance fields: the 2★-verified answer path
  (`describe_target(stars=StarsInfo(2))` — exercised by tests with injected
  data only) and `stars_from_level()` policy (no clamping, conflicts →
  UNKNOWN).
- Known data-quality finding for the reviewer: the official RU display name
  of Neck observed in this install's logs is **«Никс»** (A14's TTS list uses
  "некк" — worth a separate correction there), and Greydwarf appeared once as
  mixed **«Грей dwarf»** in EVENT-AUDIT-01; both are encoded as catalog
  aliases for the greydwarf case, and `ru_verified=False` marks names that
  were NOT observed on this machine (boar/troll/bear/ghost/rancid/brute).
- Explicitly out of scope and untouched: `src/Companions/`, `tools/`,
  NPC combat behavior, pinned runtime, game DLL deployment. The proposed
  read-only Bridge DTO substage is described in §3 of the report and awaits
  user agreement before any change.

## Outstanding items / suggested next steps

1. Independent review of Stage A and Stage B (implementer cannot self-approve).
2. Live smoke in an isolated profile (game run): species questions against a
   real target, TARGET_ACQUIRED cadence (no spam), PTT priority, no obsolete
   reply after reconnect/rebind, tamed boar not announced as enemy. Only after
   the review; never into the primary profile.
3. If live star identification is desired: agree the minimal read-only Bridge
   field substage (report §3), implement in an isolated build, then wire
   `target_level` → `stars_from_level` and add the instance-id dedup.
4. Consider committing the current dirty diff only on explicit user request.
