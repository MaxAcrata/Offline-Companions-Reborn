"""A12 memory speech proxy: text only, no audio/model imports or game writes."""

from .character_launcher import state_root
from .chasm_memory_store import atomic_json
from .dialogue_speech import speech_settings
from .persona_speech import spoken_for_display


class RemoteSpeech:
    def __init__(self, project, dialogue, events):
        self.events = events
        self.dialogue = dialogue
        self.path = state_root(project) / "speech-settings.json"
        self.settings = speech_settings(self.path)
        self.enabled = self.settings["enabled"]
        self.session = {
            "world_uid": dialogue.identity.world_uid,
            "session_epoch": str(dialogue.load()["epoch"]),
            "companion_id": dialogue.identity.companion_id,
        }
        events("speech_binding", self.session)
        events("speech_enabled", "on" if self.enabled else "off")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def cancel(self, reason="input"):
        pass  # Coordinator/PTT owns cancellation and turn fences.

    def close(self):
        pass

    def command(self, text):
        if not text.strip().startswith("/speech"):
            return False
        action = text.strip()
        if action in {"/speech on", "/speech off"}:
            self.enabled = action.endswith(" on")
            self.settings["enabled"] = self.enabled
            atomic_json(self.path, self.settings)
            self.events("speech_enabled", "on" if self.enabled else "off")
        return True

    def _outcome(self, result, correlation, delivered=None):
        """AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): explicit delivery outcome.

        Every terminal path of speak() reports one of these so the GUI can
        acknowledge a reaction exactly once at the documented delivery
        boundary (``speak`` frame dispatched) or resolve it negatively when
        the output was rejected/canceled. GROUPS-01 (G1): a delivery outcome
        carries the final approved group representation so the ack commits
        exactly what was delivered.
        """
        payload = {"correlation": correlation, "result": result}
        if delivered is not None:
            payload["delivered"] = delivered
        self.events("speech_outcome", payload)

    def speak(self, answer, correlation=None):
        enemy_guard = getattr(self.dialogue, "enemy_warning_guard", None)
        guard_delivered = (
            enemy_guard.get("members")
            if isinstance(enemy_guard, dict) and enemy_guard.get("members")
            else None
        )
        if not self.enabled:
            # Accepted content with speech intentionally off: the display IS
            # the delivery boundary here (retrying can never produce speech).
            self._outcome("disabled", correlation, guard_delivered)
            return
        expected = (
            self.session["world_uid"],
            int(self.session["session_epoch"]),
            self.session["companion_id"],
        )
        stamp, _ = self.dialogue.bridge.current()
        if stamp != expected:
            self._outcome("stale_session", correlation)
            return
        # AUDIT-REREMEDIATION (R7): a deterministic current-target warning is
        # rechecked against FRESH telemetry immediately before speech; a
        # lost or replaced target kills the line, so no obsolete present-
        # tense claim can be spoken. MARTIN-PERCEPTION-AUDIO-01 (Stage B):
        # the ENEMY_SPOTTED guard is rechecked the same way against the
        # fresh perception summary. GROUPS-01 (G3): the claimed coverage
        # semantics are rechecked too, so a transition to weaker coverage
        # (or lost data) kills an exact-count line instead of dispatching it.
        guard = getattr(self.dialogue, "target_warning_guard", None)
        has_guard = isinstance(guard, str) and guard
        has_enemy_guard = isinstance(enemy_guard, dict) and bool(enemy_guard)
        delivered = guard_delivered if has_enemy_guard else None
        if has_guard or has_enemy_guard:
            self.dialogue.target_warning_guard = None
            self.dialogue.enemy_warning_guard = None
            try:
                _stamp, _context, facts, _has = self.dialogue.bridge.current_details()
            except Exception:
                self._outcome("revalidated", correlation)
                return
            if has_guard:
                telemetry = (facts or {}).get("telemetry")
                combat = (
                    telemetry.get("combat") if isinstance(telemetry, dict) else None
                )
                combat = combat if isinstance(combat, dict) else {}
                fresh = combat.get("target_name")
                fresh = (
                    fresh.strip().casefold().replace("ё", "е")
                    if isinstance(fresh, str)
                    else None
                )
                if combat.get("has_target") is not True or fresh != guard:
                    self._outcome("revalidated", correlation)
                    return
            if has_enemy_guard:
                from martin_live import perception as perception_contract

                enemies = (facts or {}).get("perception_enemies")
                status = (facts or {}).get("perception_status")
                groups = perception_contract.enemy_groups(
                    enemies if isinstance(enemies, list) else []
                )
                current = next(
                    (
                        g["count"]
                        for g in groups
                        if g["species_id"] == enemy_guard.get("species_id")
                    ),
                    0,
                )
                want = enemy_guard.get("count")
                claimed_lower = enemy_guard.get("lower_bound") is True
                # Coverage semantics (G3): weaker coverage or lost data makes
                # an exact-count claim obsolete; a lower-bound claim stays
                # true under complete coverage (it is conservative wording).
                coverage_ok = status == "available" or (
                    claimed_lower and status == "partial"
                )
                # Never speak a count the current evidence no longer
                # supports (never say two if only one remains).
                if type(want) is not int or current < want or not coverage_ok:
                    self._outcome("revalidated", correlation)
                    return
        # One shared speech owner: the prepared spoken form of this turn's
        # outcome, or an explicit skip (never legacy display cleanup).
        result = getattr(self.dialogue, "last_speech_result", None)
        text = spoken_for_display(answer, result)
        if text is None:
            decision = getattr(result, "decision", None)
            skipped = getattr(decision, "name", "") == "SPEECH_SKIPPED"
            self._outcome("skipped" if skipped else "rejected", correlation, delivered)
            return
        frame = {"text": text, "session": self.session}
        if correlation is not None:
            # AUDIT-REREMEDIATION (R3): the correlation token rides back to
            # the GUI so the speech phase is validated, never relabeled.
            frame["correlation"] = correlation
        if delivered is not None:
            frame["delivered"] = delivered
        self.events("speech_request", frame)


def for_dialogue(project, combat, dialogue, *, events=None):
    return RemoteSpeech(project, dialogue, events)
