"""MARTIN-PERCEPTION-AUDIO-01 Stage B (B-i): pre-attack enemy perception.

Validates the deployed ``a15_v1`` ``companion.perception`` block and derives
CONFIRMED-hostile, LOS-visible, living enemies inside a policy radius, for a
deterministic ENEMY_SPOTTED warning. This module is pure decision logic: no
network, speech, game or Unity I/O. The caller (voice worker / ReactionEngine)
owns the snapshot freshness gate, the single speech pipeline, PTT fences and
delivery acknowledgement.

Design rules (task §5 + AUDIT_PLAN_PERCEPTION_THREAT_INTEGRATION §5/§6):
- UNKNOWN-first: a missing/mismatched/partial block yields NO enemy, never a
  fabricated one. ``hostile``/``visible`` must be strictly ``True``; an
  UNKNOWN (None) never counts as an enemy.
- One canonical species namespace: ``species_code`` is validated by SHAPE
  (lowercase + underscore, as the C# ``Observation`` guard) and mapped to the
  local catalog by EXACT prefab/species alias. Unknown/unmapped species are
  never announced (no fuzzy guess, no reference-knowledge-as-observation).
- ``distance_m`` is the documented HORIZONTAL distance; the policy radius
  (default 25 m) is separate from the collector scan radius (50 m). A partial
  scan is a LOWER BOUND, never "all clear".
- Warning wording is the user-approved deterministic form
  ``Вижу врага "<вид>"`` with NO distance (the sensor proves geometric LOS +
  hostility, not a measured range estimate the user wants spoken).
- Raw game level (1/2/3) is normalized to displayed stars (0/1/2) EXACTLY once
  here; the catalog's ``stars_from_level`` interprets 0/1/2 directly, so a raw
  level must never reach it unchanged (off-by-one). Stars are B-ii enrichment
  and are not required for the enemy warning.
"""

from __future__ import annotations

import importlib.util
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# --- contract bounds (deployed a15_v1 bridge) --------------------------------

PERCEPTION_STATUS = frozenset({"available", "partial", "unsupported", "unavailable"})
USABLE_STATUS = frozenset({"available", "partial"})
MAX_PERCEPTION_OBS = 16
MAX_DISTANCE_M = 100.0
MAX_COMPONENT_M = 100.0
# AUDIT-CODEX-PERCEPTION-AUDIO-01 (F3): health is NOT a distance. The C#
# producer accepts any finite nonnegative HP (bosses/modded creatures exceed
# 100 easily), so health gets its own generous bound instead of the 100 m
# distance ceiling that silently discarded valid values.
MAX_HEALTH = 1_000_000.0
MAX_ID_LEN = 128
MAX_SPECIES_LEN = 32
FRESHNESS_WINDOW_S = 2.0  # matches voice_worker.identity binding gate
DEFAULT_POLICY_RADIUS_M = 25.0  # warning radius; separate from the 50 m scan

# --- catalog loader (worktree martin_ai is pinned/read-only in the worker) ---

_CATALOG: Any = None


def _catalog() -> Any:
    """Load the worktree creature catalog by path when martin_ai is pinned.

    Mirrors event_reactions._creatures: in the GUI/memory process the ordinary
    package import wins; in the voice worker (pinned martin_ai first on
    sys.path) the catalog is loaded from its canonical file path so identity
    is shared with every other consumer and the pinned package is untouched.
    """
    global _CATALOG
    if _CATALOG is None:
        try:
            from martin_ai import creatures

            _CATALOG = creatures
        except ImportError:
            path = Path(__file__).resolve().parents[1] / "martin_ai" / "creatures.py"
            spec = importlib.util.spec_from_file_location(
                "martin_live_perception_catalog", path
            )
            if spec is None or spec.loader is None:
                raise
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                del sys.modules[spec.name]
                raise
            _CATALOG = module
    return _CATALOG


# --- primitive validators ----------------------------------------------------


def _bool(value: Any) -> bool | None:
    return value if type(value) is bool else None


def _distance(value: Any) -> float | None:
    if type(value) is bool:
        return None
    if type(value) is int:
        return float(value) if 0 <= value <= MAX_DISTANCE_M else None
    if type(value) is float and math.isfinite(value):
        return value if 0 <= value <= MAX_DISTANCE_M else None
    return None


def _component(value: Any) -> float | None:
    if type(value) is bool:
        return None
    if type(value) is int:
        return float(value) if -MAX_COMPONENT_M <= value <= MAX_COMPONENT_M else None
    if type(value) is float and math.isfinite(value):
        return value if -MAX_COMPONENT_M <= value <= MAX_COMPONENT_M else None
    return None


def _health_value(value: Any) -> float | None:
    """Finite nonnegative HP with a health-specific bound (F3).

    Distinct from the distance validator on purpose: a troll at 600/600 HP is
    valid data and must survive validation; bool/NaN/inf/negatives are
    UNKNOWN (None), never invented or clamped into range.
    """
    if type(value) is bool:
        return None
    if type(value) is int:
        return float(value) if 0 <= value <= MAX_HEALTH else None
    if type(value) is float and math.isfinite(value):
        return value if 0 <= value <= MAX_HEALTH else None
    return None


def _short_id(value: Any) -> str | None:
    if not isinstance(value, str) or not value or len(value) > MAX_ID_LEN:
        return None
    if any(not c.isprintable() or c in "<>{}`" for c in value):
        return None
    return value


def _species_code(value: Any) -> str | None:
    """SHAPE validation matching the C# Observation guard (no value whitelist).

    A whitelist silently dropped valid codes (greyling/neck and every future
    species); shape-check instead, then map to the catalog for naming.
    """
    if not isinstance(value, str) or not value or len(value) > MAX_SPECIES_LEN:
        return None
    if not all(c.islower() or c == "_" for c in value):
        return None
    return value


def _age_seconds(observed: Any) -> float | None:
    if not isinstance(observed, str) or not observed or len(observed) > 40:
        return None
    try:
        parsed = datetime.fromisoformat(observed.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        return None
    try:
        return (datetime.now(UTC) - parsed).total_seconds()
    except (OverflowError, OSError):
        return None


# --- block validation --------------------------------------------------------


def _empty_block(status: str) -> dict:
    return {
        "status": status,
        "reason": None,
        "observer_companion_id": None,
        "world_uid": None,
        "session_epoch": None,
        "observed_at_utc": None,
        "scan_radius_m": None,
        "truncated": None,
        "method": None,
        "observations": [],
    }


def validate_perception(
    raw: Any,
    *,
    expected_world: Any,
    expected_epoch: Any,
    expected_companion_id: Any,
) -> dict | None:
    """Validate ``companion.perception`` against the bound snapshot identity.

    Returns an UNKNOWN-first dict, or None when the block is absent/malformed
    or its provenance disagrees with the snapshot (caller treats None as
    "no perception"). Never invents coordinates, species or hostility.
    """
    if not isinstance(raw, dict) or not raw:
        return None
    status = raw.get("status")
    if not isinstance(status, str) or status not in PERCEPTION_STATUS:
        return None
    if status in {"unsupported", "unavailable"}:
        block = _empty_block(status)
        reason = raw.get("reason")
        block["reason"] = (
            reason if isinstance(reason, str) and len(reason) <= 64 else None
        )
        return block
    # Provenance must agree with the bound snapshot (available/partial only).
    if raw.get("world_uid") != expected_world:
        return None
    epoch = raw.get("session_epoch")
    if type(epoch) is not int or epoch != expected_epoch:
        return None
    if raw.get("observer_companion_id") != expected_companion_id:
        return None
    observed = raw.get("observed_at_utc")
    age = _age_seconds(observed)
    if age is None or not -FRESHNESS_WINDOW_S <= age <= FRESHNESS_WINDOW_S:
        return None
    truncated = _bool(raw.get("truncated"))
    if truncated is None:
        return None
    radius = _distance(raw.get("scan_radius_m"))
    method = raw.get("method")
    if method is not None and (not isinstance(method, str) or len(method) > 64):
        return None
    raw_obs = raw.get("observations")
    if not isinstance(raw_obs, list) or len(raw_obs) > MAX_PERCEPTION_OBS:
        return None  # over-cap / wrong type: reject whole block, no partial invent
    observations: list[dict] = []
    for item in raw_obs:
        if not isinstance(item, dict):
            return None
        oid = _short_id(item.get("id"))
        species = _species_code(item.get("species_code"))
        alive = _bool(item.get("alive"))
        distance = _distance(item.get("distance_m"))
        if oid is None or species is None or alive is None or distance is None:
            return None
        observations.append(
            {
                "id": oid,
                "species_code": species,
                "alive": alive,
                "visible": _bool(item.get("visible")),
                "hostile": _bool(item.get("hostile")),
                "distance_m": distance,
                "dx": _component(item.get("dx")),
                "dz": _component(item.get("dz")),
                # B-ii enrichment (nullable; ignored by the enemy filter):
                "raw_level": item.get("raw_level")
                if type(item.get("raw_level")) is int
                else None,
                "health": _health_value(item.get("health")),
                "max_health": _health_value(item.get("max_health")),
                "alerted": _bool(item.get("alerted")),
            }
        )
    return {
        "status": "partial" if (truncated and status == "available") else status,
        "reason": None,
        "observer_companion_id": expected_companion_id,
        "world_uid": expected_world,
        "session_epoch": expected_epoch,
        "observed_at_utc": observed,
        "scan_radius_m": radius,
        "truncated": truncated,
        "method": method if isinstance(method, str) else None,
        "observations": observations,
    }


def perception_usable(block: Any) -> bool:
    """True when a validated block can ground a positive enemy claim."""
    if not isinstance(block, dict):
        return False
    return block.get("status") in USABLE_STATUS and isinstance(
        block.get("observations"), list
    )


# --- enemy selection ---------------------------------------------------------


def hostile_visible_enemies(
    block: Any, *, policy_radius_m: float = DEFAULT_POLICY_RADIUS_M
) -> list[dict]:
    """Confirmed-hostile, LOS-visible, living enemies within the policy radius.

    Strictly requires alive/hostile/visible == True (UNKNOWN never counts) and
    a finite 0 <= distance <= policy radius. Deduplicated by instance id (the
    same creature is never counted twice). A partial/truncated block is still
    usable but represents a LOWER BOUND — absence of an enemy here is never a
    safety guarantee.
    """
    if not perception_usable(block):
        return []
    if not (type(policy_radius_m) in (int, float) and math.isfinite(policy_radius_m)):
        return []
    if policy_radius_m < 0:
        return []
    enemies: list[dict] = []
    seen: set[str] = set()
    for item in block.get("observations"):
        if not isinstance(item, dict):
            continue
        if item.get("alive") is not True:
            continue
        if item.get("hostile") is not True:
            continue
        if item.get("visible") is not True:
            continue
        distance = item.get("distance_m")
        if type(distance) is bool or not isinstance(distance, (int, float)):
            continue
        if not math.isfinite(distance) or distance < 0 or distance > policy_radius_m:
            continue
        oid = item.get("id")
        if not isinstance(oid, str) or oid in seen:
            continue
        seen.add(oid)
        enemies.append(item)
    return enemies


# --- naming + deterministic group wording ------------------------------------


def species_entry(species_code: Any) -> Any:
    """Catalog entry for an authoritative species_code/prefab, or None."""
    if not isinstance(species_code, str):
        return None
    return _catalog().identify_by_prefab(species_code)


#: Cardinal numerals for the accusative count wording (after «вижу»).
#: 2-4 use the animate accusative forms; 5-16 are indeclinable in accusative.
#: The perception contract caps observations at 16, so this table is complete.
_NUMERALS = {
    2: "двух",
    3: "трёх",
    4: "четырёх",
    5: "пять",
    6: "шесть",
    7: "семь",
    8: "восемь",
    9: "девять",
    10: "десять",
    11: "одиннадцать",
    12: "двенадцать",
    13: "тринадцать",
    14: "четырнадцать",
    15: "пятнадцать",
    16: "шестнадцать",
}


def _noun_phrase(species_code: Any, count: Any, *, lower_bound: bool) -> str | None:
    entry = species_entry(species_code)
    forms = _catalog().ru_count_forms(entry)
    if forms is None:
        return None
    if type(count) is not int or not 1 <= count <= MAX_PERCEPTION_OBS:
        return None
    one, one_lower, gen_pl = forms
    if count == 1:
        return one_lower if lower_bound else one
    return f"{_NUMERALS[count]} {gen_pl}"


def group_warning_text(
    species_code: Any, count: Any, *, lower_bound: bool = False
) -> str | None:
    """Deterministic single-species group warning (MARTIN-PERCEPTION-GROUPS-01).

    one troll: «Вижу тролля.»; two: «Вижу двух троллей.»; three:
    «Вижу трёх троллей.»; incomplete coverage with two observed:
    «Вижу как минимум двух троллей.». No distance is spoken. None for any
    species the catalog cannot decline exactly — an unknown creature is never
    announced (no fuzzy guess, no reference-knowledge-as-observation).
    """
    if lower_bound:
        noun = _noun_phrase(species_code, count, lower_bound=True)
        return f"Вижу как минимум {noun}." if noun else None
    noun = _noun_phrase(species_code, count, lower_bound=False)
    return f"Вижу {noun}." if noun else None


def enemy_warning_text(species_code: Any) -> str | None:
    """Singular deterministic warning (one confirmed enemy)."""
    return group_warning_text(species_code, 1)


def enemy_groups(enemies: Any) -> list[dict]:
    """Group confirmed enemy rows by CANONICAL species (distinct instance ids).

    Duplicate observation rows never inflate a count; unknown/modded species
    are never grouped (they cannot be named or declined). Each group keeps its
    per-instance provenance (ids in order of appearance).
    """
    groups: dict[str, dict] = {}
    for item in enemies if isinstance(enemies, list) else []:
        if not isinstance(item, dict):
            continue
        code = item.get("species_code")
        oid = item.get("id")
        entry = species_entry(code)
        if entry is None or not isinstance(oid, str) or not oid:
            continue
        forms = _catalog().ru_count_forms(entry)
        if forms is None:
            continue  # cannot be declined -> cannot be announced
        rec = groups.setdefault(
            entry.species_id,
            {
                "species_id": entry.species_id,
                "species_code": code,
                "instance_ids": [],
                "count": 0,
            },
        )
        if oid in rec["instance_ids"]:
            continue  # duplicate rows never inflate the count
        rec["instance_ids"].append(oid)
        rec["count"] = len(rec["instance_ids"])
    return sorted(groups.values(), key=lambda rec: (-rec["count"], rec["species_id"]))


def unclassified_count(enemies: Any) -> int:
    """Confirmed enemy rows whose species cannot be named/declined.

    GROUPS-01 audit G2: unknown species is NOT unknown enemy presence. These
    instances are confirmed hostile/visible/living but can never be announced
    or named; explicit answers must not present their existence as an empty
    scene. Counted by distinct instance id.
    """
    seen: set[str] = set()
    nameable = 0
    for item in enemies if isinstance(enemies, list) else []:
        if not isinstance(item, dict):
            continue
        oid = item.get("id")
        if not isinstance(oid, str) or not oid or oid in seen:
            continue
        seen.add(oid)
        entry = species_entry(item.get("species_code"))
        if entry is not None and _catalog().ru_count_forms(entry) is not None:
            nameable += 1
    return len(seen) - nameable


def enemy_answer_text(enemies: Any, *, lower_bound: bool = False) -> str | None:
    """Deterministic factual answer for explicit враги-вокруг questions.

    Covers every confirmed group in one sentence («Вижу двух троллей и
    грейдворфа.»); None when nothing nameable is confirmed (the caller decides
    between fresh-empty and unavailable wording).
    """
    phrases = []
    for rec in enemy_groups(enemies):
        noun = _noun_phrase(rec["species_code"], rec["count"], lower_bound=lower_bound)
        if noun is None:
            continue
        phrases.append(noun)
    if not phrases:
        return None
    if len(phrases) == 1:
        joined = phrases[0]
    elif len(phrases) == 2:
        joined = f"{phrases[0]} и {phrases[1]}"
    else:
        joined = ", ".join(phrases[:-1]) + f" и {phrases[-1]}"
    prefix = "Вижу как минимум " if lower_bound else "Вижу "
    return f"{prefix}{joined}."


# --- raw-level → displayed-stars normalization (B-ii enrichment) ------------


def stars_from_raw_level(raw_level: Any, naturally_starred: bool | None) -> int | None:
    """Normalize a RAW game level (1/2/3) to displayed stars (0/1/2) ONCE.

    The catalog's ``stars_from_level`` interprets its argument as the DISPLAYED
    star tier (0/1/2). A raw ``Character.GetLevel`` of 1/2/3 must therefore be
    shifted by -1 here and never passed through unchanged (off-by-one). Raw
    level <= 0 or a non-int is UNKNOWN (None); nonstandard/modded levels (> 3)
    fall through to the catalog helper, which returns UNKNOWN (never clamped).
    """
    if type(raw_level) is not int or raw_level <= 0:
        return None
    info = _catalog().stars_from_level(raw_level - 1, naturally_starred)
    return info.stars
