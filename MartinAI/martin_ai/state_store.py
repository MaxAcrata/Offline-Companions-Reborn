"""Per-identity state directories and atomic metadata; no network requests."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import uuid
from pathlib import Path

from .state_policy import HomeError, Identity, bound, read_json

STATE_NAME = ".martin-state"
LEGACY_STATE_NAME = ".chasm-memory-a7"
MIGRATION_MARKER = "migration-a7-v1.json"
# Every settings file the application reads from the state root. Recordings,
# model caches and conversations are intentionally not copied.
LEGACY_SETTINGS = (
    "audio-output-settings.json",
    "engine-settings.json",
    "humor-settings.json",
    "kto-settings.json",
    "launcher-settings.json",
    "persona-profile-settings.json",
    "speech-engine-settings.json",
    "speech-settings.json",
    "stt-profile.json",
    "voice-dialogue-settings.json",
)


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


def _publish_copy(source: Path, target: Path) -> None:
    """Copy one settings file atomically; a truncated copy is never visible."""
    temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with source.open("rb") as src, temporary.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        # Settings are JSON: a partial or damaged copy must not reach the target.
        json.loads(temporary.read_text(encoding="utf-8"))
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def migrate_legacy(project: Path) -> None:
    """Copy the pre-migration settings once, with a resumable explicit marker.

    The marker records which files were copied, so an empty or interrupted run
    is retried instead of being mistaken for a finished migration. Each copy is
    published atomically, and a file that already exists in the new root is
    never overwritten.
    """
    root = project / STATE_NAME
    legacy = project / LEGACY_STATE_NAME
    if not legacy.is_dir():
        return
    root.mkdir(exist_ok=True)
    marker = root / MIGRATION_MARKER
    done = set()
    if marker.exists():
        try:
            recorded = read_json(marker).get("copied")
        except HomeError:
            recorded = None
        if isinstance(recorded, list) and all(isinstance(x, str) for x in recorded):
            done = set(recorded)
    copied = set(done)
    for name in LEGACY_SETTINGS:
        if name in done:
            continue
        source = legacy / name
        if not source.is_file():
            copied.add(name)
            continue
        target = root / name
        if target.exists():
            copied.add(name)  # Keep the newer file, mark the item as resolved.
            continue
        try:
            _publish_copy(source, target)
        except (OSError, ValueError, UnicodeError):
            continue  # Retried on the next start; the marker stays incomplete.
        copied.add(name)
    atomic_json(
        marker,
        {
            "schema_version": 1,
            "source": LEGACY_STATE_NAME,
            "copied": sorted(copied),
        },
    )


class StateRoot:
    """One directory per (world, companion) pair; no registries behind it."""

    def __init__(self, project: Path):
        self.project = project.resolve()
        if not self.project.is_dir():
            raise HomeError("missing_project")
        self.base = self.project / STATE_NAME

    def _safe_base(self):
        if self.base.exists():
            from .state_policy import no_links

            no_links(self.base)
        bound(self.base, self.project)

    def home(self, identity: Identity) -> Path:
        self._safe_base()
        return bound(self.base / identity.namespace, self.base)

    def inspect(self, identity: Identity) -> Path:
        home = self.home(identity)
        if not home.is_dir():
            raise HomeError("home_not_found")
        return home

    def initialize(self, identity: Identity) -> Path:
        self._safe_base()
        self.base.mkdir(exist_ok=True)
        (self.base / ".locks").mkdir(exist_ok=True)
        with self.lock(identity):
            home = self.home(identity)
            (home / "adapter").mkdir(parents=True, exist_ok=True)
            (home / "history").mkdir(exist_ok=True)
            return home

    def lock(self, identity: Identity):
        self._safe_base()
        (self.base / ".locks").mkdir(parents=True, exist_ok=True)
        return home_lock(self.base / ".locks" / (identity.namespace + ".lock"))

    def registry_path(self, identity: Identity) -> Path:
        return self.home(identity) / "adapter/registry.json"

    def read_registry(self, identity: Identity) -> dict | None:
        path = self.registry_path(identity)
        if not path.exists():
            return None
        registry = read_json(path)
        if (
            set(registry)
            != {
                "schema_version",
                "namespace",
                "world_uid",
                "companion_id",
                "turn_id",
                "epoch",
                "status",
            }
            or type(registry["schema_version"]) is not int
            or registry["schema_version"] != 1
        ):
            raise HomeError("unsupported_registry_schema")
        if (
            registry["namespace"] != identity.namespace
            or registry["world_uid"] != identity.world_uid
            or registry["companion_id"] != identity.companion_id
        ):
            raise HomeError("identity_mismatch")
        if not isinstance(registry["turn_id"], str) or (
            registry["turn_id"] and not _is_uuid(registry["turn_id"])
        ):
            raise HomeError("invalid_registry")
        if type(registry["epoch"]) is not int:
            raise HomeError("invalid_registry")
        if registry["status"] not in {"ready", "pending", "quarantined"}:
            raise HomeError("invalid_registry")
        return registry

    def write_registry(self, identity: Identity, registry: dict) -> None:
        atomic_json(self.registry_path(identity), registry)


def _is_uuid(value: str) -> bool:
    try:
        return uuid.UUID(value).hex == value
    except ValueError:
        return False


def new_registry(identity: Identity, epoch: int) -> dict:
    return {
        "schema_version": 1,
        "namespace": identity.namespace,
        "world_uid": identity.world_uid,
        "companion_id": identity.companion_id,
        "turn_id": "",
        "epoch": epoch,
        "status": "ready",
    }
