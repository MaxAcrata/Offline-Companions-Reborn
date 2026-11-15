"""Bounded local snapshots of engine-owned history; never auto-restore/delete."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import UTC, datetime

from .chasm_facts import reject_known_secrets
from .chasm_memory_policy import HomeError, bound, read_json
from .chasm_memory_store import atomic_json
from .client import _reject_constant, _strict_object

MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024


def atomic_bytes(path, raw):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class EngineCheckpoint:
    """Use only while the home lifetime lease/turn lock is held and engine idle."""

    def __init__(self, homes, identity):
        self.homes, self.identity = homes, identity
        self.home = homes.base / identity.namespace
        self.root = self.home / "adapter/checkpoints"
        self.manifest = self.root / "latest-v1.json"

    def allowed(self, relative):
        profile = "profiles/" + self.identity.profile_id + "/"
        if relative in {
            profile + "headless/" + name
            for name in (
                "live-chats.json",
                "journals.json",
                "relationships.json",
                "skills.json",
            )
        }:
            return True
        prefix = profile + "group chats/"
        return (
            relative.startswith(prefix)
            and re.fullmatch(
                r"a3-" + self.identity.namespace + r"-[0-9a-f]{32}\.jsonl",
                relative[len(prefix) :],
            )
            is not None
        )

    def verify(self):
        self.homes.inspect(self.identity)
        data = read_json(self.manifest)
        if (
            set(data) != {"schema_version", "namespace", "created_at", "files"}
            or type(data["schema_version"]) is not int
            or data["schema_version"] != 1
            or data["namespace"] != self.identity.namespace
            or not isinstance(data["created_at"], str)
            or not isinstance(data["files"], dict)
            or not 1 <= len(data["files"]) <= 256
        ):
            raise HomeError("invalid_checkpoint_manifest")
        total = 0
        for relative, item in data["files"].items():
            if (
                not self.allowed(relative)
                or not isinstance(item, dict)
                or set(item) != {"sha256", "bytes"}
                or not isinstance(item["sha256"], str)
                or re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) is None
                or type(item["bytes"]) is not int
                or not 0 <= item["bytes"] <= MAX_FILE
            ):
                raise HomeError("invalid_checkpoint_manifest")
            blob = bound(self.root / "blobs" / (item["sha256"] + ".bin"), self.home)
            if not blob.is_file() or blob.stat().st_size != item["bytes"]:
                raise HomeError("checkpoint_blob_missing_or_corrupt")
            if hashlib.sha256(blob.read_bytes()).hexdigest() != item["sha256"]:
                raise HomeError("checkpoint_blob_missing_or_corrupt")
            total += item["bytes"]
        if total > MAX_TOTAL:
            raise HomeError("checkpoint_capacity_reached")
        return data

    def capture(self):
        self.homes.inspect(self.identity)
        previous = self.verify() if self.manifest.exists() else None
        profile = self.home / "profiles" / self.identity.profile_id
        sources = [
            profile / "headless" / name
            for name in (
                "live-chats.json",
                "journals.json",
                "relationships.json",
                "skills.json",
            )
        ]
        sources += sorted((profile / "group chats").glob("*.jsonl"))
        selected = {
            p.relative_to(self.home).as_posix(): p for p in sources if p.is_file()
        }
        if not selected or len(selected) > 256:
            raise HomeError("checkpoint_capacity_reached")
        if previous and not set(previous["files"]).issubset(selected):
            raise HomeError("checkpoint_source_missing")
        raw_files = {}
        for relative, path in selected.items():
            if not self.allowed(relative) or path.stat().st_size > MAX_FILE:
                raise HomeError("checkpoint_source_invalid_or_large")
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8")
                reject_known_secrets(text)
                records = (
                    [text]
                    if path.suffix == ".json"
                    else [s for s in text.splitlines() if s.strip()]
                )
                for record in records:
                    parsed = json.loads(
                        record,
                        object_pairs_hook=_strict_object,
                        parse_constant=_reject_constant,
                    )
                    json.dumps(parsed, allow_nan=False)
                    if not isinstance(parsed, dict) or (
                        path.suffix == ".jsonl"
                        and not isinstance(parsed.get("mes"), str)
                    ):
                        raise ValueError
            except (ValueError, UnicodeError, RecursionError):
                raise HomeError("checkpoint_source_corrupt") from None
            if (
                previous
                and relative.endswith(".jsonl")
                and relative in previous["files"]
            ):
                old = (
                    self.root
                    / "blobs"
                    / (previous["files"][relative]["sha256"] + ".bin")
                )
                if not raw.startswith(old.read_bytes()):
                    raise HomeError("checkpoint_history_rewritten")
            raw_files[relative] = raw
        blobs = self.root / "blobs"
        blobs.mkdir(parents=True, exist_ok=True)
        existing_bytes = sum(p.stat().st_size for p in blobs.glob("*.bin"))
        additional = {
            hashlib.sha256(raw).hexdigest(): raw for raw in raw_files.values()
        }
        needed = sum(
            len(raw)
            for sha, raw in additional.items()
            if not (blobs / (sha + ".bin")).exists()
        )
        if existing_bytes + needed > MAX_TOTAL:
            raise HomeError("checkpoint_capacity_reached")
        files = {}
        try:
            for relative, raw in raw_files.items():
                sha = hashlib.sha256(raw).hexdigest()
                path = bound(blobs / (sha + ".bin"), self.home)
                if not path.exists():
                    atomic_bytes(path, raw)
                elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
                    raise HomeError("checkpoint_blob_missing_or_corrupt")
                files[relative] = {"sha256": sha, "bytes": len(raw)}
            atomic_json(
                self.manifest,
                {
                    "schema_version": 1,
                    "namespace": self.identity.namespace,
                    "created_at": datetime.now(UTC).isoformat(),
                    "files": files,
                },
            )
        except OSError:
            raise HomeError("checkpoint_write_failed_data_retained") from None
        return self.verify()
