# CHASM-BRIDGE-02-RUNTIME

Developer: codex. Reviewer: MiMo. One substantial-risk review only.
Implement read-only MartinAI text dialogue using existing BridgeClient and pinned
Chasm d740b9742869e436576d93180f7b5886afdfa9db; isolated profile/runtime, no game
commands/FNV/voice/scripts/memory/planner. Allowed: MartinAI and task documentation.
Forbidden changes: OCRS, MartinBridge, MartinVoice. No merge/push.
User explicitly requested a Git commit and one MiMo review.

Required checks: pytest, ruff check, ruff format --check, bandit; Windows launch
and live Valheim health/mode/unknowns/disconnection/session/error acceptance.
User runtime task: prepare portable CUDA llama.cpp + Qwen3.5-4B-Q4_K_M, pinned
Chasm, improve existing launcher as necessary, real Russian generation and
Valheim read-only E2E if game available. Report docs/CHASM_BRIDGE_02_RUNTIME_RESULT.md.
One MiMo review including narrow recheck of the two old defects in 11e2084.
No game/voice/DLL changes, cloud, FNV, action scripts, extra models, merge/push.
No system tooling without separate approval (approval obtained, prefer portable).
Base be850f4, no tracked changes at entry; unrelated .mimocode retained.
