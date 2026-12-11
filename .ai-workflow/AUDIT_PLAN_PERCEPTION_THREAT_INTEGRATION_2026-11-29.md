# Plan Audit — Perception, Threat Assessment and Creature Identification Integration

Date: 2026-11-29 (Europe/Vilnius).
Verdict: **NOT READY for implementation as written. The layered direction is sound; use the corrected hybrid described below.**

This is a design/source audit of the proposed plan and integration options. It is not a new acceptance audit of the latest Creature Identification fix, an implementation, a merge or authorization to deploy.

## 1. Recommendation

Use **one versioned Perception contract, deterministic Python assessment and deterministic initial warnings**, combining selected A15 components with the manifest-pinned Creature Identification code. Add optional LLM wording only after claim-level evidence validation exists. Do not globally relax the output guard based on a recent event type.

The catalog and grounding/speech/cancellation fixes from Creature Identification are useful dependencies. The A15 collector, perception validator and delivery-acknowledgement design are useful donors. Neither a whole-worktree merge nor a second independent announcement loop is recommended.

## 2. Verified Source State

### Creature Identification

Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`, branch `codex/martin-creature-identification-01`, HEAD `6afad4108b1e191520558cf19b99f4926739dd7b` plus dirty files.

A newer snapshot exists than the cycle-4 snapshot previously audited:

- [Latest handoff](./HANDOFF_MIMO_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.md).
- [Latest manifest](./MANIFEST_CREATURE_IDENTIFICATION_CYCLE4_FIXES_2026-11-29.json).
- Latest manifest: **40 entries**, all file hashes and byte sizes matched.
- Python tree: **130 files**, fingerprint **0b9fe15a33739170227daaf58cfa870cd5962a40800f80aad59bd8807a868c25**, matched.

The latest handoff describes a new default-deny T2 fix. Hash equality proves snapshot identity, not correctness or independent acceptance of that fix. This plan audit does not promote the latest implementation report's test claims to independently reproduced results. Independently close the outstanding grounding acceptance before using the snapshot as an accepted integration baseline.

Older manifests identify older snapshots. Do not apply their expected hashes to today's changed files, and do not treat a manifest as source code or a patch. It must accompany actual source copies or a reproducible commit-plus-diff bundle, including untracked files.

### A15 backend

Worktree: `D:/Projects/Offline-Companions-Reborn/A15-PERCEPTION`, branch `codex/a15-perception-backend`, HEAD `52ee388176622ee564c5b5f846286e08005a897c`, with tracked modifications and an untracked `MartinBridge/PerceptionProbe.cs`.

Verified current code:

- PerceptionProbe inherits **50 m** radius from PerceptionValues, not the plan's assumed 30 m.
- Maximum **16 observations**; **2 ms is a soft collection budget**, checked between character iterations, not a guaranteed total cost ceiling.
- Collection walks Character.GetAllCharacters, excludes self/player/dead objects, and can truncate before reaching every relevant character.
- Distance is horizontal, computed from dx/dz; it is not automatically a 3D combat distance.
- Existing observation fields are id, species_code, alive, visible, hostile, distance_m, dx and dz. They do not include raw level, stars, health, max_health or alerted.
- The current C# health source already advertises **both** repeat_cancel_v1 and a15_v1. This coexistence is verified in source, not in a currently installed DLL.
- a15_v1 already has an identity/freshness envelope: observer_companion_id, world_uid, session_epoch, observed_at_utc, status, truncated, scan_radius_m and method.

MHR_Mover.CanSee is a Physics.Linecast between endpoints offset by 1.6 m, using a selected layer mask. The collector explicitly describes geometric LOS, **not FOV, lighting/night detection or an actual AI noticed-target state**. A camera rotation is not itself a visibility transition under this method.

Existing IDs use a companion prefix plus Unity GetInstanceID. They identify loaded instances within the applicable runtime context; they are not demonstrated durable IDs across unload/reload/process restart.

The donor is not automatically a clean green component: its current TransportTests expects SpeciesCode("Deer") == "unknown", while current PerceptionValues returns "deer". This static source/assertion mismatch must be reconciled before citing the old backend test count as evidence for a new build. No C# tests/build were run in this audit.

### A15 Python

`D:/Projects/Ai-character-A15-danger`, branch `codex/a15-danger-context`, HEAD `2e01acbe728284dd9e2d2fd75655d5be293e0053`, also contains significant dirty/untracked implementation files.

Already present:

- optional_perception validates identity, short freshness bounds, size limits, fields and partial/unavailable status.
- danger_auto.AutoAnnouncer has pending revalidation, an announcement ID, cancellation/retry handling and cooldown set only after acknowledged delivery.
- meadows_report distinguishes partial lower-bound counts from complete scans. Its visible-supported-creature counter is not itself an enemy filter: it includes visible supported species without requiring hostile=True. Do not reuse that counter unchanged as the count of hostile enemies.

The old documentation contains some historical live evidence for a boar query. It does not establish current multi-species/star/risk/cancellation acceptance for this proposed integration.

## 3. Prioritized Findings in the Proposed Plan

### P1 — A Recent Event Type Must Not Authorize Arbitrary Claims

The proposed ten-second COMBAT_ENDED/ENEMY_SPOTTED whitelist recreates the guard failures already audited. An encounter ending does not prove that Martin killed anything; seeing one creature does not prove every creature or location mentioned by an LLM. Event history is evidence with identity and scope, not global permission to use action verbs.

Use typed evidence: the exact observed instance, event, timestamp, observer/session and supported predicate. Permit a sighting claim only for the corresponding fresh perception evidence. Permit a kill/credit claim only when an authoritative death/attribution source supplies it. A template rendered from validated facts may use the existing approved deterministic speech path, including raw sensitive-content filtering. Free LLM text must not receive that approval automatically.

The current Creature Identification implementation already keeps unverified/incomplete rejections per turn and quarantines only sensitive generated content. Removing scene quarantine for ordinary stop-word hits is therefore not a missing feature in that snapshot. Preserve the sensitive-content boundary.

### P1 — COMBAT_ENDED Does Not Prove Victory or Kill Count

The planned example “Побеждено врагов: 3” has no supporting source in the proposed schema. Ending combat may mean disengagement, escape, loss of target or an observation gap. A creature disappearing from a scan may have left the radius, become occluded, unloaded or been omitted by a partial scan. Even a confirmed death does not establish Martin's kill credit.

The existing Creature Identification wrapper already emits COMBAT_ENDED from the pinned encounter-state machine; do not add a second emitter or modify the pinned detector merely because it emits only starts itself. Explicitly handle trust gaps/interrupted encounters so reconnection cannot be treated as victory.

Store measured encounter observations separately: start/end timestamps, observed distinct instance IDs, completeness, HP at start/end and whether observation was interrupted. Keep kills and outcome UNKNOWN unless independently proven. No authoritative death/credit input means no generated kill total.

### P1 — The Proposed Formula Is Not a Battle-Outcome Estimate

The multiplier `1 + 0.5 * (raw_level - 1)` is consistent with the stated standard 1/2/3 raw-level damage multipliers. The problem is the claim made from the score, not that arithmetic.

`sum(current_enemy_hp * star_damage_multiplier) / martin_current_hp` omits species base attack damage, attack frequency/type/range, resistances, armor/blocking, stamina, crowd pressure and terrain. By construction, different species with identical health/level receive identical scores despite potentially different attacks. The score also falls tenfold when a creature's HP falls from 100 to 10, even though the schema gives no basis for a tenfold reduction in its next attack's danger. Martin at 50/50 HP and 50/200 HP has the same denominator, despite very different health fractions.

No thresholds, calibration set or confidence rules are specified. “Справлюсь без проблем” is a victory guarantee unsupported by a heuristic. Deterministic computation alone does not make a prediction an observed fact.

Reframe the result as a **versioned qualitative threat assessment**, with reasons and data completeness. Do not publish win probabilities or guaranteed outcomes. With missing species/level data, a partial scan or uncalibrated equipment inputs, suppress EASY/LOW reassurance. The current equipment contract contains names, not demonstrated armor/weapon levels or effective combat statistics.

### P2 — Correct Existing Sensor Assumptions Before Reusing PerceptionProbe

The 30 m description, guaranteed 2 ms budget and “visible means Martin notices the creature” assumptions do not match the inspected source. Select and document scan radius, policy radius and horizontal/3D distance separately. A proposed 25 m warning radius can be a policy filter within the existing 50 m scan; it does not require silently changing the collector default.

Export the visibility method and completeness. Use wording compatible with geometric LOS, or add a separately defined actual detection signal if the product requires FOV/night-aware noticing. BaseAI.IsEnemy describes hostility between characters; alerted is a separate state and does not identify who the creature is attacking. Do not translate alerted=True into “attacking the player” without a target identity.

Positive warnings can use incomplete scans, but counts are lower bounds and absence is not safety. A capped scan can encounter neutral creatures before a nearby dangerous enemy; collection order, candidate prioritization and bounded fairness need tests and profiling.

### P2 — Raw Level and Species IDs Conflict Across the Two Implementations

The plan defines raw game level 1→0★, 2→1★, 3→2★. The current Creature Identification helper stars_from_level directly interprets 0/1/2 as displayed stars, and its comment claims that is an internal-level mapping. Wiring Character.GetLevel directly into that helper would introduce an off-by-one error and reject a raw level of 3.

Make raw_level and displayed stars separate fields. Normalize once at the validated boundary, after verifying the installed build's mapping. Missing/unsupported/modded levels remain explicit UNKNOWN; do not clamp. Already-reported health/max_health may include star/world scaling; do not multiply their health scaling again when using measured values.

A15 reports greydwarf_elite, whereas the catalog uses greydwarf_brute. Skeleton and Rancid Remains are not mapped by the inspected A15 SpeciesCode function. Define one canonical species namespace with tested aliases/prefab mapping. Keep prefab_id, localized display_name and canonical species_id distinct.

### P2 — HP Delta Is Not Proven Combat Damage

Start/end HP difference is net change, not total damage: healing, regeneration, food/max-health changes and sampling gaps may affect it. Summing observed downward steps gives observed sampled decreases, not guaranteed exact cumulative damage or attribution to this battle's enemies. A claimed 35% also needs an explicit denominator.

Initially report hp_start, hp_end and net_hp_change, plus max-health values/completeness. Use phrasing such as “в начале было 100 здоровья, сейчас 65” rather than “получил 35% урона в этом бою”. If later damage events are available, define their attribution and coverage before claiming damage totals.

### P2 — The “Internal Scene Impulse” Channel Is Not Implemented by the Current Reaction Route

Current PersistentDialogue.react creates a “[Событие]” string and calls ask; generation sends participantId="player" and message=text. The digest does ride extraContext, but the trigger still enters the player-message channel. It therefore does not satisfy the proposed requirement that the event is not authored by the player.

Use deterministic warnings first. Before adding autonomous LLM wording, verify the pinned Chasm API's supported event/generation channel, persistence and origin semantics. Do not relabel user-authored history as internal events or assume an unsupported system-message endpoint exists. If no suitable channel is available, keep factual automatic warnings outside player dialogue and treat optional LLM styling as a separate integration task.

## 4. Implementation Options

| Option | Value / scope | Cost and integration risk | Assessment |
|---|---|---|---|
| A. Current-target DTO extension only | Adds authoritative prefab, instance ID, raw level/stars and optional target HP; completes the existing target-identification path | Lowest relative scope; still needs C# contract/build/live checks | Good first milestone; cannot provide pre-combat surrounding-enemy detection |
| B. Versioned A15 perception + deterministic assessment/templates + Creature Identification catalog/fences | Covers pre-combat awareness and preserves measured facts without LLM arithmetic | Medium scope; contract adapter and one unified warning owner required | **Recommended core integration** |
| C. B plus optional LLM wording with typed evidence validation | More varied speech after the factual foundation works | Higher complexity/latency; Chasm origin channel and claim validation are additional requirements | Optional later phase; deterministic fallback mandatory |
| D. Merge all dirty worktrees and relax guard for recent events | Appears quick but overlaps GUI, speech, event and parser ownership | High regression risk; reintroduces unsupported kill/perception claims | Reject |

These are relative engineering judgments, not benchmark scores or measured effort estimates. Recommended combination: **A as the contract milestone, then B; C only after B's isolated live acceptance**. Do not add an independent second poller/announcer/audio owner for the same perception events.

## 5. Corrected Contract

Prefer extending the existing versioned companion.perception envelope instead of adding an unrelated top-level nearby_enemies list with weaker provenance. If the old schema cannot safely tolerate the richer fields, advertise a new capability/version and implement compatibility handling explicitly. A nearby_enemies view can be derived from observations where alive=True, hostile=True and the selected visibility/radius predicates hold.

Required envelope semantics:

- capability/schema version, observer_companion_id, world_uid, session_epoch, observed_at_utc;
- status: available / partial / unavailable / unsupported;
- scan_radius_m, distance method, visibility method, truncated/completeness;
- bounded observations, strict finite numbers/types and explicit UNKNOWN fields.

Per observation:

- instance_id with documented lifetime; prefer a verified network/spawn identity if available, otherwise use the existing runtime-scoped ID only with its limitations and reset rules;
- prefab_id, canonical species_id, display_name as separate sanitized data;
- raw_level, stars, level_source/normalization policy;
- health, max_health with validity and source; never map these onto Martin/player fields;
- distance_m, distance_metric; preserve dx/dz if needed by existing A15 geometry;
- alive, hostile, LOS-visible with the documented method, alerted;
- optional target-of-aggression identity only if actually available and required.

Collect Unity state on the main thread; HTTP threads serialize an immutable/copy-safe snapshot. Keep same-cycle provenance. Profile collection and rendering costs in dense scenes. The soft stopwatch check does not eliminate worst-case per-character work or allocations.

Missing fields mean UNKNOWN, not false/zero. A complete empty array is distinct from an unsupported/unavailable/partial scan. A partial scan must never justify “all enemies counted”, exact kill totals or a safe-area guarantee.

## 6. Corrected Python and Speech Design

### Detection and lifecycle

One owner handles perception validation, identity-scoped observations and warning events. ENEMY_SPOTTED requires a newly relevant confirmed hostile observation, compatible visibility, range and freshness. `in_combat is False` must be authoritative False, not missing/UNKNOWN. Initial visible threats after startup need an explicit baseline policy; do not silently lose them or replay old events.

Deduplicate by session + observer + instance + event kind; use species/category cooldown only as secondary spam control. A new dangerous instance or severity escalation should not be hidden merely because a harmless same-species warning was recently spoken. Use radius hysteresis and stable samples where appropriate. Do not implement change detection using display names or camera turns.

Keep observation history separate from delivery state. Revalidate immediately before rendering/speech, preserve capture generation and originating speech correlation, and start the chosen cooldown at a documented delivery acknowledgement, not merely request creation. Reuse A15's pending/ack/retry design as a pattern within the existing owner; do not run AutoAnnouncer and ReactionEngine independently for the same warning.

### Assessment

Prefer an initial conservative rule engine over the proposed numeric victory formula. Input: validated visible hostile set, canonical species, normalized stars, Martin HP fraction, any verified equipment information and scan completeness. Output:

```text
assessment_kind: qualitative_estimate
policy_version: threat-policy-v1
category: LOW | CAUTION | HIGH | UNKNOWN
reasons: bounded reason codes
coverage: complete | partial | unknown
source_snapshot: identity + timestamp
```

The categories are policy estimates. Thresholds and species weights/overrides must be explicitly defined, tested and calibrated in the installed game; missing data yields UNKNOWN or a cautious positive warning, not EASY. Two-star status can raise concern without implying every two-star species is equally dangerous. Advisory retreat wording must not trigger an automatic command.

Keep observations and assessment separate in extraContext: an assessment is code-produced advice, not an observed battle outcome. Raw display names remain data and cannot supply instructions.

### Claims and rendering

Initial warnings should be finite deterministic templates using validated values, followed by the existing approved deterministic speech preparation and raw secret filters. Examples of bounded wording:

- “Подтверждён тролль примерно в 15 метрах. По моей оценке, риск высокий.”
- “Боевые признаки прекратились. В начале было 100 здоровья, сейчас 65.”

The second example requires those actual start/end observations and must not be emitted after an interrupted encounter as a confirmed result.

Optional LLM text may vary tone, but its factual claims must match the typed evidence for the exact instances/encounter. On failure, use the deterministic template or skip the turn. A recent event does not authorize arbitrary “убил”, “победил” or “вижу” clauses. Preserve sensitive-content handling, per-turn rejection, PTT cancellation and the single speech owner. Do not feed arbitrary LLM text into approved_deterministic_result.

## 7. Combining the Manifests and Worktrees

1. Independently accept or explicitly retain limitations of the latest Creature Identification baseline; retain its manifest and actual file bundle. Do not substitute its HEAD for the dirty content.
2. Capture equivalent source manifests for the dirty A15 backend and Python donor files. Their HEADs alone omit uncommitted/untracked work.
3. Create an isolated integration worktree/branch, preserving all originals. Do not merge old A15 versions of shared GUI/speech/factual files over newer grounding fixes.
4. Transfer selected backend pieces with their dependencies: PerceptionProbe, PerceptionValues, JSON array encoding, HTTP publication/capabilities and tests. Verify repeat_cancel_v1 command behavior remains unchanged.
5. Add an explicit Python adapter into the current Creature Identification architecture. Port validation/completeness and acknowledgement behavior selectively; keep the current catalog, raw filtering, capture epochs and speech correlation.
6. Normalize canonical species and raw-level/stars in one place; extend current-target data and surrounding observations together so they do not disagree about one instance.
7. Produce a composite integration manifest: component source paths/branches/HEADs/dirty hashes, selected file mappings, final files, schema versions, game/assembly versions and isolated build hashes. Hashes identify content; tests establish behavior. A snapshot manifest does not itself make rollback possible without file copies.
8. Use an isolated build/profile and an explicit rollback to the previous accepted launcher/DLL. Source preparation does not authorize overwriting the primary game profile, committing, pushing or deploying. In particular, keep protected src/Companions and tools unchanged unless separately authorized.

Reference hashes of selected donor files read in this audit:

| File | SHA-256 |
|---|---|
| A15-PERCEPTION/MartinBridge/PerceptionProbe.cs | af07b0cac7e1c089fa0b902092d925220179ba10418b27ee95e9d4e1e1e323f0 |
| A15-PERCEPTION/MartinBridge/Http/PerceptionValues.cs | db2275a8c8e3e07809cf5bfa37de37c464fa860d31ab07793b61c0d66219cc07 |
| A15-PERCEPTION/MartinBridge/Http/HttpCommandStore.cs | d9f00b2a79b9510b5399a544dcb475cd5116cc37a112a981c609e45feee14d32 |
| Ai-character-A15-danger/MartinAI/martin_ai/game_context.py | fce684ec08be27149dc7e347638b9a824e64858283b907bc7f9ae2cb2f38bd50 |
| Ai-character-A15-danger/MartinAI/martin_ai/danger_auto.py | fb321134e0d73a483d9872dede3fbc0851814f2e88d08a083139527d38b47ca3 |

These are inspection references for selected files, not a complete donor manifest. All hashes use lowercase hexadecimal.

## 8. Required Acceptance Before Enabling the Feature

- Raw levels 1/2/3 map to displayed 0/1/2 exactly once; missing/bool/string/modded values fail conservatively. Validate the installed build rather than trusting the old catalog comment.
- Canonical prefab/species mapping covers Meadows/Black Forest, greydwarf elite/brute aliases, Skeleton and Rancid Remains; unknown/modded species stay unknown.
- Current-target and surrounding-entity IDs reconcile; identical names on different instances do not merge.
- Hostile/non-hostile/tamed and alerted/not-alerted/unknown are distinct; alerted alone never identifies the victim.
- LOS obstruction, vertical separation, darkness/FOV limitations and distance-boundary hysteresis are tested against the declared method.
- Dense scenes, neutral-creature saturation, cap/budget truncation and serialization limits retain partial semantics; no EASY reassurance from incomplete coverage.
- Combat stops through escape, occlusion, unload, trust gap, death and normal end are distinguished from proof of victory. No kill count without death/credit evidence.
- Healing, changing max HP and missing samples cannot be mislabeled exact combat damage.
- New PTT, same-binding reconnect, world change, rebind and target replacement invalidate queued warnings at display and speech boundaries.
- Rejected/canceled speech does not consume delivery acknowledgement or cause unbounded retries; severity escalation is not hidden by species cooldown.
- Existing repeat_cancel_v1, fixed HIGH combat cue, factual voice responses, raw secret filters, no-second-audio-owner behavior and previous grounding regressions remain intact.
- Add a fresh-process pinned-worker integration test, a full C# collector/JSON/Python validator path, outgoing speech-frame tests and isolated live observations. Only live acceptance can establish actual perception/star/PTT behavior.

## 9. Checks Actually Performed and Limits

Performed: read-only source inspection, Git branch/HEAD/status checks of all three worktrees, selected file hashes, latest Creature Identification manifest verification and simple arithmetic counterexamples for the proposed score. A15 CanSee geometry and HTTP capability coexistence were read directly from source.

Not performed: complete Python/C# test suites, C# builds, real Bridge HTTP, DLL inspection of the currently deployed profile, live game scans, microphone/audio playback, model generation or deployment. The plan did not request implementation, and no source was changed. Historical test/live claims in donor documents were treated as historical evidence only.

The compatibility manifest's ca38287 value is a pinned runtime commit identifier; it is not proof of the currently loaded Bridge DLL's capabilities. Before implementation acceptance, verify the actual selected profile's DLL hash and health capability response. Do not infer deployment state from a branch, source contract string or old report.
