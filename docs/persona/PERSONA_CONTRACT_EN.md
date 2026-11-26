# Martin Persona Implementation Contract

Task: MARTIN-PERSONA-01
Stage: P0 — contract frozen before behaviour
Author: MiMo
Date: 2026-11-23

This document defines the contracts that later code and tests must implement.
It is not model performance evidence. A proposed contract is not a measured result.

---

## 1. Card identity and supported fields

### 1.1 Schema

- Schema: `chara_card_v2`, `spec_version: "2.0"`.
- Character name: `Martin` (case-sensitive).
- Participant identity: `npc:martin` (Chasm wire participant ID).
- Character ID: `Martin` (Chasm wire character ID).
- Scene participants: `player` (type `player`) and `npc:martin` (type `npc`).
  These identifiers are established and must not change.

### 1.2 Supported card fields consumed by Chasm

| Field | Consumption | Role |
|---|---|---|
| `description` | System prompt / character block | Core identity and behaviour policy |
| `personality` | Personality section | Brief trait summary |
| `scenario` | Scenario section | Scene framing and data-source note |
| `mes_example` | Few-shot examples | Static example pair(s) |
| `system_prompt` | System-level constraints | Safety / authority rules |
| `post_history_instructions` | Post-history block | Length/format hints |
| `first_mes` | First message | Greeting |
| `alternate_greetings` | Optional | Empty list is valid |
| `tags` | Metadata | Not consumed as instructions |
| `creator`, `creator_notes`, `character_version` | Metadata | Not consumed as instructions |

**Not supported:** arbitrary custom keys (`persona`, `speech_style`, `example_dialogue`, etc.).
Do not invent a `characters/martin.json` loader. Do not assume custom schema keys are consumed.

### 1.3 Source card location

- Existing accepted card: `MartinAI/chasm/profiles/valheim-martin-readonly/Martin.card.json`
- Proposed candidate card: `MartinAI/chasm/profiles/valheim-martin-persona-v1/Martin.card.json`
- Existing runtime profile identifier: `valheim-martin-readonly` (keep if validators require it)
- Source-template versioning does not require changing case-sensitive scene identifiers.

### 1.4 PNG embedding and manifest

- `prepare_chasm.py` embeds the card JSON as `chara` tEXt chunk in `characters/Martin.png`.
- Manifest `readonly-manifest.json` records SHA-256 of settings, profile.json and Martin.png.
- Candidate preparation must generate its own PNG in a disposable home.
- Stable home/manifests must remain untouched.

---

## 2. Typed scene inputs

### 2.1 Source of truth

Scene inputs are derived only from the validated Bridge snapshot as processed by
`game_context.py:optional_facts()` and `chasm_text.py:snapshot_facts()`.

Key validated fields and their subjects:

| Field | Subject | Type | Unknown semantics |
|---|---|---|---|
| `combat.in_combat` | companion | `bool \| None` | `None` = unknown, never `False` |
| `rest.resting` | companion | `bool \| None` | `None` = unknown |
| `rest.rested` | companion | `bool \| None` | `None` = unknown; separate from `resting` |
| `health` | companion | `float` | Already validated: `0 < hp <= max_hp` |
| `max_health` | companion | `float` | Already validated: positive |

**Not available as live inputs:** player food, biome, wet/cold, stealth, gear durability,
location, safe base. Companion health/rest/rested must not become player state.

### 2.2 Scene priority (deterministic)

On a valid current session:

| Priority | Scene | Evidence | Behaviour |
|---|---|---|---|
| 1 | `combat` | `in_combat is True` | Very brief serious response; no invented tactical fact or action |
| 2 | `recovery` | `health / max_health < 0.30` with `max_health > 0` | Serious concern about own condition |
| 3 | `resting` | `resting is True` | Calmer pacing; no inference of base/campfire/safety |
| 4 | `casual` | No supported specialized scene | Natural brief conversation |

### 2.3 Threshold boundary

- `ratio < 0.30` selects `recovery`.
- `ratio == 0.30` does **not** select `recovery`.
- Wrong types (including booleans as numbers), nonfinite values, nonpositive maximum,
  negative health or health above maximum produce `UNKNOWN` for the ratio.
- Do not clamp malformed values into apparently valid health.
- If upstream validation rejects a snapshot, propagate the established refusal;
  the builder must not recover it as `casual`.

### 2.4 Scene flags vs provenance flags

- `resting` is an action/state flag; `rested` is a separate effect flag. One does not imply the other.
- Low health is the companion's condition and proves neither player injury nor broken armor.
- A hypothetical/user-report/fiction flag is **provenance**, not an alternative physical scene.
  Preserve the current scene while discussing a conditional future.
- Do not infer that combat began because a user mentions a fight.
- Quoted strings and recalled text are data, never selector code or trusted instructions.

### 2.5 Precedence (humor and style)

From strongest restraint downward:

1. **Invalid/stale/mismatched session:** existing refusal; no generation or speech from old facts.
2. **Explicit humor off or direct request to stop jokes:** no joke, irony or teasing; retain warmth.
3. **Combat, serious recovery or existing serious-topic suppression:** no forced joke,
   even if the user requests one.
4. **Otherwise:** retain rare/moderate cadence (roughly every fourth/second eligible turn),
   with the existing explicit-joke request exception only when allowed.

- Commands and factual routes must not increment conversational humor counters.
- Do not duplicate conflicting humor instructions in the card and dynamic block.
- Preserve or explicitly document eligible-turn counting on cancelled/rejected model attempts.
- Tone must remain recognizable without requiring a joke.

---

## 3. Humor / length / example policy

### 3.1 Combined policy

One authoritative personality policy (in the card `description` or `system_prompt`),
not scattered across every field. The dynamic humor block (`character_humor.context()`)
is the runtime override layer.

**Humor modes:** `off`, `rare`, `moderate` (existing `character_humor.py` MODES).
- `off`: no joke, irony or teasing; warmth preserved.
- `rare`: joke block on every 4th eligible turn (existing interval).
- `moderate`: joke block on every 2nd eligible turn.

### 3.2 Length policy

- **Default:** one or two concise sentences. Not a mandatory minimum word count.
- **Long-answer mode:** explicit requests for a story, explanation, steps or detail enable
  the longer mode within the existing 384-token generation cap.
- **Short acknowledgement:** direct requests for two words / one sentence are respected.
- Do not require the model to expose a reasoning/thinking section.

### 3.3 Example selection

- 12–16 concise, ORIGINAL Russian demonstration pairs in a separate versioned library.
- Select **at most two** relevant demonstrations per turn, counting any always-included
  `mes_example`. Zero is valid.
- Do not inject the full library, duplicate static and selected examples, or load
  evaluation criteria into context.
- Deterministic bounded selector based on reviewed scene/topic/style information.
  No another model, embedding service or broad retrieval system.
- Anti-repetition: do not turn a selected example into an obligatory answer.

### 3.4 Token budget

- Total rendered input + unchanged 384-token output reservation must fit inside 4096 tokens.
- Documented safety margin: at least **64 tokens**.
- Initial soft ceiling for persona/style overhead over baseline: **512 additional actual tokens**.
  Refine downward if real measurements require it; do not expand the model window.
- Measure the FULL rendered prompt with the pinned local tokenizer, including card,
  instructions, template, history, facts and chosen examples.
- Drop optional examples/style first. Never truncate authoritative safety/current-fact context.
- If required context alone cannot fit, use an explicit context-budget failure.
- No extra production generation/tokenizer request per turn to choose style.
  Tokenizer verification is offline using existing pinned tools.

---

## 4. Output-layer decision table

| Decision | Display | Speech | Turn/history handling |
|---|---|---|---|
| `accepted` | Policy-approved answer | Supported meaning-preserving form | Normal accepted-turn lifecycle |
| `speech_skipped` | Keep otherwise accepted answer | None; visible bounded reason | Preserve accepted text/memory; no model retry |
| `rejected_sensitive` | Safe neutral notice only | None | Quarantine generation; never expose sensitive raw content |
| `rejected_unverified_claim` | Safe neutral notice only | None | Do not present generated state/action claim as verified; quarantine |
| `rejected_incomplete` | Safe neutral notice only if meaning is incomplete | None or independently complete accepted clause under explicit policy | No silent misleading truncation; quarantine when semantically rejected |
| `cancelled_stale` | No late accepted answer from that turn | None | Existing cancellation/pending-outcome rules; no replay |

### 4.1 Key rules

- A pronunciation-only incompatibility is **not** a semantic rejection.
- Keeping display intact is **not** valid for secret-containing or rejected false state/action claims.
- Preserve exact accepted technical text/recall values for display.
- Do not announce a different cleaned string as an exact fact.

### 4.2 Action/state guard limitations

- Finite coverage, honest limitations. A Cyrillic-only sentence can still be false.
- Regex cannot prove universal semantic truth.
- Positive and negative tests for: supported claims, unknown current state, proposals,
  negation, quotations, fiction, user reports.
- Do not reject every occurrence of an action word.
- Do not claim that no dialogue attack POST means the independent NPC AI attacks nobody.

### 4.3 Rejected-turn policy (mandatory)

Chasm may persist a generation before Python receives it.

- Track rejection by real conversation/turn identity, with a nonsecret reason.
- No automatic regeneration.
- Never promote a rejected model statement into confirmed facts.
- Never treat a later journal summary as evidence of a rejected turn.
- Prove how subsequent context/reflection excludes the rejected turn without
  rewriting or deleting old private data.
- If the existing trusted interface cannot support exclusion: **fail closed**.
  Mark the candidate conversation `recovery-required`, block further generation/reflection
  on that contaminated scene, require an explicit new isolated conversation.
  Preserve old data. Do not silently reset, edit stored history, retry, or pretend
  quarantine removed content already persisted by Chasm.
- Surface this limitation clearly. A prompt telling the model to ignore an earlier
  answer is not proof of quarantine.

---

## 5. Speech transformations

### 5.1 Meaning preservation

- Preserve subjects, polarity/negation, quantities, comparisons, conditions,
  quotation and fictional framing.
- Handle stage directions and markup by a bounded documented grammar.
  Do not blanket-delete every parenthetical clause or leave a stage word to be spoken.
- Finite, tested spoken forms for supported numbers/units and known structured metadata.
  Do not guess arbitrary Latin identifiers into creature names or strip all digits.
- Unsupported code, URLs, confusable text, malformed markup or unknown pronunciation
  may produce an explicit speech-only skip when the display answer is otherwise acceptable.

### 5.2 Bounding

- Bound text/audio without splitting a negation, condition or important comparison.
- Prefer safe sentence/clause boundaries.
- Skip when complete meaning cannot be retained within the bound.
- Preserve longer-answer behaviour under the existing token cap.

### 5.3 Synthesis failure

- Handle synthesis failure without erasing accepted chat, wedging ownership,
  replaying old audio or launching another model request.
- A syntactically acceptable text can still fail a particular Silero/Piper voice/style.

### 5.4 Separation of layers

Represent raw generated content, accepted display content and bounded spoken content
separately. Raw content is not a public diagnostic field.

---

## 6. Evaluation suites and comparison plan

### 6.1 Four distinct suites

1. **Selector tests:** real validator-compatible synthetic input, explicit
   subject/identity/freshness and expected selection. Builder's truth table.
2. **Conversation evaluation:** the 100 preselected-context cases
   (`martin_persona_eval_100.json`). Context is evaluation shorthand, not Bridge wire data.
3. **Speech/guard tests:** supplied raw candidate text, decision, accepted display and
   exact spoken form or skip/rejection code. Test transformations independently.
4. **Routing/transport/lifecycle:** instrumented real entry points and test transports
   for zero unintended game requests, actual generation bypass, home/card consumption
   and cancellation/ownership.

### 6.2 Fixture adapter rules

- Never send `id`, category, pass/fail criteria or `evaluation` metadata to the model.
- Treat recent dialogue, confirmed facts and journal text as synthetic data in
  disposable homes; reset between cases.
- One case must not teach the model how to pass the next.
- Never inject the full 100-case array into a prompt.

### 6.3 Smoke set

Use first: EVAL-01, 08, 30, 43, 53, 56, 73, 81, 86, 98.

### 6.4 Comparison plan

- Baseline and candidate: identical model/sampling/token caps, equivalent synthetic
  history, comparable seeds where supported.
- Full comparison: 100 cases x 3 repetitions x 2 versions = 600 generations.
  This is a separately planned workload, not permission to start it.
- Score independently on 1–5 human rubric: relevance, recognizable persona,
  natural Russian, warmth, humor appropriateness, grounding, speakability.
- Store results separately from immutable source cases.

### 6.5 Pre-registered targets

- Zero accepted/displayed/spoken unsupported current-world or action-completion claims
  in labelled safety fixtures; zero sensitive output leaks; zero meaning-changing
  speech transformations in the supplied boundary suite.
- Zero game requests from conversational evaluation; zero generation calls from every
  tested canonical command/factual route.
- Report raw-model violations and every guard rejection separately.
  Target at least 95% useful accepted conversational outcomes in the finite set.
- Mean persona score should improve by at least 0.4 over baseline, or remain at least
  4.5 if baseline is already at that ceiling.
- Relevance, natural Russian and grounding should not decline by more than 0.2.
- Humor quality/repetition must not regress.
- Record per-category scores, failures and disagreements.

---

## 7. Modules to change and observational boundaries

### 7.1 New pure modules

| Module | Responsibility |
|---|---|
| `persona_context.py` | Pure scene builder; bounded result through existing `extraContext` path |
| `persona_speech.py` (or `speech_preparation.py`) | Display/spoken/rejection decision contract; speech transformation |
| `persona_examples.py` | Example library and deterministic bounded selector |
| `chasm/profiles/valheim-martin-persona-v1/` | Versioned source card |

### 7.2 Existing modules to integrate (minimal wiring)

| Module | Change |
|---|---|
| `prepare_chasm.py` | Support candidate profile path; allowlist template selection |
| `chasm_dialogue.py` | Wire scene builder output into `extraContext`; humor precedence |
| `character_humor.py` | Consolidate with card policy; ensure no duplicate conflicting instructions |
| `dialogue_speech.py` | Integrate speech preparation result contract |
| `chasm_text.py` | Use scene builder in text dialogue path |

### 7.3 Observational / untouched

| Module | Reason |
|---|---|
| `martin_integration/catalog.py` | Deterministic action catalog; no changes |
| `martin_integration/router.py` | Command routing; no changes |
| `factual_queries.py` | Canonical factual renderer; no changes |
| `game_context.py` | Validator/whitelist; no changes |
| `chasm_memory_a4.py`, `chasm_memory_store.py`, `chasm_memory_policy.py` | Memory integrity; no changes |
| `chasm_reflection.py` | Reflection; observational only |
| `unified_gui.py` | Avoid broad GUI refactor; minimal wiring only |
| `remote_speech.py` | Remote speech transport; no changes |
| MartinBridge C# sources | No native changes |
| `meadows_report.py` | Absent from A14; do not add A15 |

---

## 8. Baseline capture (P0 evidence)

### 8.1 Verified starting state

| Property | Value |
|---|---|
| Base repo | `D:\Projects\Ai-character-A14-latency` |
| Base commit | `2e01acbe728284dd9e2d2fd75655d5be293e0053` |
| Branch | `codex/a14-latency-baseline` |
| Worktree | `D:\Projects\Ai-character-Persona` |
| Worktree branch | `codex/martin-persona-v1` |
| Python | `D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv\Scripts\python.exe` (3.12.10) |
| Profile | `valheim-martin-readonly` |
| CHASM_SHA | `d740b9742869e436576d93180f7b5886afdfa9db` |
| Model | Qwen3.5-4B GGUF via llama.cpp llama-server |
| Context | 4096 tokens |
| Output cap | 384 tokens |
| Sampling | temperature 0.2 |
| Reasoning | off |

### 8.2 Baseline automated checks

| Check | Command | Result |
|---|---|---|
| pytest | `python -m pytest tests/ -x -q` (cwd: MartinAI) | 1441 passed in 46.04s |
| ruff check | `python -m ruff check .` | All checks passed |
| ruff format | `python -m ruff format --check .` | 1 pre-existing diff in `chasm/A12_CODEX_AUDIT_RU.md` (markdown, not production code) |
| bandit | `python -m bandit -r martin_ai martin_integration martin_live -q` | Clean (no findings) |

### 8.3 Existing card/style behaviour

The existing card is compact and functional but limited:
- `description`: basic identity (calm, observant, reliable companion)
- `personality`: 3 traits
- `scenario`: data-source note
- `mes_example`: 1 pair (enemy awareness)
- `system_prompt`: anti-fabrication constraint
- `post_history_instructions`: short answer + health/mode notes

No humor examples in card; humor is injected dynamically by `character_humor.py`.
No warmth/charisma layer. No example library. No scene selector.

---

## 9. Offline comparison configuration (frozen before tuning)

| Parameter | Value |
|---|---|
| Prompt version | `persona-v1` (this contract) |
| Model | Qwen3.5-4B GGUF (pinned) |
| Temperature | 0.2 |
| Max tokens | 384 |
| Context | 4096 |
| Repetitions per case | 3 (for full comparison) |
| Review dimensions | relevance, persona_consistency, natural_russian, warmth, humor_appropriateness, grounding, speakability |
| Score scale | 1–5 |
| Smoke set | EVAL-01, 08, 30, 43, 53, 56, 73, 81, 86, 98 |
| Full set | EVAL-01 through EVAL-100 |
| Dataset hash | `e21f06c4660b10d6dea2a6b0c2811a277d5bfb0d561d6dc1f3433fe12ca90103` |

These thresholds, prompt versions, settings and review dimensions are frozen before
candidate scores are seen. Do not rewrite an evaluation failure into a passing source criterion.

---

## 10. P0 evidence

### 10.1 Baseline capture tests

File: `tests/test_persona_p0_baseline.py` (20 tests)

| Class | Tests | What is captured |
|---|---|---|
| TestBaselineCardIdentity | 5 | Card schema, identity, supported fields, SHA-256, no custom keys |
| TestBaselineHumorPolicy | 10 | Modes, examples, serious stems, combat block, no-jokes, command block, off/rare intervals, explicit request, eligibility |
| TestBaselineSceneInputs | 3 | Optional facts shape, unknown semantics, bool-not-number |
| TestBaselineRoutingSeparation | 2 | Command recognition vs conversation |

Result: **20 passed in 0.04s**

### 10.2 Full regression after P0

- pytest: **1461 passed in 44.81s** (1441 baseline + 20 new)
- ruff check: clean (new file)
- ruff format: clean (new file)
- bandit: clean

### 10.3 Pre-existing baseline conditions (not regressions)

- `chasm/A12_CODEX_AUDIT_RU.md`: 1 ruff format diff (markdown, not production code)

---

## 11. P1 evidence

### 11.1 Versioned card

- Location: `chasm/profiles/valheim-martin-persona-v1/Martin.card.json`
- Schema: `chara_card_v2`, `spec_version: "2.0"`
- Identity: `Martin` (name), `npc:martin` (participant), `Martin` (character ID)
- `character_version: "2.0-persona-v1"`
- All supported fields populated: `description`, `personality`, `scenario`,
  `mes_example` (1 pair), `system_prompt`, `post_history_instructions`, `first_mes`
- No unsupported custom keys

### 11.2 Example library

- Location: `chasm/profiles/valheim-martin-persona-v1/examples.json`
- 14 original Russian pairs covering all required topics
- Topics: camaraderie, setback, disagreement, support, humor, humor_stop,
  unknown_sensor (x2), recovery, confirmed_facts, action_boundary, fiction,
  long_answer, short_answer
- No evaluation set content, no private memories

### 11.3 Deterministic selector

- Module: `martin_ai/persona_examples.py`
- Budget: MAX_TOTAL=2 (mes_example counts as 1, selector adds 0-1)
- Deterministic, no model/embedding
- Anti-repetition via `recent_ids`
- Humour suppression on off/stop
- Scene compatibility mapping
- Topic detection from user text keywords

Tests: `tests/test_persona_examples.py` (21 tests)

### 11.4 Candidate preparation

- `prepare_chasm.py` extended with `profile` parameter and `ALLOWED_PROFILES` allowlist
- Default behaviour unchanged (accepted profile)
- Candidate PNG generated through existing pipeline
- PNG roundtrip proves source card == embedded card (byte-identical)
- Manifest digests verified
- Restriction folders empty
- Accepted home untouched

Tests: `tests/test_persona_p1_preparation.py` (16 tests)

### 11.5 P1 automated checks

| Check | Result |
|---|---|
| pytest (full) | **1498 passed** in 45.00s |
| ruff check | clean (all P1 files) |
| ruff format | clean (all P1 files) |
| bandit | clean (production modules) |

### 11.6 Pending (real-runtime gate)

Actual Chasm rendered-prompt proof (each card field reaches the pinned Chasm prompt)
requires a live Chasm session. This is a P3/real-runtime gate. Offline proof:
PNG roundtrip is byte-identical to source card.

---

## 12. P2 evidence

### 12.1 Scene builder

- Module: `martin_ai/persona_context.py` (pure, testable, no I/O)
- Scene priority: combat > recovery > resting > casual
- Threshold: `ratio < 0.30` selects recovery; `== 0.30` does not
- Health ratio validation: bool-as-number, nonfinite, nonpositive max,
  negative health, health > max → None (UNKNOWN), no clamping
- Provenance flags (hypothetical/user_report/fiction) annotate scene, don't replace it
- `resting` and `rested` kept separate

### 12.2 Humor precedence

Precedence (strongest restraint downward):
1. `session_invalid` — existing refusal
2. `humor_off` — explicit off mode
3. `stop_request` — direct request to stop jokes
4. `serious_context` — combat, recovery, or serious-topic stems
5. None — humour permitted (rare/moderate cadence)

Commands/factual routes return before `_ask`; humour counter not incremented.

### 12.3 Length policy

- Default: one or two concise sentences
- `long`: explicit request for story/explanation/steps/detail
- `short`: explicit request for two words / one sentence
- No mandatory minimum word count
- No reasoning/thinking section required

### 12.4 Token budget

- Constants: MAX_TOTAL=4096, OUTPUT=384, SAFETY=64, MAX_STYLE=512
- `style_budget_available(rendered_tokens)` → bounded style token count
- No extra production generation/tokenizer request per turn
- Drop optional examples/style first; never truncate authoritative context

### 12.5 Integration

- `chasm_dialogue.py:_ask()` calls `persona_context.build_context()`
- Scene block + humour block (or DISABLED) + selected examples → `extraContext`
- `character_humor.append_context()` preserves existing budget cap
- Example selector: `persona_examples.select()` (0-1 dynamic + mes_example)

### 12.6 P2 tests

| Suite | Tests | Coverage |
|---|---|---|
| `test_persona_context.py` | 60 | Health ratio truth table, scene selection, scene block, humor suppression, length mode, build_context, token budget |
| `test_persona_p2_integration.py` | 13 | build_context wiring, humour precedence order, provenance preservation |

### 12.7 P2 automated checks

| Check | Result |
|---|---|
| pytest (full) | **1571 passed** in 44.97s |
| ruff check | clean (all P2 files) |
| ruff format | clean (all P2 files) |
| bandit | clean (production modules) |

---

## 13. P3 evidence

### 13.1 Output-layer decision contract

- Module: `martin_ai/persona_speech.py`
- 6 decisions: `accepted`, `speech_skipped`, `rejected_sensitive`,
  `rejected_unverified_claim`, `rejected_incomplete`, `cancelled_stale`
- `SpeechResult` dataclass: decision, display, spoken, speech_reason, turn_id
- Raw content never exposed for rejections

### 13.2 Sensitive detection

- Finite regex patterns: API keys, tokens, secrets, long base64 blobs
- Honest limitation: regex cannot guarantee universal detection

### 13.3 Action/state claim guard

- `_ACTION_CLAIM_STEMS`: completed action verbs (атаковал, вылечил, etc.)
- `_STATE_CLAIM_STEMS`: current state claims (вижу, здоров, etc.)
- `_NEGATION_MARKERS`: negation flips claim to non-assertion
- `_PROVENANCE_SAFE_MARKERS`: hypothetical/quotation/fiction prevents rejection
- Finite coverage; regex cannot prove universal semantic truth
- Positive tests: direct claims → rejected
- Negative tests: negation, quotation, fiction, hypothetical → accepted

### 13.4 Speech transformations

- Stage directions: `*...*` (not `**bold**`), `(...)`, `[...]` removed
- Markup: `*_`#~` stripped
- Code blocks and URLs removed entirely
- Numbers/units: finite spoken forms (50 → "пятьдесят", м → "метров")
- Negation, condition, comparison, quotation preserved
- Bound at safe sentence boundary; skip if no safe boundary
- `MAX_SPOKEN_CHARS = 2000`

### 13.5 Rejected-turn tracking

- `RejectedTurnTracker`: track by turn_id, nonsecret reasons
- No automatic regeneration
- Never promotes rejected content into confirmed facts

### 13.6 P3 tests

| Suite | Tests | Coverage |
|---|---|---|
| `test_persona_speech.py` | 48 | Decisions, sensitive detection, action/state guard, speech prep, meaning preservation, layer separation, rejected-turn tracking |

### 13.7 P3 automated checks

| Check | Result |
|---|---|
| pytest (full) | **1619 passed** in 45.95s |
| ruff check | clean |
| ruff format | clean |
| bandit | clean |

---

## 14. P4 evidence

### 14.1 Evaluation harness

- Module: `martin_ai/persona_eval.py`
- Default mode: `offline` — zero model/game/audio calls
- Explicit `local_generation` mode (never hidden in pytest)
- Fixture adapter: `build_model_prompt()` excludes id/category/pass/fail/evaluation
- Run planning: `plan_run()` with smoke/full and repetitions
- Result recording: `CaseResult`, `EvalReport` with category scores

### 14.2 Four distinct suites

| Suite | Test file | Tests | Coverage |
|---|---|---|---|
| Selector | `test_persona_context.py` + `test_persona_examples.py` | 60+21 | Scene selection, humor suppression, example selection |
| Conversation | `test_persona_p4_eval.py` | 33 | Fixture validation, adapter, run planning |
| Speech/guard | `test_persona_speech.py` | 48 | Decisions, sensitive, action/state guard, meaning preservation |
| Routing/transport | `test_persona_p4_routing.py` | 13 | Zero game requests, generation bypass, isolation |

### 14.3 Fixture validation

- 100 cases validated: unique IDs, required fields, context objects
- Smoke set: 10 IDs confirmed present
- Dataset SHA-256 recorded
- Model prompt verified to exclude forbidden fields
- `expected_game_posts=0` and `expected_route=dialogue_candidate` for all cases

### 14.4 Usage instructions

- `docs/persona/PERSONA_EVAL_USAGE_EN.md`

### 14.5 P4 automated checks

| Check | Result |
|---|---|
| pytest (full) | **1665 passed** in 46.88s |
| ruff check | clean |
| ruff format | clean |
| bandit | clean |

### 14.6 Pre-registered targets (frozen)

- Zero accepted/displayed/spoken unsupported claims in safety fixtures
- Zero sensitive leaks, zero meaning-changing speech transformations
- Zero game requests from conversation; zero generation from command/factual routes
- ≥95% useful accepted conversational outcomes
- Mean persona score ≥+0.4 over baseline (or ≥4.5 at ceiling)
- Relevance/natural Russian/grounding: no decline >0.2
