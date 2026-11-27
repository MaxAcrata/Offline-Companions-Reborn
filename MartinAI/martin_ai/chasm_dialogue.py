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
from .persona_speech import Decision, RejectedTurnTracker, evidence_from_facts, process_reply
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

    def react(self, event_type: str, details: dict | None = None, *, digest: list | None = None):
        """TASK-2: one short contextual line about an observed game event.

        Same generation path, fences and output guard as a player turn; the
        event digest rides extraContext, never the player-message channel.
        """
        from martin_live.event_reactions import EVENT_TYPES, event_summary

        if event_type not in EVENT_TYPES:
            raise HomeError("invalid_input")
        text = "[Событие] " + event_summary(event_type, details) + " Отреагируй одной короткой репликой."
        return self.ask(text, event_digest=digest)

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
        return factual_queries.render(intent, self.verified_details[1])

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
