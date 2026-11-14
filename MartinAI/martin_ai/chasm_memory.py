"""Stage A3: isolated local text dialogue; owns its backend processes."""

from __future__ import annotations

import argparse
import os
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

from .chasm_dialogue import PersistentDialogue
from .chasm_dialogue_runtime import Backends
from .chasm_dialogue_transport import LocalJSON
from .chasm_memory_policy import HomeError, Identity
from .chasm_memory_store import MemoryHomes, home_lock
from .errors import MartinAIError


def main(argv=None):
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
        required=True,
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
    parser.add_argument("--once")
    args = parser.parse_args(argv)
    try:
        if len({args.bridge_port, args.chasm_port, args.llm_port}) != 3:
            raise HomeError("ports_must_differ")
        bridge = LocalJSON(
            args.bridge_port, timeout=2, token=os.environ.get("MARTINBRIDGE_TOKEN", "")
        )
        stamp, _ = bridge.current()
        project = Path(__file__).resolve().parents[1]
        homes = MemoryHomes(project)
        identity = Identity(stamp[0], stamp[2])
        homes.initialize(identity)
        home = homes.base / identity.namespace
        with home_lock(home / "adapter/dialogue.lock"):
            chasm = LocalJSON(args.chasm_port)
            dialogue = PersistentDialogue(homes, identity, bridge, chasm)
            dialogue.prepare_storage()
            with Backends(
                project, home, args.tools, chasm, args.llm_port, args.gpu_layers
            ).run():
                dialogue.connect(
                    new_conversation=args.new_conversation,
                    continue_history=args.continue_history,
                )
                print("Мартин: текстовый диалог, без игровых действий. /quit — выход.")
                while True:
                    text = args.once if args.once is not None else input("Игрок> ")
                    if text.strip() == "/quit":
                        return 0
                    started = time.monotonic()
                    answer = dialogue.ask(text)
                    print(f"Мартин> {answer}\n[{time.monotonic() - started:.1f} s]")
                    if args.once is not None:
                        return 0
    except (EOFError, KeyboardInterrupt):
        print("Диалог остановлен. Ход мог сохраниться; повтора нет.")
        return 0
    except (HomeError, MartinAIError) as error:
        code = error.code if isinstance(error, MartinAIError) else str(error)
        print(
            f"A3: {code}. Данные сохранены; автоматического повтора нет.",
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print(
            "A3: local_runtime_error. Проверьте пути/доступ; данные не сброшены.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
