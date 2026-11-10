# CHASM-BRIDGE-02-RUNTIME — one MiMo review

Developer Codex, reviewer MiMo. Review source commit
`c87b7da05a8d2ae8805c13c2da01e09ac21ef660` vs base `be850f4`.
Branch codex/chasm-bridge-02-text-mvp. No tracked changes at entry; pre-existing
.mimocode retained. Source frozen. Task metadata edits are outside source diff.

User requires ONE substantial-risk review, including narrow recheck of the two
old 11e2084 defects (malformed-response crash and broad routes). Their fixes are
in d584023, UTF-8 entrypoint in be850f4; 9 targeted regressions pass. Do not
automatically overturn old NOT READY. Return READY / READY WITH CONDITIONS /
NOT READY with BLOCKER/HIGH/MEDIUM only. No extra audit stages or delegation.

Read-only review. Do not edit source/config, launch/stop services, read/print
secrets, or issue gameplay commands. Exact changed files, current adapter and
tests are attached to avoid MiMo external-directory permissions. Return the
review in the response; no plan file, PlanExit or placeholder tool calls needed.

Implemented: official portable Qwen/llama CUDA/Chasm downloads with SHA-256;
existing launcher improved; Qwen original model template retained as suffix
with only system-message coalescing prefix (real Chasm otherwise returned 500).
No OCRS/Bridge/Voice source/DLL changes, no alternative adapter/LLM/store/planner.
All game calls are BridgeClient health/state; no POST /v1/commands. Backend token
environment cleared. No binaries, models, runtime files or tokens staged.

Real evidence summarized in docs/CHASM_BRIDGE_02_RUNTIME_RESULT.md. Current
runtime: MartinAI/.chasm-runs/4221f729844f4dbab98a00f6d4203109; previous verified
conversation/failure evidence: .chasm-runs/cc43fba351e64b24b74d1684e8278b29.
Actual Valheim health/mode → adapter → Chasm → Qwen Russian replies observed.
ExtraContext HP 72.37773 → answer 72.38. Enemies/inventory unknown, attack text
only. True socket timeout resets scene while Bridge stays ready. Backend stopped
and restarted; Bridge remains ready/bound. Duplicate launcher refuses second LLM.
Original failed Qwen template attempt is documented, not hidden.

Validation: 274 pytest pass; ruff check, format check, bandit pass; both PS AST
parsers pass. CUDA0 + CUDA DLLs loaded + llama PID in GPU list, VRAM ~6.9GB total
with game. Wood/Stone and exit/re-enter explicitly deferred by user, FPS not
measured; full gameplay acceptance is not claimed. No Rust/MSVC installed:
official nightly full SHA, asset hash and embedded current_commit d740b97 match.

Focus substantial operational/integration risks, honest evidence boundaries,
process isolation, locality and secrets, role handling in Qwen normalization,
read-only constraints, and the TWO old fixes. One pass only.

## Single review result / developer response

MiMo completed one pass: READY WITH CONDITIONS; no BLOCKER/HIGH, three MEDIUM.
Original text preserved in RUNTIME_REVIEW.md. No additional audit performed.
The original 11e2084 NOT READY is retained separately, not silently overwritten.

- M1: recursive book guard implemented with rglob; six nested-directory cases
  cover profile/global action books, catalogs and quests. Guard now fails closed.
- M2: took the explicitly permitted documentation option. Full downloaded asset
  archives are hashed; per-run source/Chasm EXE/GGUF hashes remain. Unpacked DLLs
  and resources are trusted local files after verified extraction, not a local
  adversary boundary. README/result report now state this scope plainly.
- M3: bounded live recency check, 12 turns in ONE scene (same chat ID), real HP
  changed 67.40324 → 66.74029; final answer 66.74 HP, zero game-command POSTs.
  Safe raw evidence only in ignored runtime 922a4e357d49489bb9bfdf59b97404b1.
  This does not prove unlimited-history factual accuracy; 4096 context remains.

Final checks after M1: 280 pytest pass, ruff check/format and bandit pass.
Both PowerShell parsers previously passed and launch scripts unchanged since
their real repeated-start checks. No repeat OCRS/Voice tests or source edits.
Final fixes are developer-verified, not independently re-audited. User manually
deferred Wood/Stone/relogin; FPS remains unmeasured. End state awaiting_user.
