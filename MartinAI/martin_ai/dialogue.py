"""One dialogue turn: live Bridge facts in, guarded persona reply out."""

from __future__ import annotations

import threading
import time
import uuid

from . import (
    character_humor,
    factual_queries,
    persona_card,
    persona_context,
    persona_examples,
    prompt,
)
from .dialogue_state import DialogueState
from .dialogue_store import HistoryStore
from .persona_speech import (
    Decision,
    RejectedTurnTracker,
    approved_deterministic_result,
    evidence_from_facts,
    process_reply,
)
from .secrets import reject_known_secrets
from .state_policy import HomeError, Identity
from .state_store import StateRoot, new_registry
from .turn_timing import StageTimer


def card_mode(project) -> str:
    """Frozen child mode wins; otherwise the saved preference decides."""
    import os

    from .persona_profile import MODES, load

    frozen = os.environ.get("MARTIN_PERSONA_PROFILE")
    if frozen is not None:
        if frozen not in MODES:
            raise HomeError("invalid_persona_profile_settings")
        return frozen
    return load(project)["mode"]


class Dialogue:
    """Per-process turn pipeline; the model transport is injected by the caller."""

    def __init__(
        self,
        state: StateRoot,
        identity: Identity,
        bridge,
        engine,
        project,
        *,
        events=None,
    ):
        self.state, self.identity = state, identity
        self.bridge, self.engine, self.project = bridge, engine, project
        self.events = events
        self.home = state.home(identity)
        # One validated mode for the whole process: card, style and history.
        self.card_mode = card_mode(project)
        self.history = HistoryStore(self.home, self.card_mode)
        self.last_history_saved = True
        self._ready_unsaved = False
        self.verified_details = None
        self.verified_identity = None
        self.verified_telemetry = False
        self.last_speech_result = None
        self.last_speech_correlation = None
        self.target_warning_guard = None
        self.enemy_warning_guard = None
        self.last_generation_ms = None
        self.last_answer_source = "model"
        self.last_turn_metrics = None
        self.last_stage_metrics = None
        self._turn_lock = threading.Lock()
        self._humor_turn = 0
        self._rejected_tracker = RejectedTurnTracker()
        self._recent_example_ids: list[str] = []
        self._capture_floor = None
        # §2 (Contextual Dialogue): bounded in-memory state for this
        # conversation and game session only; cleared on identity change and
        # on a new conversation.
        self.dialogue_state = DialogueState()

    def load(self) -> dict:
        registry = self.state.read_registry(self.identity)
        if registry is None:
            raise HomeError("home_not_initialized")
        return registry

    def current(self):
        stamp, context, facts, telemetry = self.bridge.current_details()
        if (stamp[0], stamp[2]) != (
            self.identity.world_uid,
            self.identity.companion_id,
        ):
            raise HomeError("binding_changed")
        self.verified_details = facts
        self.verified_identity = stamp
        self.verified_telemetry = telemetry
        return stamp, context

    def verified_view(self):
        """Last verified read as (identity, facts, telemetry); never does I/O."""
        return (self.verified_identity, self.verified_details, self.verified_telemetry)

    def connect(self, *, new_conversation=False, continue_history=False):
        stamp, _ = self.current()
        self._flush_ready()
        registry = self.state.read_registry(self.identity)
        if registry is None:
            self.state.write_registry(
                self.identity, new_registry(self.identity, stamp[1])
            )
            return
        if new_conversation:
            self.history.clear()
            self._rejected_tracker.clear()
            self._recent_example_ids = []
            self.dialogue_state.clear()
            self.state.write_registry(
                self.identity, new_registry(self.identity, stamp[1])
            )
            return
        if registry["status"] == "quarantined":
            raise HomeError("recovery_required_new_conversation")
        if registry["status"] != "ready":
            raise HomeError("previous_outcome_unknown_choose_new_conversation")
        if registry["epoch"] != stamp[1]:
            if not continue_history:
                raise HomeError("new_epoch_choose_continue_or_new_conversation")
            registry["epoch"] = stamp[1]
            self.state.write_registry(self.identity, registry)

    def ask(
        self,
        text: str,
        *,
        event_digest: list | None = None,
        event_identity: tuple | None = None,
    ):
        if not self._turn_lock.acquire(blocking=False):
            raise HomeError("turn_in_progress")
        started = time.perf_counter()
        self._stage_timer = StageTimer(started)
        self.last_generation_ms = None
        self.last_answer_source = "model"
        self.last_speech_result = None
        self.last_speech_correlation = None
        self.target_warning_guard = None
        self.enemy_warning_guard = None
        try:
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
                raise HomeError("invalid_input")
            # §2: at most three recent events relevant to THIS question; the
            # verified snapshot stays the only source of current conditions.
            from martin_live.event_reactions import select_relevant_events

            digest = select_relevant_events(event_digest, text) if event_digest else []
            # State repair belongs to the model path only: a deterministic
            # Bridge answer must not depend on being able to save the chat.
            intent = self._timed("routing", factual_queries.classify, text)
            if intent is not None:
                self.last_answer_source = "bridge"
                return self._factual_answer(intent)
            if self.dialogue_state.is_visibility_followup(text):
                self.last_answer_source = "bridge"
                return self._visibility_answer(text, digest, event_identity)
            return self._chat(text, digest, event_identity)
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

    def _factual_answer(self, intent):
        # Deterministic answers never depend on the model or on its last turn.
        stamp, _ = self._timed("pre_context", self.current)
        if self._timed("post_context", self.current)[0] != stamp:
            raise HomeError("session_changed_reply_discarded")
        self.dialogue_state.sync_identity((stamp[1], stamp[0], stamp[2]))
        return self._approved_fact(
            factual_queries.render(intent, self.verified_details)
        )

    def _visibility_answer(self, text, event_digest, event_identity):
        stamp, _ = self._timed("pre_context", self.current)
        if self._timed("post_context", self.current)[0] != stamp:
            raise HomeError("session_changed_reply_discarded")
        self._note_turn_context(text, event_digest, event_identity, stamp)
        species = self.dialogue_state.resolve_visible_creature(text)
        return self._approved_fact(
            factual_queries.creature_visibility(
                self.verified_details,
                species,
            )
        )

    def _approved_fact(self, answer):
        result = approved_deterministic_result(answer)
        self.last_speech_result = result
        if result.decision == Decision.REJECTED_SENSITIVE:
            return result.display
        return answer

    def _style(self, text, facts, humor_mode, context, event_digest=None) -> str:
        """Optional style blocks only; the grounding context is added by prompt."""
        if not persona_context.style_blocks_fit(context, ""):
            raise HomeError("context_budget_overflow")
        digest_block = ""
        if event_digest:
            from martin_live.event_reactions import render_digest

            digest_block = render_digest(event_digest)
        state_block = self.dialogue_state.block()
        if self.card_mode != "persona":
            return (
                character_humor.context(humor_mode, text, facts, self._humor_turn)
                + digest_block
                + state_block
            )
        scene_result = persona_context.build_context(
            in_combat=facts.get("telemetry", {}).get("combat", {}).get("in_combat"),
            resting=facts.get("telemetry", {}).get("rest", {}).get("resting"),
            health=facts.get("health"),
            max_health=facts.get("max_health"),
            humor_mode=humor_mode,
            user_text=text,
        )
        blocks: list[str] = []
        if scene_result["context_block"]:
            blocks.append(scene_result["context_block"])
        if scene_result["humor_suppressed"]:
            blocks.append(character_humor.DISABLED)
        else:
            blocks.append(
                character_humor.context(
                    humor_mode,
                    text,
                    facts,
                    self._humor_turn,
                    include_example=False,
                )
            )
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
        if digest_block:
            blocks.append(digest_block)
        if state_block:
            blocks.append(state_block)
        for ex in selected:
            self._recent_example_ids.append(ex["id"])
        self._recent_example_ids = self._recent_example_ids[-6:]
        style = "".join(blocks)
        if not persona_context.style_blocks_fit(context, style):
            style = "".join(
                b
                for b in blocks
                if "EXAMPLE" not in b and "MARTIN_HUMOR_POLICY" not in b
            )
            if not persona_context.style_blocks_fit(context, style):
                style = "".join(
                    b
                    for b in blocks
                    if (
                        "SCENE:" in b
                        or "PROVENANCE:" in b
                        or "RECENT_EVENTS" in b
                        or "DIALOGUE_STATE" in b
                    )
                )
                if not persona_context.style_blocks_fit(context, style):
                    raise HomeError("context_budget_overflow")
        return style

    def _note_turn_context(self, text, event_digest, event_identity, stamp):
        identity = (stamp[1], stamp[0], stamp[2])
        self.dialogue_state.sync_identity(identity)
        if event_identity is not None and identity != tuple(event_identity):
            event_digest = []
        self.dialogue_state.note_events(event_digest)
        self.dialogue_state.note_player(text)
        return event_digest

    def _chat(
        self,
        text: str,
        event_digest: list | None = None,
        event_identity: tuple | None = None,
    ):
        reject_known_secrets(text)
        # Repair a ready-state write this process failed to persist, so the
        # on-disk "pending" of a resolved turn does not block the next one.
        self._flush_ready()
        registry = self._timed("registry_read", self.load)
        if registry["status"] == "quarantined" or len(self._rejected_tracker) > 0:
            raise HomeError("recovery_required_new_conversation")
        if registry["status"] != "ready":
            raise HomeError("previous_outcome_unknown_choose_new_conversation")
        stamp, context = self._timed("pre_context", self.current)
        if registry["epoch"] != stamp[1]:
            raise HomeError("new_epoch_choose_continue_or_new_conversation")
        event_digest = self._note_turn_context(
            text, event_digest, event_identity, stamp
        )
        humor_mode = character_humor.load(self.project)["mode"]
        facts = self.verified_details
        if character_humor.eligible(text, facts):
            self._humor_turn += 1
        style = self._style(text, facts, humor_mode, context, event_digest)
        # Build and size the request BEFORE pending: a refused or over-budget
        # request must not leave the conversation in an unknown state.
        messages, _tokens = prompt.fit(
            persona_card.load(self.project, self.card_mode),
            context,
            style,
            self.history.load(),
            text,
            count=self.engine.count_tokens,
            limit=self.engine.context_size,
            reserve=self.engine.answer_reserve,
        )
        registry.update(status="pending", turn_id=uuid.uuid4().hex)
        try:
            self._timed(
                "pending_write", self.state.write_registry, self.identity, registry
            )
        except (OSError, HomeError):
            raise HomeError("state_unwritable") from None
        try:
            started = time.perf_counter()
            answer = self._timed("generation", self.engine.reply, messages)
            self.last_generation_ms = round((time.perf_counter() - started) * 1000, 1)
        except Exception:
            # Nothing is stored on the model side, so a failed request cannot
            # leave an unknown outcome: release the turn and let the user retry.
            self._resolve_ready(registry)
            raise
        try:
            if self._timed("post_context", self.current)[0] != stamp:
                raise HomeError("session_changed_reply_discarded")
            speech_result = process_reply(
                answer,
                turn_id=registry["turn_id"],
                evidence=evidence_from_facts(facts),
                facts=facts,
            )
        except Exception:
            self._resolve_ready(registry)
            raise
        self.last_speech_result = speech_result
        if speech_result.decision == Decision.REJECTED_SENSITIVE:
            self._rejected_tracker.record(
                registry["turn_id"], speech_result.decision.value
            )
            registry["status"] = "quarantined"
            self._timed(
                "reply_write", self.state.write_registry, self.identity, registry
            )
            return speech_result.display
        self._resolve_ready(registry)
        if speech_result.decision == Decision.ACCEPTED:
            self._remember(text, speech_result.display)
            self.dialogue_state.note_answer(speech_result.display)
        return speech_result.display

    def _resolve_ready(self, registry: dict) -> None:
        registry.update(status="ready", turn_id="")
        try:
            self.state.write_registry(self.identity, registry)
        except (OSError, HomeError):
            # A lost state write must not hide an answer that is already decided.
            # The in-memory flag lets this process repair the file on the next
            # turn instead of stranding the conversation in "pending".
            self._ready_unsaved = True
            if self.events is not None:
                self.events(
                    "notice",
                    "Состояние хода не сохранено на диск; ответ показан. "
                    "Повторно писать не требуется.",
                )
            return
        self._ready_unsaved = False

    def _flush_ready(self) -> None:
        """Repair a ready-state write that failed in this process."""
        if not self._ready_unsaved:
            return
        registry = self.load()  # a missing home keeps its own honest code
        registry.update(status="ready", turn_id="")
        try:
            self.state.write_registry(self.identity, registry)
        except (OSError, HomeError):
            raise HomeError("state_unwritable") from None
        self._ready_unsaved = False

    def _remember(self, text: str, answer: str):
        try:
            self.history.append(text, answer)
        except (HomeError, OSError):
            # A full or damaged history file must never discard a shown reply;
            # the panel tells the user the transcript was not saved.
            self.last_history_saved = False
            if self.events is not None:
                self.events("notice", "История не сохранена; ответ показан.")

    def validate_event(self, event: dict | None) -> tuple:
        """Origin validation of one event against live data, before generation."""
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

    def react(
        self,
        event_type: str,
        details: dict | None = None,
        *,
        digest: list | None = None,
        event: dict | None = None,
        correlation: str | None = None,
    ):
        """One short contextual line about an observed game event."""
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
        self.last_speech_correlation = correlation
        age_after = event_age_seconds(event.get("observed_at_utc"))
        if age_after is None or not -MAX_EVENT_FUTURE_SKEW_S <= age_after <= (
            MAX_EVENT_AGE_S
        ):
            raise HomeError("event_expired")
        if tuple(str(part) for part in self.current()[0][:3]) != expected:
            raise HomeError("event_identity_mismatch")
        return answer

    @staticmethod
    def _norm_name(value) -> str:
        return value.strip().casefold().replace("ё", "е")

    def _render_target_warning(self, details: dict) -> str:
        from . import creatures

        combat = self._combat_view(self.verified_details)
        if combat.get("has_target") is not True:
            raise HomeError("event_target_lost")
        fresh = combat.get("target_name")
        if not isinstance(fresh, str) or not fresh.strip():
            raise HomeError("event_target_lost")
        want = details.get("target_name")
        if (
            not isinstance(want, str)
            or not want.strip()
            or (self._norm_name(want) != self._norm_name(fresh))
        ):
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
        self.target_warning_guard = self._norm_name(fresh)
        return line

    def _render_enemy_warning(self, details: dict) -> str:
        """Regenerate the ENEMY_SPOTTED group line from this child's own data."""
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
        facts = self.verified_details or {}
        enemies = facts.get("perception_enemies")
        status = facts.get("perception_status")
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

    def react_rendered(self, event: dict, details: dict | None, *, correlation=None):
        """Deterministic event warning, regenerated from this process's snapshot."""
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
            render = self._render_target_warning
        else:
            raise HomeError("invalid_input")
        expected = self.validate_event(event)
        self.target_warning_guard = None
        self.enemy_warning_guard = None
        self.last_speech_correlation = correlation
        details = details if isinstance(details, dict) else {}
        render(details)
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
        line = render(details)
        result = approved_deterministic_result(line)
        if result.decision == Decision.REJECTED_SENSITIVE:
            self.target_warning_guard = None
            self.enemy_warning_guard = None
            self.last_speech_result = result
            return result.display
        self.last_speech_result = result
        return line
