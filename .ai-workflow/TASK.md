# CHASM-BRIDGE-02

Developer: codex. Reviewer: MiMo. One substantial-risk review only.
Implement read-only MartinAI text dialogue using existing BridgeClient and pinned
Chasm d740b9742869e436576d93180f7b5886afdfa9db; isolated profile/runtime, no game
commands/FNV/voice/scripts/memory/planner. Allowed: MartinAI and task documentation.
Forbidden changes: OCRS, MartinBridge, MartinVoice. No merge/push.
User explicitly requested a Git commit and one MiMo review.

Required checks: pytest, ruff check, ruff format --check, bandit; Windows launch
and live Valheim health/mode/unknowns/disconnection/session/error acceptance.
Live checks remain unavailable: no Chasm binary/model/toolchain/game session found.
