"""A2 isolation, persistence, fail-closed validation and atomic metadata."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from martin_ai.chasm_memory_policy import HomeError, Identity
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json, home_lock


@pytest.fixture
def homes(tmp_path):
    return MemoryHomes(tmp_path)


def home_path(homes, identity):
    return homes.base / identity.namespace


def test_persistence_preserves_card_history_flags_and_conversation(homes):
    identity = Identity("world-1", "npc-1")
    original = homes.initialize(identity)
    home = home_path(homes, identity)
    settings = home / "chasm.settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    data["self_improvement"]["journaling_enabled"] = True
    data["self_improvement"]["skill_creation_enabled"] = True
    atomic_json(settings, data)
    history = home / "profiles" / identity.profile_id / "headless" / "journals.json"
    history.write_text('{"characters": {}}', encoding="utf-8")
    before = {
        str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()
    }
    again = MemoryHomes(homes.project).initialize(identity)
    assert again == original
    assert homes.inspect(identity) == original
    assert before == {
        str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*") if p.is_file()
    }
    assert not (home / "readonly-manifest.json").exists()
    assert not settings.read_bytes().startswith(b"\xef\xbb\xbf")


def test_world_and_companion_isolation(homes):
    identities = [
        Identity("one", "npc"),
        Identity("two", "npc"),
        Identity("one", "other"),
    ]
    registries = [homes.initialize(i) for i in identities]
    assert len({r["namespace"] for r in registries}) == 3
    assert len({r["profile_id"] for r in registries}) == 3
    assert len({r["conversation_id"] for r in registries}) == 3


@pytest.mark.parametrize("value", ["", " leading", "trailing ", "a\nb", None, 123])
def test_invalid_identity(value):
    with pytest.raises(HomeError):
        Identity(value, "npc")


@pytest.mark.parametrize(
    "group,key,value",
    [
        ("llm", "provider", "openai"),
        ("llm", "orchestrator_enabled", True),
        ("movement", "enabled", True),
        ("self_improvement", "skill_execution_enabled", True),
        ("persona", "enabled", True),
        ("retrieval", "enabled", True),
        ("llm", "api", {"openai": {"api_key": "private-secret"}}),
    ],
)
def test_unsafe_settings_rejected_not_repaired(homes, group, key, value):
    identity = Identity("w", "n")
    homes.initialize(identity)
    path = home_path(homes, identity) / "chasm.settings.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings[group][key] = value
    atomic_json(path, settings)
    before = path.read_bytes()
    with pytest.raises(HomeError) as error:
        homes.initialize(identity)
    assert path.read_bytes() == before
    assert "private-secret" not in str(error.value)


@pytest.mark.parametrize(
    "content",
    [
        "bad private-secret",
        '{"schema_version":2}',
        '{"schema_version":1,"schema_version":1}',
        '{"schema_version":NaN}',
    ],
)
def test_corrupt_or_unknown_registry_not_overwritten(homes, content):
    identity = Identity("w", "n")
    homes.initialize(identity)
    registry = home_path(homes, identity) / "adapter/registry.json"
    registry.write_text(content, encoding="utf-8")
    with pytest.raises(HomeError) as error:
        homes.initialize(identity)
    assert registry.read_text(encoding="utf-8") == content
    assert "private-secret" not in str(error.value)


def test_identity_tampering_rejected(homes):
    identity = Identity("w", "n")
    homes.initialize(identity)
    path = home_path(homes, identity) / "adapter/registry.json"
    data = json.loads(path.read_text())
    data["companion_id"] = "different"
    atomic_json(path, data)
    with pytest.raises(HomeError, match="identity_mismatch"):
        homes.inspect(identity)


def test_game_catalog_refused(homes):
    identity = Identity("w", "n")
    homes.initialize(identity)
    folder = (
        home_path(homes, identity)
        / "profiles"
        / identity.profile_id
        / "headless/action-books"
    )
    (folder / "unapproved.json").write_text("{}")
    with pytest.raises(HomeError, match="game_catalog_present"):
        homes.inspect(identity)


def test_failed_atomic_replace_keeps_original(tmp_path, monkeypatch):
    path = tmp_path / "registry.json"
    atomic_json(path, {"v": 1})
    monkeypatch.setattr(
        os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError())
    )
    with pytest.raises(PermissionError):
        atomic_json(path, {"v": 2})
    assert json.loads(path.read_text()) == {"v": 1}
    assert list(tmp_path.glob("*.tmp")) == []


def test_partial_home_never_reset(homes):
    identity = Identity("w", "n")
    home = home_path(homes, identity)
    home.mkdir(parents=True)
    (home / "precious.txt").write_text("keep")
    with pytest.raises(HomeError):
        homes.initialize(identity)
    assert (home / "precious.txt").read_text() == "keep"


def test_linked_tree_rejected(homes, monkeypatch):
    identity = Identity("w", "n")
    homes.initialize(identity)
    original = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda p: p == homes.base or original(p))
    with pytest.raises(HomeError, match="linked_path"):
        homes.inspect(identity)


def test_initialization_has_no_network(homes, monkeypatch):
    import socket

    monkeypatch.setattr(
        socket, "create_connection", lambda *a, **k: pytest.fail("network attempted")
    )
    homes.initialize(Identity("w", "n"))


def test_cross_process_lock_and_crash_release(tmp_path):
    lock = tmp_path / "home.lock"
    code = (
        "from pathlib import Path;import sys;"
        "from martin_ai.chasm_memory_store import home_lock;"
        "ctx=home_lock(Path(sys.argv[1]));ctx.__enter__();"
        "print('locked',flush=True);sys.stdin.readline()"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    child = subprocess.Popen(
        [sys.executable, "-u", "-c", code, str(lock)],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(HomeError, match="home_busy"):
            with home_lock(lock):
                pass
        out, err = child.communicate("exit\n", timeout=8)
        assert child.returncode == 0 and not err
        with home_lock(lock):
            pass
    finally:
        if child.poll() is None:
            child.communicate("exit\n", timeout=8)


def test_selected_card_is_copied_once_without_touching_source(homes):
    first = Identity("w", "template")
    homes.initialize(first)
    source = (
        home_path(homes, first)
        / "profiles"
        / first.profile_id
        / "characters/Martin.png"
    )
    original = source.read_bytes()
    second = Identity("w", "different")
    result = homes.initialize(second, source)
    copied = (
        home_path(homes, second)
        / "profiles"
        / second.profile_id
        / "characters/Martin.png"
    )
    assert source.read_bytes() == copied.read_bytes() == original
    assert homes.initialize(second, Path("not-read-on-resume.png")) == result


def test_backup_is_separate_and_identity_checked(homes):
    identity = Identity("world", "npc")
    original = homes.initialize(identity)
    registry_path = home_path(homes, identity) / "adapter/registry.json"
    before = registry_path.read_bytes()
    backup = homes.backup(identity)
    assert json.loads(backup.read_text(encoding="utf-8")) == original
    assert registry_path.read_bytes() == before
    assert backup.parent.name == "backups"
    assert homes.inspect(identity) == original
    with pytest.raises(HomeError):
        homes.backup(Identity("other", "npc"))
