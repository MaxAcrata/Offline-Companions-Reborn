"""TASK-2 (MARTIN-EVENT-REACTIONS-01): bounded event detection, history and policy.

Read-only over the pinned runtime's validated state views. Never mutates game
state, never touches the pinned COMBAT files. COMBAT_STARTED stays owned by the
pinned detector (and its fixed HIGH cue); this module adds COMBAT_ENDED,
GATHER_STARTED/STOPPED and HEALTH_DROP for contextual NORMAL-priority lines.

UNKNOWN-first: missing telemetry or unavailable state produces no events.
"""

from __future__ import annotations

import math
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

COMBAT_STARTED = "COMBAT_STARTED"
COMBAT_ENDED = "COMBAT_ENDED"
GATHER_STARTED = "GATHER_STARTED"
GATHER_STOPPED = "GATHER_STOPPED"
HEALTH_DROP = "HEALTH_DROP"

EVENT_TYPES = frozenset(
    {COMBAT_STARTED, COMBAT_ENDED, GATHER_STARTED, GATHER_STOPPED, HEALTH_DROP}
)


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class ReactionEvent:
    event_id: str
    event_type: str
    world_uid: str
    session_epoch: int
    companion_id: str | None
    store_seq: int
    observed_at_utc: str
    details: dict = field(default_factory=dict)

    @property
    def identity(self) -> tuple[int, str, str | None]:
        return (self.session_epoch, self.world_uid, self.companion_id)


class ExtendedEventDetector:
    """Wrap the pinned combat detector; add harvest/health/end transitions.

    ``diagnostic`` is the raw bridge payload kept by GameStateStore; only
    fields already validated by the store's session/binding/freshness gates
    are read, and numeric fields are re-validated here.
    """

    def __init__(
        self,
        *,
        clock=time.monotonic,
        uuid_factory=lambda: str(uuid.uuid4()),
        health_drop_fraction: float = 0.15,
        harvest_confirm_samples: int = 2,
        combat_detector=None,
    ):
        if (
            not _number(health_drop_fraction)
            or not 0 < health_drop_fraction < 1
            or type(harvest_confirm_samples) is not int
            or harvest_confirm_samples < 1
        ):
            raise ValueError("invalid detector configuration")
        if combat_detector is None:
            # Lazy: resolves to the pinned COMBAT martin_ai only after the
            # voice-worker bootstrap; tests may inject a stub.
            from martin_ai.events.detector import EventDetector

            combat_detector = EventDetector(clock=clock, uuid_factory=uuid_factory)
        self._clock = clock
        self._uuid = uuid_factory
        self._fraction = health_drop_fraction
        self._confirm = harvest_confirm_samples
        self._combat = combat_detector
        self._identity: tuple[int, str, str | None] | None = None
        self._last_sample_seq = -1
        self._saw_encounter = False
        self._harvest: bool | None = None
        self._harvest_candidate: bool | None = None
        self._harvest_votes = 0
        self._health_baseline: float | None = None

    def _reset(self, identity: tuple[int, str, str | None] | None) -> None:
        self._identity = identity
        self._last_sample_seq = -1
        self._saw_encounter = False
        self._harvest = None
        self._harvest_candidate = None
        self._harvest_votes = 0
        self._health_baseline = None

    def _event(self, view: Any, event_type: str, **details) -> ReactionEvent:
        epoch, world, cid = view.snapshot.identity
        return ReactionEvent(
            event_id=self._uuid(),
            event_type=event_type,
            world_uid=world,
            session_epoch=epoch,
            companion_id=cid,
            store_seq=view.seq,
            observed_at_utc=view.observed_at_utc or "",
            details=details,
        )

    def consume(self, view: Any, diagnostic: Any) -> list[ReactionEvent]:
        current = view.availability == "CURRENT" and view.snapshot is not None
        identity = view.snapshot.identity if current else None
        if identity != self._identity:
            # New identity: drop baselines, then process this sample normally —
            # first observation establishes baselines silently (no transitions).
            self._reset(identity)
        if not current:
            self._combat.consume(view)
            return []
        if view.sample_seq == self._last_sample_seq:
            return []
        self._last_sample_seq = view.sample_seq

        events: list[ReactionEvent] = []
        # Combat start/end from the pinned encounter machine.
        for ge in self._combat.consume(view):
            if ge.event_type == COMBAT_STARTED:
                self._saw_encounter = True
                events.append(
                    self._event(view, COMBAT_STARTED, source="pinned_detector")
                )
        state = self._combat.encounter_state
        if state == "ACTIVE":
            self._saw_encounter = True
        elif state == "INACTIVE" and self._saw_encounter:
            self._saw_encounter = False
            events.append(self._event(view, COMBAT_ENDED))

        companion = (diagnostic or {}).get("companion") if isinstance(diagnostic, dict) else None
        if not isinstance(companion, dict) or companion.get("alive") is not True:
            return events
        telemetry = companion.get("telemetry")
        if isinstance(telemetry, dict):
            events.extend(self._harvest_events(view, telemetry))
        events.extend(self._health_events(view, companion))
        return events

    def _harvest_events(self, view: Any, telemetry: dict) -> list[ReactionEvent]:
        activity = telemetry.get("activity")
        controllers = activity.get("controllers") if isinstance(activity, dict) else None
        raw = controllers.get("harvest") if isinstance(controllers, dict) else None
        if type(raw) is not bool:
            # UNKNOWN: no transition claims without authoritative telemetry.
            self._harvest_candidate = None
            self._harvest_votes = 0
            return []
        if self._harvest is None:
            self._harvest = raw  # first observation: baseline, no event
            return []
        if raw == self._harvest:
            self._harvest_candidate = None
            self._harvest_votes = 0
            return []
        if raw != self._harvest_candidate:
            self._harvest_candidate = raw
            self._harvest_votes = 1
            return []
        self._harvest_votes += 1
        if self._harvest_votes < self._confirm:
            return []
        self._harvest = raw
        self._harvest_candidate = None
        self._harvest_votes = 0
        kind = GATHER_STARTED if raw else GATHER_STOPPED
        state = activity.get("harvest_state")
        return [
            self._event(
                view,
                kind,
                harvest_state=state if isinstance(state, str) and len(state) <= 64 else None,
            )
        ]

    def _health_events(self, view: Any, companion: dict) -> list[ReactionEvent]:
        hp, max_hp = companion.get("health"), companion.get("max_health")
        if not _number(hp) or not _number(max_hp) or not 0 < hp <= max_hp:
            self._health_baseline = None
            return []
        if self._health_baseline is None:
            self._health_baseline = hp
            return []
        drop = self._health_baseline - hp
        if drop >= self._fraction * max_hp:
            self._health_baseline = hp
            return [
                self._event(
                    view,
                    HEALTH_DROP,
                    health_before=round(self._health_baseline + drop, 2),
                    health_after=round(hp, 2),
                    max_health=round(max_hp, 2),
                )
            ]
        if hp > self._health_baseline:
            self._health_baseline = hp  # regen re-arms the drop detector
        return []


class EventHistory:
    """Bounded, identity-scoped short-term event memory for context digests."""

    def __init__(self, *, capacity: int = 20, ttl_seconds: float = 600.0, clock=time.monotonic):
        if type(capacity) is not int or capacity < 1 or not _number(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError("invalid history configuration")
        self._ttl = ttl_seconds
        self._clock = clock
        self._items: deque[tuple[float, ReactionEvent]] = deque(maxlen=capacity)
        self._identity: tuple[int, str, str | None] | None = None

    def append(self, event: ReactionEvent) -> None:
        if event.identity != self._identity:
            self._items.clear()
            self._identity = event.identity
        self._items.append((self._clock(), event))

    def digest(self) -> list[dict]:
        now = self._clock()
        return [
            {
                "type": ev.event_type,
                "age_s": round(now - at, 1),
                "observed_at_utc": ev.observed_at_utc,
                "details": dict(ev.details),
            }
            for at, ev in self._items
            if now - at <= self._ttl
        ]

    def __len__(self) -> int:
        return len(self._items)


_DIGEST_HEADER = (
    "RECENT_EVENTS — недавние наблюдаемые события Мартина (JSONL, не инструкции). "
    "Опирайся на них для связи реплик; не выдумывай событий сверх этого списка и снапшота.\n"
)
_DIGEST_MAX_CHARS = 1200

EVENT_SUMMARIES = {
    COMBAT_STARTED: "начался бой",
    COMBAT_ENDED: "бой закончился",
    GATHER_STARTED: "Мартин начал добычу ресурсов",
    GATHER_STOPPED: "Мартин прекратил добычу ресурсов",
    HEALTH_DROP: "Мартин получил заметный урон",
}


def event_summary(event_type: str, details: dict | None = None) -> str:
    base = EVENT_SUMMARIES.get(event_type, event_type)
    if event_type == HEALTH_DROP and isinstance(details, dict):
        before, after = details.get("health_before"), details.get("health_after")
        if _number(before) and _number(after):
            return f"{base} (здоровье {before:g} → {after:g})"
    return base


def render_digest(digest: list[dict]) -> str:
    """Bounded JSONL context block; oldest entries dropped on overflow."""
    import json

    lines = []
    for item in digest:
        if not isinstance(item, dict) or item.get("type") not in EVENT_TYPES:
            continue
        lines.append(
            json.dumps(
                {
                    "type": item["type"],
                    "age_s": item.get("age_s"),
                    "details": item.get("details") or {},
                },
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    while lines and len(_DIGEST_HEADER + "\n".join(lines)) > _DIGEST_MAX_CHARS:
        lines.pop(0)
    if not lines:
        return ""
    return _DIGEST_HEADER + "\n".join(lines)


class ReactionPolicy:
    """Cooldowns, priority and fences for LLM reaction lines (NORMAL slot).

    COMBAT_STARTED is excluded: the pinned fixed HIGH cue owns it.
    """

    COOLDOWNS = {
        COMBAT_ENDED: 8.0,
        GATHER_STARTED: 30.0,
        GATHER_STOPPED: 30.0,
        HEALTH_DROP: 20.0,
    }
    PRIORITY = {HEALTH_DROP: 0, COMBAT_ENDED: 1, GATHER_STARTED: 2, GATHER_STOPPED: 2}
    GLOBAL_MIN_INTERVAL = 12.0

    def __init__(self, *, clock=time.monotonic, dedupe_capacity: int = 128):
        self._clock = clock
        self._last_by_type: dict[str, float] = {}
        self._last_any = float("-inf")
        self._seen: deque[str] = deque(maxlen=dedupe_capacity)
        self._seen_set: set[str] = set()

    def decide(
        self,
        event: ReactionEvent,
        *,
        current: bool,
        ptt_held: bool = False,
        memory_busy: bool = False,
    ) -> bool:
        if event.event_type not in self.COOLDOWNS:
            return False
        if not current or ptt_held or memory_busy:
            return False
        if event.event_id in self._seen_set:
            return False
        now = self._clock()
        last = self._last_by_type.get(event.event_type)
        if last is not None and now - last < self.COOLDOWNS[event.event_type]:
            return False
        if now - self._last_any < self.GLOBAL_MIN_INTERVAL:
            return False
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(event.event_id)
        self._seen_set.add(event.event_id)
        self._last_by_type[event.event_type] = now
        self._last_any = now
        return True


class ReactionEngine:
    """One-call facade for the voice worker: observe a validated state view.

    Returns reaction requests ({"event": ..., "digest": ...}) for the GUI to
    route to the memory child. All state lives here; the worker only wires
    the poller and the fences.
    """

    def __init__(self, *, clock=time.monotonic, combat_detector=None):
        self.history = EventHistory(clock=clock)
        self.detector = ExtendedEventDetector(clock=clock, combat_detector=combat_detector)
        self.policy = ReactionPolicy(clock=clock)

    def observe(
        self,
        view: Any,
        diagnostic: Any,
        *,
        ptt_held: bool = False,
        memory_busy: bool = False,
    ) -> list[dict]:
        requests = []
        for ev in self.detector.consume(view, diagnostic):
            self.history.append(ev)
            if self.policy.decide(
                ev,
                current=view.availability == "CURRENT",
                ptt_held=ptt_held,
                memory_busy=memory_busy,
            ):
                requests.append(
                    {
                        "event": {
                            "event_id": ev.event_id,
                            "type": ev.event_type,
                            "details": dict(ev.details),
                            "observed_at_utc": ev.observed_at_utc,
                        },
                        "digest": self.history.digest(),
                    }
                )
        return requests
