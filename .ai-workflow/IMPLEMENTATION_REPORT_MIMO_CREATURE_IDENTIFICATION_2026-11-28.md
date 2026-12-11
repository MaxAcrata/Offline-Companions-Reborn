# MARTIN-CREATURE-IDENTIFICATION-01 — implementation report (MiMo)

Date: 2026-11-28 (Europe/Vilnius). Implementer: MiMo (Qwen Code session).
This is an implementer report, not an independent review. Independent review
of both stages remains a required separate step.

## 1. Branch, HEAD, dirty diff, dependencies

- Worktree: `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`.
- Working branch: `codex/martin-creature-identification-01`, created with
  `git switch -c` from `codex/martin-context-grounding-01` at HEAD `6afad41`
  with the audited uncommitted diff preserved (no commit/push/merge performed,
  per the task boundary).
- Dirty diff carried in: the CONTEXT-GROUNDING-01 changes to
  `MartinAI/martin_ai/{chasm_dialogue,chasm_reflection,chasm_text,factual_queries,persona_speech}.py`
  plus untracked `MartinAI/tests/test_context_grounding.py`,
  `probe_contour.py`, `results/`. None was deleted or reset.
- `config.json`, `STATE.json`, `TASK.md`, `HANDOFF.md` (MARTIN-PERSONA-A14-INTEGRATION
  documents) were left untouched; this report and the handoff are new files.
- No files in `src/Companions/`, `tools/`, the pinned runtime, game DLLs or the
  primary game profile were modified. No new dependencies were installed and
  none were needed.
- Files changed by this task (on top of the carried diff):
  - `MartinAI/martin_ai/persona_speech.py` — F1, F3, F4, F6.
  - `MartinAI/martin_live/event_reactions.py` — F2 (identity/age), history
    rebind, TARGET_ACQUIRED.
  - `MartinAI/martin_live/voice_worker.py` — F2 capture provenance on emit.
  - `MartinAI/martin_ai/unified_gui.py` — F2 admission/validation, F5 lifecycle.
  - `MartinAI/martin_ai/chasm_dialogue.py` — F2 `validate_event` + react
    pre/post checks; deterministic-warning validation.
  - `MartinAI/martin_ai/chasm_memory_a4.py` — F2 /react payload contract.
  - `MartinAI/martin_ai/factual_queries.py` — Stage B question routes.
  - `MartinAI/martin_ai/creatures.py` — NEW: versioned catalog + star rules.
  - Tests: NEW `test_audit_fixes_creature_identification.py`,
    NEW `test_creature_identification_stage_b.py`; updated
    `test_persona_speech_evidence.py`, `test_event_reactions.py`,
    `test_chasm_dialogue.py`, `test_factual_a133.py` (contract changes
    documented below).

## 2. F1–F6 response table

> Correction (2026-11-28, after the independent audit): the "fixed" statuses
> of F2, F3, F4 and F6 below were NOT supported at the time of writing —
> the audit's R2–R6 residuals proved them only partially fixed. §7 records
> the re-remediation that actually closes each row; §7 supersedes this
> table where they conflict.

| Finding | Status | Concrete change | Tests | Result |
|---|---|---|---|---|
| F1 (P1) activity ≠ completion | **fixed** | The topic-only exemption in `has_unverified_action_claim` was replaced by `_ongoing_claim_corroborated()`: exemption requires the clause to assert an imperfective/onset form of a corroborated topic (`_ONGOING_ACTION_STEMS`, `_ONGOING_ONSET_STEMS`); `_RESULT_CLAIM_STEMS` (kill/pickup/transfer/mode-change verbs) are never exempt regardless of evidence. Meaning-based (verb aspect × corroborated topic), not a forbidden-word list. | `test_f1_*` (3 tests incl. parametrized "Я убил врага/Я сразил врага/Я взял меч/Я переключил режим" through `process_reply` with combat evidence); updated `test_statement_scope_mixed_clauses` | rejected, `spoken is None`; corroborated ongoing gather keeps an accepted spoken form (`test_f1_corroborated_ongoing_gather_keeps_working_responses`) |
| F2 (P1) event identity/freshness | **fixed** | Identity chain: `ReactionEvent` fields now flow through `ReactionEngine.observe` requests (event_id, world_uid, session_epoch, companion_id, store_seq, observed_at_utc) → worker adds `capture_generation`/`captured_at_utc` → `Panel.game_event_decision/forward_game_event` validates identity against the current binding, validates the timestamp (documented `MAX_EVENT_AGE_S = 120 s`, `MAX_EVENT_FUTURE_SKEW_S = 10 s`, naive/unparseable → reject) and forwards the full identity into `/react` → `chasm_memory_a4` strict payload validation → `PersistentDialogue.validate_event` re-checks origin against the live verified snapshot BEFORE generation and again AFTER generation, before the answer can reach speech. `EventHistory.sync_identity` clears history on identity change even without a new event. New PTT invalidates queued reactions: `voice_hold` (recording_started → terminal stage, 30 s expiry) + `react_turn` suppression — an answer whose turn was superseded is neither displayed nor spoken (the existing worker turn/session/fresh fences keep it out of audio). An external digest age no longer substitutes for origin verification (`test_digest_age_does_not_validate_origin`). | `test_f2_engine_request_carries_full_identity_and_valid_timestamp`, `test_f2_valid_event_forwards_identity_into_react_payload`, `test_f2_admission_rejects_invalid_origin` (7 cases incl. previous-day event), `test_f2_incomplete_identity_rejected`, `test_f2_event_queued_before_ptt_never_produces_reply_or_speech`, `test_f2_ptt_hold_recovers_after_terminal_stages`, `test_f2_new_binding_invalidates_old_events`, `test_f2_child_*` (4), `test_digest_age_does_not_validate_origin` | all regressions in the task list (old event, foreign world/epoch/companion, reconnect with same audio worker, event queued before recording_started, session change during generation) produce no reply display and no speech |
| F3 (P2) health values | **fixed** | `_health_numbers_corroborated()`: every asserted number is bound to its semantic role — `N` must equal current health, `N из M` must match health AND max_health, `N%`/`N процентов` must match health/max within a 0.5 rounding tolerance; percentages outside 0..100, unbound extras, ambiguous multi-number and missing/invalid data stay unverified. max_health alone no longer validates a current-health claim. | `test_f3_rejects_mismatched_or_ambiguous_health_claims` (6), `test_f3_accepts_fully_validated_health_claims`, `test_f3_accepts_rounded_and_decimal_forms`, `test_f3_no_data_is_unknown_not_corroborated`, `test_f3_process_reply_matrix` | "У меня 100 здоровья" and "У меня 40 здоровья из 999" rejected; "У меня 40 из 100 здоровья" and "У меня 40% здоровья" accepted after full validation; decimal point/comma handled (clause splitter no longer splits inside decimals) |
| F4 (P2) uncertainty/question scope | **fixed** | `has_unverified_player_claim` rewritten clause-scoped with punctuation preserved: a clause is exempt only when it is itself interrogative (`?`, particle `ли`, or question-word initial) or carries an uncertainty marker; sentence-level skips removed. | `test_f4_rejects_independent_player_assertions` (4), `test_f4_preserves_questions_and_uncertainty` (5), `test_f4_second_sentence_still_guarded` | "Не знаю, где враг, но ты ранен" and "Ты ранен, нужна помощь?" rejected; "Ты ранен?", "Не знаю, ранен ли ты", "Я не вижу твоё состояние" accepted; "Ты не ранен" still requires corroboration |
| F5 (P2) pending_turn lifecycle | **fixed** | `Panel.send` no longer sets `pending_turn`. It now means unfinished generation: armed by `/react` send and by the child's `phase=thinking`; released by the matching `answer`, by `error`, `stopped`, `prompt` (input boundary — covers local commands that never answer) and by `reconnect()`. A stale react answer (F2 suppression) returns before display but the child's next `prompt`/`answer` re-arms/releases correctly, so reactions cannot be permanently blocked. | `test_f5_local_commands_never_block_reactions`, `test_f5_error_stopped_and_prompt_release_the_fence`, `test_f5_recovery_after_local_command_next_valid_event_admitted`, `test_f5_reconnect_clears_stale_fences` | `/speech off`, `/facts`, error and reconnect → memory ready → the next valid event is admitted; during a genuine player turn (mode busy / phase thinking) reactions are not forwarded |
| F6 (P2) perception vs flags | **fixed** | `_state_corroborated`: the "вижу" corroboration is removed entirely — `has_target`/`in_combat` prove their own facts only, never line of sight, location or surroundings; no authoritative visibility field exists in this contract. Sentence-wide keyword exemption eliminated together with that branch. Target-posession wording ("У меня есть цель / цель — X") is corroborated by `has_target=True` plus `_target_names_agree()` — every content word naming a creature must match the telemetry `target_name`, so unknown names stay unverified and values are never mixed. "Моя текущая цель — …" remains valid wording. | `test_f6_visual_claims_not_corroborated_by_combat_flags` (4, incl. "В бою я вижу деревню" mixed-clause case), `test_f6_verifiable_target_wording_preserved`, `test_f6_negated_target_still_matches_has_target_false` | "Я вижу врага за горой" rejected with has_target=True/in_combat=True; verifiable target wording preserved |

Test files updated for intentional contract changes:
`test_persona_speech_evidence.test_statement_scope_mixed_clauses` (old
assertion encoded the F1 bug), `test_event_reactions.view()` (fixtures now
emit current UTC stamps because the engine validates real-time freshness),
`test_chasm_dialogue.test_react_rides_event_digest_in_extra_context`
(`react()` requires the identity dict), `test_factual_a133`
(star-rule reference answers cite the catalog, not Bridge).

## 3. Catalog, game version, target contract, sources, limitations

- Installed game verified on this machine: **Valheim 1.0.31 (network version
  42)** — from the New profile BepInEx log (2026-11-27 run); game language is
  Russian (localization files #0–#12 loaded as 'Russian'; ObeliskRU 0.2.11 also
  active).
- Catalog: `MartinAI/martin_ai/creatures.py`, `CATALOG_VERSION =
  "creature-catalog-01"`. Entries (stable ID / prefab / EN / RU):
  - Meadows: boar/`Boar` (RU "Вепрь" — **not yet observed locally**),
    neck/`Neck` (RU "Никс" — **observed in game logs**),
    greyling/`Greyling` (RU "Грейлинг" — observed).
  - Black Forest: greydwarf/`Greydwarf` (RU "Грейдворф" — observed; raw token
    `$enemy_greydwarf` observed untranslated in a real /react payload),
    greydwarf_brute/`Greydwarf_Elite` (RU form not observed),
    greydwarf_shaman/`Greydwarf_Shaman` (RU "Грейдворф-шаман" — observed),
    troll/`Troll` (RU "Тролль" — not observed locally),
    skeleton/`Skeleton` (RU "Скелет" — observed).
  - Dungeon: ghost/`Ghost`, rancid_remains/`Skeleton_Poison` (both unobserved
    RU forms). Bear: `Bjorn` present in the installed build's species-map
    diagnostics; availability/star policy flagged `naturally_starred=None`
    and explicitly marked unverified — the bear is NOT declared supported for
    starred answers.
  - Each entry carries biomes, star-capability flags (never-starred list and
    near-center 0%-star radii per the Creature_stars source), a qualitative
    Russian threat description, exact alias set (EN, RU, `$enemy_*` tokens,
    species codes), source citation and the verified game version.
  - `ru_verified=False` fields are documentation-sourced, not observed on this
    machine; identification indexes them anyway, and the report states the
    boundary. Localization was NOT invented: only names observed in this
    install's logs are marked verified (including the surprising "Никс" for
    Neck, which A14's TTS transliteration "некк" did not match).
- Star rules implemented per §5: 0★ ×1/×1, 1★ ×2 health/+50% damage (x1.5),
  2★ ×3 health/×2 damage; wording keeps "150% = +50%"; multipliers described as
  standard rules, never as instance measurements; current health ≠ maximum
  health; world/multiplayer/mod modifiers are not attributed to stars.
  `stars_from_level()` accepts only an authoritative int 0..2; anything else
  (missing, negative, >2, bool, string) → explicit UNKNOWN, no clamping;
  a positive level on a never-starred species is a conflict → UNKNOWN.
- **Target contract inventory (actual, installed runtime)**: from the pinned
  parser `martin_ai/telemetry.py` and bridge source
  `src/Companions/Companion/CompanionTelemetry.cs`:
  `in_combat, hunt_mode, has_target, target_name, retreating, retreat_reason`
  (+ top-level `observed_at_utc`, `world_uid`, `session_epoch`,
  `companion_id`). There is **no** `target_instance_id`, `target_prefab_id`,
  `target_level`/`target_stars` in any deployed bridge generation on this
  machine. The A15 `a15_v1` perception block adds nearby observations
  (`id`, `species_code`, `visible`, `hostile`, `distance_m`, `dx/dz`) —
  including instance ids for surroundings — but not the *current target's*
  prefab/level; and this worktree's parser does not read perception.
- Consequences, explicitly marked rather than papered over:
  - **Live star identification is INCOMPLETE** (no authoritative star/level
    field). All star answers take the honest route "Количество звёзд мне не
    передано…". Tests still cover the 2★ verified wording via the renderer's
    injected `StarsInfo` so the path exists when a field arrives.
  - Species identification is by exact verified alias of `target_name` only;
    a name is data (the mixed "Грей dwarf" observed in EVENT-AUDIT-01 proves
    display names are unreliable), no fuzzy matching, no LLM guessing.
  - Instance hostility/attack state are UNKNOWN fields → `hostile_state()`
    keeps the three-way split (species tendency / instance hostility /
    current attack); a tamed boar can never be announced as an enemy.
- Proposed minimal Bridge substage (NOT applied — §6 boundary; requires
  separate agreement): in `MartinBridge` (`src/Companions` untouched), extend
  the existing `combat` telemetry with read-only fields
  `target_prefab_id` (`Utils.GetPrefabName(target)`), `target_instance_id`
  (`target.GetZDOID()`), `target_level` (`target.GetLevel()`),
  `observed_at_utc` reuse. Files: the telemetry read point
  `src/Companions/Companion/CompanionTelemetry.cs` (out of authorized scope —
  would need the OCRS owner's agreement) or, scope-compliant, the MartinBridge
  `PerceptionProbe`-style read-only capture. Verification: contract strings in
  the built DLL, `/v1/state` field check, level↔stars mapping test in-game
  before trusting numbers. Until then `stars_from_level` stays UNKNOWN-driven.

## 4. Commands, exit codes, counts

Interpreter used (audited one): `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe` (bare `python` on this machine is the WindowsApps stub). Working directory: `D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI`.

| Command | Exit | Result |
|---|---|---|
| `-m pytest -q -p no:cacheprovider` | 0 | **1909 passed** (baseline before this task: 1801 passed; +98 tests in the two new files, +10 parametrized cases from the five new factual intents entering the existing parametrized suites; 4 pre-existing tests updated for intentional contract changes; 0 failed, 0 skipped) |
| `-m ruff check martin_ai martin_live tests martin_integration` | 0 | All checks passed (baseline audit recorded 22 errors; the 21 E501 + 1 I001 are resolved) |
| `-m ruff format --check martin_ai martin_live tests martin_integration` | 0 | 127 files already formatted (baseline: 7 files would be reformatted) |
| `-m bandit -r martin_ai martin_live -q` | 0 | no findings |

Manual checks NOT performed in this session: live game, microphone PTT,
audible playback, real model generation, real Bridge HTTP. The unit/integration
tests above are headless with fake transports only. Live verification of the
acceptance-matrix row "manual verification in an isolated game profile" is
explicitly omitted here — **do not treat this report as live readiness**.

## 5. Launch and rollback

Launch (unchanged entry point): run `Start-A13.bat` in
`D:\Projects\Ai-character-A14-Persona` for the working A14 panel. To exercise
THIS worktree instead, the venv of MartinVoice can be pointed at it with
`PYTHONPATH=D:\Projects\MARTIN-CONTEXT-GROUNDING-01\MartinAI` using
`D:\Projects\Offline-Companions-Reborn\MartinVoice\.venv` — launch at most one
panel instance at a time (dual instances break the backend). No game-profile
installation is involved: no DLL was built or deployed by this task.

Rollback (corrected 2026-11-28 after AUDIT_CODEX_MIMO finding R8; the
previous wording here was WRONG and has been withdrawn):
- Operational rollback does not need source surgery: the working A14 install
  (`D:\Projects\Ai-character-A14-Persona`, launched via `Start-A13.bat`) was
  never touched by this task; using it simply ignores this worktree.
- A `git checkout <branch>` in this worktree does NOT undo the task: both
  branches share the working tree and the dirty diff follows it. Do not
  rely on a branch switch to roll back content.
- `git checkout -- <file>` was previously recommended here; it is destructive
  and withdrawn: it restores files to HEAD `6afad41`, discarding BOTH this
  task's edits AND the carried uncommitted CONTEXT-GROUNDING-01 work that
  the task was required to preserve. No pre-MiMo content snapshot of the
  dirty files was captured before this task started, so a selective reverse
  rollback of only MiMo's edits is NOT currently reproducible from the
  repository alone; it would require a reviewed selective patch.
- What makes a future selective rollback reproducible: the immutable
  per-file SHA-256 manifest of the current dirty state
  (`.ai-workflow/MANIFEST_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.json`).
  Preserve that manifest plus a full file copy before any rollback attempt;
  never use `reset`/`clean`. `results/`, `probe_contour.py`, recordings and
  configs are untouched originals and must not be deleted by any rollback.

## 6. Readiness boundaries

- Unit-test green does not replace live verification (see §4): speech, PTT
  timing, real Bridge payloads and warning cadence in a game session remain
  unverified in this session.
- Live star identification is incomplete by contract (no authoritative
  field); the code path is ready and tested via injection, but no real
  "2★" answer can occur until the agreed Bridge substage ships.
- Bear and two RU display names (Вепрь, Тролль, Гнилые останки, Призрак,
  громила) are documentation-level, not machine-observed; the catalog marks
  them `ru_verified=False`.
- Automatic warnings fire only for catalog-known species on target-name
  transitions, with a 25 s per-type cooldown plus the 12 s global interval;
  deduplication is per (session identity, target name) because no target
  instance id exists — two same-name instances cannot be distinguished yet.
- This implementer's report is not an approval. Independent review of Stage A
  (and of Stage B boundaries above) is the next required step.

## 7. Re-remediation of the independent audit (R1–R8), 2026-11-28

The independent Codex audit
(`.ai-workflow/AUDIT_CODEX_MIMO_CREATURE_IDENTIFICATION_2026-11-28.md`)
returned NOT READY: 3 HIGH/P1 and 5 MEDIUM/P2. The blanket "all six
findings fixed" claim of §2 above is WITHDRAWN for F2/F3/F4/F6 — the
residual cases R2–R6 proved those rows only partially fixed. Everything
below supersedes the §2 table where they conflict.

| Audit finding | Concrete change | Behavioral regression (actual reproduction of the audit case) | Result |
|---|---|---|---|
| R1 (HIGH) catalog unimportable in the pinned worker layout | `martin_live/event_reactions.py` loads the catalog through `_creatures()`: normal package import when available, otherwise a file-path load anchored at `__file__` (module registered in `sys.modules` before exec). The pinned runtime is not modified and package isolation is preserved. Worker reaction failures now emit a bounded `reaction_error` diagnostic (reason = exception class, throttled 60 s per reason) instead of vanishing in `except: return`; the panel writes it to the log. | `test_r1_catalog_usable_in_fresh_pinned_worker_process` — a real fresh subprocess runs the actual `voice_worker.bootstrap()` with `MARTIN_VOICE_RUNTIME=D:/Projects/Ai-character-A13-runtime-v3`, asserts `martin_ai` resolves inside the pinned runtime, `martin_ai.creatures` still raises `ModuleNotFoundError` there (isolation intact), then a baseline + Troll transition through `ExtendedEventDetector` yields `TARGET_ACQUIRED` and a `Neck` transition through `ReactionEngine` renders the deterministic line; `test_r1_reaction_failures_surface_bounded_diagnostics`; `test_r1_event_reactions_never_import_the_pinned_package_catalog` | FIXED — the audit's exact repro now succeeds (verified exit 0 and observed event/line output) |
| R2 (HIGH) capture_generation produced but never enforced | One cancellation/admission epoch owned by the audio worker, preserved end to end: the batch generation is read BEFORE detection (`on_state`), travels as `capture_generation`/`captured_at_utc` in every `game_event` frame, and is also announced on every worker epoch change (`capture_epoch` from bind/cancel/turn/mic_off; `recording_started` now carries the post-PTT epoch). The panel maintains `capture_floor` (monotonic within one audio process, re-primed at `worker_ready`) and rejects `generation < floor` as `stale_capture` — permanently, independent of `voice_hold`. Missing/invalid provenance fails closed. The payload forwards both fields plus a `correlation` token into `/react`; the child validates provenance sanity and its own monotonic floor per identity in `validate_event`. | `test_r2_stale_event_rejected_permanently_after_ptt_completes` (the audit repro: recording_started → terminal blocked route → old frame → `stale_capture`, then a current-epoch frame is admitted), `test_r2_missing_or_invalid_provenance_fails_closed` (missing, `-100`, string, bool, naive/garbage stamps), `test_r2_same_binding_reconnect_epoch_invalidates_old_captures`, `test_r2_capture_paths_notify_the_panel_of_new_epochs`, `test_r2_child_enforces_provenance_epoch_per_identity` | FIXED |
| R3 (HIGH) suppressed reaction could be spoken as the new turn | The correlation token (`correlation`, equal to `event_id`) rides the `/react` payload → child (`react`/`react_rendered`) → `RemoteSpeech.speak(answer, correlation)` → `speech_request` frame. The panel freezes `speech_turn` (the ORIGINATING turn) and `speech_correlation` when an answer is displayed; a suppressed answer or an error/stopped terminal sets the dead marker. `speech_request` validates the token against the frozen pair and stamps the speak control with the ORIGINATING turn — never with the mutable current `self.turn` — so obsolete text cannot acquire a newer turn's authorization (a superseded originating turn then fails the worker's `speech_valid` fence). Legacy uncorrelated producers keep working. | `test_r3_suppressed_answer_speech_is_not_forwarded` (audit interleaving: suppressed answer → its speech_request, correlated and uncorrelated → NO outgoing speak frame), `test_r3_accepted_speech_keeps_the_originating_turn_id` (outgoing speak carries `turn-1`, not `ptt-new`), `test_r3_foreign_correlation_token_is_dropped`, `test_r3_terminal_events_kill_pending_speech`, `test_r3_child_echoes_the_correlation_token` | FIXED |
| R4 (MED) health numbers without assertion semantics | `_health_numbers_corroborated` rewritten: negation/comparison wording (`не/нет/больше/меньше/более/менее/свыше/ниже/выше/около/примерно/почти`) is never corroborated; verification scope is the whole sentence so connected clauses keep subject/field scope; every number is role-bound (`N` current, `N из M`, `N%`/`N процентов`, `N максимального …` → max_health) and unbound or unequal values stay unverified. `has_unverified_state_claim` also detects number+health-word clauses without "у меня". | `test_r4_residual_health_assertions_reject` — all four audit texts (`не 40`, `больше 40`, `меньше 40`, `40 здоровья и 999 максимального здоровья`) through the complete `process_reply` pipeline; `test_r4_fully_supported_health_claims_still_accept` (originals), `test_r4_connected_correct_values_accept`; original F3 suite unchanged | FIXED |
| R5 (MED) player claims joined by "и" | `_PLAYER_CLAUSE_SPLIT` now splits coordinated assertions on ` и ` like on `но/а`; the uncertainty marker governs only its own clause. | `test_r5_coordinated_player_assertions_reject` — the three audit texts via `process_reply`; `test_r5_genuine_embedded_questions_preserved` keeps coordinated/embedded question shapes accepted; original F4 suite unchanged | FIXED |
| R6 (MED) positive-perception whitelist | `"вижу только"` removed from `safe_negative` in `has_unverified_state_claim`; restricting the scope of a positive perception claim no longer supplies missing evidence. | `test_r6_restrictive_positive_perception_is_still_a_claim` (audit example via `process_reply`), `test_r6_mixed_perception_clauses_reject`; original F6 suite unchanged | FIXED |
| R7 (MED) deterministic warning echoed after target loss | The child NEVER echoes producer text: `PersistentDialogue.react_rendered` regenerates the line via `describe_target` from its own fresh validated snapshot, requires `has_target=True` and the live `target_name` to match the event (and species id when present), and rechecks identity/age/target after the line exists (before display/speech). `RemoteSpeech.speak` rechecks the target once more immediately before speech (`target_warning_guard`); a lost/replaced target kills the line with `event_target_lost`/`event_target_mismatch` diagnostics. Same-name instances remain indistinguishable until authoritative ids exist (boundary kept, wording unchanged). | `test_r7_target_loss_invalidates_queued_warning`, `test_r7_replaced_target_invalidates_queued_warning` (Troll→Neck and Troll→Greyling), `test_r7_line_is_regenerated_from_fresh_state`, `test_r7_producer_text_is_never_echoed`, `test_r7_speech_proxy_rechecks_the_target_before_speaking` (speech-boundary drop) | FIXED |
| R8 (MED) rollback did not restore pre-task state | §5 rewritten above: destructive `git checkout -- <file>` recommendation withdrawn; branch-switch limitation stated; immutable per-file manifest added (`MANIFEST_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.json`) as the reproducible basis for any future selective rollback. No rollback command was executed. | documentation change; manifest recomputable | FIXED (as far as possible in this dirty tree; stated honestly) |

Contract changes tests were updated for: `game_frame()`/warning fixtures now
carry `capture_generation`/`captured_at_utc` (the real worker always attached
them; the audit found the GUI ignoring them); `/react` payloads now require
`capture_generation`/`captured_at_utc`/`correlation`; `dialogue.react()`
accepts `correlation`; `RemoteSpeech.speak()` accepts `correlation`.

Verification actually run after these changes (same interpreter and
directory as §4): pytest **1944 passed** (was 1909; +35 new R-regressions in
`tests/test_audit_reremediation_creature_identification.py`), `ruff check`
exit 0, `ruff format --check` 128 files already formatted, `bandit -q`
exit 0 with no findings; plus the fresh-process pinned-runtime reproduction
of R1 (exit 0, `TARGET_ACQUIRED` + rendered line observed).

## 8. Re-re-review remediation (S1/S2), 2026-11-28

> Correction (round 3, 2026-11-28): the S1 statement below that "the same
> secret filtering applies" to the approved deterministic path was
> INCORRECT — the helper ran `prepare_speech` without the raw
> `detect_sensitive`/`contains_known_secret` gates, and the surviving
> post-cleanup exact check could be defeated by markup transformation.
> That is audit finding T1; §9 records its closure. The §8 table row for
> S1 is kept for history and is superseded by §9.

The second Codex review
(`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.md`)
confirmed R1–R8 resolved in the reviewed cases but found NOT READY again:
S1 HIGH/P1 (a new speech regression created by the R4 guard) and S2
MEDIUM/P2 (a remaining subject/field defect in R4). Both are addressed
here; §7's statuses for R1/R2/R3/R5/R6/R7/R8 stand.

| Finding | Concrete change | Behavioral regression | Result |
|---|---|---|---|
| S1 (HIGH) correct factual health/star answers silently dropped before speech | The deterministic routes no longer rely on re-running the model-output guard. `persona_speech.approved_deterministic_result()` produces a turn-bound accepted outcome for exact rendered text (shared `prepare_speech`, same secret filtering, `spoken_for_display` honors it ONLY when the display matches exactly — no speech bypass for any other text). `_factual_answer` records it after `factual_queries.render`; `react_rendered` records it for the verified target warning. Generated model output still goes through `process_reply` with the validating facts and keeps rejecting unverified claims (probe: calling `process_reply(rendered_text)` directly WITHOUT the validating context still returns rejected — the guard was not weakened; approval is a property of the code path that produced the text). | `tests/test_audit_rerereview_creature_identification_s1_s2.py`: `test_s1_health_route_speech_survives`, `test_s1_star_rules_route_speech_survives`, `test_s1_target_stars_route_speech_survives`, `test_s1_target_species_route_unaffected` — all run the real chain ask()-routing → render → `RemoteSpeech.speak` on the genuine homes+fake-Engine harness and assert the OUTGOING `speech_request` content; `test_s1_generated_unverified_health_claim_still_rejected` — model output "У тролля 40 здоровья." on the same harness receives NO speech_request; `test_s1_approval_binds_exact_text_and_still_filters_secrets` | FIXED |
| S2 (MED) numeric equality confirmed the wrong health subject/field | `_health_numbers_corroborated` now first establishes the subject: only sentences whose `у …` possessors are exclusively Martin ("у меня") can be corroborated — "У тролля/противника/него 40 здоровья" and mixed-possessor sentences stay unverified (opponent/player health is not in this contract → UNKNOWN). Maximum-role recognition extended to "максимум N"/"N максимум(а)"; an unrecognized maximum wording next to a number is never validated as current health, and each role is checked against its own field. | `test_s2_wrong_subject_or_field_rejects` (5 texts incl. all three audit examples via `process_reply`), `test_s2_supported_martin_shapes_accept` (current, `40 из 100`, `40%`, `максимум 100`, connected current+maximum); the original R4 rejection set and F3 matrix still pass unchanged | FIXED |

Contract notes: no guard was removed; `process_reply` semantics for model
output are unchanged. The only behavioral delta for deterministic routes is
that their exact rendered text now carries an approved, turn-bound speech
outcome (previously `last_speech_result` stayed None and speech silently
dropped).

Verification actually run after these changes: pytest **1961 passed**
(+17 new S-regressions; all 1944 previous tests still pass, including the
35 R-regressions and the fresh-process R1 test without a skip), `ruff check`
exit 0, `ruff format --check` 129 files already formatted, `bandit -q` exit 0
with no findings. A direct probe of the three S1 factual routes through
`process_reply` (without the validating context) confirms the guard itself
still rejects them — approval lives in the code path, not in a weakened
guard; the S2 audit texts confirm as expected.

## 9. Round-3 audit remediation (T1/T2), 2026-11-28

The third Codex review
(`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_ROUND3_2026-11-28.md`,
verdict NOT READY, at the workflow's three-cycle limit; the user explicitly
authorized further remediation) found:

| Finding | Concrete change | Behavioral regression | Result |
|---|---|---|---|
| T1 (HIGH) approval path bypassed raw sensitive-content gates | `approved_deterministic_result` now runs `detect_sensitive(text)` and `contains_known_secret(text)` on the ORIGINAL rendered text BEFORE `prepare_speech`, returning the standard `REJECTED_SENSITIVE` non-spoken result with the safe notice ("Ответ не может быть показан."). Both deterministic consumers use it: `_factual_answer` returns the safe notice instead of the unfiltered original string, and `react_rendered` returns the safe notice and clears `target_warning_guard`. Rationale implemented as the audit specifies: dynamic Bridge strings are data subject to raw filtering; the post-cleanup exact check alone was defeatable by markup cleanup (underscore removal), so the gate moved before any transformation. The claim-guard exemption for validated deterministic content is preserved. | `tests/test_audit_rerereview_creature_identification_s1_s2.py`: `test_t1_sensitive_looking_dynamic_bridge_name_never_spoken` (audit repro 1: synthetic `api_key=REVIEW_ONLY_SYNTHETIC` as Bridge target_name through the real routing → renderer → `RemoteSpeech.speak`: safe-notice display, `rejected_sensitive`, zero outgoing `speech_request`), `test_t1_configured_secret_in_dynamic_name_filtered_before_cleanup` (audit repro 2: subprocess-local fake `OPENAI_API_KEY` value, asserted absent from all outgoing frames in BOTH raw and cleanup-mutated forms), `test_t1_approval_helper_gates_raw_before_transformation`, `test_t1_target_warning_route_uses_safe_notice` (second call site). A reviewer-style probe of the full chain independently reproduced: `answer='Ответ не может быть показан.'`, `decision=rejected_sensitive`, `speech_requests=[]`. | FIXED |
| T2 (MED) one Martin possessor corroborated another subject | The validator now checks EVERY health-assertion segment of the sentence: a segment carrying a number+health word with a non-Martin assertion verb (`имеет/имеют/имеется/получил*/получает/набрал*/набирает` — first-person forms excluded) and without its own "у меня" makes the whole claim unverified; connected statements WITHOUT a new subject (joined by "и") keep the shared Martin subject as required. | `test_t2_mixed_subject_sentences_reject` — both audit texts plus "враг получил 40 здоровья" through the complete `process_reply` pipeline; `test_t2_shared_subject_statements_preserved` — the required connected `У меня 40 здоровья и 100 максимального здоровья.` case and a first-person ongoing form remain accepted; all previous S2/R4 cases unchanged | PARTIAL — round-3 used a finite verb blacklist (default-allow); the cycle-4 audit showed unknown subject/verb shapes and verbless elliptical clauses still inherited Martin's snapshot. Completed by the default-deny subject gate in §10 |

Scope preserved: no previous gate was weakened; S1's factual-speech path
and all 1944 R/S regressions remain green.

Verification actually run after these changes: pytest **1970 passed**
(+9 new T-tests; 1961 previous tests still pass, including the fresh-process
R1 test without skip), `ruff check` exit 0, `ruff format` applied (129
files formatted), `bandit -q` exit 0 with no findings. New immutable
manifest for this snapshot: `MANIFEST_CREATURE_IDENTIFICATION_ROUND3_FIXES_2026-11-28.json`;
handoff: `HANDOFF_MIMO_CREATURE_IDENTIFICATION_ROUND3_FIXES_2026-11-28.md`.

Boundaries unchanged and restated: the three-cycle review limit was
reached at round 3; this round-4 remediation exists only because the user
explicitly authorized it. Live game/PTT/star acceptance still NOT
performed; no deployment or readiness claim is made. Review beyond this
point must remain an explicit user decision per the round-3 audit.


## 10. Cycle-4 audit remediation (T2 default-deny), 2026-11-28

The fourth Codex review
(`.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE4_2026-11-28.md`,
verdict NOT READY: T1 resolved, T2 open MEDIUM/P2) found the round-3 T2
remediation was still default-allow. The round-3 gate rejected a
health-assertion segment only when its verb matched a finite blacklist
(`имеет/имеют/имеется/получил*/получает/набрал*/набирает`-class); the
validator then fell back to the sentence-wide Martin possessor, so an
unknown subject/verb shape or a verbless elliptical clause inherited
Martin's snapshot. The audit's independent reproduction confirmed
`У меня 40 здоровья, противник сохранил 40 здоровья.` and
`У меня 40 здоровья, а тролль — тоже 40 здоровья.` were ACCEPTED and
produced an outgoing `speech_request` frame through the real
`PersistentDialogue.ask → generated-output guard → RemoteSpeech.speak`
chain. The audit directed a narrow supported-shape check (not blacklist
expansion) and a generated-reply-to-speech behavioral test.

| Finding | Concrete change | Behavioral regression | Result |
|---|---|---|---|
| T2 (MED) default-allow subject-shift blacklist | Removed `_HEALTH_SUBJECT_SHIFT` entirely. `_health_numbers_corroborated` now applies a DEFAULT-DENY subject gate: every segment of the sentence that carries a number AND a health word (`здоров`/`жизн`/`хп`) must either contain its own `у меня` possessor, or be a subjectless current/maximum/percentage continuation recognized by `_subjectless_health_continuation` — i.e. EVERY word in the segment is health role vocabulary (`здоров*`, `жизн*`, `максимальн*`/`максимум*`/`максимума*`, `процент*`, `из`, `хп`). Any other subject, verb, or modifier in such a segment rejects the whole sentence. Decimal/rounding handling, the connected `N … и M максимального …` form, the `N из M` pair, percentage binding, ambiguous-op rejection, and the whole-sentence numeric scope are unchanged. The possessor check (`у X` ⇒ X must be `меня`) and the finite numeric-field binding are preserved. | `tests/test_audit_cycle5_creature_identification_t2.py` (+19): `test_cycle5_unsupported_health_subject_rejects` (both audit repros plus unknown-verb `восстановил/теряет`, subjectless finite verb `получил`, the round-3 blacklist verbs, and the wrong-number continuation `999 максимального`) through `process_reply`; `test_cycle5_supported_martin_shapes_accept` (all S2 Martin shapes incl. decimals `39,5`/`40.5`, the required connected `100 максимального` form, the first-person non-numeric continuation, and a subjectless percentage continuation); `test_cycle5_generated_subject_shift_claim_produces_no_speech_frame` — the audit's exact chain repro (`противник сохранил 40 здоровья`) through the REAL `ask → guard → RemoteSpeech.speak`, asserting `rejected_unverified_claim`, `spoken is None`, and ZERO outgoing `speech_request` frames; `test_cycle5_continuation_parser_is_default_deny` — helper-level boundary. | FIXED |

Scope preserved: no previous gate was weakened; the round-3 T2 tests
(`test_t2_mixed_subject_sentences_reject`,
`test_t2_shared_subject_statements_preserved`) and all S1/S2/R regressions
remain green, and the T1 sensitive-content closure from §9 is untouched.

Verification actually run after these changes: pytest **1989 passed**
(1970 previous + 19 new cycle-5 tests; no skips on the fresh-process R1
test), `ruff check martin_ai martin_live tests martin_integration` exit 0,
`ruff format` left 130 files formatted, `bandit -r martin_ai martin_live -q`
exit 0 with no findings. The audit's five-row reproduction table now
resolves as: rows 1–2 rejected (unchanged), rows 3–4 (`противник сохранил`,
`а тролль — тоже`) now REJECTED (previously accepted), row 5 (`100
максимального здоровья`) still accepted. New immutable manifest for this
snapshot: `MANIFEST_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.json`;
handoff: `HANDOFF_MIMO_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.md`.

Boundaries unchanged and restated: this cycle-5 remediation exists only
because the user explicitly directed work on the cycle-4 audit, which is
beyond the default three-cycle limit. No live game, real Bridge HTTP,
microphone, audible playback, real model generation, paid API request, DLL
build or deployment was performed; no readiness claim is made. Live
species/star/PTT acceptance remains OUTSTANDING and is a separate matter
from this T2 code correction. Further review remains an explicit user
decision.
