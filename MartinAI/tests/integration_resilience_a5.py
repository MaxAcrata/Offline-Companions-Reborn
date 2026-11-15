"""Explicit A5 resilience run: real engine, injected disconnect/lost receipt.

Not collected by pytest. Requires --tools with existing approved local assets.
Keeps private fixtures/logs for inspection; never connects to a game or deletes data.
"""

import argparse
import json
import re
import threading
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from martin_ai.chasm_dialogue_runtime import Backends
from martin_ai.chasm_dialogue_transport import LocalJSON
from martin_ai.chasm_memory_policy import HomeError, Identity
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
                "world_uid": "INTEGRATION-A5",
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
        identity = Identity("INTEGRATION-A5", "SIMULATED-Martin")
        bridge = LocalJSON(server.server_port, 2, "a" * 64)
    homes.initialize(identity)
    chasm_wire = []

    class ObservedChasm(MemoryClient):
        def request(self, method, path, body=None):
            if self._allowed(method, path, body):
                chasm_wire.append((method, path))
            return super().request(method, path, body)

    class LostReply(ObservedChasm):
        lost_suffix = "/generate"

        def request(self, method, path, body=None):
            result = super().request(method, path, body)
            if method == "POST" and path.endswith(self.lost_suffix):
                raise HomeError("a5_simulated_lost_receipt_after_accept")
            return result

    chasm = ObservedChasm(17342)
    dialogue = MemoryDialogue(homes, identity, bridge, chasm)
    home = dialogue.home
    report = {
        "bridge": "real Valheim" if args.bridge_config else "simulated",
        "engine": "real pinned Chasm",
        "llm": "real Qwen3.5-4B",
    }
    try:
        with home_lock(home / "adapter/dialogue.lock"):
            configure_journaling(homes, identity, enable=True)
            dialogue.fact_command("/remember sentinel=БРУСНИКА")
            facts_before = dialogue.facts.path.read_bytes()
            dialogue.prepare_storage()
            print("A5: starting real backends for fault injection", flush=True)
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                dialogue.connect(continue_history=args.continue_history)
                dialogue.ask("Привет. Ответь кратко.")
                old_chat = dialogue.load()["chat_id"]
                old_transcript = (
                    home
                    / "profiles"
                    / identity.profile_id
                    / "group chats"
                    / (old_chat + ".jsonl")
                )
                old_history = old_transcript.read_bytes()
                count = sum(
                    m == "POST" and p.endswith("/generate") for m, p in chasm_wire
                )
                original_bridge = dialogue.bridge

                class DisconnectedBridge:
                    def current(self):
                        raise HomeError("a5_simulated_bridge_disconnect")

                dialogue.bridge = DisconnectedBridge()
                try:
                    dialogue.ask("Не отправлять эту реплику")
                    raise RuntimeError("bridge failure was ignored")
                except HomeError as error:
                    if str(error) != "a5_simulated_bridge_disconnect":
                        raise
                finally:
                    dialogue.bridge = original_bridge
                assert (
                    sum(m == "POST" and p.endswith("/generate") for m, p in chasm_wire)
                    == count
                )
                assert old_transcript.read_bytes() == old_history
                report["bridge_failure_before_send_preserved_history"] = True
                dialogue.chasm = LostReply(17342)
                try:
                    dialogue.ask("Ответь коротко: принято.")
                    raise RuntimeError("lost receipt was ignored")
                except HomeError as error:
                    if str(error) != "a5_simulated_lost_receipt_after_accept":
                        raise
                assert dialogue.load()["status"] == "pending"
                assert old_transcript.read_bytes().startswith(old_history)
                assert len(old_transcript.read_bytes()) > len(old_history)
                try:
                    dialogue.ask("Не повторять запрос")
                    raise RuntimeError("pending turn was silently retried")
                except HomeError as error:
                    if "unknown" not in str(error):
                        raise
                assert (
                    sum(m == "POST" and p.endswith("/generate") for m, p in chasm_wire)
                    == count + 1
                )
                report["accepted_generate_lost_receipt_no_retry"] = True
            print("A5: restarting; pending turn must remain pending", flush=True)
            restored = MemoryDialogue(homes, identity, bridge, chasm)
            with Backends(project, home, args.tools, chasm, 15002, 99).run():
                before_posts = sum(m == "POST" for m, _ in chasm_wire)
                try:
                    restored.connect()
                    raise RuntimeError("pending turn was silently reset")
                except HomeError as error:
                    if "unknown" not in str(error):
                        raise
                assert sum(m == "POST" for m, _ in chasm_wire) == before_posts
                assert restored.facts.recall("sentinel")["value"] == "БРУСНИКА"
                report["pending_preserved_after_full_restart"] = True
                restored.connect(new_conversation=True)
                answer = restored.ask("Какое значение у факта sentinel? Ответь кратко.")
                report["new_scene_facts_available"] = "брусника" in answer.lower()
                lost_reflection = LostReply(17342)
                lost_reflection.lost_suffix = "/api/game/v1/reflect"
                restored.chasm = lost_reflection
                reflection = Reflection(restored)
                try:
                    reflection.start()
                    raise RuntimeError("lost reflection receipt was ignored")
                except HomeError as error:
                    if str(error) != "a5_simulated_lost_receipt_after_accept":
                        raise
                assert reflection.load()["status"] == "requested"
                try:
                    reflection.start()
                    raise RuntimeError("reflection was silently retried")
                except HomeError as error:
                    if "unresolved" not in str(error):
                        raise
                restored.chasm = chasm
                outcome = reflection.wait(
                    180, lambda status: print("A5 reflection:", status, flush=True)
                )
                report["late_reflection_observed"] = outcome
                report["reflection_post_count"] = sum(
                    m == "POST" and p == "/api/game/v1/reflect" for m, p in chasm_wire
                )
                assert report["reflection_post_count"] == 1
                assert old_transcript.read_bytes().startswith(old_history)
                assert restored.facts.path.read_bytes() == facts_before
                report["facts_and_old_history_preserved"] = True
                checkpoint = restored.checkpoint.verify()
                report["checkpoint_verified_files"] = len(checkpoint["files"])
                old_relative = old_transcript.relative_to(home).as_posix()
                saved = (
                    restored.checkpoint.root
                    / "blobs"
                    / (checkpoint["files"][old_relative]["sha256"] + ".bin")
                )
                report["checkpoint_preserves_old_history"] = (
                    saved.read_bytes().startswith(old_history)
                )
        report["bridge_post_count"] = sum(method == "POST" for method, _ in requests)
        report["bridge_control_files"] = (
            len(list((home / "bridge/control").rglob("*")))
            if (home / "bridge/control").exists()
            else 0
        )
        report["checked_at_utc"] = datetime.now(UTC).isoformat()
        report["test_home"] = str(home)
        report["faults"] = "adapter-injected; real game and engine not modified"
        (fixture / "a5-result.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2), flush=True)
        if report["bridge_post_count"] or report["bridge_control_files"]:
            raise SystemExit(1)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
