"""Explicit A4 integration: real Chasm/Qwen, journal, restart, new empty scene.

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
    JOURNALS,
    MemoryClient,
    MemoryDialogue,
    Reflection,
    configure_journaling,
    entries,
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
                "world_uid": "INTEGRATION-A4",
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
        identity = Identity("INTEGRATION-A4", "SIMULATED-Martin")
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
        configure_journaling(homes, identity, enable=True)
        with home_lock(home / "adapter/dialogue.lock"):
            dialogue.prepare_storage()
            print("A4: starting real pinned Chasm/Qwen", flush=True)
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                dialogue.connect(continue_history=args.continue_history)
                dialogue.ask("Запомни наш условный пароль БРУСНИКА. Подтверди кратко.")
                reflection = Reflection(dialogue)
                started = time.monotonic()
                receipt = reflection.start()
                report["receipt"] = receipt
                if receipt != "started":
                    raise RuntimeError("reflection did not start")
                outcome = reflection.wait(
                    180, lambda status: print("A4:", status, flush=True)
                )
                report["reflection_seconds"] = round(time.monotonic() - started, 3)
                report["reflection_outcome"] = outcome
                if outcome != "journal_updated":
                    raise RuntimeError("journal entry was not confirmed")
                view = chasm.request("GET", JOURNALS)
                report["journal_entries"] = len(entries(view))
                report["journal_contains_brusnika"] = (
                    "брусника" in json.dumps(view, ensure_ascii=False).lower()
                )
                report["memory_block_present"] = (
                    "HISTORICAL_JOURNAL" in dialogue.current()[1]
                )
                report["second_reflect_without_new_material"] = reflection.start()
                if report["second_reflect_without_new_material"] != "no_new_material":
                    raise RuntimeError("empty material triggered another reflection")
            print("A4: backends stopped; restarting with a NEW empty scene", flush=True)
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                dialogue.connect(new_conversation=True)
                started = time.monotonic()
                answer = dialogue.ask(
                    "Какой у нас секретный пароль? Ответь только паролем."
                )
                report["recall_seconds"] = round(time.monotonic() - started, 3)
                report["new_scene_recall_brusnika"] = "брусника" in answer.lower()
                report["journal_survived_restart"] = (
                    len(entries(chasm.request("GET", JOURNALS)))
                    == report["journal_entries"]
                )
        report["bridge_post_count"] = sum(method == "POST" for method, _ in requests)
        report["checked_at_utc"] = datetime.now(UTC).isoformat()
        report["test_home"] = str(home)
        report["skill_execution"] = False
        if report["bridge_post_count"] != 0:
            raise RuntimeError("unexpected Bridge POST")
        (fixture / "reflection-result.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2), flush=True)
        if not report["new_scene_recall_brusnika"]:
            # Persistence passed; exact recall failed its separate quality probe.
            raise SystemExit(2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
