# MiMo task — Perception groups and factual enemy answers

Date: 2026-11-29 (Europe/Vilnius).
Task ID: MARTIN-PERCEPTION-GROUPS-01.
Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
Implementer: MiMo. Independent reviewer: Codex; implementation is not self-approved.
Documentation language: English. Russian is used only for product wording and test fixtures.

## 1. User live feedback and acceptance status

The user reports the following after the PERCEPTION-AUDIO REV3 review:

- Headset identified by the user as "Montif 2": audio is not ideal and residual echo remains, but is acceptable for now. Record **provisional user acceptance with known residual echo**, not FIXED or clean-audio acceptance. Audio correction is not the implementation scope of this follow-up.
- Pre-attack detection and the first warning work in the user's game session.
- Constant repetition is not reported, but occasional repetition remains. Its timing/cause was not captured; do not claim a reproduced duplicate without evidence.
- When asked during combat, Martin can answer: `В текущем снимке нет подтверждённых врагов вокруг.` This conflicts with the user's visible enemy situation and needs investigation of the actual answer path and runtime data.
- A second enemy of the same species is not represented to the user: Martin speaks about only one. The user explicitly requests plural wording when more than one same-species enemy is confirmed.

These are user observations, not captured endpoint/DLL identities or proof that the collector exports every instance. Verify the running configuration before assigning the cause.

Baseline review: `AUDIT_CODEX_PERCEPTION_AUDIO_01_REV3_2026-11-29.md`. Its source findings were closed; live acceptance and T2 were separate. This is a new requested behavior/factual-answer correction, not a reset of the previous task's review count or a waiver of T2. The user's provisional audio acceptance supersedes requiring complete echo elimination before this investigation.

## 2. Source evidence already inspected

- `MartinAI/martin_live/perception.py`: enemy_warning_text currently takes only species_code and returns the singular form `Вижу врага "<вид>"`. Its text cannot communicate a group count.
- `MartinAI/martin_ai/chasm_text.py`: the validated perception_enemies addendum contains id/species_code/distance_m, is outside the LLM CURRENT_SNAPSHOT, and is documented for deterministic warning revalidation.
- `MartinAI/martin_ai/factual_queries.py`: the enemies answer still says the Bridge does not provide surrounding creatures; target-related answers use a separate combat-target path.
- Automatic ENEMY_SPOTTED remains gated by authoritative in_combat=False. That gate must NOT suppress factual answers to an explicit player question during combat.

These establish a source integration gap. They do not establish which path generated the user's exact quoted sentence or prove that two runtime observations were received. Trace both before changing behavior.

## 3. Scope and required behavior

### A. Diagnose the actual runtime path

Record effective launcher/config path, endpoint, loaded Bridge DLL hash/capability and bound world/session/companion identity. Never print tokens or private memory. The launchers default to the Bridge config under profile New; do not assume a different game profile automatically isolates the endpoint.

Capture sanitized evidence for one and two simultaneous same-species enemies, before and during combat: observation IDs, canonical species, alive/hostile/visible flags, distances, scan status/truncation, timestamps, event/admission/resolution IDs, and the factual-answer intent selected. Determine whether the missing second enemy originates in collection, validation, event policy, group rendering, revalidation or speech delivery.

For occasional repeat warnings, distinguish proven loss/reacquisition, new instance, severity change and retry from an actual duplicate delivery. Preserve the confirmed fresh-instance semantics and runtime-scoped IDs.

### B. Build one validated enemy view shared by warnings and factual answers

Use fresh provenance-validated perception data, existing strict hostility/visibility/alive checks and the declared policy radius. Count distinct instance IDs, not observation rows or species names. Canonicalize species through the existing exact catalog mapping.

Preserve available / partial / unavailable / unsupported distinctions. An empty list must not erase whether data was unavailable, stale, foreign or truncated. Partial scans prove a lower bound; never infer all-clear or absence from omitted instances. Counts describe confirmed visible enemies within the stated observation scope, not every enemy in the world.

Keep unknown/modded species and missing fields UNKNOWN. Preserve correct raw-level normalization and health validation; neither stars nor Martin's HP may be invented or reassigned to enemies. Expanding spoken star descriptions or combat-chance calculation is outside this task.

### C. Aggregate same-species warnings and use plural wording

When two or more distinct confirmed enemies of one species are currently in scope, produce one short deterministic group warning with grammatical plural/count wording. Examples, when supported by fresh observations:

- one troll: `Вижу тролля.`
- two trolls: `Вижу двух троллей.`
- three trolls: `Вижу трёх троллей.`
- incomplete coverage with two observed trolls: `Вижу как минимум двух троллей.`

Use explicit catalog forms or a small deterministic grammar helper; do not ask the LLM to infer Russian inflection or count. No distance is required in spoken warnings.

If a second troll becomes confirmed while the first remains present, update the group warning once. Same-species identity must not hide the new instance. Continuous unchanged membership must stay silent; departures alone must not create repetitive warnings. Handle multiple species without parallel speech owners or a flood of lines. Specify aggregation/coalescing timing and bounded pending behavior in the report.

Preserve per-instance provenance inside a group event. On the child's fresh-state and final speech-boundary checks, validate the claimed group/count against current evidence: regenerate a supported smaller group or discard/release the obsolete claim. Never say two if only one remains confirmed. Preserve the lower-bound wording for partial coverage.

### D. Correct explicit questions about nearby enemies, including during combat

Route the existing enemies intent and ordinary equivalent questions through the same validated enemy view using a deterministic grounded answer. Examples: `Кто рядом?`, `Какие враги рядом?`, `Сколько врагов рядом?` in the appropriate enemy-query context; avoid accidentally intercepting unrelated questions about players or friendly companions.

A current positive observation must be usable for an explicit answer even when in_combat=True. Keep the automatic warning gate unchanged unless separately justified and authorized.

- Two confirmed trolls: answer with the supported plural count.
- Partial coverage: state the confirmed lower bound.
- Perception unavailable/stale/foreign: say current surrounding-enemy data is unavailable; do not present it as an observed empty scene.
- A valid complete scan with no qualifying observations: say none are currently confirmed within the observation scope, without implying world-wide safety.
- Combat target only, surrounding perception unavailable: distinguish the known current target from unknown surrounding enemies; do not count it as an extra instance or assert proven hostility merely from species/has_target.

Remove the unconditional obsolete statement that Bridge never supplies surrounding creatures when a compatible current perception block is available. The user's quoted denial must not occur when current validated positive observations support an answer. Keep optional free dialogue UNKNOWN-first; do not broadly whitelist generated perception claims or weaken output-guard rules.

### E. Preserve the reviewed delivery contract

Keep correlated reaction ownership across its own turn, exact generation matching for ack/nack/release, typed admission release without spending the genuine-failure budget, bounded failure/timeouts, and exactly-once pacing at the documented boundary. Define what an acknowledged group event marks delivered for its member instances; an added instance must remain eligible without resending the unchanged group every poll.

Retain fresh-state revalidation, capture epochs, PTT/rebind/world-change cancellation, deterministic text regeneration, the single audio owner, raw sensitive-content checks and compact health wording `Здоровье 98 из 98`. Keep T2 OPEN. Do not introduce a second announcer or relax guards to make group text pass.

## 4. Regressions and verification

Add meaningful end-to-end cases through the existing full-protocol harness, including actual turn/speak/resolution frames:

1. One enemy, two simultaneous same-species IDs, and sequential addition of a second ID.
2. Duplicate observation rows do not inflate counts; unchanged group stays silent across repeated fresh samples.
3. Group count shrinks between event creation, child rendering and speech; no unsupported count is dispatched.
4. Multiple species; partial/truncated omissions do not prove group loss or exact global counts.
5. Explicit enemy questions during combat with positive data; unavailable vs fresh-empty data; target-only fallback without double counting.
6. Busy GUI/PTT release, failed send, cancellation, malformed provenance and genuine bounded failure with group membership.
7. Neutral/tamed/unknown instances and cross-world/stale data cannot become grounded enemy groups.

Run full pytest, Ruff check, Ruff format --check and Bandit for the established roots. If collector changes are demonstrably necessary, explain the cause/scope and run relevant C# checks; do not modify protected mod areas or deploy to a game profile without authorization.

Manual acceptance after reviewed changes: one troll warning; a second troll entering yields one plural update; the unchanged group stays quiet; an explicit question during combat reports current supported enemies; PTT interrupts safely. Record residual echo independently without declaring it solved by perception work.

## 5. Deliverables and boundaries

- English implementation report with actual runtime evidence or explicit evidence limits, root cause by pipeline stage, design/pacing decisions and a change -> regression -> result table.
- Separate English handoff and immutable manifest of the complete effective changed-source/test/report set, including carried dirty dependencies and staged artifacts if relevant.
- Status table separating grouping, factual answers, occasional-repeat investigation, provisional audio acceptance with residual echo, and carried T2.
- Preserve all prior artifacts and dirty work. Use an isolated direction branch/worktree according to the existing workflow; do not reset or clean the current tree to create it. No commit/push, dependencies, deployment, system-audio changes or memory migration without the applicable explicit authorization.
- Independent review before presenting this implementation as accepted. Do not self-approve or claim user gameplay acceptance from unit tests.