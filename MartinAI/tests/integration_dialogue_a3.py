"""Explicit Windows integration run: real Chasm+Qwen, simulated read-only Bridge.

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

from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_dialogue_runtime import Backends
from martin_ai.chasm_dialogue_transport import LocalJSON
from martin_ai.chasm_memory_policy import Identity
from martin_ai.chasm_memory_store import MemoryHomes, home_lock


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
                "world_uid": "INTEGRATION-A3",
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
        homes = MemoryHomes(project)
    else:
        homes = MemoryHomes(fixture)
        identity = Identity("INTEGRATION-A3", "SIMULATED-Martin")
        bridge = LocalJSON(server.server_port, 2, "a" * 64)
    homes.initialize(identity)
    chasm = LocalJSON(17342)
    dialogue = PersistentDialogue(homes, identity, bridge, chasm)
    home = dialogue.home
    report = {
        "bridge": "real Valheim" if args.bridge_config else "simulated",
        "engine": "real pinned Chasm",
        "llm": "real Qwen3.5-4B",
    }
    try:
        with home_lock(home / "adapter/dialogue.lock"):
            dialogue.prepare_storage()
            for number, question in enumerate(
                [
                    "Запомни слово БРУСНИКА. Ответь кратко.",
                    "Какое наше условное слово? Ответь только словом.",
                ],
                1,
            ):
                start = time.monotonic()
                print(
                    f"launch {number}: checking pinned assets and starting backends",
                    flush=True,
                )
                with Backends(project, home, args.tools, chasm, 15002, 99).run():
                    dialogue.connect(continue_history=args.continue_history)
                    # A second adapter cannot claim the active home.
                    try:
                        with home_lock(home / "adapter/dialogue.lock"):
                            raise RuntimeError(
                                "duplicate adapter acquired lifetime lease"
                            )
                    except Exception as error:
                        if str(error) != "home_busy":
                            raise
                    report["duplicate_adapter_blocked"] = True
                    scene = dialogue.load()["chat_id"]
                    if number == 1:
                        report["scene"] = scene
                    elif report["scene"] != scene:
                        raise RuntimeError("scene changed after restart")
                    ready = time.monotonic()
                    answer = dialogue.ask(question)
                    report[f"run{number}_startup_seconds"] = round(ready - start, 3)
                    report[f"run{number}_generation_seconds"] = round(
                        time.monotonic() - ready, 3
                    )
                    report[f"run{number}_recall_brusnika"] = (
                        "брусника" in answer.lower()
                    )
                    print(f"launch {number}: generation completed", flush=True)
                print(f"launch {number}: owned processes stopped", flush=True)
        report["bridge_post_count"] = sum(method == "POST" for method, _ in requests)
        report["scene_restored"] = True
        report["world_uid"] = identity.world_uid
        report["companion_id"] = identity.companion_id
        report["checked_at_utc"] = datetime.now(UTC).isoformat()
        report["test_home"] = str(home)
        if report["bridge_post_count"] != 0:
            raise RuntimeError("unexpected game POST")
        (fixture / "result.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2), flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
