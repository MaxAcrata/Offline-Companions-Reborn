# MARTIN-BRIDGE-CONTEXT-02 — implementation report

**Status: READY WITH CONDITIONS.**
Source-level and mocked-test verification is complete; **no live Valheim
verification was performed by the implementer** (no DLL was deployed into any
game profile). Final acceptance belongs to the user.

## 1. Task environment

| Item | Value |
|---|---|
| Implementation worktree | `D:\Projects\MARTIN-BRIDGE-CONTEXT-02` (new linked worktree) |
| Branch | `mimo/martin-bridge-context-02` |
| HEAD | `6afad4108b1e191520558cf19b99f4926739dd7b` (same commit as the audited branch) |
| Audited worktree (untouched) | `D:\Projects\MARTIN-CONTEXT-GROUNDING-01`, branch `codex/martin-perception-groups-01` |
| A15 reference (read-only) | `D:\Projects\Offline-Companions-Reborn\A15-PERCEPTION`, branch `codex/a15-perception-backend`, HEAD `52ee388176622ee564c5b5f846286e08005a897c` |
| Training project (read-only) | `D:\Projects\Martin-Model-Training` (not a git repository; untouched) |

The audited worktree carried 78 pending entries (20 modified tracked files, 58
untracked paths). They were **copied into the new worktree as the baseline
state** so no user work was overwritten and the audited copy stayed untouched;
the database baseline is therefore identical to the audited state, and every
change listed in section 7 is the implementer's own.

## 2. Pre-implementation findings

| Question | Finding |
|---|---|
| Is A15 perception integrated in the target worktree? | **No.** `MartinBridge/PerceptionProbe.cs` and `MartinBridge/Http/PerceptionValues.cs` were absent; `PublishHttpState` had no `perception` block and `Health()` had no capability keys. MartinAI, however, already consumed `companion.perception` (`martin_live/perception.py`, `chasm_text._perception_enemy_summary`). |
| Which telemetry fields exist? | None in this worktree: no `TelemetryProbe`, and OCRS has no `CompanionTelemetry` (A15-only). MartinAI already reads an optional `telemetry` block and degrades it to `unknown`. |
| Which fields reach the LLM request? | Only the snapshot JSON (`_CONTEXT_PREFIX + json(facts)`) built by `chasm_text.snapshot_facts`, sent as `extraContext` by `PersistentDialogue._ask` (`chasm_dialogue.py:707-715`). |
| Which perception data was routing-only? | All of it: `snapshot_facts` built the context string at `chasm_text.py:205-206` and attached `perception_enemies`/`perception_status` **after** serialization (old lines 214-221). Perception therefore never reached the model. |
| Do serializers tolerate extra fields? | Yes in both directions: the bridge builds explicit `JsonCodec.Map` payloads; the AI reads an allowlist of keys and ignores unknown ones; `client.py` validates only required keys. Verified by an old-AI-vs-new-payload run (section 6). |
| Unity APIs for player health and biome | `Player.m_localPlayer` (a `Character`) → `GetHealth()/GetMaxHealth()`; `WorldGenerator.instance.GetBiome(Vector3)` — the same confirmed API OCRS uses for its biome speech tags (`CompanionTalk.cs:390`). |

## 3. MartinBridge changes

### 3.1 New payload (additive only)

```json
{
  "player": {"health": 85.0, "max_health": 100.0, "biome": "Swamp"},
  "companion": { "...existing fields...", "biome": "BlackForest", "perception": { "...a15_v1 block..." } }
}
```

* `player` is `null` when there is no active session or no local player. It is
  produced only from `Player.m_localPlayer` — never from the companion and never
  from another player's entity.
* `companion.biome` and `companion.perception` are added inside the existing
  companion block; the block's presence conditions are unchanged (bound id,
  exactly one cached instance, valid, alive, owner ok, local player present).
* `observed_at_utc` is now produced once per publish and shared by the companion
  snapshot and the perception block, so the consumer can never mix ages.
* No existing field changed meaning; `companion.health` remains Martin's health.

### 3.2 Files

| File | Kind | Change |
|---|---|---|
| `MartinBridge/Http/BiomeValues.cs` | new, 69 lines | Pure canonical biome mapping (9 identifiers). Unknown/None/combined values → `null`. |
| `MartinBridge/BiomeProbe.cs` | new, 75 lines | Main-thread `WorldGenerator.GetBiome` reads with a per-entity cache (1 s TTL, 2 m movement), exception-safe, `Reset()` on session change/destroy. |
| `MartinBridge/Http/PerceptionValues.cs` | new, 178 lines | **Verbatim reuse** of the A15 contract serializer (`a15_v1`, radius 50 m, 16 observations, species shape checks, stars normalization). |
| `MartinBridge/PerceptionProbe.cs` | new, 138 lines | **Verbatim reuse** of the A15 collector (bounded `Character.GetAllCharacters` scan, 2 ms budget, `BaseAI.IsEnemy`, `MHR_Mover.CanSee`, per-species diagnostic log). Not a second pipeline. |
| `MartinBridge/MartinBridgePlugin.Http.cs` | modified | `CapturePlayer()`, shared `observed_at_utc`, `companion.biome`, `companion.perception`, `player` in state and in the unavailable fallback. |
| `MartinBridge/MartinBridgePlugin.cs` | modified (+2) | `BiomeProbe.Reset()` next to the two `StateProbe.ClearCache()` sites. |
| `MartinBridge/Http/HttpCommandStore.cs` | modified | `Health()` advertises `perception_contract:"a15_v1"`; default pre-snapshot state includes `"player":null`. |

Perception capability is advertised explicitly (`perception_contract`) rather
than inferred from `bridge_version`, satisfying the "no version sniffing"
requirement.

## 4. MartinAI changes

**New module `martin_ai/world_context.py` (155 lines, pure):**

* `health_pair()` delegates to the existing `persona_context.health_ratio` — one
  implementation of the validity rules (finite, non-bool, `max>0`, `0<=hp<=max`).
* `classify()` — descriptive states with central thresholds:
  `healthy >= 0.75`, `lightly_wounded >= 0.50`, `wounded >= 0.30`,
  `low >= 0.15`, `critical < 0.15`, `unknown` otherwise. `0.30` is the existing
  `RECOVERY_THRESHOLD`; the invariant "recovery scene ⇔ state ∈ {low, critical}"
  is asserted by test.
* `normalize_biome()` — the same nine canonical identifiers as the bridge;
  unknown, unsupported and **combined** values → `None`.
* `entity_block()`, `block_from_raw()`, `perception_block()` — build the
  LLM-facing blocks; perception rows are reduced to
  `{species_code, distance_m, stars}` and the routing status `absent` is mapped
  to the documented `unavailable`.

**`martin_ai/chasm_text.py`:**

* `_CONTEXT_PREFIX` gains three explicit rule sections (subject separation,
  biome-is-environment-only, perception semantics) and no longer claims that all
  state is Martin's. Existing anchor phrases used by earlier tests
  ("null означает неизвестно", "Неизвестны сведения вне контракта",
  "а не завершённая работа") are preserved.
* `snapshot_facts` now validates perception **before** serialization and adds
  `player`, `martin`, `perception` blocks to the facts that are serialized into
  the context. `perception_enemies`/`perception_status` are still attached for
  deterministic routing, so factual answers and warnings are unchanged.
* Flat `health`/`max_health` stay as the documented alias of
  `martin.health`/`martin.max_health`.

Health states are descriptive only: no threshold here triggers, gates or changes
an NPC action or a command.

## 5. Serialized context: actual example

Produced by the running code (`snapshot_facts`), telemetry abbreviated:

```json
{
  "observed_at_utc": "2026-12-06T14:45:54.953790+00:00",
  "health": 24, "max_health": 100, "mode_code": 1,
  "selected_mode": "GatherWood / добыча дерева",
  "position_m": {"x": 1, "y": 2, "z": 3}, "distance_to_player_m": 8.2,
  "telemetry": {"combat": {"in_combat": null}, "equipment": {"weapon_name": null},
                "activity": {"controllers": {"harvest": null}, "harvest_state": null},
                "rest": {"resting": null}},
  "player": {"health": 85.0, "max_health": 100.0, "health_pct": 85, "health_state": "healthy", "biome": "Swamp"},
  "martin": {"health": 24.0, "max_health": 100.0, "health_pct": 24, "health_state": "low", "biome": "Swamp"},
  "perception": {"status": "available", "enemies": [{"species_code": "greydwarf", "distance_m": 15.0, "stars": 1}]}
}
```

Missing-data, partial, stale, unsupported-biome and critical examples are in
`docs/MARTIN_LLM_CONTEXT_CONTRACT.md` §8; 16 dialogue scenarios with
confirmed/unknown splits are in §9 of the same document.

## 6. Tests

| Suite | Command | Result |
|---|---|---|
| MartinBridge (pure logic + serializer + real loopback socket tests) | `dotnet run --project MartinBridge.Tests/MartinBridge.Tests.csproj -- <abs MartinBridge dir>` | **445 passed, 0 failed** (baseline in the audited worktree: 357) |
| MartinAI (unit + integration) | `python -m pytest tests -q` | **2219 passed** (baseline in the audited worktree: 2118 passed) |
| MartinBridge compile | `dotnet build MartinBridge/MartinBridge.csproj -c Release -t:Rebuild` | success, 0 warnings, 0 errors |

New coverage added (101 AI tests + 88 bridge checks):

* **Player health:** healthy/injured combinations, different maximums, missing
  block, missing `max_health`, NaN/inf/negative/over-max/bool/string inputs,
  stale snapshot, ownership separation.
* **Biome:** same/different biomes, transition, unknown/unsupported/combined
  values, identifier normalization (incl. `AshLands → Ashlands`), missing player,
  missing companion, inactive session.
* **Perception:** available with an enemy, available empty, partial, unavailable,
  unsupported, stale, duplicate ids, non-hostile/dead/invisible, outside the
  policy radius, world/epoch/observer mismatch, unknown and impossible star
  levels, malformed block.
* **Context integration:** the actual `generate` request body is inspected in
  `test_chasm_dialogue.py` (`test_generate_body_carries_player_biome_and_perception`,
  `test_generate_body_never_carries_unconfirmed_enemies`) — player/Martin health
  are not swapped, biomes stay distinct, validated perception is present, an
  unconfirmed observation never reaches the request, existing fields and
  `actionBookScopes` are preserved.
* **Bridge serializers:** biome mapping, perception envelope/shape guards,
  over-cap → `partial` + 16 rows, missing provenance → `unavailable`,
  `Health()` capability key, default state shape.
* **Backward compatibility:** new AI + old-style payload (no player/biome/
  perception/contract) works; additionally an old-AI-vs-new-payload run was
  executed manually: the audited `snapshot_facts` accepted the new payload,
  ignored the new fields and still produced its previous facts and perception
  routing (`perception_status=available`, 1 enemy).
* **No socket blockage observed:** the loopback HTTP tests (real listener, 401/
  405/413/415, concurrency, restart) all passed on this machine; the previously
  reported Windows error 10013 did not reproduce here.

## 7. Files changed by this task

Modified (line deltas versus the audited baseline):

| File | Δ |
|---|---|
| `MartinBridge/MartinBridgePlugin.Http.cs` | +29 / −4 |
| `MartinBridge/MartinBridgePlugin.cs` | +2 / −0 |
| `MartinBridge/Http/HttpCommandStore.cs` | +4 / −2 |
| `MartinBridge.Tests/Program.cs` | +1 / −0 |
| `MartinAI/martin_ai/chasm_text.py` | +38 / −14 |
| `MartinAI/tests/test_chasm_dialogue.py` | +130 / −0 |
| `MartinAI/tests/test_context_grounding.py` | +12 / −3 |

Added: `MartinBridge/Http/BiomeValues.cs`, `MartinBridge/BiomeProbe.cs`,
`MartinBridge/Http/PerceptionValues.cs` (A15 reuse), `MartinBridge/PerceptionProbe.cs`
(A15 reuse), `MartinBridge.Tests/ContextTests.cs`,
`MartinAI/martin_ai/world_context.py`,
`MartinAI/tests/test_context_02_player_biome_perception.py`,
`docs/MARTIN_LLM_CONTEXT_CONTRACT.md`, `docs/MARTIN-BRIDGE-CONTEXT-02_REPORT.md`.

`test_context_grounding.py::test_prefix_separates_player_npc_environment` was
updated because its assertion encoded the old "player state is never available"
contract; it now asserts the new subject-separation, biome and perception rules.
No other baseline test was modified.

No commit or push was performed. `Environment.props` exists locally (gitignored)
only to compile against the installed game/OCRS assemblies.

## 8. Compatibility assessment

* **New bridge + old AI:** safe. The AI reads an allowlist; new fields are
  ignored (verified by running the audited code against a new payload).
* **Old bridge + new AI:** safe. `player`/`biome`/`perception` are optional;
  missing values become `null`/`unknown`/`unavailable`; the context and all
  factual routing still work (dedicated test).
* **Command lifecycle, factual routing, persona instructions and dialogue
  history:** untouched. No new listeners, threads, dependencies or services;
  Bearer/localhost restrictions unchanged. (Round 2 of this task extended the
  output guard and the player-health answer — see
  `.ai-workflow/CONTEXT_02_HANDOFF_R2.md`; this section describes round 1.)
* **Prompt size:** prefix 2335 → 3167 chars (+832); a typical snapshot grows by
  ~341 chars (new blocks); context total 4335 chars typical, 5269 chars worst
  case (16 enemies), still under the pre-existing `MAX_CONTEXT_CHARS = 6000`.
  The 4096-token inference configuration was not changed and no new truncation
  was introduced.
* **HTTP payload:** `/v1/state` grows by ~60 chars (`player`), ~20
  (`companion.biome`) and the perception envelope (~400 chars plus ~120 per
  observation, ≤16). Publication cadence (4 Hz) unchanged.
* **Cost control:** biome queries are cached per entity (1 s / 2 m); the
  perception collector keeps the A15 2 ms budget and 50 m/16-observation caps.

## 9. Remaining limitations

1. **No live game verification.** The plugin was compiled but not deployed; the
   game currently running on this machine uses a different (A15-era) build.
   Server-side "the values appear in-game" is unverified.
2. **Telemetry block stays empty** in this worktree: OCRS `CompanionTelemetry`
   exists only on the A15 branch, and porting the whole telemetry stack was out
   of scope, so `combat`/`rest`/`activity` remain `null`. Activity/result
   grounding is therefore unchanged (mode is known, real activity is not).
3. **Biome edge cases:** `Heightmap.Biome.None`, modded biomes and combined flag
   values normalize to `null` (never guessed). Boundary crossings appear on the
   next sample (≤1 s cache).
4. **Perception equivalence** relies on the A15 files being reused verbatim and
   on `MHR_Mover.CanSee` / `BaseAI.IsEnemy` of the installed assemblies. Their
   in-game behaviour was not re-verified here.
5. **Policy radius** for the LLM view remains the existing 25 m; enemies between
   25 m and the 50 m scan radius never reach the model.
6. **Player health** covers the local player only; multiplayer peers are out of
   contract by design.
7. Never-starred species keep `stars = null` for impossible raw levels (existing
   catalog rule, covered by tests).

## 10. Minimal manual smoke checklist

1. Build the plugin from this worktree; **do not** deploy without approval.
2. Deploy to a test r2modman profile; start Valheim; confirm the BepInEx log
   shows the new `MartinBridge 0.2.0-a` load and port 8765 is listening.
3. `GET /v1/health` → contains `"perception_contract":"a15_v1"`.
4. `GET /v1/state` → contains `player{health,max_health,biome}` and
   `companion.biome`; compare health with the in-game HUD.
5. Damage the player only → `player.health` drops, `companion.health` unchanged.
6. Cross a biome boundary (Meadows → Black Forest) → both biomes change within
   ~1 s; check a case where player and companion differ (ocean ferry, wide gap).
7. Approach a greyling/deer → `companion.perception.status = available` with a
   matching `observations[]` row (`species_code`, distance, stars).
8. Ask Martin something contextual in-game → the generated `extraContext` (log
   or dialogue debug) contains the perception block; his answer does not invent
   enemies.
9. Walk away (>25 m) → the enemy disappears from the LLM view; Martin must not
   keep asserting it.
10. Verify the player's health question returns the deterministic answer built
    from `player.health/max_health` (numbers + percent) and switches back to the
    "твоё здоровье я не вижу / не передаёт" refusal when the bridge omits or
    invalidates `player.*`.
11. Verify commands (`follow`, work mode) still work and their receipts are
    unchanged (`execution_verified=false`).
12. Confirm Martin never claims completed work from mode/controller state.

## 11. Handoff

**Status: READY WITH CONDITIONS** — source + mocked tests complete, no live
game verification, nothing deployed.

Recommended next step: a focused independent audit (Codex) of three risks only:
(1) the ported perception collector's behaviour/cost on the real main thread,
(2) biome query cost and session-change cache invalidation,
(3) prompt-size headroom with the real persona card and dialogue history. Then
deploy to a test profile and run the checklist above with the user's approval.
