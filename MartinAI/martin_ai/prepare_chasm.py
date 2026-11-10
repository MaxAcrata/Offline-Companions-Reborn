"""Prepare a new disposable Chasm home without modifying an installed profile."""

import argparse
import base64
import hashlib
import json
import struct
import zlib
from pathlib import Path

from .chasm_text import CHASM_SHA, PROFILE


def chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def prepare(root: Path, max_tokens: int = 384) -> None:
    if type(max_tokens) is not int or not 16 <= max_tokens <= 1024:
        raise ValueError("max_tokens must be 16..1024")
    # Never reuse a directory: old schedules, memory or profiles may be unsafe.
    root.mkdir(parents=True, exist_ok=False)
    source = Path(__file__).resolve().parents[1] / "chasm" / "profiles" / PROFILE
    target = root / "profiles" / PROFILE
    for directory in (
        "characters",
        "worlds",
        "groups",
        "headless/action-books",
        "headless/action-catalogs",
        "headless/quest-books",
    ):
        (target / directory).mkdir(parents=True)
    for directory in (
        "data/headless/action-books",
        "data/headless/action-catalogs",
        "data/headless/quest-books",
        "bridge",
        "engines",
        "voices",
    ):
        (root / directory).mkdir(parents=True)
    (target / "profile.json").write_bytes((source / "profile.json").read_bytes())
    card = (source / "Martin.card.json").read_bytes()
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"tEXt", b"chara\0" + base64.b64encode(card))
        + chunk(b"IDAT", zlib.compress(b"\0\x48\x68\x70\xff"))
        + chunk(b"IEND", b"")
    )
    (target / "characters" / "Martin.png").write_bytes(png)
    settings = {
        "profile": PROFILE,
        "llm": {
            "provider": "local",
            "orchestrator_enabled": False,
            "orchestrator_max_speakers": 1,
            "sampling": {"temperature": 0.2, "max_tokens": max_tokens},
        },
        "retrieval": {"enabled": False},
        "movement": {"enabled": False, "offscreen_simulation": False},
        "persona": {"enabled": False},
        "self_improvement": {
            "journaling_enabled": False,
            "skill_creation_enabled": False,
            "skill_execution_enabled": False,
        },
    }
    (root / "chasm.settings.json").write_text(
        json.dumps(settings, indent=2), encoding="utf-8"
    )
    files = (
        "chasm.settings.json",
        f"profiles/{PROFILE}/profile.json",
        f"profiles/{PROFILE}/characters/Martin.png",
    )
    manifest = {
        "profile": PROFILE,
        "chasm_sha": CHASM_SHA,
        "sha256": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in files
        },
    }
    (root / "readonly-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_dir", type=Path)
    parser.add_argument("--max-tokens", type=int, default=384)
    args = parser.parse_args()
    prepare(args.runtime_dir.resolve(), args.max_tokens)
    print(args.runtime_dir.resolve())


if __name__ == "__main__":
    main()
