"""Isolated homes and atomic metadata; no Chasm/Bridge requests (A2 only)."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import struct
import uuid
from pathlib import Path

from .chasm_memory_policy import (
    HomeError,
    Identity,
    bound,
    no_links,
    read_json,
    validate_settings,
)
from .prepare_chasm import PROFILE, prepare


@contextlib.contextmanager
def home_lock(path: Path):
    if path.is_symlink() or path.is_junction():
        raise HomeError("linked_lock")
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise HomeError("home_busy") from None
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _embedded_card(source: Path) -> tuple[bytes, dict]:
    """Return (png_bytes, embedded card data) for a Martin card PNG."""
    try:
        if source.stat().st_size > 4 * 1024 * 1024:
            raise ValueError
        raw = source.read_bytes()
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError
        offset = 8
        while offset + 12 <= len(raw):
            size = struct.unpack(">I", raw[offset : offset + 4])[0]
            kind = raw[offset + 4 : offset + 8]
            body = raw[offset + 8 : offset + 8 + size]
            offset += size + 12
            if kind == b"tEXt" and body.startswith(b"chara\0"):
                card = json.loads(
                    base64.b64decode(body.split(b"\0", 1)[1], validate=True)
                )
                data = card.get("data", card)
                if data.get("name") != "Martin" or data.get("extensions", {}).get(
                    "chasm"
                ):
                    raise ValueError
                return raw, data
        raise ValueError
    except (OSError, ValueError, TypeError, AttributeError):
        raise HomeError("unsupported_card") from None


def card_bytes(source: Path) -> bytes:
    return _embedded_card(source)[0]


def card_character_version(source: Path) -> str:
    """Return the embedded character card version of a Martin card PNG."""
    return _embedded_card(source)[1].get("character_version", "")


class MemoryHomes:
    def __init__(self, project: Path):
        self.project = project.resolve()
        if not self.project.is_dir():
            raise HomeError("missing_project")
        self.base = self.project / ".chasm-memory-a"

    def _safe_base(self):
        if self.base.exists():
            no_links(self.base)
        bound(self.base, self.project)

    def _validate(self, home: Path, identity: Identity) -> dict:
        bound(home, self.base)
        no_links(home)
        registry = read_json(home / "adapter/registry.json")
        expected = {
            "schema_version",
            "namespace",
            "world_uid",
            "companion_id",
            "profile_id",
            "conversation_id",
            "card_initial_sha256",
            "phase",
        }
        if (
            set(registry) != expected
            or type(registry.get("schema_version")) is not int
            or registry["schema_version"] != 1
        ):
            raise HomeError("unsupported_registry_schema")
        if (
            registry["namespace"] != identity.namespace
            or registry["world_uid"] != identity.world_uid
            or registry["companion_id"] != identity.companion_id
            or registry["profile_id"] != identity.profile_id
            or registry["phase"] != "storage_only"
        ):
            raise HomeError("identity_mismatch")
        try:
            if (
                uuid.UUID(registry["conversation_id"]).hex
                != registry["conversation_id"]
            ):
                raise ValueError
            if not isinstance(registry["card_initial_sha256"], str) or not re.fullmatch(
                r"[0-9a-f]{64}", registry["card_initial_sha256"]
            ):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise HomeError("invalid_registry") from None
        validate_settings(read_json(home / "chasm.settings.json"), identity)
        profile = home / "profiles" / identity.profile_id
        if read_json(profile / "profile.json").get("id") != identity.profile_id:
            raise HomeError("profile_mismatch")
        card_bytes(profile / "characters/Martin.png")
        for folder in (profile / "headless", home / "data/headless"):
            for name in ("action-books", "action-catalogs", "quest-books"):
                if any((folder / name).rglob("*.json")):
                    raise HomeError("game_catalog_present")
        return registry

    def inspect(self, identity: Identity) -> dict:
        self._safe_base()
        home = self.base / identity.namespace
        if not home.is_dir():
            raise HomeError("home_not_found")
        # Same lock coordinates readers and initialization, including other processes.
        with home_lock(self.base / ".locks" / (identity.namespace + ".lock")):
            return self._validate(home, identity)

    def backup(self, identity: Identity) -> Path:
        self._safe_base()
        home = self.base / identity.namespace
        if not home.is_dir():
            raise HomeError("home_not_found")
        with home_lock(self.base / ".locks" / (identity.namespace + ".lock")):
            registry = self._validate(home, identity)
            directory = bound(home / "adapter/backups", home)
            directory.mkdir(exist_ok=True)
            destination = bound(
                directory / ("registry-" + uuid.uuid4().hex + ".json"), home
            )
            atomic_json(destination, registry)
            return destination

    def initialize(
        self, identity: Identity, card: Path | None = None, profile: str = PROFILE
    ) -> dict:
        self._safe_base()
        self.base.mkdir(exist_ok=True)
        locks = self.base / ".locks"
        locks.mkdir(exist_ok=True)
        with home_lock(locks / (identity.namespace + ".lock")):
            target = bound(self.base / identity.namespace, self.base)
            if target.exists():
                return self._validate(target, identity)
            # Partial preparations remain isolated; never replace an existing home.
            staging = bound(self.base / (".preparing-" + uuid.uuid4().hex), self.base)
            prepare(staging, profile=profile)
            old_profile = bound(staging / "profiles" / profile, staging)
            profile = bound(staging / "profiles" / identity.profile_id, staging)
            old_profile.rename(profile)
            profile_data = read_json(profile / "profile.json")
            profile_data.update(
                id=identity.profile_id,
                name="Martin - dialogue A",
                description="Isolated persistent storage. No game execution.",
            )
            atomic_json(profile / "profile.json", profile_data)
            png = profile / "characters/Martin.png"
            if card is not None:
                png.write_bytes(card_bytes(card))
            else:
                card_bytes(png)
            settings = read_json(staging / "chasm.settings.json")
            settings["profile"] = identity.profile_id
            atomic_json(staging / "chasm.settings.json", settings)
            (
                staging / "readonly-manifest.json"
            ).unlink()  # Own newly-created template only.
            registry = dict(
                schema_version=1,
                namespace=identity.namespace,
                world_uid=identity.world_uid,
                companion_id=identity.companion_id,
                profile_id=identity.profile_id,
                conversation_id=uuid.uuid4().hex,
                card_initial_sha256=hashlib.sha256(png.read_bytes()).hexdigest(),
                phase="storage_only",
            )
            (staging / "adapter").mkdir()
            atomic_json(staging / "adapter/registry.json", registry)
            self._validate(staging, identity)
            # Verify both absolute paths inside the dedicated base before moving.
            bound(staging, self.base)
            bound(target, self.base)
            if target.exists():
                raise HomeError("home_already_exists")
            staging.rename(target)
            return registry
