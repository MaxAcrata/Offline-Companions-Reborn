# A14 + Persona integration implementation — 2026-11-25

Developer: Codex, task-scoped explicit integration request. Independent review not performed on this new implementation. MiMo is the assigned potential reviewer; no agent was dispatched automatically.

## Source identity and scope

New worktree D:/Projects/Ai-character-A14-Persona, branch codex/a14-persona-integration, base/HEAD 2e01acbe728284dd9e2d2fd75655d5be293e0053. No integration commit created. Started from accepted A14 and copied only the 37 manifest-verified cycle-8 Persona source/test/resource/doc files. No private home, candidate conversation, token, binary or model was copied from Persona. Original A14 and original Persona source remain unchanged.

## Changes

- persona_profile.py: strict versioned nonsecret selection, atomic persistence, stable child arguments. New unified GUI defaults to Persona; direct character_launcher CLI without --candidate retains its prior A14-card behavior.
- Unified GUI: explicit two-card selector, confirmation, idle/OFF restrictions, existing reconnect sequence. Selection is frozen into each new memory child environment; it does not start an extra audio/STT worker.
- dialogue_memory.py threads the selected profile into the existing --candidate factory. Candidate home/card/version/hash validation remains mandatory.
- Separate permanent homes for the Persona and A14 cards; no migration or scene reset. Returning to an existing home uses existing epoch/quarantine choices.
- _style_context gates new Persona examples/scene style on the actual embedded card version. A14-card mode retains its original example format. Shared safety and meaning-preserving output guards remain active; this is not a binary rollback switch.
- Required-context overflow guard retained before either style branch. This remains character approximation, not closure of R6.
- Finite R12 incident aliases added, including the exact typo and correctly spelled health-level question; verified snapshot responses bypass the model. Original Persona branch remains independently frozen and its R12 status was not rewritten.
- Default voice dependency now points at the already approved detached Ai-character-A13-runtime-v3 (@ca3828775d5a54761b8d351cf5533c2f42ce6970), not the mismatching COMBAT-VOICE-01. Compatibility pins unchanged.
- Start-A14-Persona.bat uses the existing verified Python GUI runtime and relative worktree PYTHONPATH.
- Git ignores added for this checkout's local memory/scenario/model state. No runtime homes or settings are staged.

Local-only setup: separate nonsecret copies of microphone/output/TTS/humour settings; fresh local LLM preference. Existing approved shared Silero CPU environment linked via a new worktree-local junction; content hash matched. No pip/download/model replacement, Windows audio default changes or secret migration.

## Validation actually run

- Full final feature regression: 1740 passed in 63.28s. Initial implementation failures (4 then 2 then a test-helper issue) were corrected and rerun; no failing test was silently excluded.
- Subsequent final presentation/default dependency changes: 112 focused tests passed in 2.62s (integration/launcher/A13 panel); no broader behavior changes after the green full suite.
- Ruff check: passed, full martin_ai/tests. Ruff format --check: passed, 108 files. Bandit: passed, full martin_ai.
- New integration module has 29 cases: selection persistence, malformed settings, frozen child mode, blocked/cancelled/confirmed profile changes, save failure, independent fact stores, legacy/Persona style isolation, four snapshot-only health aliases, actual hidden Tk GUI build in isolated subprocess without workers.
- Selected COMBAT compatibility: PASS. Silero runtime present and pinned model SHA-256 matched. No model loading/synthesis/recording/playback during those checks.
- Gameplay source/catalog/Bridge/native DLL paths unchanged. No real Bridge request, generation, microphone, playback, API call or live game action was used during implementation tests; loopback network tests use synthetic local servers only.

## Remaining acceptance and rollback

R6 full rendered pinned-tokenizer admission remains open. Large live generation evaluation, audible speech, actual ON/OFF/reconnect and gameplay regression acceptance have not been performed on this integration. No READY verdict or self-approval is claimed.

Fresh integration homes do not contain previous personal history. Original A14 runtime and memory are preserved. Normal shutdown then D:/Projects/Ai-character-A14-latency/Start-A13.bat is the rollback. GUI A14-card mode is a separate home in the new checkout, not reuse of the original private home.

No merge into accepted A14, commit, push or deployment. See A14_PERSONA_INTEGRATION_RU.md for the user's launch and acceptance checklist. Existing external Persona test kit still targets its pinned source checkout; do not misattribute its results to this integration.
