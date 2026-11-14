"""A2 offline home initialization/inspection. Does not start A3 dialogue."""

import argparse
import json
from pathlib import Path

from .chasm_memory_policy import HomeError, Identity
from .chasm_memory_store import MemoryHomes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("init", "inspect", "backup"))
    parser.add_argument("--world-id", required=True)
    parser.add_argument("--companion-id", required=True)
    parser.add_argument("--card", type=Path)
    args = parser.parse_args(argv)
    try:
        identity = Identity(args.world_id, args.companion_id)
        homes = MemoryHomes(Path(__file__).resolve().parents[1])
        if args.operation == "backup":
            path = homes.backup(identity)
            print(
                json.dumps(
                    {
                        "phase": "storage_only",
                        "backup": path.name,
                        "network_requests": 0,
                    }
                )
            )
            return 0
        registry = (
            homes.initialize(identity, args.card)
            if args.operation == "init"
            else homes.inspect(identity)
        )
        print(
            json.dumps(
                {
                    "phase": "storage_only",
                    "namespace": registry["namespace"],
                    "profile_id": registry["profile_id"],
                    "network_requests": 0,
                }
            )
        )
        return 0
    except HomeError as exc:
        print(f"Home operation refused ({exc}); existing data was not reset.")
        return 1
    except OSError:
        print("Home operation refused (io_error); existing data was not reset.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
