"""TASK-2 (MARTIN-EVENT-REACTIONS-01): bounded event detection, history and policy.

Read-only over the pinned runtime's validated state views. Never mutates game
state, never touches the pinned COMBAT files. COMBAT_STARTED stays owned by the
pinned detector (and its fixed HIGH cue); this module adds COMBAT_ENDED,
GATHER_STARTED/STOPPED and HEALTH_DROP for contextual NORMAL-priority lines.

UNKNOWN-first: missing telemetry or unavailable state produces no events.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# AUDIT-REREMEDIATION (R1): the audio worker bootstraps martin_ai from the
# pinned COMBAT runtime BEFORE this project enters sys.path, so
# ``martin_ai.creatures`` (worktree-only) is not reachable as a submodule of
# the already-imported pinned package. Load the catalog by its file path
# anchored to this module instead: one canonical file, no pinned-package
# modification, no mixed packages. In the GUI/memory process the ordinary
# package import wins and identity is shared with every other consumer.
_CATALOG: Any = None


def _creatures() -> Any:
    global _CATALOG
    if _CATALOG is None:
        try:
            from martin_ai import creatures

            _CATALOG = creatures
        except ImportError:
            import importlib.util
            import sys

            path = Path(__file__).resolve().parents[1] / "martin_ai" / "creatures.py"
            spec = importlib.util.spec_from_file_location(
                "martin_live_creature_catalog", path
            )
            if spec is None or spec.loader is None:
                raise
            module = importlib.util.module_from_spec(spec)
            # dataclass resolution needs the module registered before exec.
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                del sys.modules[spec.name]
                raise
            _CATALOG = module
    return _CATALOG


COMBAT_STARTED = "COMBAT_STARTED"
COMBAT_ENDED = "COMBAT_ENDED"
GATHER_STARTED = "GATHER_STARTED"
GATHER_STOPPED = "GATHER_STOPPED"
HEALTH_DROP = "HEALTH_DROP"
# MARTIN-CREATURE-IDENTIFICATION-01 (§7): a new validated target line. Only
# catalog-known species produce it; loss of the target never speaks.
TARGET_ACQUIRED = "TARGET_ACQUIRED"
# MARTIN-PERCEPTION-AUDIO-01 (Stage B): a CONFIRMED-hostile, LOS-visible enemy
# inside the policy radius, before combat starts. Driven by the surrounding
# companion.perception scan (a15_v1), NOT by the combat target. Instance-scoped
# (never name-scoped); unknown species and UNKNOWN in_combat never announce.
ENEMY_SPOTTED = "ENEMY_SPOTTED"

EVENT_TYPES = frozenset(
    {
        COMBAT_STARTED,
        COMBAT_ENDED,
        GATHER_STARTED,
        GATHER_STOPPED,
        HEALTH_DROP,
        TARGET_ACQUIRED,
        ENEMY_SPOTTED,
    }
)

# AUDIT-FIX (F2): documented maximum age for a reaction request. A digest
# supplied from outside never replaces this verification: the event must
# carry a parseable UTC timestamp no older than this bound (and no
# meaningfully in the future) to be admissible at the GUI and at the memory
# child.
MAX_EVENT_AGE_S = 120.0
# Clock-skew allowance: a timestamp up to this many seconds ahead is tolerated.
MAX_EVENT_FUTURE_SKEW_S = 10.0


def event_age_seconds(
    observed_at_utc: Any, *, now: datetime | None = None
) -> float | None:
    """Age of an event in seconds by its UTC timestamp; None when invalid.

    Rejects missing/non-string/oversize values, unparseable timestamps and
    naive datetimes (no local-time guessing).
    """
    if not isinstance(observed_at_utc, str) or not 10 <= len(observed_at_utc) <= 40:
        return None
    try:
        parsed = datetime.fromisoformat(observed_at_utc.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    reference = now if now is not None else datetime.now(UTC)
    return (reference - parsed.astimezone(UTC)).total_seconds()


def event_age_valid(observed_at_utc: Any) -> bool:
    """True only for a parseable timestamp inside the admissible window."""
    age = event_age_seconds(observed_at_utc)
    return age is not None and -MAX_EVENT_FUTURE_SKEW_S <= age <= MAX_EVENT_AGE_S


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


# Baseline sentinel distinguishing "never observed" from "observed no target".
_UNSET = object()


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
        self._target = _UNSET
        # ENEMY_SPOTTED instance tracking (id -> {"votes", "misses", "state",
        # "stars", "species_code", "species_id"}); never name-scoped.
        self._enemies: dict[str, dict] = {}
        # GROUPS-01 per-species group bookkeeping (species_id -> in-flight
        # event id, member ids, failed-delivery count).
        self._groups: dict[str, dict] = {}

    def _reset(self, identity: tuple[int, str, str | None] | None) -> None:
        self._identity = identity
        self._last_sample_seq = -1
        self._saw_encounter = False
        self._harvest = None
        self._harvest_candidate = None
        self._harvest_votes = 0
        self._health_baseline = None
        self._target = _UNSET
        self._enemies = {}
        self._groups = {}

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

        companion = (
            (diagnostic or {}).get("companion")
            if isinstance(diagnostic, dict)
            else None
        )
        if not isinstance(companion, dict) or companion.get("alive") is not True:
            return events
        telemetry = companion.get("telemetry")
        if isinstance(telemetry, dict):
            events.extend(self._harvest_events(view, telemetry))
            events.extend(self._target_events(view, telemetry))
        events.extend(self._health_events(view, companion))
        events.extend(self._perception_events(view, companion))
        return events

    def _target_events(self, view: Any, telemetry: dict) -> list[ReactionEvent]:
        """TARGET_ACQUIRED on a new validated target (transition only).

        Unknown has_target (None) changes nothing; losing the target never
        speaks. Only catalog-known species produce an event, so no automatic
        line can present reference knowledge as an observation of an unknown
        creature, and a tamed boar is never announced as an enemy by species
        alone (hostility of the instance is never claimed here).
        """
        combat = telemetry.get("combat")
        combat = combat if isinstance(combat, dict) else {}
        has = combat.get("has_target")
        if type(has) is not bool:
            return []
        name = combat.get("target_name") if has else None
        if not isinstance(name, str) or not name.strip():
            name = None
        if self._target is _UNSET:
            self._target = name  # first observation: baseline, no warning
            return []
        if name == self._target:
            return []  # no transition
        self._target = name
        if name is None:
            return []  # target lost: invalidate silently (no obsolete claims)
        entry = _creatures().identify_by_name(name)
        if entry is None:
            return []  # UNKNOWN species: no automatic line
        return [
            self._event(
                view,
                TARGET_ACQUIRED,
                target_name=name[:160],
                species_id=entry.species_id,
            )
        ]

    # --- ENEMY_SPOTTED (pre-attack perception, Stage B / GROUPS-01) ---------
    # Stable-transition tuning: a NEW hostile instance must survive
    # ENEMY_CONFIRM_SAMPLES consecutive fresh sightings (flicker suppression)
    # before it joins its species group, and it is forgotten after
    # ENEMY_FORGET_AFTER consecutive misses on COMPLETE scans only (a
    # partial/truncated scan never proves absence). ENEMY_ENTER_RADIUS_M
    # (25 m, = perception policy radius) admits a warning; membership
    # persists up to ENEMY_EXIT_RADIUS_M (bounded radius hysteresis).
    #
    # GROUPS-01: same-species confirmed instances are aggregated into ONE
    # deterministic group warning with Russian count wording (see
    # perception.group_warning_text): one troll / two trolls / lower bound.
    # Per-instance provenance rides inside the group event. A group event
    # covers its CURRENT confirmed members; an added instance triggers ONE
    # update (bigger count), departures stay silent, and an unchanged
    # membership never re-emits. Severity escalation of a delivered member
    # still updates once.
    #
    # Delivery lifecycle (AUDIT-CODEX-PERCEPTION-AUDIO-01 F1/REV2 R2-1/R2-2):
    # an emitted event is NOT delivered speech. One group event is in-flight
    # per species until an explicit correlated ack/nack/release; the ack
    # marks the event's member instances delivered exactly once. Negative
    # resolutions release (no attempt spent) or fail (bounded by
    # ENEMY_MAX_DELIVERY_ATTEMPTS failures: the species group goes quiet
    # until proven loss). Every retry is a NEW event built from the CURRENT
    # sample (visibility/range/combat revalidated by construction).
    ENEMY_CONFIRM_SAMPLES = 2
    ENEMY_FORGET_AFTER = 3
    ENEMY_ENTER_RADIUS_M = 25.0
    ENEMY_EXIT_RADIUS_M = 30.0
    ENEMY_MAX_DELIVERY_ATTEMPTS = 4

    def _perception_events(self, view: Any, companion: dict) -> list[ReactionEvent]:
        """One ENEMY_SPOTTED group event from companion.perception (a15_v1).

        Pre-attack detection, NOT the combat target: CONFIRMED-hostile,
        LOS-visible, living, catalog-nameable enemies inside the enter
        radius, aggregated per canonical species with distinct instance ids
        (duplicate observation rows never inflate a count). Announced only
        while ``in_combat`` is authoritatively ``False``; UNKNOWN is never
        coerced to False. Unknown/modded species and UNKNOWN
        hostility/visibility never announce. At most ONE group event per
        poll (escalation first, then the largest pending group, then the
        nearest): multiple species coalesce without parallel speech owners.
        """
        from . import perception as perception_contract

        raw = companion.get("perception")
        if not isinstance(raw, dict):
            return []  # absent block: freeze tracking, claim nothing
        epoch, world, cid = view.snapshot.identity
        block = perception_contract.validate_perception(
            raw,
            expected_world=world,
            expected_epoch=epoch,
            expected_companion_id=cid,
        )
        if block is None or not perception_contract.perception_usable(block):
            return []  # stale/foreign/malformed/unavailable: UNKNOWN, no change

        present: dict[str, dict] = {}
        for item in perception_contract.hostile_visible_enemies(
            block, policy_radius_m=self.ENEMY_EXIT_RADIUS_M
        ):
            oid = item.get("id")
            code = item.get("species_code")
            if not isinstance(oid, str) or not isinstance(code, str):
                continue
            if perception_contract.enemy_warning_text(code) is None:
                continue  # unknown/undeclinable species: no deterministic line
            present[oid] = item

        for oid, item in present.items():
            code = item["species_code"]
            entry = perception_contract.species_entry(code)
            species_id = getattr(entry, "species_id", None)
            stars = perception_contract.stars_from_raw_level(
                item.get("raw_level"),
                getattr(entry, "naturally_starred", None),
            )
            stars = stars if type(stars) is int else None
            rec = self._enemies.get(oid)
            if rec is None:
                self._enemies[oid] = {
                    "votes": 1,
                    "misses": 0,
                    "state": "observed",
                    "failures": 0,
                    "stars": stars,
                    "delivered_stars": None,
                    "species_code": code,
                    "species_id": species_id,
                }
                continue
            rec["votes"] += 1
            rec["misses"] = 0
            rec["species_code"] = code
            rec["species_id"] = species_id
            known = rec.get("stars")
            if type(known) is not int and type(stars) is int:
                rec["stars"] = stars  # fill in a missing tier; not escalation
            elif type(known) is int and type(stars) is int and stars > known:
                rec["stars"] = stars  # high-water tier of this instance

        # Absence evidence comes ONLY from a complete scan (GROUPS-01/F2): a
        # partial/truncated block is a lower bound, so omitted instances never
        # accumulate misses or retrigger warnings when they reappear.
        complete = (
            block.get("status") == "available" and block.get("truncated") is False
        )
        if complete:
            for oid in [o for o in self._enemies if o not in present]:
                rec = self._enemies[oid]
                rec["misses"] += 1
                if rec["misses"] >= self.ENEMY_FORGET_AFTER:
                    del self._enemies[oid]  # lost: a later re-acquisition re-announces
        # Species with no tracked members left drop their group bookkeeping,
        # so a proven loss + re-acquisition is a fresh bounded lifecycle.
        live_species = {rec.get("species_id") for rec in self._enemies.values()}
        for species_id in [s for s in self._groups if s not in live_species]:
            del self._groups[species_id]

        # Per-species confirmed members inside the ENTER radius (the group).
        members_by_species: dict[str, list[tuple[float, str, dict]]] = {}
        for oid, item in present.items():
            rec = self._enemies.get(oid)
            if rec is None:
                continue
            if rec["votes"] < self.ENEMY_CONFIRM_SAMPLES:
                continue  # stable-transition hysteresis
            distance = item.get("distance_m")
            if type(distance) not in (int, float) or distance > (
                self.ENEMY_ENTER_RADIUS_M
            ):
                continue  # policy radius; presence hysteresis uses EXIT above
            species_id = rec.get("species_id")
            if not isinstance(species_id, str):
                continue
            members_by_species.setdefault(species_id, []).append(
                (float(distance), oid, rec)
            )

        eligible: list[tuple[int, float, str, dict, bool]] = []
        for species_id, members in members_by_species.items():
            group = self._groups.setdefault(
                species_id,
                {
                    "in_flight_event_id": None,
                    "in_flight_ids": [],
                    "in_flight_tiers": {},
                    "failures": 0,
                },
            )
            if group.get("in_flight_event_id") is not None:
                continue  # one in-flight group event per species
            if group.get("failures", 0) >= self.ENEMY_MAX_DELIVERY_ATTEMPTS:
                continue  # bounded pending: quiet until proven loss
            pending = [m for m in members if m[2].get("state") != "delivered"]
            escalated = any(
                m[2].get("state") == "delivered"
                and type(m[2].get("delivered_stars")) is int
                and type(m[2].get("stars")) is int
                and m[2]["stars"] > m[2]["delivered_stars"]
                for m in members
            )
            if not pending and not escalated:
                continue  # unchanged delivered membership: silent
            nearest = min(m[0] for m in members)
            eligible.append((-len(pending), nearest, species_id, group, escalated))

        telemetry = companion.get("telemetry")
        combat = telemetry.get("combat") if isinstance(telemetry, dict) else None
        combat = combat if isinstance(combat, dict) else {}
        if combat.get("in_combat") is not False:
            # Announce strictly BEFORE combat: only an authoritative False
            # opens the gate; True/UNKNOWN never announce and UNKNOWN is
            # never coerced to False. Eligible groups stay pending.
            return []
        if not eligible:
            return []
        # At most one group warning per poll: severity escalation first (a
        # rising danger), then the largest pending group, then the nearest.
        eligible.sort(key=lambda row: (0 if row[4] else 1, row[0], row[1]))
        _neg, _near, species_id, group, escalation = eligible[0]
        members = sorted(members_by_species[species_id], key=lambda m: m[0])
        code = members[0][2]["species_code"]
        instance_ids = [m[1] for m in members]
        member_records = [
            {
                "id": m[1],
                "species_code": m[2]["species_code"],
                "distance_m": round(m[0], 1),
                "stars": m[2].get("stars"),
            }
            for m in members
        ]
        max_stars = max(
            (m[2].get("stars") for m in members if type(m[2].get("stars")) is int),
            default=None,
        )
        event = self._event(
            view,
            ENEMY_SPOTTED,
            species_code=code,
            species_id=species_id,
            count=len(instance_ids),
            instance_ids=instance_ids,
            members=member_records,
            lower_bound=block.get("status") == "partial",
            stars=max_stars,
            escalation=escalation,
        )
        # Emission is NOT delivery: the group event is in-flight until its
        # correlated ack/nack/release (F1). The ADMITTED member tiers are
        # frozen here (G1): delivery evidence is this representation, never
        # the mutable current tier state read later.
        group["in_flight_event_id"] = event.event_id
        group["in_flight_ids"] = list(instance_ids)
        group["in_flight_tiers"] = {m["id"]: m["stars"] for m in member_records}
        return [event]

    def ack_event(self, event_id: Any, delivered: Any = None) -> bool:
        """Exactly-once delivery acknowledgement for one ENEMY_SPOTTED group.

        Commits ONLY the delivered representation (GROUPS-01 audit G1):
        ``delivered`` is the final approved group's member/tier evidence from
        the child's regenerated line (list of {"id", "stars"}); without it the
        event's ADMITTED members and their emission-time tiers are committed.
        The mutable current tier state is never read as delivery evidence, so
        a severity observed while in flight can not be silently committed by
        an earlier delivery. Duplicate/unknown ids commit nothing.
        """
        if not isinstance(event_id, str):
            return False
        for group in self._groups.values():
            if group.get("in_flight_event_id") != event_id:
                continue
            tiers = group.get("in_flight_tiers") or {}
            plan: list[tuple[str, int | None]] = []
            if isinstance(delivered, list):
                for item in delivered:
                    if not isinstance(item, dict):
                        plan = []
                        break
                    oid = item.get("id")
                    if not isinstance(oid, str) or not oid:
                        plan = []
                        break
                    stars = item.get("stars")
                    # Tier evidence: the delivered entry's tier, else the
                    # admitted tier; never the mutable current state.
                    tier = (
                        stars
                        if type(stars) is int
                        else tiers.get(oid)
                        if type(tiers.get(oid)) is int
                        else None
                    )
                    plan.append((oid, tier))
            if not plan:
                plan = [
                    (oid, stars if type(stars) is int else None)
                    for oid, stars in tiers.items()
                ]
            for oid, tier in plan:
                rec = self._enemies.get(oid)
                if rec is None:
                    continue
                rec["state"] = "delivered"
                rec["delivered_stars"] = tier
            group["in_flight_event_id"] = None
            group["in_flight_ids"] = []
            group["in_flight_tiers"] = {}
            return True
        return False

    def nack_event(self, event_id: Any) -> bool:
        """Genuine failed delivery attempt (child/speech rejection, timeout):
        counts against the bounded retry budget of the species group."""
        return self._resolve_in_flight(event_id, failed=True)

    def release_event(self, event_id: Any) -> bool:
        """Admission release / cancellation (no attempt spent)."""
        return self._resolve_in_flight(event_id, failed=False)

    def _resolve_in_flight(self, event_id: Any, *, failed: bool) -> bool:
        if not isinstance(event_id, str):
            return False
        for group in self._groups.values():
            if group.get("in_flight_event_id") != event_id:
                continue
            group["in_flight_event_id"] = None
            group["in_flight_ids"] = []
            group["in_flight_tiers"] = {}
            if failed:
                group["failures"] = group.get("failures", 0) + 1
            return True
        return False

    def discard_in_flight(self, *, keep_event_id: Any = None) -> None:
        """Cancellation (PTT/reconnect/rebind/unrelated turn): unacked group
        events die here; the sightings return to pending and any later
        emission is a NEW, revalidated event, never a blind replay.
        ``keep_event_id`` spares the admission owned by the turn being
        established by the reaction's own /react forward (R2-1).
        """
        keep = keep_event_id if isinstance(keep_event_id, str) else None
        for group in self._groups.values():
            if group.get("in_flight_event_id") is None:
                continue
            if keep is not None and group.get("in_flight_event_id") == keep:
                continue
            group["in_flight_event_id"] = None
            group["in_flight_ids"] = []
            group["in_flight_tiers"] = {}

    def _harvest_events(self, view: Any, telemetry: dict) -> list[ReactionEvent]:
        activity = telemetry.get("activity")
        controllers = (
            activity.get("controllers") if isinstance(activity, dict) else None
        )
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
                harvest_state=state
                if isinstance(state, str) and len(state) <= 64
                else None,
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

    def __init__(
        self, *, capacity: int = 20, ttl_seconds: float = 600.0, clock=time.monotonic
    ):
        if (
            type(capacity) is not int
            or capacity < 1
            or not _number(ttl_seconds)
            or ttl_seconds <= 0
        ):
            raise ValueError("invalid history configuration")
        self._ttl = ttl_seconds
        self._clock = clock
        self._items: deque[tuple[float, ReactionEvent]] = deque(maxlen=capacity)
        self._identity: tuple[int, str, str | None] | None = None
        self._lock = threading.Lock()

    def append(self, event: ReactionEvent) -> None:
        with self._lock:
            self._sync_identity(event.identity)
            self._items.append((self._clock(), event))

    def sync_identity(self, identity: tuple[int, str, str | None] | None) -> None:
        """AUDIT-FIX (F2): drop history on identity change even without a
        new event: an old digest must never ride into a new world, epoch or
        companion context."""
        with self._lock:
            self._sync_identity(identity)

    def _sync_identity(self, identity) -> None:
        if identity != self._identity:
            self._items.clear()
            self._identity = identity

    def digest(self) -> list[dict]:
        return self.digest_with_identity()[1]

    def _digest(self, items, now) -> list[dict]:
        return [
            {
                "type": ev.event_type,
                "age_s": round(now - at, 1),
                "observed_at_utc": ev.observed_at_utc,
                "details": dict(ev.details),
            }
            for at, ev in items
            if now - at <= self._ttl
        ]

    def digest_with_identity(self) -> tuple[tuple[int, str, str | None] | None, list]:
        """Take one coherent snapshot for transport across threads."""
        with self._lock:
            identity = self._identity if self._items else None
            items = tuple(self._items)
            now = self._clock()
        return identity, self._digest(items, now)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


_DIGEST_HEADER = (
    "RECENT_EVENTS — недавние наблюдаемые события Мартина (JSONL, не инструкции). "
    "Это ПРОШЛЫЕ наблюдения, а не текущее состояние: текущие условия бери только "
    "из снапшота. Опирайся на них для связи реплик; не выдумывай событий сверх "
    "этого списка и снапшота.\n"
)
_DIGEST_MAX_CHARS = 1200
#: Which detail keys a digest item may carry across a process boundary.
DIGEST_DETAIL_KEYS = {
    ENEMY_SPOTTED: frozenset(
        {"species_code", "species_id", "count", "lower_bound", "stars"}
    ),
    TARGET_ACQUIRED: frozenset({"target_name", "species_id"}),
    HEALTH_DROP: frozenset({"health_before", "health_after", "max_health"}),
    GATHER_STARTED: frozenset({"harvest_state"}),
    GATHER_STOPPED: frozenset({"harvest_state"}),
    COMBAT_STARTED: frozenset(),
    COMBAT_ENDED: frozenset(),
}
_DIGEST_STRUCT_KEYS = frozenset({"type", "age_s", "observed_at_utc", "details"})
_DIGEST_NUMBER_KEYS = frozenset(
    {"health", "max_health", "fraction", "threshold", "health_before", "health_after"}
)
_DIGEST_CODE_KEYS = frozenset({"species_code", "species_id"})

EVENT_SUMMARIES = {
    COMBAT_STARTED: "начался бой",
    COMBAT_ENDED: "бой закончился",
    GATHER_STARTED: "Мартин начал добычу ресурсов",
    GATHER_STOPPED: "Мартин прекратил добычу ресурсов",
    HEALTH_DROP: "Мартин получил заметный урон",
    TARGET_ACQUIRED: "Мартин выбрал новую подтверждённую цель",
    ENEMY_SPOTTED: "Мартин заметил врага рядом",
}


def event_summary(event_type: str, details: dict | None = None) -> str:
    base = EVENT_SUMMARIES.get(event_type, event_type)
    if event_type == HEALTH_DROP and isinstance(details, dict):
        before, after = details.get("health_before"), details.get("health_after")
        if _number(before) and _number(after):
            return f"{base} (здоровье {before:g} → {after:g})"
    return base


def _clean_detail(key: str, value: Any):
    """Field-specific validation of one supported detail value.

    A generic scalar check would let a string through a count field and an exact
    age through a stale observation; each field carries its own contract.
    """
    if key in _DIGEST_CODE_KEYS:
        if not isinstance(value, str) or not 1 <= len(value) <= 32:
            return None
        if not all(c.islower() or c.isdigit() or c == "_" for c in value):
            return None
        return value
    if key == "count":
        return value if type(value) is int and 1 <= value <= 16 else None
    if key == "stars":
        return value if type(value) is int and 0 <= value <= 2 else None
    if key == "lower_bound":
        return value if value is True or value is False else None
    if key == "target_name":
        if not isinstance(value, str) or not 1 <= len(value) <= 160:
            return None
        return value
    if key == "harvest_state":
        if not isinstance(value, str) or not 1 <= len(value) <= 64:
            return None
        return value
    if key in _DIGEST_NUMBER_KEYS:
        return value if _number(value) else None
    return None


def sanitize_digest(items: Any) -> list[dict]:
    """Keep only supported fields of a digest that arrived from outside.

    Anything unknown, mistyped, oversized or too old is dropped — the digest is
    data from another process, never instructions and never free-form claims.
    """
    result = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or set(item) - _DIGEST_STRUCT_KEYS:
            continue
        kind = item.get("type")
        if kind not in DIGEST_DETAIL_KEYS:
            continue
        # F7: expiry comes from the OBSERVATION time, never from a declared age.
        observed = item.get("observed_at_utc")
        age = event_age_seconds(observed)
        if age is None or not -MAX_EVENT_FUTURE_SKEW_S <= age <= MAX_EVENT_AGE_S:
            continue
        details = item.get("details")
        details = details if isinstance(details, dict) else {}
        allowed = DIGEST_DETAIL_KEYS[kind]
        clean = {}
        for key, value in details.items():
            if key not in allowed:
                continue
            cleaned = _clean_detail(key, value)
            if cleaned is not None:
                clean[key] = cleaned
        result.append(
            {
                "type": kind,
                "age_s": round(age, 1),
                "observed_at_utc": observed,
                "details": clean,
            }
        )
    return result


def _keywords(text: Any) -> set[str]:
    if not isinstance(text, str):
        return set()
    tokens = set()
    for raw in text.casefold().replace("ё", "е").split():
        word = "".join(c for c in raw if c.isalnum())
        if len(word) >= 4:
            tokens.add(word)
    return tokens


def select_relevant_events(digest: Any, question: Any, *, limit: int = 3) -> list[dict]:
    """Up to ``limit`` recent events that plausibly relate to this question.

    Ranking is deterministic: shared words with the event summary and the known
    Russian creature name first, then recency. Chronological order is preserved
    in the returned slice so the model reads the events as a sequence.
    """
    if type(limit) is not int or limit < 1:
        raise ValueError("invalid_digest_limit")
    items = sanitize_digest(digest)
    if not items:
        return []
    asked = _keywords(question)
    scored = []
    for position, item in enumerate(items):
        text = event_summary(item["type"], item["details"])
        species_id = item["details"].get("species_id")
        if isinstance(species_id, str):
            entry = _creatures().BY_SPECIES_ID.get(species_id)
            if entry is not None:
                text += " " + entry.ru_name
        overlap = len(asked & _keywords(text))
        # Newer events win ties: position is chronological.
        scored.append((overlap, position, item))
    scored.sort(key=lambda row: (-row[0], -row[1]))
    chosen = sorted(scored[:limit], key=lambda row: row[1])
    return [row[2] for row in chosen]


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
        # §7: one short line per new target, never per poll.
        TARGET_ACQUIRED: 25.0,
        # Stage B: re-acquisition pacing per instance (see decide()'s key);
        # a first sighting of a NEW instance is never held back by this.
        ENEMY_SPOTTED: 8.0,
    }
    PRIORITY = {
        HEALTH_DROP: 0,
        TARGET_ACQUIRED: 0,
        ENEMY_SPOTTED: 0,
        COMBAT_ENDED: 1,
        GATHER_STARTED: 2,
        GATHER_STOPPED: 2,
    }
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
        # Stage B cooldown/change policy: ENEMY_SPOTTED is paced per
        # (identity, instance, stars) key, so a NEW dangerous instance or a
        # severity escalation is never hidden by a recent same-species (or
        # any) line — only a repeat of the same instance at the same tier in
        # the SAME identity is held back.
        key = event.event_type
        if event.event_type == ENEMY_SPOTTED:
            key = self._enemy_key(event)
        now = self._clock()
        last = self._last_by_type.get(key)
        if last is not None and now - last < self.COOLDOWNS[event.event_type]:
            return False
        if event.event_type != ENEMY_SPOTTED and now - self._last_any < (
            self.GLOBAL_MIN_INTERVAL
        ):
            return False
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(event.event_id)
        self._seen_set.add(event.event_id)
        if event.event_type != ENEMY_SPOTTED:
            # Legacy types commit pacing at admission (unchanged behavior).
            self._commit(event)
        return True

    def commit_delivery(self, event: ReactionEvent, delivered: Any = None) -> None:
        """AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): pacing commits ONLY on an
        explicit delivery acknowledgement for ENEMY_SPOTTED — a rejected or
        lost warning never consumes the cooldown of its (identity, species,
        count, tier) key. GROUPS-01 (G1): ``delivered`` is the spoken
        representation; its key is what gets paced, so a delivery that shrank
        to a smaller group can never suppress the fuller update it did not
        speak.
        """
        self._commit(event, delivered=delivered)

    @staticmethod
    def _enemy_key(event: ReactionEvent, delivered: Any = None) -> str:
        """Pacing key: identity + species + count + tier (GROUPS-01).

        A grown group (count change) or a severity escalation is an
        important change with a fresh key; an unchanged delivered membership
        (same key) is paced by the cooldown. Audit G1: when a delivered
        representation is given, the key reflects WHAT WAS SPOKEN (its count
        and tier), so a delivery that shrank to a smaller group can never
        suppress the fuller update it did not speak.
        """
        count = event.details.get("count")
        stars = event.details.get("stars")
        if isinstance(delivered, list) and delivered:
            rows = [
                d
                for d in delivered
                if isinstance(d, dict) and isinstance(d.get("id"), str)
            ]
            if rows:
                count = len(rows)
                tiers = [d.get("stars") for d in rows]
                stars = max((t for t in tiers if type(t) is int), default=None)
        return (
            f"{event.event_type}|{event.world_uid}|{event.session_epoch}"
            f"|{event.companion_id}|{event.details.get('species_id')}"
            f"|{count}|{stars}"
        )

    def _commit(self, event: ReactionEvent, delivered: Any = None) -> None:
        key = event.event_type
        if event.event_type == ENEMY_SPOTTED:
            key = self._enemy_key(event, delivered)
        now = self._clock()
        self._last_by_type[key] = now
        self._last_any = now


class ReactionEngine:
    """One-call facade for the voice worker: observe a validated state view.

    Returns reaction requests for the GUI to route to the memory child. All
    state lives here; the worker only wires the poller and the fences.

    AUDIT-FIX (F2): every request carries the FULL event identity (event_id,
    world_uid, session_epoch, companion_id) plus its UTC timestamp, so the
    GUI and the memory child can compare origin against the current binding
    and validated snapshot before generation and before speech. Requests
    whose timestamp is missing, unparseable or outside the documented
    maximum age are not emitted at all.

    AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): an emitted ENEMY_SPOTTED request is
    NOT a delivered warning. Admitted requests go in-flight until an explicit
    ack (delivery boundary) or nack/timeout/discard; cooldown pacing commits
    only on ack. The GUI echoes the request's capture generation so a stale
    acknowledgement can never deliver the wrong capture.
    """

    #: An unacked request older than this is resolved negatively (bounded
    #: retry) instead of waiting forever for a lost acknowledgement.
    IN_FLIGHT_TIMEOUT_S = 20.0

    def __init__(self, *, clock=time.monotonic, combat_detector=None):
        self._clock = clock
        self.history = EventHistory(clock=clock)
        self.detector = ExtendedEventDetector(
            clock=clock, combat_detector=combat_detector
        )
        self.policy = ReactionPolicy(clock=clock)
        # event_id -> (ReactionEvent, admitted_at, capture_generation)
        self._in_flight: dict[str, tuple[ReactionEvent, float, int | None]] = {}

    def observe(
        self,
        view: Any,
        diagnostic: Any,
        *,
        ptt_held: bool = False,
        memory_busy: bool = False,
        capture_generation: int | None = None,
    ) -> list[dict]:
        self._sweep_in_flight()
        current = view.availability == "CURRENT" and view.snapshot is not None
        if current:
            self.history.sync_identity(view.snapshot.identity)
        requests = []
        for ev in self.detector.consume(view, diagnostic):
            self.history.append(ev)
            if not event_age_valid(ev.observed_at_utc):
                # Invalid or stale origin timestamp: keep it in history for
                # context accounting but never request a reaction on it. An
                # undelivered sighting is released, not consumed (F1).
                self.detector.release_event(ev.event_id)
                continue
            if self.policy.decide(
                ev,
                current=current,
                ptt_held=ptt_held,
                memory_busy=memory_busy,
            ):
                request = {
                    "event": {
                        "event_id": ev.event_id,
                        "type": ev.event_type,
                        "details": dict(ev.details),
                        "observed_at_utc": ev.observed_at_utc,
                        "world_uid": ev.world_uid,
                        "session_epoch": ev.session_epoch,
                        "companion_id": ev.companion_id,
                        "store_seq": ev.store_seq,
                    },
                    "digest": self.history.digest(),
                }
                if ev.event_type == TARGET_ACQUIRED:
                    # §7: one short deterministic line; never model
                    # generation, so reference knowledge cannot drift into
                    # an invented observation.
                    creatures = _creatures()
                    entry = creatures.BY_SPECIES_ID.get(ev.details.get("species_id"))
                    if entry is None:
                        continue
                    request["rendered"] = creatures.describe_target(
                        {
                            "has_target": True,
                            "target_name": ev.details.get("target_name"),
                        },
                        species=entry,
                    )
                elif ev.event_type == ENEMY_SPOTTED:
                    # Stage B / GROUPS-01: deterministic-only group line with
                    # Russian count wording (no distance); an unnamed species
                    # never reaches this branch (the detector filters it),
                    # and the memory child REGENERATES the claim (count
                    # included) from its own fresh perception summary.
                    from . import perception as perception_contract

                    line = perception_contract.group_warning_text(
                        ev.details.get("species_code"),
                        ev.details.get("count"),
                        lower_bound=ev.details.get("lower_bound") is True,
                    )
                    if line is None:
                        self.detector.release_event(ev.event_id)
                        continue
                    request["rendered"] = line
                if ev.event_type == ENEMY_SPOTTED:
                    # F1: one admitted request = one in-flight delivery
                    # attempt awaiting its acknowledgement.
                    self._in_flight[ev.event_id] = (
                        ev,
                        self._clock(),
                        capture_generation,
                    )
                requests.append(request)
            else:
                # Admission rejected (PTT/memory fences): the sighting stays
                # pending for a later revalidated emission (F1) — nothing was
                # sent, so no delivery attempt is spent.
                self.detector.release_event(ev.event_id)
        return requests

    def ack(
        self, event_id: Any, capture_generation: Any = None, delivered: Any = None
    ) -> bool:
        """Delivery acknowledgement: exactly-once commit for one request.

        AUDIT-CODEX-PERCEPTION-AUDIO-01-REV2 (R2-3): runtime resolutions are
        STRICT. A resolution must carry an exact nonnegative int capture
        generation equal to the generation the request was sent with;
        missing, boolean, string or foreign provenance fails closed (the
        request stays resolvable) instead of delivering the wrong capture.

        GROUPS-01 audit G1: ``delivered`` is the final approved group's
        member/tier evidence (list of {"id", "stars"}) regenerated by the
        child. Only that representation is committed; without it the event's
        admitted members/tiers are committed, never mutable current state.
        """
        return self._resolve(
            event_id, capture_generation, outcome="delivered", delivered=delivered
        )

    def nack(self, event_id: Any, capture_generation: Any = None) -> bool:
        """Genuine failed attempt (child/speech rejection, timeout): counts
        against the bounded retry budget."""
        return self._resolve(event_id, capture_generation, outcome="failed")

    def release(self, event_id: Any, capture_generation: Any = None) -> bool:
        """Admission release / cancellation (R2-2): the request never reached
        child/speech processing, so NO failed attempt is spent — the sighting
        stays retryable instead of being exhausted by GUI fences."""
        return self._resolve(event_id, capture_generation, outcome="release")

    def _resolve(
        self,
        event_id: Any,
        capture_generation: Any,
        *,
        outcome: str,
        delivered: Any = None,
    ) -> bool:
        # Fail closed (R2-3): exact event id + exact nonnegative int
        # generation equal to the stored sent generation is required for
        # every runtime resolution; malformed frames commit nothing and
        # leave the request resolvable.
        if not isinstance(event_id, str) or not event_id:
            return False
        if type(capture_generation) is not int or capture_generation < 0:
            return False
        rec = self._in_flight.get(event_id)
        if rec is None:
            return False  # unknown or already resolved: exactly-once
        ev, _admitted_at, sent_generation = rec
        if type(sent_generation) is not int or capture_generation != sent_generation:
            return False  # foreign/missing provenance: cannot resolve this capture
        del self._in_flight[event_id]
        if outcome == "delivered":
            self.detector.ack_event(event_id, delivered)
            self.policy.commit_delivery(ev, delivered=delivered)
        elif outcome == "failed":
            self.detector.nack_event(event_id)
        else:
            self.detector.release_event(event_id)
        return True

    def discard_in_flight(self, *, keep_event_id: Any = None) -> None:
        """Cancellation (PTT/reconnect/rebind/unrelated turn): unacked events
        die; sightings return to pending and any later emission is NEW output
        revalidated against the CURRENT sample — never a blind replay.

        AUDIT-CODEX-PERCEPTION-AUDIO-01-REV2 (R2-1): ``keep_event_id`` is the
        explicit correlated ownership of the turn being established by the
        reaction's own /react forward — that admission must survive its own
        speech turn so its ack can still commit the sighting.
        """
        keep = keep_event_id if isinstance(keep_event_id, str) else None
        for event_id in list(self._in_flight):
            if keep is not None and event_id == keep:
                continue
            del self._in_flight[event_id]
            self.detector.release_event(event_id)

    def _sweep_in_flight(self) -> None:
        now = self._clock()
        for event_id, (_ev, admitted_at, _gen) in list(self._in_flight.items()):
            if now - admitted_at > self.IN_FLIGHT_TIMEOUT_S:
                del self._in_flight[event_id]
                self.detector.nack_event(event_id)
