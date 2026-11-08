"""CLI: JSON on stdout, safe JSON errors on stderr, token only from environment."""

import argparse
import json
import os
import sys

from .client import BridgeClient
from .errors import MartinAIError
from .text_commands import parse_text_command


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
    direct = {
        "follow": "follow_player",
        "wood": "gather_wood",
        "stone": "gather_stone",
        "repair": "repair_restock",
    }
    command_parsers = []
    for name, bridge_command in direct.items():
        command_parser = commands.add_parser(
            name,
            help="Send " + bridge_command + " (completion never verifies NPC work)",
        )
        command_parsers.append((command_parser, bridge_command))
    text_command = commands.add_parser(
        "text", help="Exact Russian MARTIN command phrase; quote the complete phrase"
    )
    text_command.add_argument(
        "phrase", help="One complete quoted Russian command phrase"
    )
    command_parsers.append((text_command, None))
    for command_parser, _ in command_parsers:
        command_parser.add_argument(
            "--no-wait",
            action="store_true",
            help="Return acceptance record without polling",
        )
        command_parser.add_argument("--wait-seconds", type=float, default=15.0)
    args = parser.parse_args(argv)
    command_id = None
    direct_map = {
        "follow": "follow_player",
        "wood": "gather_wood",
        "stone": "gather_stone",
        "repair": "repair_restock",
    }
    try:
        # Reject unknown text before client construction, token checks or any HTTP.
        if args.command == "text":
            bridge_command = parse_text_command(args.phrase)
        elif args.command in direct_map:
            bridge_command = direct_map[args.command]
        else:
            bridge_command = None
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
            result = client.command(bridge_command)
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
