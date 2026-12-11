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

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum

from .secrets import contains_known_secret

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

# AUDIT-FIX (F1): imperfective first-person/present verb forms that an
# ongoing corroborated activity CAN support. The evidence exemption applies
# only when the clause itself asserts one of these forms for the corroborated
# topic — never to result verbs, so in_combat does not prove a kill.
_ONGOING_ACTION_STEMS = {
    "gather": (
        "рублю",
        "рубим",
        "рубить",
        "копаю",
        "копаем",
        "копать",
        "добываю",
        "добывать",
        "пилю",
        "пилить",
        "заготавлива",
        "собираю",
        "собираем",
    ),
    "combat": (
        "атакую",
        "атакуем",
        "атаковать",
        "сражаюсь",
        "сражаемся",
        "дерусь",
        "драться",
        "бьюсь",
        "биваться",
        "отбиваюсь",
        "обороня",
    ),
    "smelt": ("плавлю", "плавим", "плавить"),
    "cook": ("готовлю", "готовим", "готовить", "варю", "варить"),
    "farm": ("полваю", "полива", "сажаю", "сажать", "ухажива", "возделыва"),
    "fish": ("ловлю", "ловим", "ловить", "рыбач"),
    "hunt": ("охочусь", "охотимся", "преследу"),
    "repair": ("чиню", "чиним", "чинить", "ремонтирую", "латаю"),
}

# AUDIT-FIX (F1): result/state-change verbs no activity telemetry can prove
# (the contract reports no kills, pickups, transfers or mode-change outcomes).
# Unconditionally unverified even when the clause topic matches evidence.
_RESULT_CLAIM_STEMS = (
    "убил",
    "сразил",
    "взял",
    "передал",
    "отдал",
    "вылечил",
    "переключил",
    "включил",
    "выключил",
    "сделал",
    "выполнил",
    "атаковал",
    "добил",
    "повалил",
    "поджёг",
    "поджег",
)

# Onset wording an ongoing corroborated controller can support
# ("Я начал рубить дерево" while harvest=True).
_ONGOING_ONSET_STEMS = ("начал", "начинаю", "начинаем", "приступил", "взялся")

# CONTEXT-GROUNDING-01 (G02): completed-work claims. Current activity
# telemetry corroborates an ongoing process, never a finished result —
# these stems are rejected regardless of evidence.
_COMPLETION_CLAIM_STEMS = (
    "срубил",
    "добыл",
    "нарубил",
    "накопал",
    "собрал",
    "выплавил",
    "приготовил",
    "починил",
    "поймал",
    "нашёл",
    "нашел",
    "построил",
    "закончил",
    "завершил",
    "выполнил",
)

# CONTEXT-GROUNDING-01 (P3/P4/P6): assertions about the PLAYER's state.
# Player state is never exported; any positive or negative assertion is
# unverified. Questions to the player and explicit uncertainty are safe.
_PLAYER_CLAIM_PATTERNS = (
    re.compile(r"у тебя\s+(?:сейчас\s+)?(?:\d|осталось|мало|здоров|хп|жизн|ран)"),
    re.compile(r"тво[йеёя]\s+(?:здоров|жизн|хп|уровень|ран)"),
    re.compile(
        r"\bты\s+(?:ранен|рана|здоров|здорова|на пределе|при смерти|"
        r"истекаешь|не ранен|не здоров)"
    ),
    re.compile(r"тебе\s+(?:осталось|нужно лечиться|плохо)"),
    re.compile(r"мы оба\s+(?:выжил|ранен|здоров|жив|при смерти)"),
)
_PLAYER_SAFE_MARKERS = (
    "не знаю",
    "не могу",
    "не вижу",
    "не определ",
    "не переда",
    "неизвестн",
    "скажи сам",
    "не в курсе",
)


_PLAYER_CLAUSE_SPLIT = re.compile(r"(?<!\d)[,;:](?!\d)\s*|\s+—\s+|\s+(?:но|а|и)\s+")
_QUESTION_WORDS = (
    "где",
    "куда",
    "когда",
    "сколько",
    "кто",
    "что",
    "как",
    "какой",
    "какая",
    "какие",
    "какое",
    "почему",
    "зачем",
)


def _clause_is_question(value: str) -> bool:
    """AUDIT-FIX (F4): question scope for one player-state clause.

    A clause is interrogative when it keeps its question mark, contains the
    question particle ``ли`` (embedded question) or opens with a question
    word. A trailing ``?`` does NOT exempt earlier declarative clauses of the
    same sentence: ``Ты ранен, нужна помощь?`` still asserts ``ты ранен``.
    """
    stripped = value.strip()
    if stripped.endswith("?"):
        return True
    if re.search(r"\bли\b", stripped):
        return True
    first = stripped.split(maxsplit=1)[0] if stripped else ""
    return any(first.startswith(word) for word in _QUESTION_WORDS)


def has_unverified_player_claim(text: str, facts: dict | None = None) -> bool:
    """Finite guard: assertions about the player's state.

    Clause-scoped (AUDIT-FIX F4): an uncertainty marker or a question exempts
    only the clause it governs, never independent assertions elsewhere in the
    sentence. Negated assertions ("ты не ранен") still claim unknown state
    and are rejected.

    CONTEXT-02: when the Bridge publishes validated ``player.health``, a health
    assertion about the player that matches those numbers is corroborated.
    Every other player-state assertion (injury, trend, unknown or absent
    telemetry) stays unverified.
    """
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence_value = _normalize(sentence)
        for clause in _PLAYER_CLAUSE_SPLIT.split(sentence):
            value = _normalize(clause)
            if not value.strip():
                continue
            # Question about the player's state is not an assertion.
            if _clause_is_question(value):
                continue
            # Uncertainty inside this clause ("не знаю, ...") is safe.
            if any(marker in value for marker in _PLAYER_SAFE_MARKERS):
                continue
            if any(pattern.search(value) for pattern in _PLAYER_CLAIM_PATTERNS):
                if isinstance(facts, dict) and _player_health_corroborated(
                    value, facts, sentence_value
                ):
                    continue
                return True
    return False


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

    # Split by sentence-ending punctuation (never inside a decimal number
    # like "40.5" or "39,5"), commas and clause separators.
    clauses = _re.split(
        r"(?<!\d)[.!?]\s*|(?<!\d)[,;](?!\d)\s*|\s+и\s+|\s+но\s+|\s+а\s+", text
    )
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
    "gather": ("дерев", "древес", "руб", "топор", "камен", "кирк", "добыч", "руд"),
    "combat": (
        "бой",
        "битв",
        "атак",
        "враг",
        "удар",
        "сраж",
        "убил",
        "сразил",
        "меч",
        "щит",
    ),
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


def _ongoing_claim_corroborated(value: str, evidence: frozenset[str]) -> bool:
    """AUDIT-FIX (F1): narrow evidence exemption for one action clause.

    ``value`` is the normalized clause. Telemetry corroborates only the
    specific ongoing action of a corroborated topic: the clause must assert
    an imperfective (or onset) form belonging to that topic. Result verbs
    (kills, pickups, transfers, mode changes) are never exempt — activity
    does not prove them. This is meaning-based, not a forbidden-word list:
    the exemption requires BOTH topic match AND ongoing grammar match.
    """
    if not evidence:
        return False
    if any(stem in value for stem in _RESULT_CLAIM_STEMS):
        return False
    onset = any(stem in value for stem in _ONGOING_ONSET_STEMS)
    for topic in _clause_topics(value) & evidence:
        if onset:
            return True
        if any(stem in value for stem in _ONGOING_ACTION_STEMS[topic]):
            return True
    return False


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


def has_unverified_action_claim(
    text: str, evidence: frozenset[str] | None = None
) -> bool:
    """Return True when text asserts a completed action without evidence.

    Finite coverage: regex cannot prove universal semantic truth.
    Statement-scoped: negation in one clause does NOT whitelist a claim in
    another clause.  Word-boundary matching prevents substring false positives.
    Provenance scope: fiction/quotation/hypothetical markers attach to the
    relevant clause (and to the assertion a bare attribution prefix
    introduces), never as blanket permission for the whole sentence.
    TASK-2: ``evidence`` (corroborated activity topics from validated
    telemetry) relaxes rejection only for clauses whose topic is covered.
    AUDIT-FIX (F1): the exemption is narrowed to the specific corroborated
    ongoing action — the clause must assert an ongoing/onset form of that
    topic; result verbs (kill, victory, pickup, transfer, mode change) are
    never corroborated by activity telemetry.
    """
    # Split by sentences first, then by clauses within each sentence.
    sentences = re.split(r"[.!?]\s+", text)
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
            normalized = _normalize(clause)
            # G02: completed work is never corroborated by activity telemetry.
            if _stem_match(normalized, _COMPLETION_CLAIM_STEMS):
                return True
            gathering = _stem_match(
                normalized, ("собираю", "собираем")
            ) and "gather" in _clause_topics(normalized)
            if gathering or _stem_match(normalized, _ACTION_CLAIM_STEMS):
                if _ongoing_claim_corroborated(normalized, evidence or frozenset()):
                    continue
                return True
    return False


_HEALTH_AMBIGUOUS_OPS = re.compile(
    r"\b(?:не|нет|больше|меньше|более|менее|свыше|ниже|выше|около|примерно|почти)\b"
)

# ROUND 4 (T2, default-deny): the round-3 verb blacklist was default-allow —
# an unknown subject/verb shape ("противник сохранил 40 здоровья") or a
# verbless elliptical clause ("а тролль — тоже 40 здоровья") inherited
# Martin's snapshot. A verb blacklist can never establish subject ownership,
# so a numeric health-assertion segment now corroborates ONLY when it
# explicitly names Martin ("у меня") or is a subjectless current/maximum/
# percentage continuation built exclusively from health role vocabulary.
_HEALTH_CONTINUATION_STEMS = (
    "здоров",
    "жизн",
    "максимальн",
    "максимум",
    "максимума",
    "процент",
)
_HEALTH_CONTINUATION_EXACT = frozenset({"из", "хп"})


def _subjectless_health_continuation(segment: str) -> bool:
    """True only when every word in the segment is health role vocabulary.

    ``segment`` is expected in ``_normalize`` form (lowercase, ё→е). Any
    other subject, verb or modifier makes the health clause unsupported,
    and the sentence stays unverified.
    """
    words = re.findall(r"[a-zа-яе]+", segment)
    return bool(words) and all(
        word in _HEALTH_CONTINUATION_EXACT
        or word.startswith(_HEALTH_CONTINUATION_STEMS)
        for word in words
    )


def _health_numbers_corroborated(value: str, facts: dict, sentence: str = "") -> bool:
    """AUDIT-FIX (F3) + AUDIT-REREMEDIATION (R4/R6 review S2): the FULL
    health assertion must agree with the snapshot — for the RIGHT subject
    and field.

    Subject gate: Martin's snapshot corroborates only assertions whose
    possessor is Martin ("у меня"); opponent/player health is not
    transmitted by this contract, so "у тролля 40 здоровья" or a sentence
    mixing possessors stays unverified (matching a number must not confirm
    a different subject's claim).
    Role-bound values: ``N`` (current), ``N из M`` (current+maximum),
    ``N%`` / ``N процентов`` (ratio), ``N максимального …`` and
    ``максимум N`` (maximum). Negation and comparison wording ("не 40",
    "больше 40", "меньше 40") asserts something equality cannot verify —
    such claims stay unverified. Scope is the whole sentence, so a later
    connected value ("40 здоровья и 999 максимального здоровья") cannot
    escape validation by landing in its own split clause; an unrecognized
    maximum phrasing is never validated as CURRENT health merely because
    the number happens to match. Rounding tolerance of 0.5 covers
    one-decimal display. Missing or non-positive data is UNKNOWN.
    """
    health, max_health = facts.get("health"), facts.get("max_health")
    if (
        type(health) not in (int, float)
        or type(max_health) not in (int, float)
        or not math.isfinite(health)
        or not math.isfinite(max_health)
        or max_health <= 0
        or not 0 <= health <= max_health
    ):
        return False
    scope = sentence or value
    possessors = re.findall(r"\bу\s+([a-zа-яё]+)", scope)
    if not possessors or any(p != "меня" for p in possessors):
        return False
    # AUDIT ROUND 3/4 (T2): one Martin possessor must not grant sentence-wide
    # authority to another subject. Every numeric health-assertion segment
    # must belong to Martin: either it carries its own "у меня" possessor, or
    # it is a recognized subjectless current/maximum/percentage continuation
    # of a Martin-health assertion (joined by "и"/punctuation, no subject,
    # verb or modifier). Any other subject or unsupported health clause
    # rejects the whole sentence — default-deny, not a verb blacklist.
    for segment in re.split(r"[,:;]|\s+и\s+|\s+но\s+|\s+а\s+", scope):
        if (
            re.search(r"\d", segment)
            and (
                "здоров" in segment
                or "жизн" in segment
                or re.search(r"\bхп\b", segment)
            )
            and "у меня" not in segment
            and not _subjectless_health_continuation(segment)
        ):
            return False
    return _health_values_agree(scope, health, max_health)


def _health_values_agree(scope: str, health: float, max_health: float) -> bool:
    """Role-bound numbers in ``scope`` agree with one validated health pair.

    Subject-agnostic core shared by Martin's own-health check and the player's
    (CONTEXT-02) check: every numeric health value must match the field its
    wording names (current / maximum / percentage). Subject gating stays with
    the callers.
    """
    if _HEALTH_AMBIGUOUS_OPS.search(scope):
        return False
    numbers = list(re.finditer(r"\d+(?:[.,]\d+)?", scope))
    if not numbers:
        return False

    def close(a: float, b: float) -> bool:
        return abs(a - b) <= 0.51

    consumed: list[tuple[int, int]] = []
    for match in re.finditer(
        r"(\d+(?:[.,]\d+)?)\s*(?:%|процентов|процента|процент\b)", scope
    ):
        percent = float(match.group(1).replace(",", "."))
        if not 0 <= percent <= 100 or not close(percent, health / max_health * 100):
            return False
        consumed.append(match.span(1))
    pair = re.search(r"(\d+(?:[.,]\d+)?)\s+из\s+(\d+(?:[.,]\d+)?)", scope)
    if pair:
        if not close(float(pair.group(1).replace(",", ".")), health) or not close(
            float(pair.group(2).replace(",", ".")), max_health
        ):
            return False
        consumed.extend((pair.span(1), pair.span(2)))
    for match in re.finditer(
        r"(?:максимум|максимальн\w+|максимума)\s+(?:[a-zа-яё]+\s+)?(\d+(?:[.,]\d+)?)",
        scope,
    ):
        if not close(float(match.group(1).replace(",", ".")), max_health):
            return False
        consumed.append(match.span(1))
    for match in re.finditer(
        r"(\d+(?:[.,]\d+)?)\s*(?:[a-zа-яё]+\s+)?(?:максимальн\w*|максимум|максимума)",
        scope,
    ):
        if not close(float(match.group(1).replace(",", ".")), max_health):
            return False
        consumed.append(match.span(1))
    for match in numbers:
        start, end = match.span()
        if any(start >= cs and end <= ce for cs, ce in consumed):
            continue
        before = re.findall(r"[a-zа-яё]+", scope[max(0, start - 40) : start])[-2:]
        if any(w.startswith(("максимальн", "максимум", "максимума")) for w in before):
            return False  # unrecognized maximum shape: never current health
        words = re.findall(r"[a-zа-яё]+", scope[end : end + 40])[:2]
        if not any(
            word.startswith(("здоров", "жизн")) or word == "хп" for word in words
        ):
            return False
        if not close(float(match.group(0).replace(",", ".")), health):
            return False
    return True


# Words that describe the target relation itself; they name no creature and
# need no corroboration beyond the has_target fact (AUDIT-FIX F6).
_TARGET_CONTEXT_WORDS = frozenset(
    {
        "у меня",
        "меня",
        "мне",
        "есть",
        "нет",
        "цель",
        "цели",
        "цел",
        "враг",
        "врага",
        "врагов",
        "сейчас",
        "текущая",
        "текущий",
        "текушее",
        "моя",
        "мое",
        "моему",
        "противник",
        "противника",
        "бои",
        "бою",
        "битва",
        "битвы",
        "не",
        "никакой",
        "пока",
        "стала",
        "снова",
        "опять",
        "изменилась",
        "это",
        "и",
        "а",
        "но",
        "которая",
        "какая",
        "кто",
        "то",
        "его",
        "добыча",
        "ресурс",
        "ресурсы",
        "ресурсов",
        "рубка",
        "работа",
        "работы",
    }
)


def _target_names_agree(value: str, target_name: str | None) -> bool:
    """AUDIT-FIX (F6): a named target must be the telemetry name.

    Any content word in the clause that is not part of the target-relation
    vocabulary must appear in the validated ``target_name``; otherwise the
    clause names a creature the telemetry does not report and stays
    unverified. Presence-only claims (no name) are corroborated by
    has_target alone — nothing about line of sight.
    """
    known = _normalize(target_name or "")
    for token in re.findall(r"[a-zа-яё]{4,}", _normalize(value)):
        if token in _TARGET_CONTEXT_WORDS or token.rstrip("аеоуюёи") in {
            w.rstrip("аеоуюёи") for w in _TARGET_CONTEXT_WORDS
        }:
            continue
        if token not in known:
            return False
    return True


# ---------------------------------------------------------------------------
# CONTEXT-02: player health, biome, enemy sight and weather claims
# ---------------------------------------------------------------------------

# Optional player telemetry: only the validated player block can corroborate a
# claim about the player's own health.  Martin's flat health/max_health never
# stand in for the player's values (and vice versa).
_PLAYER_SUBJECT = re.compile(r"\bтебя\b|\bтво[йеёя]\b|\bты\b")
_MARTIN_SUBJECT = re.compile(r"\bя\b|\bменя\b|\bмне\b|\bмной\b|\bу меня\b|\bмо[йеёя]\b")
_JOINT_SUBJECT = re.compile(r"\bмы\b|\bнас\b|\bнам\b")

# Canonical biome identifiers -> finite Russian reference forms.  Mirrors
# world_context.BIOME_IDENTIFIERS; a biome names one entity's environment and
# never proves enemies, weather, resources or completed actions.
_BIOME_CLAIM_PATTERNS: dict[str, tuple[str, ...]] = {
    "Meadows": (r"\bлуг(?:ах|а|у|е|ов)?\b",),
    "BlackForest": (r"\bчерн\w*\s+лес\w*",),
    "Swamp": (r"\bболот\w*",),
    "Mountain": (r"\bгор(?:ах|ы|у)\b",),
    "Plains": (r"\bравнин\w*",),
    "Mistlands": (r"\bтуманн\w*\s+земл\w*",),
    "Ashlands": (r"\bпепельн\w*\s+земл\w*",),
    "Ocean": (r"\bокеан\w*",),
    "DeepNorth": (r"\b(?:крайн\w*|глубок\w*)\s+север\w*",),
}

# The contract exports no weather field at all, so a present-tense weather
# statement can never be verified.  Finite word set: inflected forms that are
# not listed stay uncovered (documented limit), nothing is guessed.
_WEATHER_WORDS = frozenset(
    {
        "дождь",
        "дождя",
        "дождю",
        "дождем",
        "дожде",
        "дожди",
        "дождик",
        "дождливо",
        "дождит",
        "ливень",
        "ливня",
        "ливнем",
        "снег",
        "снега",
        "снегу",
        "снегом",
        "снеге",
        "снегопад",
        "снежок",
        "снежно",
        "снежная",
        "снежный",
        "гроза",
        "грозы",
        "грозу",
        "грозой",
        "грозе",
        "погода",
        "погоды",
        "погоду",
        "погодой",
        "погоде",
        "метель",
        "метели",
        "метелью",
        "пасмурно",
        "ненастно",
        "ненастье",
        "ветрено",
        "ветер",
        "ветра",
        "ветром",
    }
)

# Conditional / hypothetical / future wording and uncertainty are not
# observations of the current world, so they are not affected by these guards.
_CONDITIONAL_MARKERS = (
    "если",
    "бы ",
    "будет",
    "буду",
    "будем",
    "будь",
    "может",
    "возможно",
    "наверное",
    "когда",
)


def _claim_is_hedged(value: str) -> bool:
    """Question, conditional, hypothetical or future wording (normalized)."""
    if _clause_is_question(value):
        return True
    return any(marker in value for marker in _CONDITIONAL_MARKERS)


def _player_health_pair(facts: dict | None) -> tuple[float, float] | None:
    """Validated player health pair, or None when the block is unknown."""
    player = facts.get("player") if isinstance(facts, dict) else None
    if not isinstance(player, dict):
        return None
    health, max_health = player.get("health"), player.get("max_health")
    if (
        type(health) not in (int, float)
        or type(max_health) not in (int, float)
        or not math.isfinite(health)
        or not math.isfinite(max_health)
        or max_health <= 0
        or not 0 <= health <= max_health
    ):
        return None
    return float(health), float(max_health)


def _player_health_corroborated(value: str, facts: dict, sentence: str = "") -> bool:
    """CONTEXT-02: the player's validated HP corroborates their own numbers.

    Subject gate mirrors Martin's own-health check: every numeric health
    segment must belong to the player (otherwise a mixed sentence could lend
    Martin's authority to the player's value, or the reverse), and the numbers
    must match the field their wording names.
    """
    pair = _player_health_pair(facts)
    if pair is None:
        return False
    scope = sentence or value
    if not _PLAYER_SUBJECT.search(scope):
        return False
    for segment in re.split(r"[,:;]|\s+и\s+|\s+но\s+|\s+а\s+", scope):
        if (
            re.search(r"\d", segment)
            and (
                "здоров" in segment
                or "жизн" in segment
                or re.search(r"\bхп\b", segment)
            )
            and not _PLAYER_SUBJECT.search(segment)
            and not _subjectless_health_continuation(segment)
        ):
            return False
    return _health_values_agree(scope, pair[0], pair[1])


def _entity_biome(facts: dict, subject: str) -> str | None:
    block = facts.get(subject)
    if not isinstance(block, dict):
        return None
    biome = block.get("biome")
    return biome if isinstance(biome, str) and biome else None


def _biome_mentioned(value: str) -> str | None:
    for biome, patterns in _BIOME_CLAIM_PATTERNS.items():
        if any(re.search(pattern, value) for pattern in patterns):
            return biome
    return None


def _biome_claim_supported(value: str, facts: dict) -> bool:
    """A named biome is supported only by the validated biome of that subject."""
    named = _biome_mentioned(value)
    if named is None:
        return False
    if _PLAYER_SUBJECT.search(value):
        return _entity_biome(facts, "player") == named
    if _MARTIN_SUBJECT.search(value):
        return _entity_biome(facts, "martin") == named
    if _JOINT_SUBJECT.search(value):
        player = _entity_biome(facts, "player")
        return player is not None and player == _entity_biome(facts, "martin") == named
    return False


def _weather_mentioned(value: str) -> bool:
    return any(word in _WEATHER_WORDS for word in re.findall(r"[a-zа-яё]+", value))


def has_unverified_world_claim(text: str, facts: dict | None = None) -> bool:
    """CONTEXT-02 finite guard: biome and weather assertions.

    Only ``player.biome`` / ``martin.biome`` can support a named biome, and no
    field in the contract reports weather — so every present-tense weather
    statement is unverified.  Unknown data stays UNKNOWN: a named biome with
    no validated value is rejected, never inferred from the other entity.
    Questions, uncertainty, conditional wording and provenance are not
    observations and stay allowed.
    """
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        # Same clause split as the player-claim guard: keeps the trailing "?"
        # so a question is still recognisable as a question.
        for clause in _PLAYER_CLAUSE_SPLIT.split(sentence):
            value = _normalize(clause)
            if not value.strip():
                continue
            if _clause_has_provenance(clause) or _claim_is_hedged(value):
                continue
            if any(marker in value for marker in _PLAYER_SAFE_MARKERS):
                continue
            if _weather_mentioned(value):
                return True
            if _biome_mentioned(value) is not None and not (
                isinstance(facts, dict) and _biome_claim_supported(value, facts)
            ):
                return True
    return False


# Catalog name forms as comparable stems; built once on first use.
_CREATURE_NAME_FORMS: list[tuple[str, tuple[str, ...]]] | None = None


def _creature_stem(word: str) -> str:
    """Crude case-folded stem for name comparison (no fuzzy species lookup)."""
    for ending in (
        "ами",
        "ями",
        "ов",
        "ев",
        "ей",
        "ой",
        "ый",
        "ая",
        "ое",
        "ые",
        "ий",
        "ью",
        "ам",
        "ям",
        "ах",
        "ях",
        "ом",
        "ем",
        "а",
        "я",
        "о",
        "е",
        "ы",
        "и",
        "у",
        "ю",
        "ь",
        "й",
    ):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def _creature_name_forms() -> list[tuple[str, tuple[str, ...]]]:
    """(species_id, name stems) for every catalog species, longest first."""
    global _CREATURE_NAME_FORMS
    if _CREATURE_NAME_FORMS is None:
        from . import creatures

        forms: list[tuple[str, tuple[str, ...]]] = []
        for entry in creatures.CREATURES:
            for name in (entry.ru_name, entry.en_name):
                tokens = [
                    _creature_stem(token)
                    for token in re.findall(r"[a-zа-яё]+", _normalize(name))
                    if len(token) >= 4
                ]
                if tokens:
                    forms.append((entry.species_id, tuple(tokens)))
        forms.sort(key=lambda item: len(item[1]), reverse=True)
        _CREATURE_NAME_FORMS = forms
    return _CREATURE_NAME_FORMS


def _creature_mentions(value: str) -> set[str]:
    """Species ids explicitly named in ``value`` (greedy longest name match).

    Only catalog names count as a creature mention; any other word is ordinary
    vocabulary.  A compound name wins over its base name, so "грейдворф-громила"
    is the brute, not a plain greydwarf.
    """
    tokens = [_creature_stem(token) for token in re.findall(r"[a-zа-яё]+", value)]
    found: set[str] = set()
    index = 0
    while index < len(tokens):
        for species_id, form in _creature_name_forms():
            if tuple(tokens[index : index + len(form)]) == form:
                found.add(species_id)
                index += len(form)
                break
        else:
            index += 1
    return found


def _confirmed_enemy_species(facts: dict) -> set[str]:
    """Species ids of the validated perception enemies; empty when unusable."""
    if facts.get("perception_status") not in ("available", "partial"):
        return set()
    enemies = facts.get("perception_enemies")
    if not isinstance(enemies, list):
        return set()
    from . import creatures

    confirmed: set[str] = set()
    for row in enemies:
        if not isinstance(row, dict):
            continue
        entry = creatures.identify_by_prefab(row.get("species_code"))
        if entry is not None:
            confirmed.add(entry.species_id)
    return confirmed


def _enemy_sight_corroborated(value: str, sentence: str, facts: dict) -> bool:
    """A validated observation supports "I see <that species>" — nothing more.

    Requires usable perception (available/partial) and every explicitly named
    catalog species to be a confirmed observation.  Wrong species, unknown or
    foreign/stale block, empty scan and unnameable species all stay unverified;
    distance, hostility and intent are not implied.
    """
    scope_all = _normalize(sentence or value)
    if not re.search(r"\bвижу\b|\bвидим\b|\bзаметил\b|\bзамечаю\b", scope_all):
        return False
    # Negated sub-clauses name what is NOT seen; they must not decide the claim.
    asserted = " ".join(
        segment
        for segment in _split_clauses(sentence or value)
        if not _clause_has_negation(segment)
    )
    mentions = _creature_mentions(_normalize(asserted or value))
    if not mentions:
        return False
    confirmed = _confirmed_enemy_species(facts)
    if not confirmed:
        return False
    return mentions <= confirmed


def _state_corroborated(value: str, sentence: str, facts: dict | None) -> bool:
    """CONTEXT-GROUNDING-01: authoritative telemetry can corroborate state.

    AUDIT-FIX (F3/F6) finite rules:
    - negated target possession matches has_target=False;
    - own-health numbers must all match their semantic fields in the
      snapshot (current vs maximum vs percentage), every value validated;
    - target-possession wording is corroborated by has_target=True only when
      every named creature token agrees with the telemetry target_name;
    - visual claims ("вижу") are NEVER corroborated by target/combat flags:
      they establish neither line of sight nor location, so they stay
      unverified unless a dedicated visibility field exists (it does not).
    Everything else stays unverified.
    """
    if not isinstance(facts, dict):
        return False
    telemetry = facts.get("telemetry")
    combat = telemetry.get("combat") if isinstance(telemetry, dict) else None
    combat = combat if isinstance(combat, dict) else {}
    if "у меня" in value:
        if ("нет" in value or "не " in value) and ("цел" in value or "враг" in value):
            return combat.get("has_target") is False
        if "здоров" in value or "хп" in value:
            # AUDIT-REREMEDIATION (R4): validate the FULL sentence, keeping
            # subject/field scope across connected clauses.
            return _health_numbers_corroborated(value, facts, sentence)
        if "цел" in value or "враг" in value:
            if combat.get("has_target") is not True:
                return False
            return _target_names_agree(value, combat.get("target_name"))
        return False
    # AUDIT-FIX (F6): "вижу" is a perception claim. has_target/in_combat do
    # not prove sight of anything, and no authoritative visibility field is
    # part of this contract, so such claims are never state-corroborated.
    # CONTEXT-02: the validated perception list does name confirmed enemies, so
    # it can support a sight claim for exactly those species.
    return _enemy_sight_corroborated(value, sentence, facts)


def has_unverified_state_claim(text: str, facts: dict | None = None) -> bool:
    """Return True when text asserts current state without evidence.

    Finite coverage.  Statement-scoped negation.
    Negative perception statements ("не вижу") are safe uncertainty.
    Negative behavior claims ("не атакую") are current-state claims about
    the independently controlled NPC and need evidence.
    CONTEXT-GROUNDING-01: ``facts`` (validated snapshot) corroborates
    negated target possession, own-health numbers and combat perception.
    """
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        sentence_value = _normalize(sentence)
        for clause in _split_clauses(sentence):
            value = _normalize(clause)
            # Provenance markers prevent rejection.
            if _clause_has_provenance(clause):
                continue
            # Safe negative perception/uncertainty statements first.
            # AUDIT-REREMEDIATION (R6): "вижу только" was removed from this
            # list — restricting a positive perception claim does not supply
            # the missing visibility evidence.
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
                if _state_corroborated(value, sentence_value, facts):
                    continue
                return True
            # AUDIT-REREMEDIATION (R4): a value attached to a health word is
            # a health-state claim even without "у меня" wording, so the
            # second half of a connected assertion cannot escape validation.
            # The FULL sentence is the verification scope in both branches.
            if re.search(r"\d", value) and (
                "здоров" in value or "жизн" in value or re.search(r"\bхп\b", value)
            ):
                # CONTEXT-02: the numbers may belong to Martin (own health) or
                # to the player (optional player.health); each subject is
                # validated against its own field only.
                if isinstance(facts, dict) and (
                    _health_numbers_corroborated(value, facts, sentence_value)
                    or _player_health_corroborated(value, facts, sentence_value)
                ):
                    continue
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


def approved_deterministic_result(text: str, *, turn_id: str = "") -> SpeechResult:
    """AUDIT-REREREVIEW (S1) + ROUND 3 (T1): the turn-bound outcome of a
    DETERMINISTIC route (validated factual rendering, verified target
    warning).

    The claim guards exist to stop unverified GENERATED claims; a
    deterministic renderer states only validated snapshot fields or
    explicitly labeled reference rules. The approval replaces only the
    CLAIM checks — never raw content policy: detect_sensitive and
    contains_known_secret run on the ORIGINAL text BEFORE any speech
    transformation, because dynamic Bridge strings (target/equipment
    names) are data subject to the same filtering and markup cleanup can
    defeat the exact post-cleanup match. A sensitive render returns the
    standard non-spoken rejection with its safe notice; deterministic
    consumers must display that safe notice instead of the raw string.
    """
    if not isinstance(text, str) or not text.strip():
        return SpeechResult(
            decision=Decision.REJECTED_INCOMPLETE,
            display=text if isinstance(text, str) else "",
            spoken=None,
            turn_id=turn_id,
        )
    if detect_sensitive(text) or contains_known_secret(text):
        return SpeechResult(
            decision=Decision.REJECTED_SENSITIVE,
            display=_SAFE_NOTICES[Decision.REJECTED_SENSITIVE],
            spoken=None,
            turn_id=turn_id,
        )
    spoken, skip_reason = prepare_speech(text)
    if spoken is None:
        return SpeechResult(
            decision=Decision.SPEECH_SKIPPED,
            display=text,
            spoken=None,
            speech_reason=skip_reason,
            turn_id=turn_id,
        )
    return SpeechResult(
        decision=Decision.ACCEPTED,
        display=text,
        spoken=spoken,
        turn_id=turn_id,
    )


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def process_reply(
    raw: str,
    *,
    turn_id: str = "",
    cancelled: bool = False,
    evidence: frozenset[str] | None = None,
    facts: dict | None = None,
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
    if (
        has_unverified_action_claim(raw, evidence)
        or has_unverified_state_claim(raw, facts)
        or has_unverified_player_claim(raw, facts)
        or has_unverified_world_claim(raw, facts)
    ):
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
