"""Explicit smoke test of the real A4 PowerShell launcher; synthetic Bridge only."""

import json
import os
import subprocess
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def main():
    project = Path(__file__).resolve().parents[1]
    calls = []
    token = "b" * 64  # Synthetic credential, not a user token.

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            calls.append(("POST", self.path))
            self.send_error(405)

        def do_GET(self):
            calls.append(("GET", self.path))
            body = {
                "api_version": "1",
                "game_session": "active",
                "transport": "ready",
                "world_uid": "INTEGRATION-LAUNCHER-A4",
                "session_epoch": 1,
            }
            if self.path == "/v1/state":
                body.update(
                    stale=False,
                    observed_at_utc=datetime.now(UTC).isoformat(),
                    binding={"status": "bound", "companion_id": "SIMULATED-Martin"},
                    companion={
                        "alive": True,
                        "health": 10,
                        "max_health": 10,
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
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    shell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    env = dict(os.environ, MARTINBRIDGE_TOKEN=token, PYTHONIOENCODING="utf-8")
    started = time.monotonic()
    try:
        result = subprocess.run(
            [
                str(shell),
                "-NoProfile",
                "-File",
                str(project / "chasm/Start-ChasmMemoryA.ps1"),
                "-BridgePort",
                str(server.server_port),
                "-EnableJournaling",
            ],
            input=("Привет, ответь кратко.\n/reflect\n/journal\n/quit\n").encode(),
            cwd=project,
            env=env,
            capture_output=True,
            timeout=240,
        )
        raw = result.stdout + result.stderr
        if token.encode() in raw:
            raise RuntimeError("synthetic token reflected; output suppressed")
        output = raw.decode("utf-8", errors="replace")
        report = {
            "bridge": "simulated",
            "launcher": "Start-ChasmMemoryA.ps1",
            "exit_code": result.returncode,
            "seconds": round(time.monotonic() - started, 3),
            "journal_updated_status": "новая запись дневника подтверждена" in output,
            "bridge_post_count": sum(method == "POST" for method, _ in calls),
            "token_reflected": False,
        }
        (project / ".chasm-memory-a/launcher-a4-acceptance.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2))
        if result.returncode:
            print(output[-1500:])
        if result.returncode or report["bridge_post_count"]:
            raise SystemExit(1)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    main()
