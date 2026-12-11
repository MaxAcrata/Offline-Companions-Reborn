"""Bounded in-memory dialogue state for one conversation and game session (§2).

Tracks only what the conversation itself established: the active topic, the
last unambiguously discussed creature, and any goal the player stated. Player
statements are kept apart from verified game facts — this block never claims
that an observation is current, and it is dropped on a world/session/companion
change or when a new conversation starts.
"""

from __future__ import annotations

import re
from collections import deque

MAX_GOAL_CHARS = 120
MAX_TOPIC_CHARS = 80
_MAX_MENTIONS = 4

#: Phrases that make a player turn a stated intention rather than a question.
_INTENT_MARKERS = (
    "давай",
    "пойдём",
    "пойдем",
    "пошли",
    "идём",
    "идем",
    "хочу",
    "надо",
    "нужно",
    "соберём",
    "соберем",
    "пойду",
    "будем",
)

_REFERENCE_WORDS = ("он ", "она ", "оно ", "его ", "её ", "ее ", "это ", "тогда")
_VISIBILITY_REFERENCE = frozenset({"он", "она", "оно", "они", "его", "ее", "их"})
_VISIBILITY_WORDS = ("рядом", "здесь", "поблизости", "видишь", "видно")


def _short(value, limit):
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    return text[:limit]


def _norm(value):
    return str(value).strip().casefold().replace("ё", "е")


def states_a_goal(text) -> bool:
    """True when the player turn reads as an intention («давай …»)."""
    body = _norm(text)
    return any(marker in body for marker in _INTENT_MARKERS)


def has_reference(text) -> bool:
    """True when a turn points back at the previous topic («он», «это», «тогда»)."""
    body = " " + _norm(text) + " "
    return any(word in body for word in _REFERENCE_WORDS)


def _creatures():
    from . import creatures

    return creatures


def creature_label(species_id, name=None):
    """Verified Russian name for a catalog species, else the passed name."""
    entry = _creatures().BY_SPECIES_ID.get(species_id)
    if entry is not None:
        return entry.ru_name.lower()
    return _short(name, 64)


class DialogueState:
    """Small, bounded, identity-scoped conversation memory."""

    def __init__(self, *, identity=None):
        self._identity = identity
        self._topic = None
        self._creature = None
        self._goal = None
        self._awaiting_visibility = False
        self._visibility_focus = None
        self._last_creature_observation = None
        self._mentions: deque[tuple[str, str]] = deque(maxlen=_MAX_MENTIONS)

    # --- lifecycle -------------------------------------------------------

    def sync_identity(self, identity):
        """A new world/session/companion drops every game reference."""
        if identity != self._identity:
            self.clear()
            self._identity = identity

    def clear(self):
        self._identity = None
        self._topic = None
        self._creature = None
        self._goal = None
        self._awaiting_visibility = False
        self._visibility_focus = None
        self._last_creature_observation = None
        self._mentions.clear()

    # --- observation -----------------------------------------------------

    def note_events(self, digest):
        """Fold this turn's verified events into the topic and creature slots."""
        from martin_live.event_reactions import event_summary

        latest = None
        for item in digest if isinstance(digest, list) else []:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            details = (
                item.get("details") if isinstance(item.get("details"), dict) else {}
            )
            summary = event_summary(kind, details)
            self._topic = _short(summary, MAX_TOPIC_CHARS)
            species_id = details.get("species_id")
            label = creature_label(species_id, details.get("target_name"))
            if label:
                self._creature = label
                latest = (item.get("observed_at_utc"), species_id)
                self._remember_mention(species_id, label)
        if latest is not None and latest != self._last_creature_observation:
            self._visibility_focus = None
            self._last_creature_observation = latest

    def note_player(self, text):
        """Track the player's own words: an intention, never a game fact."""
        if states_a_goal(text):
            self._goal = _short(text, MAX_GOAL_CHARS)
        for species_id, label in self._named_creatures(text):
            self._remember_mention(species_id, label)

    def note_answer(self, answer):
        """A short topic hint from the answer keeps references resolvable."""
        label = _short(answer, MAX_TOPIC_CHARS)
        if label and len(label) <= 40:
            self._topic = label

    def _remember_mention(self, species_id, label):
        row = (species_id, label)
        if row in self._mentions:
            self._mentions.remove(row)
        self._mentions.append(row)

    def _named_creatures(self, text):
        """Exact catalog names the player used (no fuzzy guessing)."""
        body = _norm(text)
        found = []
        catalog = _creatures()
        for entry in catalog.CREATURES:
            forms = catalog.ru_count_forms(entry) or ()
            names = {entry.ru_name, entry.en_name, *entry.aliases, *forms}
            if any(
                re.search(r"(?<!\w)" + re.escape(_norm(name)) + r"(?!\w)", body)
                for name in names
                if _norm(name)
            ):
                found.append((entry.species_id, entry.ru_name.lower()))
        return found

    def is_visibility_followup(self, text):
        body = _norm(text)
        words = set(re.findall(r"\w+", body))
        if self._awaiting_visibility and (
            body.startswith(("я про ", "про "))
            or (len(words) <= 3 and self._named_creatures(text))
        ):
            return True
        return bool(
            words.intersection(_VISIBILITY_WORDS)
            and (
                words.intersection(_VISIBILITY_REFERENCE) or self._named_creatures(text)
            )
        )

    def resolve_visible_creature(self, text):
        explicit = self._named_creatures(text)
        if len(explicit) == 1:
            species_id, _ = explicit[0]
        elif not explicit and self._visibility_focus is not None:
            species_id = self._visibility_focus
        else:
            catalog = _creatures().BY_SPECIES_ID
            candidates = {
                species
                for species, _ in (explicit or self._mentions)
                if species in catalog
            }
            species_id = next(iter(candidates)) if len(candidates) == 1 else None
        self._awaiting_visibility = species_id is None
        self._visibility_focus = species_id
        return species_id

    # --- readers ---------------------------------------------------------

    @property
    def creature(self):
        return self._creature

    @property
    def goal(self):
        return self._goal

    @property
    def topic(self):
        return self._topic

    def candidate_creatures(self):
        """Distinct creatures the conversation has established, newest last."""
        seen, rows = set(), []
        for _species_id, label in self._mentions:
            if label in seen:
                continue
            seen.add(label)
            rows.append(label)
        return rows

    def ambiguous(self, text):
        """Two plausible references: the player must disambiguate.

        Only an explicit back-reference («он», «это», «тогда») with more than
        one established creature is ambiguous; naming a creature is not.
        """
        if not has_reference(text):
            return None
        candidates = self.candidate_creatures()
        if len(candidates) != 2:
            return None
        return tuple(candidates)

    # --- prompt block ----------------------------------------------------

    def block(self):
        """Bounded prompt block; empty when nothing is remembered."""
        lines = []
        if self._topic:
            lines.append(f"Тема: {self._topic}")
        if self._creature:
            lines.append(f"Последнее обсуждённое существо: {self._creature}")
        if self._goal:
            lines.append(f"Игрок сказал о своих планах: «{self._goal}»")
        if not lines:
            return ""
        candidates = self.candidate_creatures()
        guidance = (
            "«Он», «это» и «тогда» относятся к этой теме, если игрок не назвал "
            "другое. Это состояние беседы, а не факты игры: текущие условия "
            "берутся только из снапшота, прошлые наблюдения — только из "
            "RECENT_EVENTS."
        )
        if len(candidates) > 1:
            guidance += (
                " В беседе упоминались: "
                + ", ".join(candidates)
                + ". Если из вопроса неясно, кто имеется в виду, задай один "
                "короткий уточняющий вопрос."
            )
        return (
            "DIALOGUE_STATE — текущая беседа:\n"
            + "\n".join(lines)
            + "\n"
            + guidance
            + "\n"
        )
