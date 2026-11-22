"""Persistent scene coordination; text data only, no game command surface."""

from __future__ import annotations

import base64
import json
import threading
import time
import uuid

from . import character_humor, factual_queries
from .chasm_dialogue_transport import BASE, CHAT, presence
from .chasm_memory_policy import HomeError, Identity, read_json
from .chasm_memory_store import MemoryHomes, atomic_json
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
            or data["status"] not in {"creating", "ready", "pending"}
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

    def ask(self, text: str):
        if not self._turn_lock.acquire(blocking=False):
            raise HomeError("turn_in_progress")
        started = time.perf_counter()
        self._stage_timer = StageTimer(started)
        self.last_generation_ms = None
        self.last_answer_source = "model"
        try:
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
                raise HomeError("invalid_input")
            intent = self._timed("routing", factual_queries.classify, text)
            if intent is not None:
                self.last_answer_source = "bridge"
                return self._factual_answer(intent)
            return self._ask(text)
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
        # No pending turn, checkpoint, journal or confirmed-fact write. Unknown
        # outcomes of previous model requests still require explicit resolution.
        data = self._timed("registry_read", self.load)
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

    def _ask(self, text: str):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
            raise HomeError("invalid_input")
        data = self._timed("registry_read", self.load)
        if data["status"] != "ready":
            raise HomeError("previous_outcome_unknown_choose_new_conversation")
        self._timed("pre_safety", self.safe)
        self._timed("pre_scene", self.verify_scene, data)
        stamp, context = self._timed("pre_context", self.current)
        if data["epoch"] != stamp[1]:
            raise HomeError("new_epoch_choose_continue_or_new_conversation")
        humor_mode = character_humor.load(self.homes.project)["mode"]
        facts = self.verified_details[1]
        if character_humor.eligible(text, facts):
            self._humor_turn += 1
        context = character_humor.append_context(
            context,
            character_humor.context(
                humor_mode,
                text,
                facts,
                self._humor_turn,
            ),
        )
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
        data["status"] = "ready"
        self._timed("reply_write", atomic_json, self.path, data)
        return message["content"]
