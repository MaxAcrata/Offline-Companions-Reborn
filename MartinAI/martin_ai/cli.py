"""CLI: JSON on stdout, safe JSON errors on stderr, token only from environment."""

import argparse
import json
import os
import sys

from .client import BridgeClient
from .errors import MartinAIError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="martin_ai", description="Local MartinBridge Stage A client"
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--timeout", type=float, default=2.0, help="Socket timeout in seconds (0.1..10)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    commands.add_parser("state")
    follow = commands.add_parser(
        "follow", help="New intention; completion never verifies Follow"
    )
    follow.add_argument(
        "--no-wait",
        action="store_true",
        help="Return acceptance record without polling",
    )
    follow.add_argument("--wait-seconds", type=float, default=15.0)
    args = parser.parse_args(argv)
    command_id = None
    try:
        client = BridgeClient(
            os.environ.get("MARTINBRIDGE_TOKEN", ""),
            port=args.port,
            timeout=args.timeout,
        )
        if args.command == "health":
            result = client.health()
        elif args.command == "state":
            result = client.state()
        else:
            # Validate before POST so an argument error cannot start a command.
            if not 0.1 <= args.wait_seconds <= 30:
                raise MartinAIError("invalid_wait", "Wait must be 0.1..30s.")
            result = client.follow()
            command_id = result["command_id"]
            if not args.no_wait and result["status"] not in {
                "completed",
                "refused",
                "aborted",
            }:
                result = client.wait_for_command(
                    result["command_id"], timeout=args.wait_seconds
                )
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 3 if result.get("status") in {"refused", "aborted"} else 0
    except MartinAIError as error:
        print(
            json.dumps(
                {
                    "error": {
                        "code": error.code,
                        "message": str(error),
                        "http_status": error.http_status,
                        "command_id": command_id,
                    }
                }
            ),
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print(
            json.dumps(
                {
                    "error": {
                        "code": "interrupted",
                        "message": "Client interrupted; command not cancelled.",
                        "command_id": command_id,
                    }
                }
            ),
            file=sys.stderr,
        )
        return 130
