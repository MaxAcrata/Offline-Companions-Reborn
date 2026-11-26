# Martin Persona Implementation Report

Task: MARTIN-PERSONA-01
Developer: MiMo
Date: 2026-11-23
Base: `D:\Projects\Ai-character-A14-latency` @ `2e01acbe728284dd9e2d2fd75655d5be293e0053`
Worktree: `D:\Projects\Ai-character-Persona` on `codex/martin-persona-v1`

---

## 1. Summary

Implemented versioned Martin persona card, meaning-preserving speech preparation,
pure scene builder, humour precedence, deterministic example selector and offline
evaluation harness. All changes are in the isolated candidate worktree. The
accepted A14.4 checkout is untouched.

## 2. File list and reasons

### New production modules

| File | Reason |
|---|---|
| `MartinAI/martin_ai/persona_context.py` | Pure scene builder: priority, threshold, humour precedence, length mode, token budget |
| `MartinAI/martin_ai/persona_speech.py` | Output-layer decision contract: 6 decisions, sensitive detection, action/state guard, speech transformations, rejected-turn tracker |
| `MartinAI/martin_ai/persona_examples.py` | Deterministic bounded example selector (≤2 total, anti-repetition, humour suppression, scene compat) |
| `MartinAI/martin_ai/persona_eval.py` | Offline evaluation harness: fixture validation, adapter, run planning, result recording |

### New resources

| File | Reason |
|---|---|
| `MartinAI/chasm/profiles/valheim-martin-persona-v1/Martin.card.json` | Versioned persona card (chara_card_v2, 7 supported fields) |
| `MartinAI/chasm/profiles/valheim-martin-persona-v1/profile.json` | Candidate profile identity |
| `MartinAI/chasm/profiles/valheim-martin-persona-v1/examples.json` | 14 original Russian demonstration pairs |

### Modified modules

| File | Change |
|---|---|
| `MartinAI/martin_ai/prepare_chasm.py` | Added `ALLOWED_PROFILES` allowlist and `--profile` flag; default behaviour unchanged |
| `MartinAI/martin_ai/chasm_dialogue.py` | Wired scene builder + example selector into `_ask()` context assembly |

### New tests

| File | Tests |
|---|---|
| `tests/test_persona_p0_baseline.py` | 20 |
| `tests/test_persona_examples.py` | 21 |
| `tests/test_persona_p1_preparation.py` | 16 |
| `tests/test_persona_context.py` | 60 |
| `tests/test_persona_p2_integration.py` | 13 |
| `tests/test_persona_speech.py` | 48 |
| `tests/test_persona_p4_eval.py` | 33 |
| `tests/test_persona_p4_routing.py` | 13 |
| **Total new** | **224** |

### New documentation

| File | Reason |
|---|---|
| `docs/persona/PERSONA_CONTRACT_EN.md` | P0 contract: card identity, scene inputs, humour/length policy, token budget, output decisions, evaluation plan |
| `docs/persona/PERSONA_EVAL_USAGE_EN.md` | Evaluation harness usage instructions |

## 3. Exact commands and results

### Automated checks (all stages)

| Check | Command | Result |
|---|---|---|
| pytest | `<python.exe> -m pytest tests/ -x -q` (cwd: MartinAI) | **1665 passed** in 46.88s |
| ruff check | `<python.exe> -m ruff check <changed files>` | All checks passed |
| ruff format | `<python.exe> -m ruff format --check <changed files>` | All formatted |
| bandit | `<python.exe> -m bandit -r martin_ai -q` | Clean |

Interpreter: `D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe` (Python 3.12.10)

### Baseline (before changes)

| Check | Result |
|---|---|
| pytest | 1441 passed in 46.04s |
| ruff check | clean |
| ruff format | 1 pre-existing diff in `chasm/A12_CODEX_AUDIT_RU.md` (markdown) |
| bandit | clean |

## 4. Stage evidence

### P0 — Contract and baseline capture

- `docs/persona/PERSONA_CONTRACT_EN.md`: card identity, typed scene inputs, humour/length policy, token budget, output decisions, evaluation plan, modules to change.
- `tests/test_persona_p0_baseline.py`: 20 tests capturing existing card identity, humour policy, scene inputs, routing separation.

### P1 — Versioned card and example library

- Card: `chara_card_v2`, identity `Martin` / `npc:martin`, 7 supported fields, `character_version: "2.0-persona-v1"`.
- Examples: 14 original Russian pairs covering all required topics.
- Selector: `persona_examples.py`, MAX_TOTAL=2, deterministic, anti-repetition.
- Preparation: `prepare_chasm.py` extended with allowlist; PNG roundtrip byte-identical proof.
- Tests: 21 selector + 16 preparation = 37.

### P2 — Scene builder and humour precedence

- `persona_context.py`: pure scene builder, priority combat > recovery > resting > casual.
- Threshold: `ratio < 0.30` selects recovery; `== 0.30` does not.
- Health ratio: bool/nonfinite/negative/above-max → None (UNKNOWN).
- Humour precedence: session > off > stop > serious > permitted.
- Integration: `chasm_dialogue.py:_ask()` wires scene + humour + examples into `extraContext`.
- Tests: 60 scene builder + 13 integration = 73.

### P3 — Speech preparation and decision contract

- `persona_speech.py`: 6-decision contract, `SpeechResult` dataclass.
- Sensitive detection: finite regex (API keys, tokens, base64 blobs).
- Action/state guard: positive+negative tests (negation, quotation, fiction, hypothetical).
- Speech transformations: stage directions, markup, code/URLs, numbers/units, meaning preservation.
- `RejectedTurnTracker`: track by turn_id, nonsecret reasons.
- Tests: 48.

### P4 — Evaluation harness

- `persona_eval.py`: offline by default, explicit `local_generation` mode.
- Fixture adapter: excludes id/category/pass/fail/evaluation from model prompts.
- Four distinct suites: selector (81), conversation (33), speech/guard (48), routing/transport (13).
- Usage instructions: `docs/persona/PERSONA_EVAL_USAGE_EN.md`.
- Tests: 33 eval harness + 13 routing = 46.

## 5. Pending checks

| Gate | Status | Reason |
|---|---|---|
| Real Chasm rendered-prompt proof | **Pending** | Requires live Chasm session; offline proof: PNG roundtrip byte-identical |
| Local generation comparison | **Pending** | 600-generation workload; separately planned and authorized |
| Real local TTS matrix | **Pending** | Requires audio devices; coordinate with user |
| Live candidate acceptance run | **Pending** | CLI candidate path implemented (`--candidate`, isolated home, card 2.0-persona-v1); audible GUI/game lifecycle needs user coordination |
| GUI/A14 candidate profile chooser | **Pending** | The working candidate route is the CLI flag; `Start-A13.bat`/unified GUI does not auto-select it |
| Human persona quality review | **Pending** | Requires actual generation + human scoring |

## 6. Known limitations

1. **Action/state guard**: finite regex coverage. A Cyrillic-only sentence can still be false. Regex cannot prove universal semantic truth.
2. **Sensitive detection**: finite patterns. Cannot guarantee universal detection.
3. **Speech transformations**: bounded grammar for stage directions. Meaning-bearing parentheticals preserved; edge cases may still pass or fail.
4. **Chasm field consumption**: offline proof is PNG roundtrip; actual prompt rendering requires live session.
5. **Example selector**: keyword-based topic detection; not semantic. Deterministic but may not always pick the most relevant example.
6. **Token budget**: `style_budget_available()` computes available tokens but real measurement requires the pinned tokenizer (offline, pending).

## 7. Unchanged boundaries

- `martin_integration/catalog.py` — 14-action catalog unchanged
- `martin_integration/router.py` — command routing unchanged
- `factual_queries.py` — canonical factual renderer unchanged
- `game_context.py` — validator/whitelist unchanged
- `chasm_memory_a4.py`, `chasm_memory_policy.py` — memory control loop and policy unchanged
- `chasm_memory_store.py` — opt-in profile selection added; accepted defaults untouched
- `chasm_reflection.py` — observational only
- MartinBridge C# sources — no native changes
- `meadows_report.py` — absent from A14; not added
- Accepted home/manifests — untouched

## 9. Fix cycle 1 (Codex audit findings)

### R2 — validate_runtime accepts allowlisted profiles

- `chasm_text.py:validate_runtime()`: accepts `ALLOWED_PROFILES` instead of hardcoded `PROFILE`
- Manifest profile checked against allowlist; paths derived from manifest profile
- Candidate preparation now passes actual validator

### R3 — speech cleaner preserves meaning

- Unit formatter: converts units ONLY after numeric measurement ("50 м" → "пятьдесят метров"), never standalone tokens like preposition "с"
- Stage-direction remover: keeps parentheticals containing negation, conditions, quantities, questions; only removes short stage-like content
- Code/URL removal unchanged (documented limitation)

### R4 — statement-scoped negation

- `_split_clauses()`: splits text into clauses for scoped analysis
- Negation in one clause does NOT whitelist a claim in another clause
- `Не волнуйся. Я атаковал тролля.` → rejected (action claim in second clause)
- `Я не вижу врагов` → accepted (safe negative perception)
- `Я не атакую` → rejected (negative NPC behavior claim)

### R1 — process_reply wired to production

- `_ask()` runs `process_reply()` on model output before returning
- Rejections recorded in `RejectedTurnTracker`, safe notice returned
- No automatic regeneration

### R5 — unified example policy

- `character_humor.context(include_example=False)` for policy text without embedded example
- Selector provides 0-1 dynamic examples; card mes_example = 1; total ≤ 2
- Examples skipped entirely when humour suppressed

### R6 — token budget connected

- `style_blocks_fit()`: character-based approximation (pending real tokenizer)
- `_ask()` drops optional examples/style when budget tight
- Authoritative scene context preserved

### R7 — anti-repetition state

- `_recent_example_ids` maintained per conversation (bounded to 6)
- Passed to `persona_examples.select(recent_ids=...)`
- Reset at conversation boundary

### R8 — eval request includes context

- `build_generation_request()` includes `case.context`, `history`, `facts` in `extraContext`
- Fixture changes now affect model-visible context

### L1 — workflow records aligned

- `TASK.md` updated to MARTIN-PERSONA-01 scope

## 10. Fix cycle 4 (Codex audit cycle-4 findings)

### R1 — prepared speech outcomes reach real consumers

- `persona_speech.spoken_for_display()` is the one shared speech owner: the
  turn-bound `last_speech_result` (display match) is honored, including the
  explicit skip/rejection decision; other answers go through `process_reply`.
- `RemoteSpeech.speak()` and `DialogueSpeech.speak()` emit/consume the prepared
  spoken form (never legacy `speech_text()` display cleanup); skipped/rejected
  turns produce no speech request.
- `PersistentDialogue`: `last_speech_result` cleared at `ask()` entry and set on
  every outcome (including rejections) — a rejected turn can never expose a
  previous accepted outcome.

### R2 — opt-in candidate launch path

- `character_launcher --candidate`: explicit opt-in launch of the persona-v1
  candidate (card `2.0-persona-v1`) on an isolated home
  (`.chasm-memory-a7-candidate`); accepted defaults/home stay intact.
- Scope of the route: the **CLI flag is the working candidate path**. The
  existing `Start-A13.bat` / unified GUI does not select `--candidate`
  automatically, and a GUI/A14 profile chooser is **not implemented** (future
  work). An unchanged ordinary BAT is never proof of candidate-card activation.
- `MemoryHomes.initialize(..., profile=...)` selects the prepared profile;
  `CandidateHomes` verifies actual card/home/scene identity on every launch
  (embedded card version, pinned `card_initial_sha256`, registry identity).

### R3 — bracket spans keep meaning

- Single-word bracketed content is retained unless it is a recognized
  stage-direction/annotation form (finite vocabulary) or pure markup.
  `Враг [не] здесь.` → `Враг не здесь.`; negation is never silently removed.

### R4 — provenance attaches to the relevant clause

- Fiction/quotation/hypothetical markers cover their own clause and (for bare
  attribution prefixes) the assertion they introduce — never an unrelated
  current-action clause in the same sentence.

### R6 — required capacity validated independently

- `style_blocks_fit()` rejects a required base alone over the input budget
  before applying the optional-style bound (empty optional style no longer
  masks an overflow).

### Test evidence (fix cycle 4)

| Check | Result |
|---|---|
| pytest developer suite | **1697 passed** |
| External review regressions (30 cases, 4 files) | **30 passed** (previously 26/30) |
| ruff check / format | clean |
| bandit | clean |

## 11. Fix cycle 5 (Codex audit cycle-5 findings)

### R9 — exact known-secret rejection restored at the common response boundary

- `chasm_facts.contains_known_secret()` is the single configured-value policy
  (nonempty `MARTINBRIDGE_TOKEN`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`);
  `reject_known_secrets()` now delegates to it.
- `process_reply()` rejects a configured known secret as `REJECTED_SENSITIVE`
  (typed safe rejection; the value never appears in display, logs or the
  spoken form) — covering the GUI/display boundary.
- `spoken_for_display()` refuses to return a known secret from any branch
  (normal, precomputed `SpeechResult` and cached turn-bound result).
- Connected output/display/speech tests use only synthetic environment values.

### Test-only cleanup (separate from product changes)

- `tests/test_chasm_text.py` future-timestamp fixture: the ±offset timestamps
  are now created at invocation instead of module import, removing the
  ~60-second full-suite timing window. No freshness threshold or product
  code was touched.

### Test evidence (fix cycle 5)

| Check | Result |
|---|---|
| pytest developer suite | **1703 passed** |
| External review regressions (30 cases, 4 files) | **30 passed** |
| External cycle-5 known-secret probes (3 cases) | **3 passed** (previously 1/3) |
| ruff check / format | clean |
| bandit | clean |

## 12. Fix cycle 6 (live-test diagnostic 2026-11-25 required follow-ups)

Work spec: `D:\Projects\AI-Audits\PERSONA_LIVE_TEST_DIAGNOSTIC_2026-11-25_EN.md`
(runtime acceptance NOT PASSED). Prohibitions respected: verification was not
bypassed, no hashes were blindly replaced, no secret/claim protection weakened,
no scene silently reset, no generation automatically retried.

### Speech dependency (combat_version_changed)

- Review outcome: the 8 differing pinned files are the already-reviewed
  `ca38287` command contract (menu-voice audits F1–F3/S28); the selected
  source `COMBAT-VOICE-01` (@`2b44935`) is 5 commits **behind** the pinned
  base. Pins were therefore kept unchanged.
- The isolated approved dependency snapshot
  `D:\Projects\Ai-character-A13-runtime-v3` (detached HEAD @ `ca38287`,
  48/48 source pins, Piper model pins) is now the selected voice source:
  `voice_project` updated in `.chasm-memory-a7/launcher-settings.json`.
  Validated read-only: `verify_combat` PASS + both `MODEL_HASHES` PASS.
  `COMBAT-VOICE-01` and the manifest were not modified.

### Allowlisted error code, no exception bodies

- `dialogue_speech.safe_error_label()`: the A9 report now carries the
  allowlisted code (e.g. `HomeError/combat_version_changed`) instead of
  `HomeError/unknown`, for both `_run` and `prepare_for_ui`. Unlisted codes
  and non-`HomeError` bodies still report `unknown` only — existing redaction
  tests keep passing. `ui_state.ERRORS` gained the missing dependency codes
  (`speech_model_missing_or_changed`, `combat_files_missing`,
  `invalid_combat_manifest`) so the allowlist covers the speech path.

### Test-kit preflight verifies the speech dependency

- `D:\Projects\Ai-character-Persona-Test\preflight.py` now runs the read-only
  `verify_combat` against the configured `voice_project` on every check —
  including the memory-only session mode, where the launcher skips it.
  Failure reports the allowlisted code only. Two refusal/coverage tests added
  (6 total); `FILES_SHA256.json` regenerated.

### Quarantine distinguished; recovery explained

- `chasm_reflection.MemoryDialogue._ask`, `chasm_dialogue._factual_answer`
  and `chasm_dialogue.connect` now raise
  `recovery_required_new_conversation` for a quarantined scene instead of
  masking it behind `previous_outcome_unknown_choose_new_conversation`
  (pending/unknown outcomes keep the generic code). Blocking generation on a
  rejected scene is unchanged and intentional.
- `ui_state`: the recovery message and the new «Ответ отклонён.» session
  choice explain that the rejected scene is archived, not continued, and
  never automatically retried.

### Explicit health paraphrase coverage

- `factual_queries.QUESTIONS["health"]` extended with 8 explicit paraphrases
  (осталось-варианты, обратный порядок слов, «какой у тебя хп»,
  «как твоё хп», «покажи здоровье/хп»). Regression tests classify and answer
  them from the validated snapshot («По снимку здоровья… Источник: Bridge»)
  — rendering unchanged.

### Test evidence (fix cycle 6)

| Check | Result |
|---|---|
| pytest `MartinAI/tests` | **1711 passed** (1703 baseline + 8 new) |
| External review regressions (30 cases, 4 files) | **30 passed** |
| External cycle-5 known-secret probes (3 cases) | **3 passed** |
| Test-kit `test_preflight.py` | **6 passed** (4 previous + 2 new) |
| ruff check / format | clean (app + test-kit) |
| bandit | clean (app + test-kit) |
| `verify_combat` + `MODEL_HASHES` vs `Ai-character-A13-runtime-v3` | PASS (48/48 + 2/2) |

## 8. Candidate launch and rollback

### Launch (candidate only)

```powershell
# Opt-in candidate launch: isolated home, card 2.0-persona-v1, identity verified.
# The accepted defaults/home are not touched.
cd D:\Projects\Ai-character-Persona\MartinAI
& "D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe" `
  -m martin_ai.character_launcher --candidate
```

```powershell
# Or prepare a disposable candidate home manually (never reuse a directory).
cd D:\Projects\Ai-character-Persona\MartinAI
& "D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe" `
  -m martin_ai.prepare_chasm "D:\Temp\martin-persona-candidate" `
  --profile valheim-martin-persona-v1
```

### Rollback

Return to the accepted launcher and home:

```powershell
# The accepted checkout at D:\Projects\Ai-character-A14-latency is unchanged.
# Use the existing accepted launcher (Start-Ai-Character.bat or equivalent).
# No candidate data is imported into the accepted home.
```

### Confirmation

- Accepted data (`D:\Projects\Ai-character-A14-latency`) was **not edited**.
- All changes are in `D:\Projects\Ai-character-Persona` (isolated worktree).
- Candidate data lives in disposable homes created at launch time.
