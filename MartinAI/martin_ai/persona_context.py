"""Pure scene builder for Martin persona v1.

Builds bounded scene/style context from a validated app snapshot.
No macro expansion, no model call, no game call.  All inputs are typed
validated data; all outputs are bounded strings for extraContext.

Scene priority (deterministic):
    1. combat    — companion in_combat is True
    2. recovery  — companion health/max_health < 0.30 (max_health > 0)
    3. resting   — companion resting is True
    4. casual    — no supported specialised scene

Provenance flags (hypothetical / user_report / fiction) are NOT physical
scenes.  They annotate the current scene without replacing it.
"""

from __future__ import annotations

import math
from typing import Any

# Recovery threshold: ratio < 0.30 selects recovery; == 0.30 does not.
RECOVERY_THRESHOLD = 0.30

# Scenes, strongest priority first.
SCENE_COMBAT = "combat"
SCENE_RECOVERY = "recovery"
SCENE_RESTING = "resting"
SCENE_CASUAL = "casual"

# Token budget constants (see PERSONA_CONTRACT_EN.md §3.4).
MAX_TOTAL_TOKENS = 4096
OUTPUT_RESERVATION = 384
SAFETY_MARGIN = 64
MAX_STYLE_OVERHEAD_TOKENS = 512

# Context character budget (existing Chasm contract).
MAX_CONTEXT_CHARS = 12000


# ---------------------------------------------------------------------------
# Health ratio
# ---------------------------------------------------------------------------


def health_ratio(health: Any, max_health: Any) -> float | None:
    """Return health/max_health as a float, or None for any invalid input.

    Rules (contract §2.3):
    - Wrong types (including bools as numbers) → None
    - Nonfinite values → None
    - Nonpositive max_health → None
    - Negative health → None
    - Health above max_health → None
    - Do NOT clamp malformed values into apparently valid health.
    """
    if type(health) is not int and type(health) is not float:
        return None
    if type(max_health) is not int and type(max_health) is not float:
        return None
    # Reject bools explicitly (bool is subclass of int).
    if isinstance(health, bool) or isinstance(max_health, bool):
        return None
    try:
        if not math.isfinite(health) or not math.isfinite(max_health):
            return None
    except (OverflowError, ValueError):
        # A JSON integer too large for a float (``10 ** 400``) is not a
        # representable health value: it is an invalid optional field, never a
        # reason to discard the whole snapshot.
        return None
    if max_health <= 0:
        return None
    if health < 0:
        return None
    if health > max_health:
        return None
    return health / max_health


# ---------------------------------------------------------------------------
# Scene selection
# ---------------------------------------------------------------------------


def select_scene(
    *,
    in_combat: bool | None,
    resting: bool | None,
    health: Any,
    max_health: Any,
) -> str:
    """Return the strongest supported scene for the given validated inputs.

    Each input is already validated by game_context / chasm_text.
    None means UNKNOWN, which does NOT select a specialised scene.
    """
    if in_combat is True:
        return SCENE_COMBAT
    ratio = health_ratio(health, max_health)
    if ratio is not None and ratio < RECOVERY_THRESHOLD:
        return SCENE_RECOVERY
    if resting is True:
        return SCENE_RESTING
    return SCENE_CASUAL


# ---------------------------------------------------------------------------
# Scene context block
# ---------------------------------------------------------------------------

_SCENE_INSTRUCTIONS: dict[str, str] = {
    SCENE_COMBAT: (
        "SCENE: combat. Very brief, serious. No invented tactical facts, "
        "no executed actions, no humour."
    ),
    SCENE_RECOVERY: (
        "SCENE: recovery. Serious concern about your own condition. "
        "No humour. Do not infer player injury or broken gear."
    ),
    SCENE_RESTING: (
        "SCENE: resting. Calmer pacing. Do not infer base, campfire, "
        "safety or player rest bonus."
    ),
    SCENE_CASUAL: "",
}


def scene_block(scene: str, *, provenance: str | None = None) -> str:
    """Return a bounded scene instruction block for extraContext.

    provenance is an optional flag (hypothetical / user_report / fiction)
    that annotates the scene without replacing it.
    """
    parts: list[str] = []
    instruction = _SCENE_INSTRUCTIONS.get(scene, "")
    if instruction:
        parts.append("\n" + instruction)
    if provenance:
        parts.append(
            f"\nPROVENANCE: {provenance}. Discuss conditionally; "
            "do not convert to a sensor observation or persistent fact."
        )
    block = "".join(parts)
    return block[:MAX_CONTEXT_CHARS]


# ---------------------------------------------------------------------------
# Humor precedence
# ---------------------------------------------------------------------------

# Humour suppression reasons, strongest first.
HUMOR_SUPPRESS_SESSION = "session_invalid"
HUMOR_SUPPRESS_OFF = "humor_off"
HUMOR_SUPPRESS_STOP_REQUEST = "stop_request"
HUMOR_SUPPRESS_SERIOUS = "serious_context"

_STOP_HUMOR_STEMS = (
    "без шуток",
    "не шути",
    "не до шуток",
    "хватит шутить",
    "не смешно",
)

_SERIOUS_STEMS = (
    "бой",
    "сраж",
    "атак",
    "умира",
    "умер",
    "опас",
    "здоров",
    "хп",
    "щит",
    "оруж",
    "инвентар",
    "координат",
    "сроч",
    "ошиб",
    "серьёз",
    "серьез",
    "тролл",
    "враг",
)


def _normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def humor_suppression(
    *,
    session_valid: bool,
    humor_mode: str,
    user_text: str,
    scene: str,
) -> str | None:
    """Return the suppression reason, or None if humour is permitted.

    Precedence (contract §2.5), strongest restraint downward:
    1. Invalid session → suppress
    2. Explicit humor off or stop request → suppress
    3. Combat / recovery / serious-topic → suppress
    4. Otherwise permitted (rare/moderate cadence applies separately)
    """
    if not session_valid:
        return HUMOR_SUPPRESS_SESSION
    if humor_mode == "off":
        return HUMOR_SUPPRESS_OFF
    value = _normalize(user_text)
    if any(stem in value for stem in _STOP_HUMOR_STEMS):
        return HUMOR_SUPPRESS_STOP_REQUEST
    if scene in (SCENE_COMBAT, SCENE_RECOVERY):
        return HUMOR_SUPPRESS_SERIOUS
    if any(word.startswith(stem) for word in value.split() for stem in _SERIOUS_STEMS):
        return HUMOR_SUPPRESS_SERIOUS
    return None


# ---------------------------------------------------------------------------
# Length policy
# ---------------------------------------------------------------------------

LONG_REQUEST_STEMS = (
    "подробно",
    "расскажи",
    "объясни",
    "историю",
    "история",
    "подробнее",
    "пошагово",
    "расскажи подробно",
    "расскажи подробнее",
    "как работает",
    "как это работает",
)

SHORT_REQUEST_STEMS = (
    "коротко",
    "двумя словами",
    "одним предложением",
    "покороче",
    "в двух словах",
)


def length_mode(user_text: str) -> str:
    """Return 'long', 'short' or 'default' based on explicit user request."""
    value = _normalize(user_text)
    if any(stem in value for stem in SHORT_REQUEST_STEMS):
        return "short"
    if any(stem in value for stem in LONG_REQUEST_STEMS):
        return "long"
    return "default"


# ---------------------------------------------------------------------------
# Combined context assembly
# ---------------------------------------------------------------------------


def build_context(
    *,
    in_combat: bool | None,
    resting: bool | None,
    health: Any,
    max_health: Any,
    humor_mode: str,
    user_text: str,
    session_valid: bool = True,
    provenance: str | None = None,
) -> dict:
    """Build a bounded scene/style context dict.

    Returns a dict with:
    - scene: one of combat/recovery/resting/casual
    - provenance: optional flag or None
    - humor_suppressed: bool
    - humor_reason: suppression reason or None
    - length: 'long'/'short'/'default'
    - context_block: bounded string for extraContext

    Pure function: same inputs → same output.  No I/O.
    """
    scene = select_scene(
        in_combat=in_combat,
        resting=resting,
        health=health,
        max_health=max_health,
    )
    reason = humor_suppression(
        session_valid=session_valid,
        humor_mode=humor_mode,
        user_text=user_text,
        scene=scene,
    )
    ln = length_mode(user_text)
    block = scene_block(scene, provenance=provenance)
    return {
        "scene": scene,
        "provenance": provenance,
        "humor_suppressed": reason is not None,
        "humor_reason": reason,
        "length": ln,
        "context_block": block,
    }


# ---------------------------------------------------------------------------
# Token budget helpers
# ---------------------------------------------------------------------------


def style_budget_available(rendered_tokens: int) -> int:
    """Return how many style/example tokens may still be added.

    rendered_tokens is the FULL rendered prompt token count (from the pinned
    tokenizer).  Returns 0 when the budget is exhausted.
    """
    if type(rendered_tokens) is not int or rendered_tokens < 0:
        return 0
    available = MAX_TOTAL_TOKENS - OUTPUT_RESERVATION - SAFETY_MARGIN - rendered_tokens
    return max(0, min(available, MAX_STYLE_OVERHEAD_TOKENS))


def approx_tokens_from_chars(char_count: int) -> int:
    """Approximate token count from character count (Russian: ~3-4 chars/token).

    Interim measure: real tokenizer measurement is pending (offline tooling).
    This is NOT a substitute for pinned-tokenizer measurement.
    """
    if type(char_count) is not int or char_count < 0:
        return 0
    return char_count // 3


def style_blocks_fit(base_context: str, style_blocks: str) -> bool:
    """Check if required context plus style blocks fit within the token budget.

    Uses character approximation (pending real tokenizer measurement).
    Required input capacity is validated independently of the optional style
    bound: a required base alone over the input budget never fits, even when
    the optional style contribution is empty.
    """
    base_tokens = approx_tokens_from_chars(len(base_context))
    style_tokens = approx_tokens_from_chars(len(style_blocks))
    required_capacity = MAX_TOTAL_TOKENS - OUTPUT_RESERVATION - SAFETY_MARGIN
    if base_tokens > required_capacity:
        return False
    return style_tokens <= style_budget_available(base_tokens)
