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

    def speak(self, answer):
        if not self.enabled:
            return
        expected = (
            self.session["world_uid"],
            int(self.session["session_epoch"]),
            self.session["companion_id"],
        )
        stamp, _ = self.dialogue.bridge.current()
        if stamp != expected:
            return
        # One shared speech owner: the prepared spoken form of this turn's
        # outcome, or an explicit skip (never legacy display cleanup).
        text = spoken_for_display(
            answer, getattr(self.dialogue, "last_speech_result", None)
        )
        if text is None:
            return
        self.events("speech_request", {"text": text, "session": self.session})


def for_dialogue(project, combat, dialogue, *, events=None):
    return RemoteSpeech(project, dialogue, events)
