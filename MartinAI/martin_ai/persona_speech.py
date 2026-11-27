"""Speech preparation and output-layer decision contract for Martin persona v1.

Separates raw generated content, accepted display content and bounded spoken
content.  Raw content is never a public diagnostic field.

Decisions (contract §4):
    accepted                  — policy-approved answer + meaning-preserving speech
    speech_skipped            — display kept, speech skipped with visible reason
    rejected_sensitive        — safe neutral notice only; quarantine
    rejected_unverified_claim — safe neutral notice only; quarantine
    rejected_incomplete       — safe notice or complete clause; quarantine if rejected
    cancelled_stale           — no late answer; existing cancellation rules

A pronunciation-only incompatibility is NOT a semantic rejection.
Keeping display intact is NOT valid for secrets or false state/action claims.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from .chasm_facts import contains_known_secret

# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


class Decision(StrEnum):
    ACCEPTED = "accepted"
    SPEECH_SKIPPED = "speech_skipped"
    REJECTED_SENSITIVE = "rejected_sensitive"
    REJECTED_UNVERIFIED_CLAIM = "rejected_unverified_claim"
    REJECTED_INCOMPLETE = "rejected_incomplete"
    CANCELLED_STALE = "cancelled_stale"


# Rejection decisions that require quarantine (no display of raw content).
_QUARANTINE_DECISIONS = frozenset(
    {
        Decision.REJECTED_SENSITIVE,
        Decision.REJECTED_UNVERIFIED_CLAIM,
    }
)

# Safe neutral notices for quarantined content.
_SAFE_NOTICES: dict[Decision, str] = {
    Decision.REJECTED_SENSITIVE: "Ответ не может быть показан.",
    Decision.REJECTED_UNVERIFIED_CLAIM: "Не могу подтвердить это утверждение.",
    Decision.REJECTED_INCOMPLETE: "Ответ неполный.",
    Decision.CANCELLED_STALE: "",
}


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpeechResult:
    """Outcome of processing one generated reply.

    - ``decision``: the typed decision.
    - ``display``: accepted display text, or safe notice for rejections.
    - ``spoken``: bounded spoken text, or None when speech is skipped/rejected.
    - ``speech_reason``: visible bounded reason when speech is skipped.
    - ``turn_id``: conversation/turn identity for rejection tracking.
    """

    decision: Decision
    display: str
    spoken: str | None = None
    speech_reason: str | None = None
    turn_id: str = ""


# ---------------------------------------------------------------------------
# Secret detection
# ---------------------------------------------------------------------------

# Patterns that suggest sensitive content.  Finite coverage, honest limits.
_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_\s-]?key|token|secret|password|пароль|ключ)\s*[:=]\s*\S+"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"[A-Za-z0-9+/]{40,}={0,2}"),  # long base64 blob
)


def detect_sensitive(text: str) -> bool:
    """Return True when text matches a known secret pattern.

    Finite coverage: regex cannot guarantee universal detection.
    """
    return any(p.search(text) for p in _SECRET_PATTERNS)


# ---------------------------------------------------------------------------
# Action / state claim guard
# ---------------------------------------------------------------------------

# Stems suggesting a completed action claim (Russian).
_ACTION_CLAIM_STEMS = (
    "атаковал",
    "атакую",
    "сразил",
    "убил",
    "вылечил",
    "передал",
    "отдал",
    "взял",
    "переключил",
    "включил",
    "выключил",
    "начал",
    "закончил",
    "завершил",
    "выполнил",
    "сделал",
)

# Stems suggesting a current-state claim.
_STATE_CLAIM_STEMS = (
    "вижу",
    "вижу врага",
    "здоров",
    "у меня",
    "мой щит",
    "мое оружие",
    "моё оружие",
)

# Negation markers that flip a claim to non-assertion.
_NEGATION_MARKERS = (
    "не ",
    "нет ",
    "не буду",
    "не стану",
    "не могу",
    "не вижу",
    "не знаю",
    "не атаковал",
    "не выполнял",
)

# Quotation / fiction / hypothetical markers that prevent rejection.
_PROVENANCE_SAFE_MARKERS = (
    "если бы",
    "представь",
    "вообрази",
    "допустим",
    "может быть",
    "может,",
    "наверное",
    "я думаю",
    "мне кажется",
    "цитирую",
    "как ты сказал",
    "в истории",
    "в сказке",
    "в рассказе",
    "вымышленный",
    "придуман",
)

# Provenance phrases that may stand alone as a hedge/attribution prefix.
# A bare prefix attaches its provenance to the assertion it introduces.
_PROVENANCE_BARE_PREFIXES = frozenset(_PROVENANCE_SAFE_MARKERS) | {"может"}

# Punctuation stripped before bare-prefix comparison.
_BARE_PREFIX_PUNCT = " \t\"'«».,;:!?()[]…-"


def _normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def _split_clauses(text: str) -> list[str]:
    """Split text into clauses by sentence/clause boundaries.

    Used for statement-scoped negation: a negation in one clause must not
    whitelist an asserted claim in another clause.
    Splits by: sentence-ending punctuation, commas, and clause connectors.
    """
    import re as _re

    # Split by sentence-ending punctuation, commas, and clause separators.
    clauses = _re.split(r"[.!?;,]\s*|\s+и\s+|\s+но\s+|\s+а\s+", text)
    return [c.strip() for c in clauses if c.strip()]


def _clause_has_negation(clause: str) -> bool:
    """Check if a single clause contains negation."""
    value = _normalize(clause)
    return any(marker in value for marker in _NEGATION_MARKERS)


def _clause_has_provenance(clause: str) -> bool:
    """Check if a single clause contains provenance (quotation/fiction/hypothetical)."""
    value = _normalize(clause)
    return any(marker in value for marker in _PROVENANCE_SAFE_MARKERS)


def _stem_match(text: str, stems: tuple[str, ...]) -> bool:
    """Check if any stem appears as a word (not substring).

    Uses word-boundary matching: "начал" matches "начал" but NOT "начала".
    """
    for stem in stems:
        if re.search(r"\b" + re.escape(stem) + r"\b", text):
            return True
    return False


def _is_bare_provenance_prefix(clause: str) -> bool:
    """True when the clause is only a hedge/attribution marker, no assertion."""
    stripped = _normalize(clause).strip(_BARE_PREFIX_PUNCT)
    return stripped in _PROVENANCE_BARE_PREFIXES


def _provenance_covered(clauses: list[str]) -> set[int]:
    """Clause indices covered by fiction/quotation/hypothetical provenance.

    Provenance attaches to the clause that carries it.  A bare hedge or
    attribution prefix also covers the assertion it introduces (the next
    clause in the same sentence), never unrelated later clauses.
    """
    covered: set[int] = set()
    for index, clause in enumerate(clauses):
        bare = _is_bare_provenance_prefix(clause)
        if bare or _clause_has_provenance(clause):
            covered.add(index)
            if bare and index + 1 < len(clauses):
                covered.add(index + 1)
    return covered


# TASK-2 (MAJOR-1): activity topics corroborated by validated telemetry.
# A claim whose clause topic is covered by current evidence is not treated
# as unverified. Substring stems here are deliberately permissive: they can
# only *relax* rejection when authoritative telemetry corroborates activity.
_EVIDENCE_TOPICS = {
    "gather": ("дерев", "руб", "топор", "камен", "кирк", "добыч", "руд"),
    "combat": ("бой", "битв", "атак", "враг", "удар", "сраж", "убил", "сразил", "меч", "щит"),
    "smelt": ("плавк", "плавиль", "слиток", "печь"),
    "cook": ("готов", "кухн", "котел", "варев"),
    "farm": ("ферм", "грядк", "посад", "урожай", "семен"),
    "fish": ("рыб", "удочк", "улов"),
    "hunt": ("охот", "звер", "кабан", "олень"),
    "repair": ("ремонт", "починк", "постро", "верстак"),
}


def _clause_topics(clause: str) -> set[str]:
    value = _normalize(clause)
    return {
        topic
        for topic, stems in _EVIDENCE_TOPICS.items()
        if any(stem in value for stem in stems)
    }


def evidence_from_facts(facts: dict) -> frozenset[str]:
    """Derive corroborated activity topics from validated snapshot facts."""
    topics: set[str] = set()
    telemetry = facts.get("telemetry") if isinstance(facts, dict) else None
    if not isinstance(telemetry, dict):
        return frozenset()
    activity = telemetry.get("activity")
    controllers = activity.get("controllers") if isinstance(activity, dict) else None
    if isinstance(controllers, dict):
        for key, topic in (
            ("harvest", "gather"),
            ("smelt", "smelt"),
            ("cook", "cook"),
            ("farm", "farm"),
            ("fish", "fish"),
            ("hunt", "hunt"),
            ("repair", "repair"),
            ("upkeep", "repair"),
        ):
            if controllers.get(key) is True:
                topics.add(topic)
    combat = telemetry.get("combat")
    if isinstance(combat, dict) and combat.get("in_combat") is True:
        topics.add("combat")
    return frozenset(topics)


def has_unverified_action_claim(text: str, evidence: frozenset[str] | None = None) -> bool:
    """Return True when text asserts a completed action without evidence.

    Finite coverage: regex cannot prove universal semantic truth.
    Statement-scoped: negation in one clause does NOT whitelist a claim in
    another clause.  Word-boundary matching prevents substring false positives.
    Provenance scope: fiction/quotation/hypothetical markers attach to the
    relevant clause (and to the assertion a bare attribution prefix
    introduces), never as blanket permission for the whole sentence.
    TASK-2: ``evidence`` (corroborated activity topics from validated
    telemetry) relaxes rejection only for clauses whose topic is covered.
    """
    # Split by sentences first, then by clauses within each sentence.
    import re as _re

    sentences = _re.split(r"[.!?]\s+", text)
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        clauses = _split_clauses(sentence)
        covered = _provenance_covered(clauses)
        for index, clause in enumerate(clauses):
            if index in covered:
                continue
            # Skip clauses with negation (they deny, not assert).
            if _clause_has_negation(clause):
                continue
            if _stem_match(_normalize(clause), _ACTION_CLAIM_STEMS):
                if evidence and (_clause_topics(clause) & evidence):
                    continue
                return True
    return False


def has_unverified_state_claim(text: str) -> bool:
    """Return True when text asserts current state without evidence.

    Finite coverage.  Statement-scoped negation.
    Negative perception statements ("не вижу") are safe uncertainty.
    Negative behavior claims ("не атакую") are current-state claims about
    the independently controlled NPC and need evidence.
    """
    clauses = _split_clauses(text)
    for clause in clauses:
        value = _normalize(clause)
        # Provenance markers prevent rejection.
        if _clause_has_provenance(clause):
            continue
        # Safe negative perception/uncertainty statements first.
        safe_negative = (
            "не вижу",
            "не знаю",
            "не могу подтвердить",
            "не могу сказать",
            "не слышу",
            "не чувствую",
            "не замеч",
        )
        if any(s in value for s in safe_negative):
            continue
        # Check for positive state claims.
        if _stem_match(value, _STATE_CLAIM_STEMS):
            return True
        # Negative behavior claims about NPC are still current-state claims.
        negative_behavior = (
            "не атакую",
            "не атакуем",
            "не сражаю",
            "не бегу",
            "не двигаю",
            "не иду",
            "не использую",
        )
        if any(b in value for b in negative_behavior):
            return True
    return False


# ---------------------------------------------------------------------------
# Speech transformations
# ---------------------------------------------------------------------------

# Stage-direction patterns: *...* but NOT **bold**.
# Use negative lookbehind/ahead to avoid matching double-asterisk bold.
_STAGE_PATTERNS = (
    re.compile(r"(?<!\*)\*(?!\*)[^*]+(?<!\*)\*(?!\*)"),
    re.compile(r"\([^)]*\)"),
    re.compile(r"\[[^\]]*\]"),
)

# Markup characters to strip.
_MARKUP_CHARS = re.compile(r"[*_`#~]")

# Code blocks.
_CODE_BLOCK = re.compile(r"```.*?```", re.S)

# URLs.
_URL = re.compile(r"https?://\S+")

# Unicode confusables: map to Latin or skip.
_CONFUSABLES = {
    "а": "a",  # Cyrillic а → Latin a (for pronunciation)
    "е": "e",
    "о": "o",
    "р": "p",
    "с": "c",
    "у": "y",
    "х": "x",
}

# Number words for supported spoken forms (finite).
_NUMBER_WORDS = {
    "0": "ноль",
    "1": "один",
    "2": "два",
    "3": "три",
    "4": "четыре",
    "5": "пять",
    "6": "шесть",
    "7": "семь",
    "8": "восемь",
    "9": "девять",
    "10": "десять",
    "12": "двенадцать",
    "30": "тридцать",
    "50": "пятьдесят",
    "100": "сто",
}

# Unit spoken forms (only applied after a numeric measurement).
_UNIT_WORDS = {
    "%": "процентов",
    "м": "метров",
    "км": "километров",
    "с": "секунд",
    "мин": "минут",
    "ч": "часов",
    "hp": "здоровья",
}

# Maximum spoken text length.
MAX_SPOKEN_CHARS = 2000

# Finite stage-direction vocabulary (gesture/tone/sound).
_STAGE_WORDS = frozenset(
    {
        "вздыхает",
        "вздох",
        "улыбается",
        "улыбка",
        "кивает",
        "кивок",
        "пожимает плечами",
        "хмыкает",
        "хмык",
        "смотрит",
        "молчит",
        "пауза",
        "поворачивается",
        "садится",
        "встаёт",
        "встает",
        "испуганно",
        "спокойно",
        "тихо",
        "громко",
        "сухо",
    }
)


def _remove_stage_directions(text: str) -> str:
    """Remove stage directions by bounded grammar.

    Finite stage-direction grammar: only remove recognized stage forms.
    - *...* single-asterisk stage directions (gesture, tone) → removed
    - (...) containing ONLY stage-direction words (gesture/tone/sound) → removed
    - (...) with any other content (qualifiers, quantities, conditions) → KEPT
    - [...] containing a recognized stage-direction/annotation form → removed
    - [...] with any other content (quantities, names, negations) → KEPT
      (brackets dropped, inner words preserved)
    """
    # Stage-direction markers: single asterisk (not **bold**).
    text = re.sub(r"(?<!\*)\*(?!\*)[^*]+(?<!\*)\*(?!\*)", " ", text)

    def _paren_replacer(m: re.Match) -> str:
        inner = m.group(0)[1:-1].strip().lower()
        # Remove ONLY if content is a recognized stage direction.
        if inner in _STAGE_WORDS:
            return " "
        # Keep everything else: qualifiers, quantities, conditions, etc.
        return m.group(0)

    text = re.sub(r"\([^)]*\)", _paren_replacer, text)

    # Bracket annotations: removed only for recognized stage/annotation forms.
    def _bracket_replacer(m: re.Match) -> str:
        inner = m.group(0)[1:-1].strip()
        # Empty or pure-markup annotation → removed.
        if not inner or re.fullmatch(r"[\W_]+", inner):
            return " "
        # Finite recognized stage-direction form → removed.
        lowered = inner.lower()
        if lowered in _STAGE_WORDS or lowered.split()[0] in _STAGE_WORDS:
            return " "
        # Meaningful single- or multi-word content is retained, brackets dropped.
        return " " + inner + " "

    text = re.sub(r"\[[^\]]*\]", _bracket_replacer, text)

    return text


def _format_numbers(text: str) -> str:
    """Convert supported numbers/units to spoken forms.

    Finite mapping.  Unknown numbers are left as-is (not stripped).
    Order: digit+unit pairs FIRST, then standalone numbers.
    Example: "50 м" → "50 метров" → "пятьдесят метров".
    """
    result = text
    # FIRST: convert digit+unit pairs (before numbers become words).
    for unit, word in _UNIT_WORDS.items():
        result = re.sub(
            r"(\d+)\s*" + re.escape(unit) + r"\b",
            r"\1 " + word,
            result,
        )
    # THEN: convert remaining numbers to words.
    for num, word in _NUMBER_WORDS.items():
        result = re.sub(r"\b" + num + r"\b", word, result)
    return result


def prepare_speech(display: str) -> tuple[str | None, str | None]:
    """Convert accepted display text to bounded spoken form.

    Returns (spoken, skip_reason):
    - spoken: bounded spoken text, or None if speech should be skipped.
    - skip_reason: visible bounded reason when skipped.

    Meaning preservation: subjects, polarity/negation, quantities, comparisons,
    conditions, quotation and fictional framing are preserved.
    """
    if not isinstance(display, str) or not display.strip():
        return None, "empty"

    text = display

    # Remove code blocks and URLs entirely (speech skip content).
    text = _CODE_BLOCK.sub(" ", text)
    text = _URL.sub(" ", text)

    # Remove stage directions (bounded grammar).
    text = _remove_stage_directions(text)

    # Remove markup characters.
    text = _MARKUP_CHARS.sub("", text)

    # Format supported numbers/units.
    text = _format_numbers(text)

    # Collapse whitespace.
    text = " ".join(text.split())

    if not text:
        return None, "empty_after_cleanup"

    if len(text) > MAX_SPOKEN_CHARS:
        # Bound at safe sentence boundary.
        truncated = text[:MAX_SPOKEN_CHARS]
        # Find last sentence boundary.
        last_period = max(
            truncated.rfind(". "),
            truncated.rfind("! "),
            truncated.rfind("? "),
            truncated.rfind(".\n"),
        )
        if last_period > MAX_SPOKEN_CHARS // 2:
            text = truncated[: last_period + 1]
        else:
            # No safe boundary; skip rather than split meaning.
            return None, "too_long_no_safe_boundary"

    return text, None


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def process_reply(
    raw: str,
    *,
    turn_id: str = "",
    cancelled: bool = False,
    evidence: frozenset[str] | None = None,
) -> SpeechResult:
    """Process one generated reply through the output-layer decision contract.

    raw is the raw model output.  It is NEVER exposed in the result for
    rejections.  For accepted/speech_skipped, display is the policy-approved
    text (which may be the raw text itself when no transformation is needed).
    TASK-2: ``evidence`` carries activity topics corroborated by validated
    telemetry; corroborated action claims are not rejected as unverified.
    """
    if cancelled:
        return SpeechResult(
            decision=Decision.CANCELLED_STALE,
            display="",
            spoken=None,
            speech_reason=None,
            turn_id=turn_id,
        )

    if not isinstance(raw, str) or not raw.strip():
        return SpeechResult(
            decision=Decision.REJECTED_INCOMPLETE,
            display=_SAFE_NOTICES[Decision.REJECTED_INCOMPLETE],
            spoken=None,
            speech_reason=None,
            turn_id=turn_id,
        )

    # Sensitive content check (strongest rejection): finite patterns AND the
    # exact configured known-secret values.
    if detect_sensitive(raw) or contains_known_secret(raw):
        return SpeechResult(
            decision=Decision.REJECTED_SENSITIVE,
            display=_SAFE_NOTICES[Decision.REJECTED_SENSITIVE],
            spoken=None,
            speech_reason=None,
            turn_id=turn_id,
        )

    # Unverified action/state claim check.
    if has_unverified_action_claim(raw, evidence) or has_unverified_state_claim(raw):
        return SpeechResult(
            decision=Decision.REJECTED_UNVERIFIED_CLAIM,
            display=_SAFE_NOTICES[Decision.REJECTED_UNVERIFIED_CLAIM],
            spoken=None,
            speech_reason=None,
            turn_id=turn_id,
        )

    # Accepted display: use raw text as display (policy-approved).
    display = raw.strip()

    # Speech preparation.
    spoken, skip_reason = prepare_speech(display)

    if spoken is None:
        return SpeechResult(
            decision=Decision.SPEECH_SKIPPED,
            display=display,
            spoken=None,
            speech_reason=skip_reason,
            turn_id=turn_id,
        )

    return SpeechResult(
        decision=Decision.ACCEPTED,
        display=display,
        spoken=spoken,
        speech_reason=None,
        turn_id=turn_id,
    )


def spoken_for_display(
    answer: str | SpeechResult, result: SpeechResult | None = None
) -> str | None:
    """Map a displayed answer to bounded spoken text, or None for an explicit skip.

    One shared speech owner for every consumer:
    - a SpeechResult answer is used directly (its spoken form, or None);
    - the turn/session-bound ``result`` (a dialogue's last outcome) is honored
      only when its exact display matches ``answer``, so a rejected or
      cancelled turn can never reuse a previous accepted outcome;
    - otherwise the answer is processed through the shared decision pipeline.

    A configured known secret is never returned, even from a precomputed
    outcome.
    """
    if isinstance(answer, SpeechResult):
        spoken = answer.spoken
    elif isinstance(result, SpeechResult) and result.display == answer:
        spoken = result.spoken
    else:
        spoken = process_reply(answer).spoken
    if spoken is not None and contains_known_secret(spoken):
        return None
    return spoken


# ---------------------------------------------------------------------------
# Rejected-turn tracking
# ---------------------------------------------------------------------------


@dataclass
class RejectedTurnTracker:
    """Track rejected turns by conversation/turn identity.

    Nonsecret reasons only.  No automatic regeneration.
    Never promotes rejected content into confirmed facts.
    """

    _rejected: dict[str, str] = field(default_factory=dict)

    def record(self, turn_id: str, reason: str) -> None:
        if not turn_id:
            return
        self._rejected[turn_id] = reason

    def is_rejected(self, turn_id: str) -> bool:
        return turn_id in self._rejected

    def reason(self, turn_id: str) -> str | None:
        return self._rejected.get(turn_id)

    def clear(self) -> None:
        self._rejected.clear()

    def __len__(self) -> int:
        return len(self._rejected)
