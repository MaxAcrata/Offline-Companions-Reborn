"""Normalized world context for the LLM: player and companion health/biome.

Pure functions only: no I/O, no game access, no speech, no NPC actions.  This
module is the single source of truth for

* health validation (delegated to ``persona_context.health_ratio`` so there is
  exactly one implementation of the validity rules),
* the descriptive health-state labels, and
* biome identifier normalization (must stay identical to the bridge's
  ``MartinBridge/Http/BiomeValues.cs`` identifiers).

Health states are DESCRIPTIVE for dialogue only.  They never trigger, gate or
change an NPC action, and they never replace the factual routing answers.
"""

from __future__ import annotations

from typing import Any

from .persona_context import RECOVERY_THRESHOLD, health_ratio

# --- health states -----------------------------------------------------------

HEALTHY = "healthy"
LIGHTLY_WOUNDED = "lightly_wounded"
WOUNDED = "wounded"
LOW = "low"
CRITICAL = "critical"
UNKNOWN = "unknown"

# Central thresholds, expressed as fractions of max_health.  The low/critical
# boundary and the wound threshold are documented here once and reused; the
# recovery scene in persona_context begins exactly at RECOVERY_THRESHOLD.
HEALTHY_MIN = 0.75
LIGHTLY_WOUNDED_MIN = 0.50
WOUNDED_MIN = float(RECOVERY_THRESHOLD)  # 0.30 - same boundary, not a new one
LOW_MIN = 0.15

# --- biome identifiers -------------------------------------------------------

MEADOWS = "Meadows"
BLACK_FOREST = "BlackForest"
SWAMP = "Swamp"
MOUNTAIN = "Mountain"
PLAINS = "Plains"
MISTLANDS = "Mistlands"
ASHLANDS = "Ashlands"
OCEAN = "Ocean"
DEEP_NORTH = "DeepNorth"

BIOME_IDENTIFIERS: tuple[str, ...] = (
    MEADOWS,
    BLACK_FOREST,
    SWAMP,
    MOUNTAIN,
    PLAINS,
    MISTLANDS,
    ASHLANDS,
    OCEAN,
    DEEP_NORTH,
)

_BIOME_BY_KEY = {name.lower(): name for name in BIOME_IDENTIFIERS}

# Perception rows are already bounded by the bridge (16 observations); the
# context keeps that bound and never widens it.
MAX_CONTEXT_ENEMIES = 16


def health_pair(health: Any, max_health: Any) -> tuple[float, float] | None:
    """Return (health, max_health) as floats, or None when either is invalid.

    Validity rules live in ``persona_context.health_ratio``: non-numeric,
    boolean, non-finite, non-positive maximum, negative health and
    health > max_health are all rejected.  Invalid values are never
    silently clamped or replaced with zero.
    """
    if health_ratio(health, max_health) is None:
        return None
    return float(health), float(max_health)


def health_pct(health: Any, max_health: Any) -> int | None:
    """Displayed percentage (0..100), or None when the pair is invalid."""
    pair = health_pair(health, max_health)
    if pair is None:
        return None
    value = pair[0] / pair[1] * 100.0
    return int(value + 0.5)


def classify(health: Any, max_health: Any) -> str:
    """Descriptive health state; ``unknown`` for any invalid or missing value."""
    ratio = health_ratio(health, max_health)
    if ratio is None:
        return UNKNOWN
    if ratio >= HEALTHY_MIN:
        return HEALTHY
    if ratio >= LIGHTLY_WOUNDED_MIN:
        return LIGHTLY_WOUNDED
    if ratio >= WOUNDED_MIN:
        return WOUNDED
    if ratio >= LOW_MIN:
        return LOW
    return CRITICAL


def normalize_biome(value: Any) -> str | None:
    """Canonical biome identifier, or None for unknown/unsupported input.

    Unknown, unsupported and combined values ("Meadows, BlackForest") all become
    None: the context never guesses a biome it cannot confirm.
    """
    if not isinstance(value, str):
        return None
    key = value.replace(" ", "").replace("_", "").replace("-", "").lower()
    return _BIOME_BY_KEY.get(key)


def entity_block(health: Any, max_health: Any, biome: Any) -> dict:
    """One entity's LLM-facing block.  Unknown values stay explicitly None."""
    pair = health_pair(health, max_health)
    return {
        "health": pair[0] if pair is not None else None,
        "max_health": pair[1] if pair is not None else None,
        "health_pct": health_pct(health, max_health),
        "health_state": classify(health, max_health),
        "biome": normalize_biome(biome),
    }


def block_from_raw(raw: Any) -> dict:
    """Entity block from an untrusted bridge sub-object (missing → unknown)."""
    if not isinstance(raw, dict):
        return entity_block(None, None, None)
    return entity_block(raw.get("health"), raw.get("max_health"), raw.get("biome"))


def _context_distance(value: Any) -> int | float | None:
    if type(value) is int:
        return value if 0 <= value <= 100 else None
    if type(value) is float and value == value and 0 <= value <= 100:
        return value
    return None


def _context_stars(value: Any) -> int | None:
    # Stars are display tiers computed by the bridge (0/1/2); anything else is
    # unknown.  Enemy levels are never guessed from species knowledge here.
    if type(value) is int and 0 <= value <= 2:
        return value
    return None


def _context_status(status: Any) -> str:
    """Map the routing summary status to the documented LLM-facing statuses.

    The routing layer distinguishes "absent" (no perception block at all) from
    "unavailable" (block present, no usable data).  For the LLM both mean the
    same thing - the current situation cannot be confirmed - so "absent" is
    reported as "unavailable" instead of inventing a new Bridge status.
    """
    if not isinstance(status, str) or not status:
        return "unavailable"
    if status == "absent":
        return "unavailable"
    return status


def perception_block(status: Any, enemies: Any) -> dict:
    """Compact LLM-facing perception summary: identity, distance, stars only.

    Raw entity ids, health, world/session identifiers and transport metadata are
    intentionally dropped: the LLM needs the observation, not its provenance.
    """
    rows: list[dict] = []
    if isinstance(enemies, list):
        for item in enemies:
            if len(rows) >= MAX_CONTEXT_ENEMIES:
                break
            if not isinstance(item, dict):
                continue
            species = item.get("species_code")
            rows.append(
                {
                    "species_code": species
                    if isinstance(species, str) and species
                    else "unknown",
                    "distance_m": _context_distance(item.get("distance_m")),
                    "stars": _context_stars(item.get("stars")),
                }
            )
    return {"status": _context_status(status), "enemies": rows}
