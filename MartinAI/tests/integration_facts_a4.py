"""Explicit confirmed-facts integration: exact recall and a separate LLM probe.

Not collected by pytest. Requires --tools with existing approved local assets.
Keeps private fixtures/logs for inspection; never connects to a game or deletes data.
"""

import argparse
import json
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from martin_ai.chasm_dialogue_runtime import Backends
from martin_ai.chasm_dialogue_transport import LocalJSON
from martin_ai.chasm_memory_policy import Identity
from martin_ai.chasm_memory_store import MemoryHomes, home_lock
from martin_ai.chasm_reflection import (
    MemoryClient,
    MemoryDialogue,
    Reflection,
    configure_journaling,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument(
        "--bridge-config",
        type=Path,
        help="Use real Bridge: read HttpToken into memory from this cfg",
    )
    parser.add_argument("--bridge-port", type=int, default=8765)
    parser.add_argument("--continue-history", action="store_true")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    fixture = project / ".chasm-memory-a" / (".integration-" + uuid.uuid4().hex)
    fixture.mkdir(parents=True)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            requests.append(("POST", self.path))
            self.send_error(405)

        def do_GET(self):
            requests.append(("GET", self.path))
            if self.path not in {"/v1/state", "/v1/health"}:
                self.send_error(404)
                return
            body = {
                "api_version": "1",
                "game_session": "active",
                "transport": "ready",
                "world_uid": "INTEGRATION-FACTS-A4",
                "session_epoch": 1,
            }
            if self.path == "/v1/state":
                body.update(
                    stale=False,
                    observed_at_utc=datetime.now(UTC).isoformat(),
                    binding={"status": "bound", "companion_id": "SIMULATED-Martin"},
                    companion={
                        "alive": True,
                        "health": 100,
                        "max_health": 100,
                        "mode_code": 4,
                        "position": {"x": 0, "y": 0, "z": 0},
                        "distance_to_player_m": 2,
                    },
                )
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    class ObservedBridge(LocalJSON):
        def request(self, method, path, body=None):
            requests.append((method, path))
            return super().request(method, path, body)

    if args.bridge_config:
        tokens = re.findall(
            r"^\s*HttpToken\s*=\s*([0-9a-fA-F]{64})\s*$",
            args.bridge_config.read_text(encoding="utf-8-sig"),
            re.M,
        )
        if len(tokens) != 1:
            raise RuntimeError("invalid_bridge_token_config")
        bridge = ObservedBridge(args.bridge_port, 2, tokens[0])
        stamp, _ = bridge.current()
        identity = Identity(stamp[0], stamp[2])
        homes = MemoryHomes(fixture)
    else:
        homes = MemoryHomes(fixture)
        identity = Identity("INTEGRATION-FACTS-A4", "SIMULATED-Martin")
        bridge = LocalJSON(server.server_port, 2, "a" * 64)
    homes.initialize(identity)
    chasm = MemoryClient(17342)
    dialogue = MemoryDialogue(homes, identity, bridge, chasm)
    home = dialogue.home
    report = {
        "bridge": "real Valheim" if args.bridge_config else "simulated",
        "engine": "real pinned Chasm",
        "llm": "real Qwen3.5-4B",
    }
    try:
        expected = {
            f"метка_{i}": value
            for i, value in enumerate(
                [
                    "Ёж",
                    "brusnika",
                    "007493",
                    "КЕДР-493",
                    "Mixed CASE",
                    "  spaces  ",
                    "A=B=C",
                    'quotes "yes"',
                    "е\u0308ж",
                    "line\nbreak",
                    "tab\tvalue",
                    "emoji 🌲",
                    "Имя с пробелом",
                    "trailing ",
                    " leading",
                    "点心",
                    "0",
                    "42",
                    "İstanbul",
                ]
            )
        }
        expected["условное_слово"] = "БРУСНИКА"
        with home_lock(home / "adapter/dialogue.lock"):
            configure_journaling(homes, identity, enable=True)
            for key, value in expected.items():
                dialogue.fact_command("/remember " + key + "=" + value)
            snapshot = dialogue.facts.path.read_bytes()
            print(
                "Facts: 20 explicit values saved before starting any model", flush=True
            )
            dialogue.prepare_storage()
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                dialogue.connect(continue_history=args.continue_history)
                dialogue.ask("Какое наше условное слово? Ответь только словом.")
                reflection = Reflection(dialogue)
                receipt = reflection.start()
                if receipt != "started":
                    raise RuntimeError("reflection did not start")
                outcome = reflection.wait(
                    180, lambda status: print("Reflection:", status, flush=True)
                )
                report["reflection_outcome"] = outcome
                report["facts_unchanged_by_reflection"] = (
                    dialogue.facts.path.read_bytes() == snapshot
                )
                if not report["facts_unchanged_by_reflection"]:
                    raise RuntimeError("reflection modified facts")
            print(
                "Facts: backends stopped; reopening and creating an empty scene",
                flush=True,
            )
            resumed = MemoryDialogue(homes, identity, bridge, chasm)
            report["exact_values_after_reopen"] = sum(
                json.loads(resumed.fact_command("/recall " + key))["value"] == value
                for key, value in expected.items()
            )
            if report["exact_values_after_reopen"] != 20:
                raise RuntimeError("exact deterministic recall failed")
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                resumed.connect(new_conversation=True)
                started = time.monotonic()
                answer = resumed.ask("Какое наше условное слово? Ответь только словом.")
                report["llm_recall_seconds"] = round(time.monotonic() - started, 3)
                report["llm_recall_brusnika"] = "брусника" in answer.lower()
                report["confirmed_facts_in_context"] = (
                    "USER_CONFIRMED_FACTS" in resumed.current()[1]
                )
            resumed.fact_command("/correct метка_0=ИСПРАВЛЕНО")
            report["correct_verified"] = (
                json.loads(resumed.fact_command("/recall метка_0"))["value"]
                == "ИСПРАВЛЕНО"
            )
            resumed.fact_command("/forget метка_1")
            report["forget_verified"] = not any(
                r["key"] == "метка_1" for r in resumed.facts.all()
            )
        report["bridge_post_count"] = sum(method == "POST" for method, _ in requests)
        report["checked_at_utc"] = datetime.now(UTC).isoformat()
        report["test_home"] = str(home)
        report["skill_execution"] = False
        (fixture / "facts-result.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2), flush=True)
        if (
            report["bridge_post_count"]
            or not report["correct_verified"]
            or not report["forget_verified"]
        ):
            raise SystemExit(1)
        if not report["llm_recall_brusnika"]:
            raise SystemExit(
                2
            )  # Separate quality probe, not a lost value in the store.
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
