# Health Response Presentation — Implementation Report and Handoff

Date: 2026-11-29 (Europe/Vilnius).
Implementer: Codex, following the user's explicit live-test feedback.
Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
Branch: `codex/martin-health-response-01`, created from `codex/martin-creature-identification-01` while preserving the existing dirty tree.
HEAD remains `6afad4108b1e191520558cf19b99f4926739dd7b`; no commit/push/deployment.

## Requested Behavior and Change

The user reported that the live smoke checks worked, with two observations: the health answer was too verbose and contained fractional values, and enemy detection happened at attack/target acquisition rather than initial appearance. This feedback is user-reported runtime evidence for the pre-change version, not a fresh independent acceptance of this edit.

The explicit health presentation change is implemented:

```text
Before: По снимку здоровья: 98.0089 из 98.0089. Источник: Bridge, проверка 09:46:09 UTC.
After:  Здоровье 98 из 98
```

Current and maximum HP use zero-decimal nearest-integer formatting for presentation only. For example, 37.5 displays as 38; 98.0089 displays as 98. The validated snapshot retains its precise values. The health answer has no source/timestamp suffix or trailing period. Other factual routes retain their existing provenance wording. The query help now documents the health exception.

The approved deterministic speech path remains in use; a direct probe confirms both display and prepared spoken text are exactly `Здоровье 98 из 98`. No grounding guard, freshness check, model request or game command was changed.

## Files Changed by This Request

1. `MartinAI/martin_ai/factual_queries.py`: compact rounded health rendering and query-help wording.
2. `MartinAI/tests/test_factual_a133.py`: existing factual-route assertions updated for the explicit presentation change; the actual 98.0089/98.0089 example is exercised through ask(), precise facts are asserted preserved, and the UTC-format check now uses the mode route that still displays a timestamp.
3. `MartinAI/tests/test_character_humor.py`: existing health factual-path expected output updated; no-humor/no-generation checks preserved.
4. `MartinAI/tests/test_audit_rerereview_creature_identification_s1_s2.py`: existing full health-routing-to-speech test expects the compact display while retaining outgoing speech content assertions.
5. `MartinAI/tests/test_persona_a14_integration.py`: existing parameterized health-query integration assertions expect whole-number output; no-generation checks retained.

No dependencies added. No source under src/Companions, tools or MartinBridge changed. Pinned runtime, game DLLs, user memory/settings and audio devices were not modified. Existing workflow STATE/config describe a different task and were left untouched. Existing reports/manifests were preserved; their hashes identify historical snapshots and no longer describe the changed health-rendering files.

Current SHA-256 values:

| File | SHA-256 |
|---|---|
| MartinAI/martin_ai/factual_queries.py | 4622aed753b230adfe24b98bac3972795a951368e1edd9936757ccec67db9730 |
| MartinAI/tests/test_factual_a133.py | 3b99710536eb484acc00e0ad21a1509142729a83ca7895b13d4197ce1e05b3ff |
| MartinAI/tests/test_character_humor.py | abdadd45a33baaa213cb746538ef0d716313bc0d334a08b448e201d30d926463 |
| MartinAI/tests/test_audit_rerereview_creature_identification_s1_s2.py | fa83dd342660dfbc9ac4917675836a1a39c4c82f0a91c797843c211166753f81 |
| MartinAI/tests/test_persona_a14_integration.py | fee2b6a48d635ef077dedc3053fadf252f09cf96bd95ef108b38400bca597045 |

## Validation Actually Run

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.
Check directory: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI`.

- Final `-B -m pytest -q -p no:cacheprovider`: **exit 0, 1989 passed in 57.36s**.
- `-B -m ruff check martin_ai martin_live tests martin_integration`: exit 0.
- `-B -m ruff format --check martin_ai martin_live tests martin_integration`: exit 0, 130 files already formatted.
- `-B -m bandit -r martin_ai martin_live -q`: exit 0, no findings.
- Direct render → approved deterministic result → spoken_for_display probe: display and spoken both `Здоровье 98 из 98`; raw facts remain 98.0089.

Intermediate checks are not hidden: the first full run found four old expected-output assertions in the Persona integration suite (1985 passed, 4 failed); they were updated to the user-requested format. A subsequent run with a command-local PYTHONIOENCODING=utf-8 override exposed the existing pinned-worker subprocess test's default-code-page decoding mismatch (1988 passed, 1 failed). Without that reviewer-added override the subprocess test passed in isolation (1 passed in 0.20s), and the final full run passed. No unrelated subprocess-test or runtime encoding code was changed.

No microphone capture, game command, model generation, actual TTS synthesis/playback or GUI restart was performed by Codex for this edit. Independent review of this small implementation has not been performed; test success is not self-approval of the broader Creature Identification work.

## Enemy Detection Observation — Still Open

The current ExtendedEventDetector reads combat.has_target/target_name and emits TARGET_ACQUIRED on a target-name transition. The application does not consume a surrounding Perception scan here. It can therefore react when the combat target becomes known rather than when a hostile creature first becomes visible. The user's observation is consistent with that implementation.

This is not fixed by the health presentation edit, and changing a combat-state condition cannot invent unavailable surrounding observations. Early pre-attack detection requires the separate Perception integration already assessed in `AUDIT_PLAN_PERCEPTION_THREAT_INTEGRATION_2026-11-29.md`: authoritative visible/hostile observations, freshness/identity validation, an ENEMY_SPOTTED policy and existing cancellation/speech correlation. No C# integration, DLL deployment or output-guard relaxation was performed or claimed here.

## Launch / Manual Retest / Rollback

For the new health wording, use OFF, close the currently running panel normally, then launch `D:/Projects/MARTIN-CONTEXT-GROUNDING-01/Start-A14-Persona.bat` again. The existing process may still hold imported old Python modules until restart. Ask “Мартин, сколько у тебя здоровья?” and verify compact whole-number text and speech. No game DLL replacement or game-profile change is needed for this edit.

The previous accepted launcher/worktree remains available for operational fallback. Switching branches does not undo this dirty edit, and restoring entire files to HEAD would discard carried uncommitted work; do not use that as selective rollback. Preserve the current files and use a reviewed selective patch if source reversal is required. Existing Creature Identification limitations and the last audit's unresolved health-reference case were not addressed or waived by this presentation-only task.
