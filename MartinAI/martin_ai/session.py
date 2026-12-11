"""Session loop: local commands, factual routes, chat turns and game events."""

from __future__ import annotations

import argparse
import contextlib
import inspect
import json
import os
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

from .bridge import BridgeView
from .dialogue import Dialogue
from .errors import MartinAIError
from .game_context import CONTEXT_LOSS_CODES
from .runtime import Engine
from .state_policy import HomeError, Identity
from .state_store import StateRoot

PROJECT = Path(__file__).resolve().parents[1]
_REACT_KEYS = {
    "type",
    "details",
    "digest",
    "event_id",
    "observed_at_utc",
    "world_uid",
    "session_epoch",
    "companion_id",
    "rendered",
    "capture_generation",
    "captured_at_utc",
    "correlation",
}
_CTX_KEYS = {"world_uid", "session_epoch", "companion_id", "events"}
CTX_MAX_EVENTS = 8


def context_payload(dialogue, text):
    """Validated digest for the NEXT ordinary turn, or None.

    The payload crosses a process boundary, so it is checked structurally, by
    identity, and by shape; only supported event fields survive. Identity that
    disagrees with this child's binding drops the whole payload, so an event
    from another world/session/companion can never ground a reply.
    """
    from martin_live.event_reactions import sanitize_digest

    try:
        payload = json.loads(text[len("/ctx ") :])
    except ValueError:
        return None
    if not isinstance(payload, dict) or set(payload) != _CTX_KEYS:
        return None
    if payload.get("world_uid") != dialogue.identity.world_uid:
        return None
    if payload.get("companion_id") != dialogue.identity.companion_id:
        return None
    epoch = payload.get("session_epoch")
    if type(epoch) is not int or epoch < 0:
        return None
    verified = dialogue.verified_identity
    if verified is not None and verified[1] != epoch:
        return None
    events = payload.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= CTX_MAX_EVENTS:
        return None
    cleaned = sanitize_digest(events)
    if not cleaned:
        return None
    # F7: the events travel WITH the identity they belong to; the turn compares
    # it with the same fresh snapshot that grounds the reply.
    return {
        "events": cleaned,
        "identity": (epoch, payload["world_uid"], payload["companion_id"]),
    }


def emit_game_context(events, details):
    """Publish a compact diagnostic from an already-verified read; no Bridge I/O."""
    if events is None:
        return
    from .game_context import diagnostic_view, unavailable_view

    try:
        identity, facts, has_telemetry = details
        events(
            "game_context",
            diagnostic_view(facts, telemetry=has_telemetry, epoch=identity[1]),
        )
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        events("game_context", unavailable_view())


def emit_game_context_unavailable(events):
    from .game_context import unavailable_view

    if events is not None:
        events("game_context", unavailable_view())


def session_choices(dialogue, *, ask=input):
    """Resolve an unresolved or new-epoch session before any model starts.

    A missing registry is the normal first run of a new world/companion, not an
    error: connect() then creates the conversation.
    """
    stamp, _ = dialogue.current()
    registry = dialogue.state.read_registry(dialogue.identity)
    if registry is None:
        return {}
    if registry["status"] != "ready":
        prompt = (
            "Ответ отклонён. 1 — новая беседа с архивом, 2 — выход: "
            if registry["status"] == "quarantined"
            else "Ответ не подтверждён. 1 — новая беседа с архивом, 2 — выход: "
        )
        if ask(prompt) != "1":
            return None
        return {"new_conversation": True}
    if registry["epoch"] != stamp[1]:
        choice = ask("Новая сессия. 1 — продолжить, 2 — новая беседа, 3 — выход: ")
        if choice == "1":
            return {"continue_history": True}
        if choice == "2":
            return {"new_conversation": True}
        return None
    return {}


def event_payload(text: str) -> dict:
    payload = json.loads(text[len("/react ") :])
    if (
        not isinstance(payload, dict)
        or set(payload) - _REACT_KEYS
        or not isinstance(payload.get("type"), str)
        or not isinstance(payload.get("event_id"), str)
        or not 1 <= len(payload["event_id"]) <= 64
        or not isinstance(payload.get("observed_at_utc"), str)
        or not isinstance(payload.get("world_uid"), str)
        or not payload["world_uid"]
        or type(payload.get("session_epoch")) is not int
        or not isinstance(payload.get("companion_id"), str)
        or not payload["companion_id"]
        or type(payload.get("capture_generation")) is not int
        or payload["capture_generation"] < 0
        or not isinstance(payload.get("captured_at_utc"), str)
        or not isinstance(payload.get("correlation"), str)
        or not 1 <= len(payload["correlation"]) <= 128
        or payload["correlation"] != payload["event_id"]
        or (
            "rendered" in payload
            and (
                not isinstance(payload["rendered"], str)
                or not 1 <= len(payload["rendered"]) <= 400
            )
        )
    ):
        raise HomeError("unknown_local_command")
    return payload


def react(dialogue, text, events):
    payload = event_payload(text)
    event = {
        "type": payload["type"],
        "event_id": payload["event_id"],
        "observed_at_utc": payload["observed_at_utc"],
        "world_uid": payload["world_uid"],
        "session_epoch": payload["session_epoch"],
        "companion_id": payload["companion_id"],
        "capture_generation": payload["capture_generation"],
        "captured_at_utc": payload["captured_at_utc"],
    }
    if events is not None:
        events("phase", "thinking")
    if "rendered" in payload:
        return dialogue.react_rendered(
            event, payload.get("details"), correlation=payload.get("correlation")
        )
    return dialogue.react(
        payload["type"],
        payload.get("details"),
        digest=payload.get("digest"),
        event=event,
        correlation=payload.get("correlation"),
    )


def speech_writer(speaker):
    """Return speak(answer, correlation) that works with local and remote speech."""
    if speaker is None:
        return lambda answer, correlation: None
    try:
        params = inspect.signature(speaker.speak).parameters
    except (TypeError, ValueError):
        params = {}
    accepts = "correlation" in params

    def speak(answer, correlation):
        if accepts and correlation is not None:
            speaker.speak(answer, correlation=correlation)
        else:
            speaker.speak(answer)

    return speak


def publish(dialogue, answer, events):
    if events is None:
        return
    events("answer", answer)
    metrics = getattr(dialogue, "last_turn_metrics", None)
    if isinstance(metrics, dict):
        events("turn_metrics", metrics)
    stages = getattr(dialogue, "last_stage_metrics", None)
    if isinstance(stages, dict):
        events("turn_stage_metrics", stages)


def start_model(stack, engine, events):
    """Start the selected engine; a refusal degrades the session, never kills it.

    Local commands, menus and the deterministic Bridge answers must keep working
    while the model is unavailable, so a startup failure is reported with its
    code and the loop continues with chat turns refused instead of silent.
    """
    try:
        stack.enter_context(engine.run())
    except (HomeError, MartinAIError) as error:
        code = error.code if isinstance(error, MartinAIError) else str(error)
        if events is not None:
            events("engine_start_error", code)
        print(
            f"{code}. Модель не запущена: команды и факты Bridge доступны, "
            "чат недоступен до устранения причины.",
            file=sys.stderr,
        )
        return False
    if events is not None:
        events("engine_ready", engine.mode)
    return True


def main(argv=None, *, on_ready=None, speech_factory=None, events=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge-port", type=int, default=8765)
    parser.add_argument("--llm-port", type=int, default=5002)
    parser.add_argument(
        "--gpu-layers", type=int, choices=range(0, 1000), default=99, metavar="0..999"
    )
    parser.add_argument("--tools", type=Path, default=None)
    parser.add_argument("--new-conversation", action="store_true")
    parser.add_argument("--continue-history", action="store_true")
    parser.add_argument("--once")
    args = parser.parse_args(argv)
    bridge = BridgeView(args.bridge_port, os.environ.get("MARTINBRIDGE_TOKEN", ""))
    try:
        stamp, _context, facts, has_telemetry = bridge.current_details()
        emit_game_context(events, (stamp, facts, has_telemetry))
        identity = Identity(stamp[0], stamp[2])
        state = StateRoot(PROJECT)
        state.initialize(identity)
        engine = Engine(
            PROJECT,
            llm_port=args.llm_port,
            gpu_layers=args.gpu_layers,
            tools=args.tools,
        )
        dialogue = Dialogue(state, identity, bridge, engine, PROJECT, events=events)
        if not (args.new_conversation or args.continue_history):
            choices = session_choices(dialogue)
            if choices is None:
                return 0
            args.new_conversation = choices.get("new_conversation", False)
            args.continue_history = choices.get("continue_history", False)
        dialogue.connect(
            new_conversation=args.new_conversation,
            continue_history=args.continue_history,
        )
        with contextlib.ExitStack() as stack:
            model_ready = start_model(stack, engine, events)
            if on_ready is not None and model_ready:
                on_ready()
            speaker = None
            if speech_factory is not None:
                try:
                    speaker = stack.enter_context(speech_factory(dialogue))
                except Exception:
                    if events is not None:
                        events("error", "speech_unavailable")
                    print("Озвучивание недоступно; текстовый диалог работает.")
            speak = speech_writer(speaker)
            print("Мартин: диалог и команды. /quit — выход.")
            pending_digest = None
            while True:
                text = args.once if args.once is not None else input("Игрок> ")
                if speaker is not None:
                    speaker.cancel()
                if text.strip() == "/quit":
                    return 0
                if text.startswith("/ctx "):
                    # §2: verified events for the next player turn only; a bad
                    # or foreign payload is dropped without touching the turn.
                    pending_digest = context_payload(dialogue, text)
                    if args.once is not None:
                        return 0
                    continue
                started = time.monotonic()
                try:
                    if speaker is not None and speaker.command(text):
                        if args.once is not None:
                            return 0
                        continue
                    if text.startswith("/react "):
                        answer = react(dialogue, text, events)
                    elif text.lstrip().startswith("/"):
                        raise HomeError("unknown_local_command")
                    else:
                        if events is not None:
                            events("phase", "thinking")
                        # F7: consume the buffer BEFORE the turn, so a failed
                        # turn cannot hand its events to the next question.
                        digest, identity = (
                            (pending_digest["events"], pending_digest["identity"])
                            if pending_digest
                            else (None, None)
                        )
                        pending_digest = None
                        answer = dialogue.ask(
                            text, event_digest=digest, event_identity=identity
                        )
                    publish(dialogue, answer, events)
                    elapsed = time.monotonic() - started
                    print(f"Мартин> {answer}\n[{elapsed:.1f} s]")
                    if speaker is not None:
                        speak(
                            answer,
                            getattr(dialogue, "last_speech_correlation", None),
                        )
                    emit_game_context(events, dialogue.verified_view())
                except (HomeError, MartinAIError) as error:
                    code = (
                        error.code if isinstance(error, MartinAIError) else str(error)
                    )
                    if code in CONTEXT_LOSS_CODES:
                        emit_game_context_unavailable(events)
                    if events is not None:
                        events("error", code)
                    print(code, "— данные сохранены, повтора нет.")
                    if args.once is not None:
                        return 1
                if args.once is not None:
                    return 0
    except (EOFError, KeyboardInterrupt):
        print("Диалог остановлен. Ход мог сохраниться; повтора нет.")
        return 0
    except (HomeError, MartinAIError) as error:
        code = error.code if isinstance(error, MartinAIError) else str(error)
        emit_game_context_unavailable(events)
        if events is not None:
            events("error", code)
        print(f"{code}. Данные сохранены; повтора нет.", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        emit_game_context_unavailable(events)
        if events is not None:
            events("error", "local_runtime_error")
        print(
            "local_runtime_error. Проверьте пути и доступ; данные не сброшены.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
