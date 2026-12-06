"""Persistent scene coordination; text data only, no game command surface."""

from __future__ import annotations

import base64
import json
import threading
import time
import uuid

from . import character_humor, factual_queries, persona_context, persona_examples
from .chasm_dialogue_transport import BASE, CHAT, presence
from .chasm_memory_policy import HomeError, Identity, read_json
from .chasm_memory_store import MemoryHomes, atomic_json, card_character_version
from .persona_speech import (
    Decision,
    RejectedTurnTracker,
    approved_deterministic_result,
    evidence_from_facts,
    process_reply,
)
from .turn_timing import StageTimer


class PersistentDialogue:
    """Caller holds the lifetime home lease, including backend startup/shutdown."""

    def __init__(self, homes: MemoryHomes, identity: Identity, bridge, chasm):
        self._turn_lock = threading.Lock()
        self.homes, self.identity = homes, identity
        self.home = homes.base / identity.namespace
        self.bridge, self.chasm = bridge, chasm
        self.path = self.home / "adapter/dialogue-v1.json"
        # Last verified Bridge read (identity, facts, has_telemetry); diagnostics
        # reuse it so publishing never adds HTTP reads of its own.
        self.verified_details = None
        self._humor_turn = 0
        self._rejected_tracker = RejectedTurnTracker()
        self._recent_example_ids: list[str] = []
        self.last_speech_result = None
        # AUDIT-REREMEDIATION (R2): monotonic capture-epoch floor per session
        # identity; a frame whose provenance generation went DOWN relative
        # to this identity is an out-of-order/obsolete capture.
        self._capture_floor = None
        # AUDIT-REREMEDIATION (R3): correlation token of the generation whose
        # speech request is about to leave this child.
        self.last_speech_correlation = None
        # AUDIT-REREMEDIATION (R7): normalized target name a deterministic
        # warning was generated for; rechecked by the speech proxy.
        self.target_warning_guard = None
        # MARTIN-PERCEPTION-AUDIO-01 (Stage B): {"id", "species_code"} of the
        # spotted enemy a deterministic warning was generated for; rechecked
        # by the speech proxy against fresh perception.
        self.enemy_warning_guard = None

    def validate_home(self):
        self.homes.inspect(self.identity)
        settings = read_json(self.home / "chasm.settings.json")
        if any(
            settings["self_improvement"][key] is not False
            for key in ("journaling_enabled", "skill_creation_enabled")
        ):
            raise HomeError("a4_features_not_allowed")

    def safe(self):
        self.validate_home()
        self.chasm.ready(self.home)

    def current(self):
        stamp, context, facts, has_telemetry = self.bridge.current_details()
        if (stamp[0], stamp[2]) != (
            self.identity.world_uid,
            self.identity.companion_id,
        ):
            raise HomeError("binding_changed")
        self.verified_details = (stamp, facts, has_telemetry)
        return stamp, context

    def load(self):
        data = read_json(self.path)
        if (
            set(data)
            != {"schema_version", "namespace", "chat_id", "epoch", "status", "turn_id"}
            or type(data["schema_version"]) is not int
            or data["schema_version"] != 1
            or data["namespace"] != self.identity.namespace
            or not isinstance(data["chat_id"], str)
            or not CHAT.fullmatch(data["chat_id"])
            or not data["chat_id"].startswith("a3-" + self.identity.namespace + "-")
            or type(data["epoch"]) is not int
            or data["status"] not in {"creating", "ready", "pending", "quarantined"}
            or not isinstance(data["turn_id"], str)
            or (data["turn_id"] and not self._uuid(data["turn_id"]))
        ):
            raise HomeError("invalid_dialogue_registry")
        return data

    @staticmethod
    def _uuid(value):
        try:
            return uuid.UUID(value).hex == value
        except ValueError:
            return False

    def prepare_storage(self):
        """Select profile paths before start; refuse fallback data."""
        self.validate_home()
        if (self.home / "data/headless/live-chats.json").exists() or any(
            (self.home / "data/group chats").glob("*.jsonl")
        ):
            raise HomeError("legacy_scene_storage_requires_review")
        profile = self.home / "profiles" / self.identity.profile_id
        store = profile / "headless/live-chats.json"
        if not store.exists():
            if self.path.exists():
                raise HomeError("scene_store_missing")
            atomic_json(store, {"items": {}})
        (profile / "group chats").mkdir(exist_ok=True)

    def verify_scene(self, data):
        chat = data["chat_id"]
        remote = self.chasm.request("GET", BASE + "/" + chat)
        local = (
            read_json(
                self.home
                / "profiles"
                / self.identity.profile_id
                / "headless/live-chats.json"
            )
            .get("items", {})
            .get(chat)
        )
        if not isinstance(local, dict):
            raise HomeError("scene_missing_or_conflicting")
        for scene in (remote, local):
            if (
                scene.get("id") != chat
                or scene.get("groupId") != chat
                or scene.get("currentSegmentId") != chat
                or set(scene.get("activeParticipantIds", []))
                != {"player", "npc:martin"}
                or not isinstance(scene.get("segments"), list)
                or len(scene["segments"]) != 1
                or scene["segments"][0].get("id") != chat
            ):
                raise HomeError("scene_missing_or_conflicting")
        for scene in (remote, local):
            try:
                session = scene["segments"][0]["sessionId"]
                decoded = json.loads(
                    base64.b64decode(
                        session + "=" * (-len(session) % 4),
                        altchars=b"-_",
                        validate=True,
                    )
                )
            except (KeyError, ValueError, TypeError):
                raise HomeError("scene_session_mismatch") from None
            if decoded != {"mode": "group", "groupId": chat, "chatId": chat}:
                raise HomeError("scene_session_mismatch")
        transcript = (
            self.home
            / "profiles"
            / self.identity.profile_id
            / "group chats"
            / (chat + ".jsonl")
        )
        if (
            data["status"] == "ready"
            and data["turn_id"]
            and (not transcript.is_file() or transcript.stat().st_size == 0)
        ):
            raise HomeError("scene_history_missing")
        expected = presence(chat)["participants"]
        for field in ("participants", "presence"):
            roster = local.get(field)
            if not isinstance(roster, dict) or set(roster) != {"player", "npc:martin"}:
                raise HomeError("scene_participants_mismatch")
            for person in expected:
                actual = roster[person["participantId"]]
                if not isinstance(actual, dict) or any(
                    actual.get(k) != v for k, v in person.items()
                ):
                    raise HomeError("scene_participants_mismatch")
        if local.get("participantSessions") not in (None, {}):
            raise HomeError("unexpected_participant_history")

    def connect(self, *, new_conversation=False, continue_history=False):
        stamp, _ = self.current()
        self.safe()
        previous = self.load() if self.path.exists() else None
        if previous is not None and not new_conversation:
            self.verify_scene(previous)
            if previous["status"] == "quarantined":
                raise HomeError("recovery_required_new_conversation")
            if previous["status"] != "ready":
                raise HomeError("previous_outcome_unknown_choose_new_conversation")
            if previous["epoch"] != stamp[1]:
                if not continue_history:
                    raise HomeError("new_epoch_choose_continue_or_new_conversation")
                previous["epoch"] = stamp[1]
                atomic_json(self.path, previous)
            return
        if previous is not None:
            archive = self.home / "adapter/backups"
            archive.mkdir(exist_ok=True)
            atomic_json(archive / ("dialogue-" + uuid.uuid4().hex + ".json"), previous)
        data = {
            "schema_version": 1,
            "namespace": self.identity.namespace,
            "chat_id": "a3-" + self.identity.namespace + "-" + uuid.uuid4().hex,
            "epoch": stamp[1],
            "status": "creating",
            "turn_id": "",
        }
        # Persist before POST; a crash never silently retries creation.
        atomic_json(self.path, data)
        chat = data["chat_id"]
        self.chasm.request("POST", BASE, {"id": chat, "groupId": chat, "title": chat})
        self.chasm.request("POST", BASE + "/" + chat + "/presence", presence(chat))
        self.verify_scene(data)
        if self.current()[0] != stamp:
            raise HomeError("session_changed")
        data["status"] = "ready"
        atomic_json(self.path, data)
        # Reset state for new conversation (R1+R7): clear rejection fence
        # and example history for the clean scene.
        self._rejected_tracker.clear()
        self._recent_example_ids = []

    def ask(self, text: str, *, event_digest: list | None = None):
        if not self._turn_lock.acquire(blocking=False):
            raise HomeError("turn_in_progress")
        started = time.perf_counter()
        self._stage_timer = StageTimer(started)
        self.last_generation_ms = None
        self.last_answer_source = "model"
        # Turn-bound speech outcome: never expose a previous turn's result.
        self.last_speech_result = None
        # AUDIT-REREMEDIATION (R3): a new input boundary clears the previous
        # generation's speech correlation and any pending target guard.
        self.last_speech_correlation = None
        self.target_warning_guard = None
        self.enemy_warning_guard = None
        try:
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
                raise HomeError("invalid_input")
            intent = self._timed("routing", factual_queries.classify, text)
            if intent is not None:
                self.last_answer_source = "bridge"
                return self._factual_answer(intent)
            return self._ask(text, event_digest)
        finally:
            self.last_turn_metrics = {
                "source": self.last_answer_source,
                "total_ms": round((time.perf_counter() - started) * 1000, 1),
                "generation_ms": self.last_generation_ms,
            }
            self.last_stage_metrics = self._stage_timer.finish(self.last_answer_source)
            self._turn_lock.release()

    def _timed(self, stage, action, *args):
        timer = getattr(self, "_stage_timer", None)
        return action(*args) if timer is None else timer.call(stage, action, *args)

    def validate_event(self, event: dict | None) -> tuple:
        """AUDIT-FIX (F2): origin validation of one event against live data.

        Returns the expected identity tuple; raises HomeError for an
        invalid/foreign/expired event BEFORE it can influence generation or
        speech. Shared by the LLM reaction path and the deterministic
        TARGET_ACQUIRED echo.

        AUDIT-REREMEDIATION (R2): the capture epoch is enforced, not
        decorative — when the frame carries capture provenance it must be
        complete and sane (int generation, parseable UTC capture stamp not
        earlier than the observation), and for one session identity the
        generation never decreases: an out-of-order/obsolete capture is
        rejected here too, independently of the GUI.
        """
        from martin_live.event_reactions import (
            MAX_EVENT_AGE_S,
            MAX_EVENT_FUTURE_SKEW_S,
            event_age_seconds,
        )

        if not isinstance(event, dict) or not isinstance(event.get("event_id"), str):
            raise HomeError("invalid_input")
        age = event_age_seconds(event.get("observed_at_utc"))
        if age is None or not -MAX_EVENT_FUTURE_SKEW_S <= age <= MAX_EVENT_AGE_S:
            raise HomeError("event_expired")
        captured = event.get("captured_at_utc")
        generation = event.get("capture_generation")
        if captured is not None or generation is not None:
            if type(generation) is not int or generation < 0:
                raise HomeError("invalid_capture_generation")
            captured_age = event_age_seconds(captured)
            if captured_age is None or captured_age > age + MAX_EVENT_FUTURE_SKEW_S:
                raise HomeError("invalid_capture_stamp")
        stamp, _ = self.current()
        expected = tuple(str(part) for part in stamp[:3])
        given = (
            str(event.get("world_uid")),
            str(event.get("session_epoch")),
            str(event.get("companion_id")),
        )
        if given != expected:
            raise HomeError("event_identity_mismatch")
        if generation is not None:
            floor = self._capture_floor
            if floor is not None and floor[0] == given and generation < floor[1]:
                raise HomeError("stale_capture")
            self._capture_floor = (
                (given, generation)
                if floor is None or floor[0] != given
                else (given, max(floor[1], generation))
            )
        return expected

    @staticmethod
    def _combat_view(facts: dict | None) -> dict:
        telemetry = (facts or {}).get("telemetry")
        combat = telemetry.get("combat") if isinstance(telemetry, dict) else None
        return combat if isinstance(combat, dict) else {}

    def react_rendered(self, event: dict, details: dict | None, *, correlation=None):
        """AUDIT-REREMEDIATION (R7): a deterministic event warning (TARGET_
        ACQUIRED or ENEMY_SPOTTED), REGENERATED from this child's fresh
        validated snapshot.

        The producer's text is never echoed: the event only testifies that a
        transition happened; the present-tense claim must come from current
        telemetry/perception. The available target name (or the spotted
        instance) must match the event, and state is rechecked AFTER the
        pre-check, immediately before the answer can reach display and
        speech.
        """
        from martin_live.event_reactions import (
            ENEMY_SPOTTED,
            MAX_EVENT_AGE_S,
            MAX_EVENT_FUTURE_SKEW_S,
            TARGET_ACQUIRED,
            event_age_seconds,
        )

        kind = event.get("type") if isinstance(event, dict) else None
        if kind == ENEMY_SPOTTED:
            render = self._render_enemy_warning
        elif kind in (None, TARGET_ACQUIRED):
            # Legacy callers omit the type; the target warning is the default.
            render = self._render_target_warning
        else:
            raise HomeError("invalid_input")
        expected = self.validate_event(event)
        self.target_warning_guard = None
        self.enemy_warning_guard = None
        self.last_speech_correlation = correlation
        details = details if isinstance(details, dict) else {}
        line = render(event, details)
        # Post-check (mirrors react()): identity, age and the live target /
        # spotted enemy must ALL still hold before this line can be displayed
        # or spoken.
        age_after = event_age_seconds(event.get("observed_at_utc"))
        if age_after is None or not -MAX_EVENT_FUTURE_SKEW_S <= age_after <= (
            MAX_EVENT_AGE_S
        ):
            self.target_warning_guard = None
            self.enemy_warning_guard = None
            raise HomeError("event_expired")
        if tuple(str(part) for part in self.current()[0][:3]) != expected:
            self.target_warning_guard = None
            self.enemy_warning_guard = None
            raise HomeError("event_identity_mismatch")
        # The FRESHEST regeneration is what ships (GROUPS-01): a group count
        # that shrank between the first render and this post-check can never
        # be spoken.
        line = render(event, details)
        # AUDIT-REREREVIEW (S1): the regenerated warning is validated
        # deterministic content; bind its approved speech outcome to it.
        # ROUND 3 (T1): a dynamic name can still carry raw sensitive
        # content — then neither the raw line nor its speech may leave:
        # the safe notice replaces it and the speech guard stays cleared.
        result = approved_deterministic_result(line)
        if result.decision == Decision.REJECTED_SENSITIVE:
            self.target_warning_guard = None
            self.enemy_warning_guard = None
            self.last_speech_result = result
            return result.display
        self.last_speech_result = result
        return line

    def _render_target_warning(self, event: dict, details: dict) -> str:
        from . import creatures

        combat = self._combat_view(
            self.verified_details[1] if self.verified_details else None
        )
        if combat.get("has_target") is not True:
            raise HomeError("event_target_lost")
        fresh = combat.get("target_name")
        if not isinstance(fresh, str) or not fresh.strip():
            raise HomeError("event_target_lost")
        want = details.get("target_name")

        def norm(value):
            return value.strip().casefold().replace("ё", "е")

        if not isinstance(want, str) or not want.strip() or norm(want) != norm(fresh):
            raise HomeError("event_target_mismatch")
        entry = creatures.identify_by_name(fresh)
        if entry is None:
            raise HomeError("event_target_unknown_species")
        species_id = details.get("species_id")
        if isinstance(species_id, str) and species_id != entry.species_id:
            raise HomeError("event_target_mismatch")
        line = creatures.describe_target(
            {"has_target": True, "target_name": fresh}, species=entry
        )
        if not isinstance(line, str) or not 1 <= len(line) <= 400:
            raise HomeError("invalid_rendered_line")
        self.target_warning_guard = norm(fresh)
        return line

    def _render_enemy_warning(self, event: dict, details: dict) -> str:
        """Regenerate the ENEMY_SPOTTED GROUP line from THIS child's fresh
        perception summary (MARTIN-PERCEPTION-GROUPS-01).

        The producer's text is never echoed. The claimed group is re-derived
        from the child's OWN fresh snapshot: the spoken count is the number
        of currently confirmed same-species enemies in scope (a shrunk group
        is regenerated smaller; none left means the claim is obsolete). Never
        say two if only one remains confirmed; partial coverage keeps the
        lower-bound wording.
        """
        from martin_live import perception as perception_contract

        species_code = details.get("species_code")
        if not isinstance(species_code, str) or not species_code:
            raise HomeError("event_enemy_mismatch")
        entry = perception_contract.species_entry(species_code)
        if entry is None:
            raise HomeError("event_enemy_unknown_species")
        species_id = details.get("species_id")
        if isinstance(species_id, str) and species_id != entry.species_id:
            raise HomeError("event_enemy_mismatch")
        facts = self.verified_details[1] if self.verified_details else None
        enemies = (facts or {}).get("perception_enemies")
        status = (facts or {}).get("perception_status")
        if not isinstance(enemies, list):
            raise HomeError("event_enemy_lost")
        groups = perception_contract.enemy_groups(enemies)
        match = [g for g in groups if g["species_id"] == entry.species_id]
        count = match[0]["count"] if match else 0
        if count < 1:
            raise HomeError("event_enemy_lost")
        line = perception_contract.group_warning_text(
            species_code, count, lower_bound=status == "partial"
        )
        if not isinstance(line, str) or not 1 <= len(line) <= 400:
            raise HomeError("invalid_rendered_line")
        # GROUPS-01 audit G1: the guard carries the DELIVERED representation—
        # the members that actually support the final line, with tier
        # evidence: the event's admitted tier where the member was claimed,
        # else the fresh summary tier; never mutable tracker state. The ack
        # commits exactly this, so a member the regenerated line dropped is
        # never marked delivered. G1/G3: the claimed coverage rides along.
        member_ids = list(match[0]["instance_ids"])
        event_tiers = {
            m.get("id"): m.get("stars")
            for m in (details.get("members") or [])
            if isinstance(m, dict) and isinstance(m.get("id"), str)
        }
        fresh_tiers = {
            row.get("id"): row.get("stars")
            for row in enemies
            if isinstance(row, dict) and isinstance(row.get("id"), str)
        }
        delivered = []
        for oid in member_ids:
            tier = event_tiers.get(oid)
            if type(tier) is not int:
                tier = fresh_tiers.get(oid)
            delivered.append({"id": oid, "stars": tier if type(tier) is int else None})
        self.enemy_warning_guard = {
            "species_id": entry.species_id,
            "count": count,
            "lower_bound": status == "partial",
            "members": delivered,
        }
        return line

    def react(
        self,
        event_type: str,
        details: dict | None = None,
        *,
        digest: list | None = None,
        event: dict | None = None,
        correlation: str | None = None,
    ):
        """TASK-2: one short contextual line about an observed game event.

        Same generation path, fences and output guard as a player turn; the
        event digest rides extraContext, never the player-message channel.

        AUDIT-FIX (F2): ``event`` carries the producer-side identity
        (event_id, observed_at_utc, world_uid, session_epoch, companion_id).
        Origin, timestamp and age are verified against this child's live
        validated snapshot BEFORE generation and re-verified AFTER it, so a
        delayed event cannot be presented as current evidence after a
        rebind, reconnect or session change.

        AUDIT-REREMEDIATION (R3): ``correlation`` is the GUI token of this
        request; it is echoed back with the speech request so the GUI can
        validate the speech phase against the ORIGINATING turn instead of
        relabeling it with whatever turn happens to be current.
        """
        from martin_live.event_reactions import (
            EVENT_TYPES,
            MAX_EVENT_AGE_S,
            MAX_EVENT_FUTURE_SKEW_S,
            event_age_seconds,
            event_summary,
        )

        if event_type not in EVENT_TYPES:
            raise HomeError("invalid_input")
        if correlation is not None and (
            not isinstance(correlation, str) or not 1 <= len(correlation) <= 128
        ):
            raise HomeError("invalid_input")
        expected = self.validate_event(event)
        self.last_speech_correlation = correlation
        text = (
            "[Событие] "
            + event_summary(event_type, details)
            + " Отреагируй одной короткой репликой."
        )
        answer = self.ask(text, event_digest=digest)
        # ask() clears the boundary token for a new input; this generation
        # owns it again for the speech phase that follows.
        self.last_speech_correlation = correlation
        # Post-generation re-check before the answer can reach speech:
        # identity must still match and the event must still be inside the
        # documented age window (generation time is bounded by the turn).
        age_after = event_age_seconds(event.get("observed_at_utc"))
        if age_after is None or not -MAX_EVENT_FUTURE_SKEW_S <= age_after <= (
            MAX_EVENT_AGE_S
        ):
            raise HomeError("event_expired")
        if tuple(str(part) for part in self.current()[0][:3]) != expected:
            raise HomeError("event_identity_mismatch")
        return answer

    def _factual_answer(self, intent):
        # No pending turn, checkpoint, journal or confirmed-fact write. Unknown
        # outcomes of previous model requests still require explicit resolution.
        data = self._timed("registry_read", self.load)
        if data["status"] == "quarantined":
            raise HomeError("recovery_required_new_conversation")
        if data["status"] != "ready":
            raise HomeError("previous_outcome_unknown_choose_new_conversation")
        self._timed("pre_safety", self.safe)
        self._timed("pre_scene", self.verify_scene, data)
        # Bypass MemoryDialogue.current's historical-context reads: live data
        # alone is authoritative here, never facts/journal/model output.
        stamp, _ = self._timed("pre_context", PersistentDialogue.current, self)
        if stamp[1] != data["epoch"]:
            raise HomeError("new_epoch_choose_continue_or_new_conversation")
        if self._timed("post_context", PersistentDialogue.current, self)[0] != stamp:
            raise HomeError("session_changed_reply_discarded")
        answer = factual_queries.render(intent, self.verified_details[1])
        # AUDIT-REREREVIEW (S1): the deterministic rendering is a validated
        # fact/reference statement, not model output. Record its turn-bound
        # speech outcome so the shared speech pipeline speaks it; generated
        # turns keep going through process_reply unchanged.
        # ROUND 3 (T1): raw sensitive/pattern gates run inside the helper
        # BEFORE any transformation; a sensitive render returns only the
        # safe notice, never the unfiltered original string.
        result = approved_deterministic_result(answer)
        self.last_speech_result = result
        if result.decision == Decision.REJECTED_SENSITIVE:
            return result.display
        return answer

    def _style_context(self, text, facts, humor_mode, context, event_digest=None):
        if not persona_context.style_blocks_fit(context, ""):
            raise HomeError("context_budget_overflow")
        digest_block = ""
        if event_digest:
            from martin_live.event_reactions import render_digest

            digest_block = render_digest(event_digest)
        png = (
            self.home / "profiles" / self.identity.profile_id / "characters/Martin.png"
        )
        if card_character_version(png) != "2.0-persona-v1":
            # Selecting the A14 card must not silently add persona examples.
            return character_humor.append_context(
                context,
                character_humor.context(humor_mode, text, facts, self._humor_turn)
                + digest_block,
            )
        # Build persona context (scene + humour suppression + length).
        scene_result = persona_context.build_context(
            in_combat=facts.get("telemetry", {}).get("combat", {}).get("in_combat"),
            resting=facts.get("telemetry", {}).get("rest", {}).get("resting"),
            health=facts.get("health"),
            max_health=facts.get("max_health"),
            humor_mode=humor_mode,
            user_text=text,
        )
        # Assemble context blocks: scene, humour, examples.
        blocks: list[str] = []
        if scene_result["context_block"]:
            blocks.append(scene_result["context_block"])
        if scene_result["humor_suppressed"]:
            blocks.append(character_humor.DISABLED)
        else:
            # Unified policy: humor text WITHOUT embedded example.
            # Examples come only from the selector (0-1) + card mes_example (1).
            blocks.append(
                character_humor.context(
                    humor_mode,
                    text,
                    facts,
                    self._humor_turn,
                    include_example=False,
                )
            )
        # Dynamic example selection (budget: mes_example + 0-1 selected).
        # Skip examples entirely when humour is suppressed (R5).
        selected = []
        if not scene_result["humor_suppressed"]:
            selected = persona_examples.select(
                text,
                scene_result["scene"],
                humor_mode,
                self._humor_turn,
                recent_ids=tuple(self._recent_example_ids),
            )
        example_block = persona_examples.format_block(selected)
        if example_block:
            blocks.append(example_block)
        # TASK-2 (MAJOR-2): bounded recent-event digest for contextual lines.
        if digest_block:
            blocks.append(digest_block)
        # Update anti-repetition state (R7).
        for ex in selected:
            self._recent_example_ids.append(ex["id"])
        # Bounded history: keep only the last 6 IDs.
        self._recent_example_ids = self._recent_example_ids[-6:]
        # Token budget check (R6): drop optional examples/style if tight.
        # Uses character approximation; real tokenizer measurement is pending.
        combined_style = "".join(blocks)
        if not persona_context.style_blocks_fit(context, combined_style):
            # Drop optional examples first, then style, keep required context.
            blocks = [
                b
                for b in blocks
                if "EXAMPLE" not in b and "MARTIN_HUMOR_POLICY" not in b
            ]
            combined_style = "".join(blocks)
            if not persona_context.style_blocks_fit(context, combined_style):
                # Still too tight: keep scene block and event digest (authoritative).
                blocks = [
                    b
                    for b in blocks
                    if "SCENE:" in b or "PROVENANCE:" in b or "RECENT_EVENTS" in b
                ]
                combined_style = "".join(blocks)
                if not persona_context.style_blocks_fit(context, combined_style):
                    # Required context alone exceeds budget: explicit refusal.
                    raise HomeError("context_budget_overflow")
        context = character_humor.append_context(context, "".join(blocks))
        return context

    def _ask(self, text: str, event_digest: list | None = None):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
            raise HomeError("invalid_input")
        data = self._timed("registry_read", self.load)
        # Quarantine guard (R1): block generation on contaminated scene.
        if data["status"] == "quarantined" or len(self._rejected_tracker) > 0:
            raise HomeError("recovery_required_new_conversation")
        if data["status"] != "ready":
            raise HomeError("previous_outcome_unknown_choose_new_conversation")
        self._timed("pre_safety", self.safe)
        self._timed("pre_scene", self.verify_scene, data)
        stamp, context = self._timed("pre_context", self.current)
        if data["epoch"] != stamp[1]:
            raise HomeError("new_epoch_choose_continue_or_new_conversation")
        humor_mode = character_humor.load(self.homes.project)["mode"]
        facts = self.verified_details[1]
        # Humour turn counter: only conversational turns increment it.
        # Commands and factual routes return before reaching _ask.
        if character_humor.eligible(text, facts):
            self._humor_turn += 1
        context = self._style_context(text, facts, humor_mode, context, event_digest)
        data.update(status="pending", turn_id=uuid.uuid4().hex)
        self._timed("pending_write", atomic_json, self.path, data)
        generation_started = time.perf_counter()
        result = self._timed(
            "generation",
            self.chasm.request,
            "POST",
            BASE + "/" + data["chat_id"] + "/generate",
            {
                "message": text,
                "participantId": "player",
                "responseFormat": "text",
                "extraContext": context,
                "forceCharacterId": "Martin",
                "forceParticipantId": "npc:martin",
                "actionBookScopes": [],
            },
        )
        self.last_generation_ms = round(
            (time.perf_counter() - generation_started) * 1000, 1
        )
        # Failure leaves pending, including interrupted/ambiguous or discarded answers.
        self._timed("post_safety", self.safe)
        self._timed("post_scene", self.verify_scene, data)
        if self._timed("post_context", self.current)[0] != stamp:
            raise HomeError("session_changed_reply_discarded")
        speaker, message = result.get("speaker"), result.get("message")
        if (
            not isinstance(speaker, dict)
            or speaker.get("characterId") != "Martin"
            or speaker.get("participantId") != "npc:martin"
            or not isinstance(message, dict)
            or not isinstance(message.get("content"), str)
            or not 1 <= len(message["content"].strip()) <= 16000
            or result.get("structured") is not None
        ):
            raise HomeError("invalid_reply_outcome_unknown")
        # Process the reply through the output-layer decision contract BEFORE
        # marking ready (R1: decide lifecycle before writing ready status).
        # TASK-2 (MAJOR-1): corroborated activity topics relax the action-claim
        # guard; only sensitive content quarantines the scene. Unverified or
        # incomplete replies are per-turn rejections — the conversation lives.
        turn_id = data.get("turn_id", "")
        speech_result = process_reply(
            message["content"],
            turn_id=turn_id,
            evidence=evidence_from_facts(facts),
            facts=facts,
        )
        # Store the turn-bound outcome for consumers on EVERY path, including
        # rejections, so a rejected turn can never expose a previous accepted
        # outcome (R1: carry display/spoken/skip decision through consumers).
        self.last_speech_result = speech_result
        if speech_result.decision == Decision.REJECTED_SENSITIVE:
            # Quarantine (R1): durable fence via registry status.
            self._rejected_tracker.record(turn_id, speech_result.decision.value)
            data["status"] = "quarantined"
            self._timed("reply_write", atomic_json, self.path, data)
            return speech_result.display
        # Accepted, speech_skipped or per-turn rejected: mark ready, return display.
        data["status"] = "ready"
        self._timed("reply_write", atomic_json, self.path, data)
        return speech_result.display
