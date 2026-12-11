# Handoff REV3 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-AUDIO-01.
Revision: 3 (post `AUDIT_CODEX_PERCEPTION_AUDIO_01_REV2_2026-11-29.md`
R2-1/R2-2/R2-3). From: MiMo (implementer). To: independent reviewer —
**cycle 3 of 3**; unresolved HIGH findings at this cycle require escalation,
not a review-count reset. **Not self-approved; deployment not authorized.**

Read in this order:

1. `AUDIT_CODEX_PERCEPTION_AUDIO_01_REV2_2026-11-29.md` — findings answered
   here (R2-1 turn-kills-own-ack, R2-2 GUI rejections exhaust, R2-3 fail-open
   generation checks).
2. `IMPLEMENTATION_REPORT_MIMO_PERCEPTION_AUDIO_01_REV3_2026-11-29.md` —
   fixes, design notes, verification.
3. `MANIFEST_PERCEPTION_AUDIO_01_REV3_2026-11-29.json` — hashes + rollback.
4. REV1/REV2 artifacts preserved unchanged; REV2 report §6 isolated-profile
   procedure and §2 audio-hypothesis language still govern.

## 1. One-paragraph state

R2-1/R2-2/R2-3 are fixed and tested TOGETHER through the real protocol: GUI
control frames (including `turn`) are routed through the actual
`Worker.control` with a real `LivePolicy` and `ReactionEngine`. A reaction's
own /react turn now carries explicit ownership (`reaction_event_id`) and its
in-flight admission survives until one strictly correlated ack (event id +
exact sent capture generation) commits the sighting and its pacing; typed
resolutions make GUI admission releases free of the failure budget while
genuine child/speech failures stay bounded; malformed resolutions fail closed
and leave the request resolvable. F2/F3 fixes, deterministic regeneration,
output guard, PTT/cancellation fences, compact health wording, single audio
owner and the carried T2 status are intact. Audio/live acceptance remain
OPEN.

## 2. Where to look (code)

- `martin_ai/unified_gui.py` — `send(..., reaction_event_id=)` (turn-frame
  ownership), `resolve_game_event(..., outcome=)` (`delivered`/`release`/
  `failed`).
- `martin_live/voice_worker.py` — `notify_epoch(keep_event_id=)`, turn
  handler, `resolve_reaction` (strict provenance, fail-closed malformed).
- `martin_live/event_reactions.py` — `ReactionEngine._resolve` (strict
  ack/nack/release), `discard_in_flight(keep_event_id=)`.
- `tests/test_audit_perception_audio_01_regressions.py` — section
  "R2-1/R2-2/R2-3: full-protocol integration" (`bare_worker`, `routed_panel`,
  `frame_for`, `confirm_and_admit`).

## 3. Verification snapshot (rerun; do not copy counts)

```powershell
$pythonExe = 'C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe'
& $pythonExe -B -m pytest -q -p no:cacheprovider        # 2092 passed (exit 0)
& $pythonExe -B -m ruff check martin_ai martin_live tests martin_integration
& $pythonExe -B -m ruff format --check martin_ai martin_live tests martin_integration
& $pythonExe -B -m bandit -r martin_ai martin_live -q
```

C# unchanged this revision (514 pure tests; staged DLL
`8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`).

## 4. Open gates (unchanged order)

1. **User audible acceptance (Stage A)** — blocking; audio root cause stays a
   supported lifecycle hypothesis.
2. **Cycle-3 independent review** of REV3 (R2-1/R2-2/R2-3 diffs + the
   full-protocol tests).
3. Isolated-profile verification first (REV2 report §6: hardcoded `New`
   config path in `dialogue_gui.py:97`/`character_launcher.py:360`; record
   effective endpoint/token, loaded DLL hash, running capability, session
   identity).
4. Separate deployment decision for the staged DLL.
5. Live perception/stars acceptance.
6. **T2 relative-health-reference finding stays OPEN.**

## 5. Design decisions to scrutinize at cycle 3

- Ownership scope: a turn frame spares at most its own `reaction_event_id`;
  no marker -> full discard (previous behavior).
- The reaction's own turn still invalidates the capture generation and aborts
  queued speech; only the in-flight admission is spared, and its ack must
  match the exact sent generation.
- Resolution typing lives in the GUI->worker frames; the engine re-validates
  provenance independently, so neither layer can commit/exhaust/strand on a
  malformed frame.
- Presentation-only ack (speech disabled / skip) unchanged per the cycle-2
  assessment.

## 6. Operational rollback

Nothing deployed. Python work uncommitted on `codex/martin-perception-audio-01`
on top of `6afad41` — restore only files listed in the REV3 manifest (plus
REV1/REV2 lists if needed) after copying anything required; never
`git reset --hard` / `git clean -fdx`. REV1/REV2 files and the donor freeze
stay byte-identical.

## 7. Launch/retest entry points

Unchanged: `Start-A13.bat` / `Start-A14-Persona.bat` (identical commands; one
Martin GUI/backend at a time). Perception manual checks require the REV2 §6
verification and a separately authorized test instance first.
