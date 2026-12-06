"""Stage A4: manual journal reflection and bounded historical memory."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from .chasm_dialogue_runtime import Backends
from .chasm_dialogue_transport import LocalJSON
from .chasm_facts import FactStore, fact_command
from .chasm_memory_policy import HomeError, Identity
from .chasm_memory_store import MemoryHomes, home_lock
from .chasm_reflection import (
    MemoryClient,
    MemoryDialogue,
    Reflection,
    configure_journaling,
    entries,
)
from .errors import MartinAIError
from .game_context import CONTEXT_LOSS_CODES, diagnostic_view, unavailable_view

STATUS_TEXT = {
    "started": "запрошено",
    "already_running": "операция уже в работе; повтор не отправлен",
    "running": "в работе",
    "waiting_or_unknown": "ожидание; завершение пока не подтверждено",
    "journal_updated": "новая запись дневника подтверждена",
    "no_entry_or_error": "обработка отмечена, новой записи нет; причина не определена",
    "no_new_material": "нового материала нет; запрос рефлексии не отправлен",
    "unknown": "результат неизвестен; автоматического повтора нет",
    "acknowledged": "неопределённый результат принят пользователем",
}


def show_status(status):
    print("Рефлексия:", STATUS_TEXT.get(status, status))


def show_fact_result(payload):
    data = json.loads(payload)
    if "facts" in data:
        if not data["facts"]:
            print("Сохранённых фактов пока нет.")
        for record in data["facts"]:
            print(record["key"], "=", json.dumps(record["value"], ensure_ascii=False))
    elif "value" in data:
        print(
            "Факт пользователя:",
            data["key"],
            "=",
            json.dumps(data["value"], ensure_ascii=False),
        )
    else:
        labels = {
            "saved": "Факт сохранён",
            "unchanged": "Этот факт уже сохранён",
            "forgotten": "Факт удалён из активной памяти",
        }
        print(labels[data["status"]] + ": " + data["key"])


def emit_game_context(events, details):
    """Publish a compact diagnostic from an already-verified read; no Bridge I/O."""
    if events is None:
        return
    try:
        identity, facts, has_telemetry = details
        events(
            "game_context",
            diagnostic_view(facts, telemetry=has_telemetry, epoch=identity[1]),
        )
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        events("game_context", unavailable_view())


def emit_game_context_unavailable(events):
    if events is not None:
        events("game_context", unavailable_view())


def main(
    argv=None, *, homes_factory=None, on_ready=None, speech_factory=None, events=None
):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge-port", type=int, default=8765)
    parser.add_argument("--chasm-port", type=int, default=7342)
    parser.add_argument("--llm-port", type=int, default=5002)
    parser.add_argument(
        "--gpu-layers", type=int, choices=range(0, 1000), default=99, metavar="0..999"
    )
    parser.add_argument(
        "--tools",
        type=Path,
        default=Path(
            "D:/Projects/Offline-Companions-Reborn/"
            "TASK CHASM-BRIDGE-01/MartinAI/.runtime-tools"
        ),
        help="Existing approved .runtime-tools directory",
    )
    parser.add_argument(
        "--new-conversation",
        action="store_true",
        help="Archive registry and explicitly create a new scene",
    )
    parser.add_argument(
        "--continue-history",
        action="store_true",
        help="Explicitly continue historical dialogue in a new epoch",
    )
    parser.add_argument("--enable-journaling", action="store_true")
    parser.add_argument(
        "--disable-memory",
        action="store_true",
        help="Back up and disable journaling; exit to A3 with the diary retained",
    )
    parser.add_argument(
        "--acknowledge-reflection",
        action="store_true",
        help="Archive an unresolved reflection receipt explicitly",
    )
    parser.add_argument("--reflection-timeout", type=float, default=120)
    parser.add_argument("--once")
    args = parser.parse_args(argv)
    try:
        if len({args.bridge_port, args.chasm_port, args.llm_port}) != 3:
            raise HomeError("ports_must_differ")
        bridge = LocalJSON(
            args.bridge_port, timeout=2, token=os.environ.get("MARTINBRIDGE_TOKEN", "")
        )
        stamp, _context, facts, has_telemetry = bridge.current_details()
        emit_game_context(events, (stamp, facts, has_telemetry))
        project = Path(__file__).resolve().parents[1]
        homes = (
            MemoryHomes(project) if homes_factory is None else homes_factory(project)
        )
        identity = Identity(stamp[0], stamp[2])
        homes.initialize(identity)
        home = homes.base / identity.namespace
        with home_lock(home / "adapter/dialogue.lock"):
            configure_journaling(
                homes,
                identity,
                enable=args.enable_journaling,
                disable=args.disable_memory,
            )
            if args.disable_memory:
                print("Journaling отключён, дневник сохранён. A3 доступен.")
                return 0
            # Explicit one-shot fact commands need no Chasm/LLM process at all.
            if args.once is not None and args.once.lstrip(" ").partition(" ")[0] in {
                "/remember",
                "/correct",
                "/recall",
                "/facts",
                "/forget",
            }:
                fresh, _ = bridge.current()
                if (fresh[0], fresh[2]) != (identity.world_uid, identity.companion_id):
                    raise HomeError("binding_changed")
                print(fact_command(FactStore(homes, identity), args.once))
                return 0
            chasm = MemoryClient(args.chasm_port)
            dialogue = MemoryDialogue(homes, identity, bridge, chasm)
            dialogue.prepare_storage()
            backends = Backends(
                project, home, args.tools, chasm, args.llm_port, args.gpu_layers
            )
            if events is not None:
                from .engine_settings import public_error

                backends.on_notice = lambda code: events("notice", public_error(code))
            with backends.run(), ExitStack() as resources:
                dialogue.connect(
                    new_conversation=args.new_conversation,
                    continue_history=args.continue_history,
                )
                if on_ready is not None:
                    on_ready()
                speaker = None
                if speech_factory is not None:
                    try:
                        speaker = resources.enter_context(speech_factory(dialogue))
                    except Exception:
                        if events is not None:
                            events("error", "speech_unavailable")
                        print("A8: озвучивание недоступно; текстовый диалог работает.")

                def status_notice(status):
                    if events is not None:
                        events(
                            "notice", "Рефлексия: " + STATUS_TEXT.get(status, status)
                        )
                    show_status(status)

                reflection = Reflection(dialogue)
                if args.acknowledge_reflection:
                    reflection.acknowledge()
                print("A4: /reflect, /reflection-status, /journal, /quit.")
                print("Факты: /remember, /recall, /correct, /facts, /forget.")
                print("Дневник — сводка модели; точные факты могут быть пропущены.")
                while True:
                    text = args.once if args.once is not None else input("Игрок> ")
                    if speaker is not None:
                        speaker.cancel()
                    if text.strip() == "/quit":
                        return 0
                    started = time.monotonic()
                    try:
                        if speaker is not None and speaker.command(text):
                            if args.once is not None:
                                return 0
                            continue
                        local_fact = dialogue.fact_command(text)
                        if local_fact is not None:
                            if events is not None:
                                events("notice", local_fact)
                            show_fact_result(local_fact)
                        elif text.strip() == "/reflect":
                            receipt = reflection.start()
                            status_notice(receipt)
                            if receipt == "started":
                                status_notice(
                                    reflection.wait(
                                        args.reflection_timeout, status_notice
                                    )
                                )
                            elif receipt == "already_running":
                                print("Операция уже в работе; повтора нет.")
                        elif text.strip() == "/reflection-status":
                            status_notice(
                                reflection.wait(args.reflection_timeout, status_notice)
                            )
                        elif text.strip() == "/journal":
                            dialogue.safe()
                            for entry in entries(
                                chasm.request("GET", "/api/ui/v1/journals")
                            ):
                                if events is not None:
                                    events(
                                        "notice",
                                        entry["createdAt"] + " " + entry["text"],
                                    )
                                print(entry["createdAt"], entry["text"])
                        elif text.startswith("/react "):
                            # TASK-2: GUI-routed game event reaction. Same
                            # generation path and fences as a player turn.
                            # AUDIT-FIX (F2): the full event identity must
                            # ride end to end; dialogue.react revalidates it
                            # against this child's live snapshot before and
                            # after generation.
                            # AUDIT-REREMEDIATION (R2/R3): capture provenance
                            # and the correlation token are required — the
                            # child fails closed without them and echoes the
                            # token back with its speech request.
                            payload = json.loads(text[len("/react ") :])
                            if (
                                not isinstance(payload, dict)
                                or set(payload)
                                - {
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
                                or not isinstance(payload.get("type"), str)
                                or not isinstance(payload.get("event_id"), str)
                                or not 1 <= len(payload["event_id"]) <= 64
                                or not isinstance(payload.get("observed_at_utc"), str)
                                or not isinstance(payload.get("world_uid"), str)
                                or type(payload.get("session_epoch")) is not int
                                or not isinstance(payload.get("companion_id"), str)
                                or not payload["world_uid"]
                                or not payload["companion_id"]
                                or type(payload.get("capture_generation")) is not int
                                or payload["capture_generation"] < 0
                                or not isinstance(payload.get("captured_at_utc"), str)
                                or not isinstance(payload.get("correlation"), str)
                                or not 1 <= len(payload["correlation"]) <= 128
                                or payload["correlation"] != payload["event_id"]
                                or "rendered" in payload
                                and (
                                    not isinstance(payload["rendered"], str)
                                    or not 1 <= len(payload["rendered"]) <= 400
                                )
                            ):
                                raise HomeError("unknown_local_command")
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
                                # AUDIT-REREMEDIATION (R7): the deterministic
                                # TARGET_ACQUIRED / ENEMY_SPOTTED line is
                                # REGENERATED from this child's fresh
                                # validated state (identity + age + the live
                                # target or spotted enemy are checked twice,
                                # before and after the line exists); the
                                # producer's text is never echoed.
                                answer = dialogue.react_rendered(
                                    event,
                                    payload.get("details"),
                                    correlation=payload.get("correlation"),
                                )
                            else:
                                answer = dialogue.react(
                                    payload["type"],
                                    payload.get("details"),
                                    digest=payload.get("digest"),
                                    event=event,
                                    correlation=payload.get("correlation"),
                                )
                            if events is not None:
                                events("answer", answer)
                                metrics = getattr(dialogue, "last_turn_metrics", None)
                                if isinstance(metrics, dict):
                                    events("turn_metrics", metrics)
                            print(f"Мартин> {answer}")
                            if speaker is not None:
                                speaker.speak(
                                    answer,
                                    correlation=getattr(
                                        dialogue, "last_speech_correlation", None
                                    ),
                                )
                            emit_game_context(events, dialogue.verified_details)
                        else:
                            if text.lstrip().startswith("/"):
                                raise HomeError("unknown_local_command")
                            if events is not None:
                                events("phase", "thinking")
                            answer = dialogue.ask(text)
                            if events is not None:
                                events("answer", answer)
                                metrics = getattr(dialogue, "last_turn_metrics", None)
                                if isinstance(metrics, dict):
                                    events("turn_metrics", metrics)
                                stages = getattr(dialogue, "last_stage_metrics", None)
                                if isinstance(stages, dict):
                                    events("turn_stage_metrics", stages)
                            print(
                                f"Мартин> {answer}"
                                f"\n[{time.monotonic() - started:.1f} s]"
                            )
                            if speaker is not None:
                                speaker.speak(answer)
                            emit_game_context(events, dialogue.verified_details)
                    except (HomeError, MartinAIError) as error:
                        code = (
                            error.code
                            if isinstance(error, MartinAIError)
                            else str(error)
                        )
                        if code in CONTEXT_LOSS_CODES:
                            emit_game_context_unavailable(events)
                        if events is not None:
                            events("error", code)
                        print(
                            "A4:",
                            code,
                            "— данные сохранены, автоматического повтора нет.",
                        )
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
        print(
            f"A4: {code}. Данные сохранены; автоматического повтора нет.",
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        emit_game_context_unavailable(events)
        if events is not None:
            events("error", "local_runtime_error")
        print(
            "A4: local_runtime_error. Проверьте пути/доступ; данные не сброшены.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
