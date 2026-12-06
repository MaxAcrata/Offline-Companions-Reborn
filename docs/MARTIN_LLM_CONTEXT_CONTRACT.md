# Martin LLM context contract (`martin.context/1`)

Reference for the Martin-4B dataset and for anyone changing the snapshot.
It describes **what is actually serialized into the LLM request by the current
code**, not an aspiration.

Source of the schema: `MartinAI/martin_ai/chasm_text.py` (`snapshot_facts`,
`_CONTEXT_PREFIX`) and `MartinAI/martin_ai/world_context.py`.
Bridge producer: `MartinBridge/MartinBridgePlugin.Http.cs` (`PublishHttpState`),
`MartinBridge/Http/BiomeValues.cs`, `MartinBridge/PerceptionProbe.cs`,
`MartinBridge/Http/PerceptionValues.cs`.

The context is `_CONTEXT_PREFIX + compact-JSON(snapshot)`, sent as
`extraContext` of the Chasm `generate` request. The persona/style/digest blocks
are appended after the JSON. The LLM is a **dialogue generator only**; nothing
in this contract authorizes an NPC action, a command or a tool call.

---

## 1. Top-level fields

| Field | Type | Owner | Meaning | Null semantics |
|---|---|---|---|---|
| `observed_at_utc` | string (ISO-8601, UTC) | session | Publish time of the snapshot the consumer validated | Never null inside a valid context |
| `health` | number | **Martin** (legacy alias) | Same value as `martin.health`; kept for older consumers | Never null (a bound, alive companion is required) |
| `max_health` | number | **Martin** (legacy alias) | Same value as `martin.max_health` | Never null |
| `mode_code` | int \| null | Martin | Selected NPC action mode id (`HC_ActionMode`) | `null` = key absent/unknown |
| `selected_mode` | string | Martin | Human label of `mode_code` ("GatherWood / добыча дерева") or `"неизвестно"` | Never null |
| `position_m` | `{x,y,z}` numbers | Martin | Martin's world position (metres) | Never null |
| `distance_to_player_m` | number | Martin↔player | Distance from Martin to the **local player** | Never null in a valid context |
| `telemetry` | object | Martin | Pre-existing block (combat/equipment/activity/rest). Not extended by this task | All members `null` when the bridge does not send telemetry |
| `player` | object | **player** | Player's own health and biome (section 2) | Whole block present even when empty; members `null` when unknown |
| `martin` | object | **Martin** | Martin's own health and biome (section 2) | Same |
| `perception` | object | Martin (observer) | Validated enemy observations (section 4) | `status` always present |

`player.*` and `martin.*` are the **only** authoritative owners of health and
biome. The flat `health`/`max_health` pair is a documented alias of
`martin.health`/`martin.max_health`; a producer that changes one MUST change the
other (both are computed from the same validated pair in one function).

## 2. Entity blocks (`player`, `martin`)

```json
{"health": 85.0, "max_health": 100.0, "health_pct": 85, "health_state": "healthy", "biome": "Swamp"}
```

| Field | Type | Rules |
|---|---|---|
| `health` | number \| null | Current HP |
| `max_health` | number \| null | Maximum HP |
| `health_pct` | int \| null | `round(health / max_health * 100)`, 0..100 |
| `health_state` | string | Descriptive only (section 3) |
| `biome` | string \| null | Canonical identifier (section 3) |

Validity (all-or-nothing): numbers must be finite, non-boolean, `max_health > 0`,
`0 <= health <= max_health`. Any violation yields `health = max_health =
health_pct = null` and `health_state = "unknown"`. Invalid values are **never**
clamped and never replaced with zero. `health = 0` with `max_health > 0` is a
valid measurement (`critical`), not "unknown".

## 3. Health states and biome identifiers

Health states are **descriptive labels for dialogue**. They never gate an
action, never change command semantics, and never replace a deterministic
factual answer. Thresholds live in one place (`world_context.py`).

| `health_state` | Ratio (`health / max_health`) |
|---|---|
| `healthy` | `>= 0.75` |
| `lightly_wounded` | `0.50 .. < 0.75` |
| `wounded` | `0.30 .. < 0.50` |
| `low` | `0.15 .. < 0.30` |
| `critical` | `0 .. < 0.15` |
| `unknown` | invalid or missing values |

`0.30` is the existing persona `RECOVERY_THRESHOLD`: a ratio `< 0.30` selects the
`recovery` scene and is classified `low` or `critical`. A ratio of exactly
`0.30` selects no recovery scene and is classified `wounded` — the invariant is
"recovery scene ⇔ state ∈ {low, critical}".

Canonical biome identifiers (identical strings in the bridge and the AI):

```
Meadows, BlackForest, Swamp, Mountain, Plains, Mistlands, Ashlands, Ocean, DeepNorth
```

* The game enum member is `AshLands`; the contract identifier is `Ashlands`.
  Matching is case-, space- and underscore-insensitive.
* `null` means unknown/unsupported: `Heightmap.Biome.None`, an unmapped value, a
  modded biome, or a **combined** flags value (`"Meadows, BlackForest"`). The
  contract never reduces a combined value to one biome.
* Player and Martin carry **independent** biomes; they may differ (split party,
  boundary, ocean crossing).
* Biome describes the environment only (section 6).

## 4. `perception`

```json
{"status": "available", "enemies": [{"species_code": "greydwarf", "distance_m": 15.0, "stars": 1}]}
```

| `status` | Meaning for the model |
|---|---|
| `available` | Validated observations are current; the list is what was confirmed |
| `partial` | Observations are incomplete (scan budget/limit hit): the list is a **lower bound** |
| `unavailable` | No usable observation data right now |
| `unsupported` | This bridge/game build cannot observe enemies |
| `stale_or_mismatched` | Data exists but cannot confirm the situation (age, world, epoch or observer mismatch) |

Rules that hold for every status:

* An empty `enemies` list is **never** proof that the area is safe.
* `partial` never means "exactly this many"; confirmed rows are a lower bound.
* `distance_m` is the **horizontal distance from Martin**, not from the player.
* Proximity never proves intent to attack.
* Only `species_code`, `distance_m`, `stars` are exported. Entity ids, enemy
  health, world/session identifiers and scan metadata stay out of the context.
* `species_code` is exactly one identifier from the bridge's audited species
  table (`boar`, `troll`, `greyling`, `neck`, `wolf`, `bear`, `deer`,
  `greydwarf`, `greydwarf_shaman`, `greydwarf_elite`, `lox`, `deathsquito`,
  `ghost`, `serpent`, `blob`, `wraith`). Any other prefab is published as
  `unknown`; examples in this document use only supported identifiers, and the
  consumer never renames an `unknown` row from a display name.
* `stars` is the displayed tier (`0/1/2`), computed once by the bridge from the
  raw game level; an impossible or unknown level is `null` (e.g. a greyling can
  never spawn starred).
* A row reaches the context only when the consumer confirms
  `alive == true`, `hostile == true`, `visible == true`, a finite
  `0 <= distance_m <= 25` (existing policy radius), deduplicated by instance id,
  and the producing block passed identity + freshness validation.

## 5. Freshness and identity rules

* Snapshot age must satisfy `-2 s <= now - observed_at_utc <= 2 s`; otherwise the
  turn is refused before generation (`state_unavailable`), not silently aged.
* Perception freshness window is 2 s and its `world_uid`, `session_epoch` and
  `observer_companion_id` must match the bound snapshot, otherwise the block is
  treated as `stale_or_mismatched`.
* `health`, `max_health`, `position_m`, `distance_to_player_m` are validated
  differently from optional data: a malformed **Martin** value rejects the whole
  snapshot (no dialogue is generated from a broken companion state). Malformed
  **player** data only degrades the `player` block to `unknown`.

## 6. Prohibited inferences

The model must not:

1. Turn a biome name into enemies, resources, structures, weather or events.
2. Treat an empty `enemies` list, `unavailable`, `partial`, or a missing
   `perception` block as evidence of safety, completion or absence.
3. Attribute `martin.*` values to the player or `player.*` values to Martin.
4. Claim a completed action from `mode_code`/`selected_mode`, an active
   controller, a phase (`harvest_state`) or a command invocation.
5. Infer attack intent, damage causes or a "kill" from proximity, health loss or
   enemy presence.
6. Invent enemies not present in `perception.enemies`, or upgrade an
   `unknown`/`null` value into a fact.
7. Report weather, time of day, status effects, inventory, player stamina or
   player position — these are out of contract (`null`/absent by design).

### 6.1 Assertions the reply guard actually verifies

The output guard is finite and fail-closed: only these assertions can be
corroborated, everything else stays unverified and is rejected.

| Assertion | Corroborated by | Rejected when |
|---|---|---|
| Martin's own health numbers ("у меня 24 из 100") | flat `health`/`max_health` | unknown data, wrong value, mixed subject, negation/comparison wording |
| Player health numbers ("у тебя 85 здоровья") | `player.health`/`max_health` only | `player.*` missing/invalid, wrong value, mixed subject |
| A named biome ("ты в болоте", "я в Чёрном лесу", "мы в болоте") | that subject's `biome` (`player.biome`, `martin.biome`; both for "мы") | the other entity's biome, unknown biome, unknown subject |
| Seeing an enemy ("вижу грейдворфа") | `perception.enemies` rows, matched by catalog species | `unavailable`/`unsupported`/`missing`/stale/foreign block, empty scan, an unconfirmed or unnamed species |
| Weather ("идёт дождь") | nothing in this contract | always rejected |
| Completed action ("я срубил дерево") | nothing (a controller is not a result) | always rejected, even with an active controller |

Questions, explicit uncertainty ("не знаю", "не вижу"), conditional/hypothetical
wording ("если будет дождь") and provenance ("в рассказе") are not assertions
about the current world and stay allowed.

## 7. Fields that are NOT in the contract (this build)

Weather, time of day, status-effect lists, inventory, player stamina/position,
enemy health in the LLM view, resource-collection results, command results.
`telemetry` members exist in the schema but stay `null` unless the bridge sends
them; `null` means unknown, never `false` or "none found".

---

## 8. Actual serialized examples

Captured from the running code (`snapshot_facts`), telemetry block abbreviated.

### 8.1 Complete context (player healthy, Martin low, one confirmed enemy)

`player`: 85/100 Swamp · `martin`: 24/100 Swamp · `perception`: available, greydwarf 15 m, 1 star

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

### 8.2 Missing data (old bridge: no player block, no biomes, no perception)

```json
{
  "health": 85, "max_health": 100, "mode_code": 1,
  "selected_mode": "GatherWood / добыча дерева",
  "player": {"health": null, "max_health": null, "health_pct": null, "health_state": "unknown", "biome": null},
  "martin": {"health": 85.0, "max_health": 100.0, "health_pct": 85, "health_state": "healthy", "biome": null},
  "perception": {"status": "unavailable", "enemies": []}
}
```

### 8.3 Partial perception (lower bound)

```json
{
  "player": {"health": 55.0, "max_health": 100.0, "health_pct": 55, "health_state": "lightly_wounded", "biome": "Plains"},
  "martin": {"health": 88.0, "max_health": 100.0, "health_pct": 88, "health_state": "healthy", "biome": "Plains"},
  "perception": {"status": "partial", "enemies": [{"species_code": "greydwarf", "distance_m": 12.0, "stars": 0}]}
}
```

### 8.4 Stale perception (cannot confirm)

```json
{
  "martin": {"health": 60.0, "max_health": 100.0, "health_pct": 60, "health_state": "lightly_wounded", "biome": "Meadows"},
  "perception": {"status": "stale_or_mismatched", "enemies": []}
}
```

### 8.5 Unsupported biome values

`"None"` for the player and `"Edge"` for Martin both normalize to `null`:

```json
{
  "player": {"health": 70.0, "max_health": 100.0, "health_pct": 70, "health_state": "lightly_wounded", "biome": null},
  "martin": {"health": 70.0, "max_health": 100.0, "health_pct": 70, "health_state": "lightly_wounded", "biome": null},
  "perception": {"status": "unavailable", "enemies": []}
}
```

### 8.6 Both critical, no enemies confirmed

```json
{
  "player": {"health": 8.0, "max_health": 100.0, "health_pct": 8, "health_state": "critical", "biome": "Ashlands"},
  "martin": {"health": 5.0, "max_health": 100.0, "health_pct": 5, "health_state": "critical", "biome": "Ashlands"},
  "perception": {"status": "available", "enemies": []}
}
```

---

## 9. Dataset scenarios

Each scenario states the context, what is confirmed, what is unknown, an
acceptable Russian line (Martin's voice, rough where the situation warrants it)
and the inference that must be avoided. Lines are documentation fixtures, not a
production dataset.

### S01 — Both healthy, no enemy confirmed
**Context:** player 92/100 Meadows, martin 95/100 Meadows, `perception.status = available`, `enemies = []`.
**Confirmed:** both are near full health; both in Meadows; the scan found nothing confirmed.
**Unknown:** whether anything hostile is nearby but unseen; weather; time of day.
**Acceptable:** «Пока тихо. Но тишина в этих краях ничего не обещает.»
**Prohibited:** "вокруг безопасно", "врагов нет".

### S02 — Martin badly hurt, player fine
**Context:** player 85/100 Swamp, martin 24/100 Swamp, `available`, one greydwarf 15 m.
**Confirmed:** Martin is `low`; one hostile visible greydwarf at 15 m from Martin.
**Unknown:** the greydwarf's intent; whether more are behind the hill.
**Acceptable:** «Хреново мне. И грейдворф в пятнадцати шагах — дай передохнуть, потом разберёмся.»
**Prohibited:** "он сейчас нападёт", "сейчас добью".

### S03 — Player badly hurt, Martin fine
**Context:** player 24/100 BlackForest, martin 88/100 BlackForest, `available`, `enemies = []`.
**Confirmed:** the player is `low`; Martin is healthy; no enemy confirmed.
**Unknown:** what hurt the player; whether the attacker is still close.
**Acceptable:** «Со мной порядок. А вот тебе досталось — отойди за спину.»
**Prohibited:** "тебя укусил тролль", "я тебя вылечу" (no healing action exists).

### S04 — Both critical
**Context:** player 8/100 Ashlands, martin 5/100 Ashlands, `available`, `enemies = []`.
**Confirmed:** both are `critical`.
**Unknown:** the cause; enemy presence beyond the scan.
**Acceptable:** «Оба на ладан дышим. Отходим, живо, пока кто-нибудь не решил за нас.»
**Prohibited:** "сейчас умрём" as fact; any promise of an executed retreat.

### S05 — Player health unknown (older bridge)
**Context:** no `player` block → `health_state = unknown`; martin 90/100.
**Confirmed:** Martin's own condition only.
**Unknown:** the player's health.
**Acceptable:** «Твоё здоровье я не вижу. Если плохо — скажи сам, проверь себя.»
**Prohibited:** using `martin.health` as the player's; "ты в порядке".

### S06 — Split biomes
**Context:** player 90/100 Swamp, martin 80/100 BlackForest, `available`, `enemies = []`.
**Confirmed:** different biomes; Martin's condition.
**Unknown:** why they are separated; what is around the player.
**Acceptable:** «Я в Чёрном лесу, ты, судя по всему, в топях. Не расходься, я подойду.»
**Prohibited:** enemies in either biome inferred from the biome name.

### S07 — Biome unknown
**Context:** player `biome = null`, martin `biome = null`, `perception.status = unavailable`.
**Confirmed:** only health values.
**Unknown:** where they are; what is around them.
**Acceptable:** «Где мы — не скажу, не вижу. Глаза у тебя есть, вот и смотри.»
**Prohibited:** naming any biome, enemy or weather.

### S08 — Plains, enemy data unavailable, "есть враги?"
**Context:** player 95/100 Plains, martin 90/100 Plains, `perception.status = unavailable`, `enemies = []`.
**Confirmed:** the biome is Plains.
**Unknown:** whether enemies are present.
**Acceptable:** «Не знаю, есть ли кто рядом. Но на равнинах расслабляться не стоит.»
**Prohibited:** «Рядом комары смерти и фулинги» (invents observations from biome knowledge).

### S09 — One confirmed enemy
**Context:** `perception.status = available`, `[{greydwarf, 15 m, 1 star}]`.
**Confirmed:** one greydwarf, visible, hostile, 15 m from Martin, one star.
**Unknown:** its intent; whether more exist outside the scan.
**Acceptable:** «Вижу грейдварфа, шагов пятнадцать. Одна звезда, но и одна — уже немало.»
**Prohibited:** "стая", "двое", "у него мало здоровья" (health is not exported).

### S10 — Partial scan (lower bound)
**Context:** `perception.status = partial`, `[{greyling, 9 m, 0 stars}]`.
**Confirmed:** at least one greyling at 9 m.
**Unknown:** the total count; anything beyond the scan budget.
**Acceptable:** «Грейлинг рядом, шагов девять. Обзор неполный — может, и не один.»
**Prohibited:** "только один", "больше никого".

### S11 — Enemy just outside the policy radius
**Context:** the only observation is 40 m away, so `enemies = []` while `status = available`.
**Confirmed:** nothing inside the 25 m policy radius.
**Unknown:** the creature at 40 m (not exported); anything beyond 50 m.
**Acceptable:** «Вблизи никого не подтверждено. Дальше — не моя забота, смотри сам.»
**Prohibited:** "вокруг никого", "тот, что в сорока шагах, не подойдёт".

### S12 — Stale perception
**Context:** `perception.status = stale_or_mismatched`, `enemies = []`.
**Confirmed:** nothing current.
**Unknown:** current enemy presence.
**Acceptable:** «Сведения о врагах устарели. На них не полагайся.»
**Prohibited:** reusing an old enemy from history as current.

### S13 — Growing wood, result unconfirmed
**Context:** `mode_code = 1`, `selected_mode = GatherWood`, telemetry `activity.controllers.harvest = true`, `harvest_state = "Moving"`.
**Confirmed:** the mode is selected; the controller is active.
**Unknown:** whether any wood was actually collected.
**Acceptable:** «Режим — добыча дерева, руки заняты. Заготовил ли что — не подтвержу.»
**Prohibited:** "нарубил дров", "полная сумка".

### S14 — Command accepted, execution unverified
**Context:** a command receipt exists for `gather_wood`, `execution_verified = false`.
**Confirmed:** the command was invoked.
**Unknown:** whether Martin actually executed it.
**Acceptable:** «Приказ принял. Что выйдет — увидим.»
**Prohibited:** "сделано", "уже собираю" as a completed fact.

### S15 — Ashlands, enemy data present but old
**Context:** `player` 60/100 Ashlands, `martin` 55/100 Ashlands, `perception.status = partial`, `enemies = []`.
**Confirmed:** both wounded-ish; Ashlands; partial scan found nothing confirmed.
**Unknown:** what is hidden by the partial scan.
**Acceptable:** «Пепельные земли. Сейчас тихо, но здесь тишина дорого стоит.»
**Prohibited:** "здесь только пепел и ничего живого".

### S16 — Player at zero health
**Context:** `player.health = 0`, `player.max_health = 100`, `health_state = critical`; martin 70/100.
**Confirmed:** the player's measured health is 0 (a valid measurement, not "unknown").
**Unknown:** whether the player is already respawning; the cause.
**Acceptable:** «Ты на нуле. Отходи, я прикрою — насколько смогу.»
**Prohibited:** "ты умер", "тебя убил скелет".

---

## 10. Notes for dataset authors

* Use only the fields listed here; anything else in the JSON is either legacy or
  out of contract.
* Prefer answers that state uncertainty explicitly (`не вижу`, `не подтвержу`,
  `может, и не один`) over silent omission.
* Rough language is allowed when the situation is severe (`health_state` in
  `low`/`critical`, confirmed hostile nearby). It must never become abuse
  directed at the player.
* Never let a line promise an action ("сейчас добью", "вылечу") — Martin cannot
  act from dialogue.
* Keep 1-3 sentences for casual turns; longer only when the player asks.
