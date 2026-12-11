"""Regressions for AUDIT_CODEX_CHAT_ONLY_01_2026-12-01 (F1-F7, U1)."""

import contextlib
import json
import shutil
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from dialogue_support import CallableBridge, FakeEngine, make_dialogue, make_project

from martin_ai import dialogue_memory, launcher, session
from martin_ai.dialogue import Dialogue
from martin_ai.state_policy import HomeError, Identity
from martin_ai.state_store import (
    LEGACY_STATE_NAME,
    MIGRATION_MARKER,
    STATE_NAME,
    StateRoot,
    migrate_legacy,
    read_json,
)
from martin_ai.voice_dialogue import accept_memory_event

WORLD = ("42", 3, "npc-test")


# --- F1: the first run of a new world/companion must work -------------------


def _session_pieces(monkeypatch, project, read, *, context_size=4096):
    engine = FakeEngine("Первый ответ")
    engine.context_size = context_size
    engine.run = contextlib.nullcontext
    monkeypatch.setattr(session, "PROJECT", project)
    monkeypatch.setattr(session, "BridgeView", lambda *a, **k: CallableBridge(read))
    monkeypatch.setattr(session, "Engine", lambda *a, **k: engine)
    return engine


def test_first_run_without_a_registry_starts_the_conversation(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    engine = _session_pieces(monkeypatch, project, lambda: (WORLD, "CTX", {}, False))
    assert session.main(["--once", "Привет"]) == 0
    assert engine.messages
    registry = read_json(
        project
        / STATE_NAME
        / Identity(WORLD[0], WORLD[2]).namespace
        / "adapter"
        / "registry.json"
    )
    assert registry["status"] == "ready"
    assert registry["epoch"] == WORLD[1]


def test_session_choices_treats_a_missing_registry_as_first_run(tmp_path):
    project = make_project(tmp_path)
    state = StateRoot(project)
    identity = Identity(WORLD[0], WORLD[2])
    state.initialize(identity)
    bridge = CallableBridge(lambda: (WORLD, "CTX", {}, False))
    dialogue = Dialogue(state, identity, bridge, FakeEngine(), project)
    asked = []
    assert session.session_choices(dialogue, ask=lambda p: asked.append(p) or "1") == {}
    assert asked == []


# --- F2: the panel owns audio; the child never starts COMBAT-VOICE ----------


def test_memory_child_asks_the_launcher_for_no_external_voice(monkeypatch):
    calls = {}

    def fake_main(argv, *, events=None):
        calls["argv"] = argv
        return 0

    monkeypatch.setattr(launcher, "main", fake_main)
    import io
    import sys

    stream = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.setattr(sys, "stdout", stream)
    assert dialogue_memory.main() == 0
    assert calls["argv"] == ["--memory-only"]


def test_memory_only_launcher_never_starts_the_voice_gui(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "state_root", lambda _: tmp_path)
    monkeypatch.setattr(
        launcher,
        "load_settings",
        lambda _: {
            "schema_version": 2,
            "voice_project": str(tmp_path),
            "tools_dir": str(tmp_path),
            "start_voice": True,
            "llm_port": 5002,
            "gpu_layers": 99,
        },
    )
    monkeypatch.setattr(launcher, "bridge_credentials", lambda _: ("a" * 64, 8765))
    monkeypatch.setattr(launcher, "session", SimpleNamespace(main=lambda *a, **k: 0))
    monkeypatch.setattr(
        launcher,
        "start_voice",
        Mock(side_effect=AssertionError("external voice must not start")),
    )
    assert launcher.main(["--memory-only"]) == 0


# --- F3: prompt admission by rendered tokens --------------------------------


def test_history_turns_are_dropped_until_the_request_fits(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    dialogue.engine.counter = lambda messages: 100 * len(messages)
    dialogue.engine.context_size = 448 + 500  # room for five messages
    for index in range(3):
        dialogue.ask(f"Вопрос {index}")
    last = dialogue.engine.messages[-1]
    assert len(last) == 4  # system + one kept turn + the new question
    assert last[-1] == {"role": "user", "content": "Вопрос 2"}


def test_style_blocks_are_dropped_when_history_is_empty(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")

    def counter(messages):
        system = messages[0]["content"]
        return 400 if ("MARTIN_HUMOR_POLICY" in system or "SCENE:" in system) else 100

    dialogue.engine.counter = counter
    dialogue.engine.context_size = 448 + 150
    assert dialogue.ask("Как дела?") == "Ответ"
    assert "MARTIN_HUMOR_POLICY" not in dialogue.engine.system


def test_oversized_request_is_refused_before_pending(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    dialogue.engine.counter = lambda messages: 10_000
    with pytest.raises(HomeError, match="context_budget_overflow"):
        dialogue.ask("Как дела?")
    assert dialogue.engine.messages == []
    assert dialogue.load()["status"] == "ready"
    assert dialogue.history.load() == []


def test_estimate_is_conservative_for_cyrillic():
    from martin_ai import chat_engine

    messages = [{"role": "user", "content": "Я " * 500}]
    estimated = chat_engine.estimate_tokens(messages)
    assert 400 <= estimated <= 2000


def test_local_token_count_uses_template_and_tokenizer(monkeypatch):
    from martin_ai import chat_engine

    seen = []

    class FakeConnection:
        def __init__(self, host, port, timeout=None):
            self.host, self.port = host, port

        def request(self, method, path, body, headers):
            seen.append((method, path, json.loads(body)))

        def getresponse(self):
            path = seen[-1][1]
            payload = (
                {"prompt": "rendered"}
                if path == chat_engine.TEMPLATE_ROUTE
                else {"tokens": [1] * 123}
            )
            body = json.dumps(payload).encode("utf-8")
            return SimpleNamespace(
                status=200,
                read=lambda _=None: body,
                getheader=lambda _name, _default="": "application/json",
            )

        def close(self):
            pass

    count = chat_engine.local_token_count(
        5002, [{"role": "user", "content": "привет"}], connection_factory=FakeConnection
    )
    assert count == 123
    assert [path for _m, path, _b in seen] == [
        chat_engine.TEMPLATE_ROUTE,
        chat_engine.TOKENIZE_ROUTE,
    ]


# --- F4: one model failure must not block the conversation ------------------


def test_model_failure_releases_the_turn_and_the_next_one_works(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    dialogue.engine.fail_with = HomeError("chat_unavailable")
    with pytest.raises(HomeError, match="chat_unavailable"):
        dialogue.ask("Привет")
    assert dialogue.load()["status"] == "ready"
    dialogue.engine.fail_with = None
    assert dialogue.ask("Ещё раз") == "Ответ"
    assert dialogue.load()["status"] == "ready"


def test_model_failure_keeps_factual_answers_available(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    dialogue.engine.fail_with = HomeError("chat_unavailable")
    with pytest.raises(HomeError):
        dialogue.ask("Привет")
    dialogue.bridge.read = lambda: (
        WORLD,
        "CTX",
        {
            "observed_at_utc": "2026-11-17T12:00:00+00:00",
            "health": 40,
            "max_health": 100,
            "selected_mode": "Stay",
        },
        False,
    )
    assert dialogue.ask("сколько у тебя здоровья") == "Здоровье 40 из 100"


# --- F5: settings migration is complete, marked and resumable ---------------


def test_migration_copies_every_settings_file_and_marks_it(tmp_path):
    legacy = tmp_path / LEGACY_STATE_NAME
    legacy.mkdir()
    for name in (
        "engine-settings.json",
        "speech-engine-settings.json",
        "stt-profile.json",
        "humor-settings.json",
    ):
        (legacy / name).write_text('{"schema_version": 1}', encoding="utf-8")
    migrate_legacy(tmp_path)
    root = tmp_path / STATE_NAME
    for name in (
        "engine-settings.json",
        "speech-engine-settings.json",
        "stt-profile.json",
        "humor-settings.json",
    ):
        assert (root / name).is_file()
    marker = read_json(root / MIGRATION_MARKER)
    assert "speech-engine-settings.json" in marker["copied"]
    assert "stt-profile.json" in marker["copied"]


def test_migration_is_resumable_and_never_overwrites_newer_settings(tmp_path):
    legacy = tmp_path / LEGACY_STATE_NAME
    legacy.mkdir()
    (legacy / "engine-settings.json").write_text('{"old": 1}', encoding="utf-8")
    root = tmp_path / STATE_NAME
    root.mkdir()  # An earlier, interrupted run left an empty directory.
    (root / "engine-settings.json").write_text('{"new": 1}', encoding="utf-8")
    (root / MIGRATION_MARKER).write_text(
        json.dumps({"schema_version": 1, "source": LEGACY_STATE_NAME, "copied": []}),
        encoding="utf-8",
    )
    (legacy / "stt-profile.json").write_text('{"stt": 1}', encoding="utf-8")
    migrate_legacy(tmp_path)
    assert (root / "engine-settings.json").read_text(encoding="utf-8") == '{"new": 1}'
    assert (root / "stt-profile.json").is_file()  # resume copied the missing file


# --- F6: a history write failure must not swallow the answer ----------------


def test_history_failure_still_returns_the_answer(tmp_path):
    events = []
    dialogue = make_dialogue(
        tmp_path, reply="Ответ", events=lambda kind, value: events.append((kind, value))
    )

    def broken(user, assistant):
        raise OSError("disk full")

    dialogue.history.append = broken
    assert dialogue.ask("Привет") == "Ответ"
    assert dialogue.last_history_saved is False
    assert dialogue.load()["status"] == "ready"
    assert ("notice", "История не сохранена; ответ показан.") in events


# --- R1 (REV2 audit): an interrupted copy must never be published ----------


def test_interrupted_copy_is_neither_published_nor_marked(tmp_path, monkeypatch):
    from martin_ai import state_store

    legacy = tmp_path / LEGACY_STATE_NAME
    legacy.mkdir()
    (legacy / "engine-settings.json").write_text('{"ok": 1}', encoding="utf-8")

    real = shutil.copyfileobj

    def broken(src, dst):
        dst.write(b"{")  # a truncated, unparsable copy
        raise OSError("interrupted")

    monkeypatch.setattr(state_store.shutil, "copyfileobj", broken)
    migrate_legacy(tmp_path)
    root = tmp_path / STATE_NAME
    assert not (root / "engine-settings.json").exists()
    assert "engine-settings.json" not in read_json(root / MIGRATION_MARKER)["copied"]

    monkeypatch.setattr(state_store.shutil, "copyfileobj", real)
    migrate_legacy(tmp_path)
    assert (root / "engine-settings.json").read_text(encoding="utf-8") == '{"ok": 1}'


# --- R2 (REV2 audit): a failed ready write is repaired, not hidden ---------


def test_failed_ready_write_is_repaired_on_the_next_turn(tmp_path):
    events = []
    dialogue = make_dialogue(
        tmp_path, reply="Ответ", events=lambda kind, value: events.append((kind, value))
    )
    state = dialogue.state
    real = state.write_registry
    failed = []

    def flaky(identity, registry):
        if registry["status"] == "ready" and not failed:
            failed.append(True)
            raise OSError("disk full")
        real(identity, registry)

    state.write_registry = flaky
    assert dialogue.ask("Привет") == "Ответ"
    assert dialogue.load()["status"] == "pending"  # honest on-disk state
    assert dialogue._ready_unsaved is True
    assert any("не сохранено на диск" in value for _k, value in events)
    assert dialogue.ask("Ещё раз") == "Ответ"
    assert dialogue.load()["status"] == "ready"


def test_permanent_state_failure_is_reported_instead_of_blocking(tmp_path):
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    state = dialogue.state
    real = state.write_registry
    failed = []

    def flaky(identity, registry):
        if registry["status"] == "ready" and not failed:
            failed.append(True)
            raise OSError("disk full")
        real(identity, registry)

    state.write_registry = flaky
    assert dialogue.ask("Привет") == "Ответ"

    def broken(identity, registry):
        raise OSError("read-only volume")

    state.write_registry = broken
    with pytest.raises(HomeError, match="state_unwritable"):
        dialogue.ask("Ещё раз")


def test_factual_answer_survives_a_state_write_failure(tmp_path):
    """A Bridge reading must not depend on saving the chat state (P2)."""
    dialogue = make_dialogue(tmp_path, reply="Ответ")
    state = dialogue.state
    real = state.write_registry
    failed = []

    def flaky(identity, registry):
        if registry["status"] == "ready" and not failed:
            failed.append(True)
            raise OSError("disk full")
        real(identity, registry)

    state.write_registry = flaky
    assert dialogue.ask("Привет") == "Ответ"
    dialogue.bridge.read = lambda: (
        WORLD,
        "CTX",
        {
            "observed_at_utc": "2026-11-17T12:00:00+00:00",
            "health": 41,
            "max_health": 100,
            "selected_mode": "Stay",
        },
        False,
    )

    def broken(identity, registry):
        raise OSError("read-only volume")

    state.write_registry = broken
    generations = len(dialogue.engine.messages)
    history = dialogue.history.load()
    # AUDIT_REV3 R4: the exact sequence — accepted chat, failed ready write,
    # disk still unavailable, factual question — must answer from the Bridge
    # without generating and without writing the conversation.
    assert dialogue.ask("сколько у тебя здоровья") == "Здоровье 41 из 100"
    assert len(dialogue.engine.messages) == generations  # no model turn needed
    assert dialogue.history.load() == history  # nothing was recorded
    # The model path stays fenced on the same broken disk.
    with pytest.raises(HomeError, match="state_unwritable"):
        dialogue.ask("Расскажи историю")


def test_factual_answer_works_on_a_fresh_home_without_registry(tmp_path):
    from martin_ai.dialogue import Dialogue

    project = make_project(tmp_path)
    state = StateRoot(project)
    identity = Identity(WORLD[0], WORLD[2])
    state.initialize(identity)  # directories only: no registry yet
    bridge = CallableBridge(
        lambda: (
            WORLD,
            "CTX",
            {
                "observed_at_utc": "2026-11-17T12:00:00+00:00",
                "health": 33,
                "max_health": 100,
                "selected_mode": "Stay",
            },
            False,
        )
    )
    dialogue = Dialogue(state, identity, bridge, FakeEngine(), project)
    assert dialogue.ask("сколько у тебя здоровья") == "Здоровье 33 из 100"
    assert dialogue.engine.messages == []


# --- R3 (REV2 audit): history is selected in whole turns -------------------


def test_character_budget_never_splits_a_turn():
    from martin_ai import prompt

    oversized = [
        {"role": "user", "content": "А" * 4000},
        {"role": "assistant", "content": "Б" * 3000},
    ]
    assert prompt.select_history(oversized) == []
    history = [
        {"role": "user", "content": "А" * 3000},
        {"role": "assistant", "content": "Б" * 2000},
        {"role": "user", "content": "В" * 2990},
        {"role": "assistant", "content": "Г" * 2000},
    ]
    kept = prompt.select_history(history)
    assert [item["role"] for item in kept] == ["user", "assistant"]
    assert kept[0]["content"].startswith("В")


def test_fit_never_sends_an_answer_without_its_question(tmp_path):
    from martin_ai import persona_card, prompt

    project = make_project(tmp_path)
    card = persona_card.load(project, "persona")
    history = [
        {"role": "user", "content": "А" * 4000},
        {"role": "assistant", "content": "Б" * 3000},
    ]
    messages, tokens = prompt.fit(
        card,
        "CURRENT_SNAPSHOT={}",
        "",
        history,
        "Привет",
        count=lambda _messages: 1,
        limit=4096,
    )
    assert [item["role"] for item in messages] == ["system", "user"]
    assert tokens == 1


def test_engine_reserve_covers_output_and_margin(tmp_path):
    from martin_ai.runtime import MAX_OUTPUT_TOKENS, SAFETY_MARGIN, Engine

    project = make_project(tmp_path)
    engine = Engine(project, llm_port=5002, gpu_layers=0, tools=tmp_path)
    assert engine.answer_reserve == MAX_OUTPUT_TOKENS + SAFETY_MARGIN
    assert engine.context_size == 4096


# --- F7: the frozen child profile wins and is used once ---------------------


def test_frozen_profile_wins_over_the_saved_preference(tmp_path, monkeypatch):
    monkeypatch.setenv("MARTIN_PERSONA_PROFILE", "legacy")
    dialogue = make_dialogue(tmp_path)  # no saved preference: defaults to persona
    assert dialogue.card_mode == "legacy"
    assert dialogue.history.path.parent.name == "legacy"


def test_invalid_frozen_profile_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("MARTIN_PERSONA_PROFILE", "nonsense")
    project = make_project(tmp_path)
    state = StateRoot(project)
    identity = Identity(WORLD[0], WORLD[2])
    state.initialize(identity)
    with pytest.raises(HomeError, match="invalid_persona_profile_settings"):
        Dialogue(
            state,
            identity,
            CallableBridge(lambda: (WORLD, "CTX", {}, False)),
            FakeEngine(),
            project,
        )


# --- U1: speech_outcome must reach the panel --------------------------------


def test_speech_outcome_passes_the_child_whitelist():
    good = {
        "kind": "speech_outcome",
        "value": {"correlation": "e-1", "result": "rejected"},
    }
    assert accept_memory_event(good)
    delivered = {
        "kind": "speech_outcome",
        "value": {
            "correlation": "e-1",
            "result": "rejected",
            "delivered": [{"id": "i-1", "stars": 2}, {"id": "i-2", "stars": None}],
        },
    }
    assert accept_memory_event(delivered)
    assert accept_memory_event(
        {"kind": "speech_outcome", "value": {"result": "disabled"}}
    )


@pytest.mark.parametrize(
    "value",
    [
        "text",
        {},
        {"result": "unknown"},
        {"correlation": 5, "result": "rejected"},
        {"correlation": "x" * 129, "result": "rejected"},
        {"result": "rejected", "delivered": "not-a-list"},
        {"result": "rejected", "delivered": [{"id": 1, "stars": 1}]},
        {"result": "rejected", "delivered": [{"id": "i", "stars": "2"}]},
        {"result": "rejected", "extra": True},
    ],
)
def test_speech_outcome_rejects_malformed_values(value):
    assert not accept_memory_event({"kind": "speech_outcome", "value": value})


def test_speech_outcome_frame_round_trips_as_json():
    payload = {"correlation": "e-1", "result": "rejected", "delivered": []}
    line = json.dumps({"kind": "speech_outcome", "value": payload})
    assert accept_memory_event(json.loads(line))
