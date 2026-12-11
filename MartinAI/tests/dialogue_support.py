"""Shared fakes for the chat-only dialogue tests: bridge, engine, project state."""

from __future__ import annotations

import shutil
from pathlib import Path

from martin_ai.dialogue import Dialogue
from martin_ai.state_policy import Identity
from martin_ai.state_store import StateRoot, new_registry

REAL_PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_REPLY = "Текст, не действие"


class FakeEngine:
    """Records every prompt; returns queued replies or the default text."""

    def __init__(self, reply: str = DEFAULT_REPLY):
        self.reply_text = reply
        self.replies: list[str] = []
        self.fail_with: Exception | None = None
        self.messages: list[list[dict]] = []
        self.calls: list[list[dict]] = []
        self.context_size = 4096
        self.answer_reserve = 448
        self.counter = None  # set to a callable for budget tests

    def count_tokens(self, messages) -> int:
        if self.counter is not None:
            return self.counter(messages)
        return 1 + sum(len(item["content"]) for item in messages) // 4

    def reply(self, messages, max_tokens=384):
        self.messages.append(messages)
        self.calls.append(messages)
        if self.fail_with is not None:
            raise self.fail_with
        return self.replies.pop(0) if self.replies else self.reply_text

    @property
    def system(self) -> str:
        return self.messages[-1][0]["content"]

    @property
    def turn_messages(self) -> list[dict]:
        return self.messages[-1][1:]


class CallableBridge:
    """BridgeView replacement reading one snapshot per call."""

    def __init__(self, read):
        self.read = read
        self.calls = 0

    def current_details(self):
        self.calls += 1
        return self.read()

    def current(self):
        stamp, context = self.current_details()[:2]
        return stamp, context


def make_project(tmp_path) -> Path:
    project = tmp_path / "project"
    (project / ".martin-state").mkdir(parents=True)
    shutil.copytree(REAL_PROJECT / "persona", project / "persona")
    return project


def make_dialogue(
    tmp_path,
    *,
    identity=("42", 3, "npc-test"),
    read=None,
    context="CURRENT_SNAPSHOT={}",
    facts=None,
    telemetry=False,
    reply=DEFAULT_REPLY,
    mode: str | None = None,
    events=None,
):
    """One connected dialogue on a temporary project with a fake engine."""
    project = make_project(tmp_path)
    if mode is not None:
        from martin_ai import persona_profile

        persona_profile.save(project, mode)
    state = StateRoot(project)
    ident = Identity(identity[0], identity[2])
    state.initialize(ident)
    state.write_registry(ident, new_registry(ident, identity[1]))
    if read is None:
        snapshot = (identity, context, facts if facts is not None else {}, telemetry)
        read = lambda: snapshot  # noqa: E731
    bridge = CallableBridge(read)
    engine = FakeEngine(reply)
    dialogue = Dialogue(state, ident, bridge, engine, project, events=events)
    dialogue.connect()
    bridge.calls = 0
    return dialogue
