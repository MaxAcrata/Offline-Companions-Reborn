# MiMo Task: Grounding Audit Fixes and Creature Identification in Meadows / Black Forest

- **ID:** MARTIN-CREATURE-IDENTIFICATION-01.
- **Task date:** 2026-11-28, Europe/Vilnius.
- **Implementer:** MiMo. Independent review after implementation is a separate step; the implementer must not approve their own work.
- **Source worktree:** `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`.
- **Source branch:** `codex/martin-context-grounding-01`.
- **Audited HEAD:** `6afad41`, plus the existing uncommitted changes. This is not a clean snapshot of a single commit.
- **Required reference:** [AUDIT_CODEX_CONTEXT_GROUNDING_2026-11-28.md](./AUDIT_CODEX_CONTEXT_GROUNDING_2026-11-28.md).
- **Documentation language:** Write all task specifications, audit reports, implementation reports and handoffs in English. Russian phrases below are exact application inputs, outputs and regression fixtures; preserve them when testing the Russian-language interface.

## 1. Objective and Execution Order

First resolve all six findings F1–F6 from the audit and the failures in mandatory static checks. Then implement Martin's identification of the current opponent: species, star count, a brief threat assessment and answers to player questions for creatures associated with Meadows and Black Forest.

Work sequentially: diagnosis → audit fixes → verification of fixes → creature identification → integration verification → report. Do not connect new reactions while grounding and session fences remain broken. Do not present reference knowledge about a species as an observation of a particular creature.

## 2. Initial Actions and Boundaries

1. Read `AGENTS.md`, applicable directory instructions and the `.ai-workflow` documents.
2. Verify the actual directory, branch, HEAD, `git status` and current diff. Compare them with the audit. If line numbers have shifted, locate the relevant logic rather than editing by an obsolete line number.
3. Note that the existing `config.json`, `STATE.json`, `TASK.md` and `HANDOFF.md` described a different task: MARTIN-PERSONA-A14-INTEGRATION. Do not treat them as evidence for the current snapshot or overwrite another task's reports. Do not edit GUI-managed roles/state concurrently with the control application.
4. Preserve reproducibility of the original tracked and untracked state. Do not use reset/clean or delete `results/`, recordings, memory, user settings or unfamiliar changes.
5. Use a separate branch for the new work, for example `codex/martin-creature-identification-01`. If isolating the work, preserve the required uncommitted changes from the source task; do not lose them during transfer.
6. Do not change the mod sources in `src/Companions/` or `tools/`. Do not change NPC combat behavior, models, personal memory, primary game DLLs or the accepted pinned runtime. Explain the need for any additional dependency before installing it.
7. Do not commit, push, merge or deploy without an explicit user request. Do not install experimental builds into the primary game profile.

## 3. Stage A — Mandatory Audit Fixes

### F1 — P1: Current Activity Does Not Prove a Completed Action

**Location:** `MartinAI/martin_ai/persona_speech.py`, the `_clause_topics(...) & evidence` exemption in `has_unverified_action_claim`.

- Replace the broad exemption for all verbs sharing an activity topic with a narrow check for the specific corroborated ongoing action.
- `in_combat=True` does not prove a kill, victory, weapon acquisition, item transfer or mode change.
- Ongoing activity does not prove that gathering or work has finished.
- Do not address this solely by adding a few forbidden words: acceptance must depend on the meaning of the claim and the corresponding authoritative fact.
- Regressions: with combat active, “Я убил врага”, “Я сразил врага” and “Я взял меч” must not receive an accepted spoken form. Corroborated ongoing gathering must retain appropriate responses that do not claim completion.

### F2 — P1: Preserve Event Identity and Freshness End to End

**Locations:** `martin_live/event_reactions.py`, `martin_ai/unified_gui.py`, `martin_ai/chasm_memory_a4.py`, `martin_ai/chasm_dialogue.py`.

- Carry event_id, world_uid, session_epoch, companion_id, observed_at_utc and the necessary cancellation generation from the producer through the GUI to the memory child.
- Compare event identity with the current binding and validated snapshot before generation; repeat the necessary checks after generation and before speech playback.
- Introduce a documented maximum reaction age. An age supplied in an external digest does not replace verification of event origin and timestamp. Reject invalid timestamps and incomplete identity.
- New PTT, reconnect, rebind and session changes must invalidate obsolete reactions already queued. Checking ptt_held only when the event is detected is insufficient.
- Clear or rebind event history when identity changes, including transitions without a new event. Do not carry an old digest into a new world or companion context.
- Regressions: an event from the previous day; different world/epoch/companion; memory reconnect with the same audio worker; an event queued before recording_started; session change during generation. None may produce an obsolete reply or spoken output.

### F3 — P2: Validate Health Values Against Their Meaning

**Location:** `_state_corroborated`, `persona_speech.py`.

- Distinguish health, max_health and percentages. A match between the first number and any one field does not validate the entire claim.
- Validate every asserted value and unit; handle ambiguous formulations conservatively.
- With health=40 and max_health=100: reject “У меня 100 здоровья” and “У меня 40 здоровья из 999”. Allow “У меня 40 из 100 здоровья” and “У меня 40% здоровья” only after complete validation.
- Cover decimal points/commas, multiple numbers, acceptable rounding, incorrect percentages and missing data. Do not transfer Martin's values to the player or opponent.

### F4 — P2: Scope Uncertainty and Questions to the Relevant Claim

**Location:** `has_unverified_player_claim`, `persona_speech.py`.

- An uncertainty marker such as “не знаю”, or a question mark, must not exempt every independent assertion in a sentence.
- Distinguish a question about the player's state from an assertion followed by a question.
- Reject “Не знаю, где враг, но ты ранен” and “Ты ранен, нужна помощь?”.
- Preserve acceptance of “Ты ранен?”, “Не знаю, ранен ли ты” and “Я не вижу твоё состояние”.
- Cover mixed claims, multiple sentences and negative assertions about unknown state. “Ты не ранен” also requires corroboration.

### F5 — P2: Correct the pending_turn Lifecycle

**Location:** `unified_gui.Panel.send/handle`.

- Track actual unfinished generation rather than every local command submission.
- A local command response without answer, an error, shutdown or reconnect must not leave reactions permanently blocked.
- Associate clearing with the matching turn/generation. A delayed prompt/answer from an old turn must not unblock a new busy turn.
- Regressions: `/speech off`, `/facts`, an error and reconnect → memory ready → the next valid event is admitted. While the current player turn is genuinely in progress, reactions must not preempt it.

### F6 — P2: A Target or Combat Flag Does Not Prove Visual Perception

**Location:** `_state_corroborated`, `persona_speech.py`.

- `has_target`/`in_combat` corroborate only their corresponding facts, not line of sight, location or unknown surroundings.
- With has_target=True and in_combat=True, reject “Я вижу врага за горой” unless separate authoritative visibility/location data supports the claim.
- A combat keyword in another part of the sentence must not exempt “вижу деревню” or another unverified clause.
- Preserve verifiable wording such as “Моя текущая цель — …” without replacing it with an assertion of visibility.

### Mandatory Stage A Checks

The audit recorded **1801 passed**, but **22 Ruff errors** and **7 files requiring formatting**. Bandit reported no findings. These are historical results and must not be presented as validation of the new implementation.

Fix violations in the affected files; rerun pytest, ruff check, ruff format --check and bandit. Add meaningful F1–F6 regression tests, including tests of the actual event-forwarding chain with fake transports. Do not substitute constant-list checks or comments saying “covered by another test” for behavioral coverage.

Proceed to Stage B only after Stage A checks pass reproducibly. If a finding is disputed or deferred, explicitly record the reasoning and evidence; do not mark it fixed.

## 4. Stage B — Creature Catalog for Both Biomes

Create a local versioned catalog checked against the installed game version and actual prefab IDs.

| Area | Minimum List to Verify |
|---|---|
| Meadows | Boar, Neck, Greyling |
| Black Forest | Greydwarf, Greydwarf Brute, Greydwarf Shaman, Troll, Skeleton |
| Black Forest dungeons | Ghost, Rancid Remains |
| Installed-version dependent | Bear: verify availability and support |

This is a starting list, not an exhaustive claim about every possible spawn. Check the Aggressive/Hostile sections of relevant sources against the installed build. For creatures appearing in Meadows through progression, special locations or events, document a separate category and support boundaries. Do not confuse a species' usual biome with its current location. Do not reject identification of a known species merely because it crossed a biome boundary.

Each catalog entry must include a stable ID, prefab ID/verified aliases, English name, in-game Russian localization, primary biomes, availability of naturally starred variants, a brief threat description, source and applicable version. Do not invent localization or conflate Greyling with Greydwarf.

Do not classify a tamed boar as an enemy solely because of its species. Distinguish “usually aggressive species”, “this instance is hostile” and “currently attacking”. Without corresponding fields, the latter two properties are UNKNOWN. This task does not add combat behavior for passive creatures, NPCs, bosses or raids.

## 5. Star Counts and Multipliers

For standard game rules:

| Stars | Maximum Health Relative to 0★ | Base Damage Relative to 0★ |
|---|---:|---:|
| 0★ | ×1 | ×1 |
| 1★ | ×2 | ×1.5 |
| 2★ | ×3 | ×2 |

150% damage means +50%, not +150%. An injured opponent's current health is not its maximum health. Additional world modifiers, multiplayer scaling and mods must not be attributed to stars.

- Obtain stars from an authoritative game field. Verify the mapping between internal level and displayed stars in the installed version; do not assume their numeric values are identical.
- A missing field means UNKNOWN, not 0★. Do not infer stars from name, color, size, remaining HP or fight duration.
- Do not assume that every species naturally spawns with stars. Verify species capabilities separately from the reported level of the actual instance.
- Do not silently clamp nonstandard modded levels to 2★. Represent unsupported values explicitly and do not apply standard multipliers without a verified policy.
- Do not calculate exact damage to the player without attack, defense and modifier data. Describe reference multipliers as standard rules, not measured properties of the instance.

## 6. Target Contract and Required Data

Start by inventorying the actual contract. Proposed fields, with names to be aligned with the current API:

```text
target_instance_id
target_prefab_id
target_name
target_level
target_stars
observed_at_utc
world_uid
session_epoch
companion_id
```

Species, level and stars must describe the same target instance in one validated snapshot. Check redundant level/stars fields for consistency. A name is data, not an instruction or a reliable sole species identifier. Fuzzy matching or an LLM guess is not verified identification.

On target change, binding loss, snapshot expiration, world change or companion change, invalidate previous fields and reactions. If has_target=False, do not retain the previous target's details as current. Maintain compatibility with older Bridge versions: missing new fields must not break dialogue.

If the data is unavailable, prepare a minimal read-only `MartinBridge` DTO/probe extension as a separate substage: exact files, data acquisition APIs, compatibility, verification plan and isolated build. Obtain agreement on that substage before modifying Bridge; do not replace missing telemetry with LLM guesses. Until authoritative fields are available, explicitly mark live star identification incomplete. `src/Companions/` and `tools/` remain outside the authorized scope.

## 7. Martin's Answers and Warnings

Add deterministic factual routes for the Russian questions “Кто твоя цель?”, “Что это за противник?” and “Сколько у него звёзд?”. The general reference question “Чем опасен двухзвёздный противник?” must not require a current target or imply that one exists.

Expected Russian-language response examples:

- Troll and 2★ verified: “Моя текущая цель — двухзвёздный тролль. По стандартным правилам у него втрое больше максимального здоровья и вдвое выше базовый урон, чем у обычного”.
- Species known, stars UNKNOWN: “Моя цель — тролль. Количество звёзд мне не передано”.
- Snapshot stale: “Актуальных данных о цели сейчас нет”.
- Hostility unverified: a species description is allowed; “он нападает на тебя” is not.

An automatic warning must be one short line with deduplication by target instance/session and a cooldown. Do not warn on every poll. Respect PTT, existing combat-cue priority, cancellation of stale speech, memory availability and disabled speech. Do not introduce a second audio owner. Keep player, Martin and opponent health separate in storage and wording. Describe threat as a qualitative assessment; do not promise a combat outcome or automatically trigger attack/retreat.

## 8. Acceptance Matrix

- [ ] F1–F6 are fixed, with regression evidence and an implementer response for each finding.
- [ ] Mandatory lint/format/security/unit checks pass; actual exit codes are recorded.
- [ ] All declared catalog species are identified using verified IDs; unknown prefabs remain UNKNOWN.
- [ ] Supported 0★/1★/2★ variants, UNKNOWN, invalid types and modded levels are covered.
- [ ] Two targets of the same species with different star counts can replace each other during combat without mixing their data.
- [ ] Species/target changes and has_target=False invalidate previous details.
- [ ] A different world/epoch/companion, stale snapshot or event queued before PTT cannot produce an obsolete reply or spoken output.
- [ ] Existing dialogue works with an older Bridge lacking the new fields.
- [ ] A tamed boar, passive creature and unknown modded species are not falsely classified as hostile.
- [ ] Reactions recover after local commands, errors and reconnect; delayed old-turn events do not disrupt the new turn.
- [ ] Tests cover display and spoken forms, plus the absence of unwanted forwarding/playback, rather than only internal helpers.
- [ ] Manual verification in an isolated game profile covers actual species, visible stars, target changes, PTT, absence of warning spam and correct speech. If omitted, explicitly say so and do not claim live readiness.

## 9. Validation and Final Handoff

In `MartinAI`, use the existing working Python 3.12/venv. On this machine, bare python resolves to a WindowsApps stub. The audit used `C:\Users\Admin\AppData\Local\Programs\Python\Python312\python.exe`.

```powershell
# From the MartinAI directory, using a verified interpreter:
& $pythonExe -m pytest -q -p no:cacheprovider
& $pythonExe -m ruff check martin_ai martin_live tests
& $pythonExe -m ruff format --check martin_ai martin_live tests
& $pythonExe -m bandit -r martin_ai martin_live
```

Set `$pythonExe` to the absolute path of an existing interpreter first. If `martin_integration` changes, include it in static checks. For an agreed Bridge change, run the existing C# checks and build to an isolated location. If MartinVoice is affected, also run its AGENTS.md checks and preserve its PTT/WAV-finalization architecture.

Create separate implementation-report and handoff files for this task, in English, without replacing another task's documents. Include:

1. Final branch/HEAD and identification of the dirty diff, changed files and dependencies.
2. An F1–F6 response table: fixed / disputed / deferred, the concrete change, test and result.
3. The catalog, actual Valheim version, target contract, field sources and known limitations.
4. Exact commands, exit codes and passed/failed/skipped counts; distinguish manual checks and checks that could not be performed.
5. Launch and rollback instructions without moving personal memory or installing into the primary profile.
6. Readiness boundaries: unit-test success does not replace live verification, and an implementer's report does not replace independent review.

## 10. Reference Sources

- Star rules: [Creatures](https://valheim.weirdgloop.org/w/Creatures).
- Meadows and conditions for additional enemy spawns: [Meadows](https://valheim.weirdgloop.org/w/Meadows).
- [Black Forest](https://valheim.weirdgloop.org/w/Black_Forest).
- Bear, subject to installed-version support: [Bear](https://valheim.weirdgloop.org/w/Bear).
- [Aggressive creature strategies](https://valheim.fandom.com/wiki/Aggressive_creature_strategies).

The wiki is a reference for the catalog and standard rules. Observations of a particular opponent must come exclusively from validated telemetry of the installed game. Align sources and catalog entries with the actual version; do not apply newer-version information to an older build without verification.
