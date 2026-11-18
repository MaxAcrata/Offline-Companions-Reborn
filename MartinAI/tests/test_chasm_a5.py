"""Stage A5: adversarial failures and preservation, without game writes."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_chasm_reflection import MemoryEngine

from martin_ai.chasm_dialogue_runtime import WindowsJob, verify_assets
from martin_ai.chasm_facts import FactStore
from martin_ai.chasm_memory_policy import HomeError, Identity, read_json
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json
from martin_ai.chasm_reflection import (
    JOURNALS,
    REFLECT,
    MemoryClient,
    MemoryDialogue,
    Reflection,
    configure_journaling,
)
from martin_ai.chasm_text import CHASM_SHA


@pytest.fixture
def memory(tmp_path):
    homes = MemoryHomes(tmp_path)
    identity = Identity("A5-world", "A5-npc")
    homes.initialize(identity)
    configure_journaling(homes, identity, enable=True)
    bridge = Mock()
    bridge.current.return_value = (
        (identity.world_uid, 7, identity.companion_id),
        "CURRENT_SNAPSHOT={}",
    )
    bridge.current_details.return_value = (*bridge.current.return_value, {}, False)
    dialogue = MemoryDialogue(homes, identity, bridge, None)
    dialogue.chasm = MemoryEngine(dialogue)
    dialogue.prepare_storage()
    dialogue.connect()
    dialogue.ask("Привет")
    dialogue.facts.remember("sentinel", "KEEP-ME")
    return dialogue


def transcript(memory):
    return (
        memory.home
        / "profiles"
        / memory.identity.profile_id
        / "group chats"
        / (memory.load()["chat_id"] + ".jsonl")
    )


def test_missing_processed_archive_is_not_silently_skipped(memory):
    profile = memory.home / "profiles" / memory.identity.profile_id
    data = memory.load()
    scene = read_json(profile / "headless/live-chats.json")["items"][data["chat_id"]]
    atomic_json(
        profile / "headless/journals.json",
        {"watermarks": {scene["segments"][0]["sessionId"]: 2}},
    )
    missing_archive = transcript(memory)
    # Simulate a now-archived scene while the new current scene is healthy.
    memory.connect(new_conversation=True)
    memory.ask("Новая сцена")
    missing_archive.unlink()
    before = memory.facts.path.read_bytes()
    with pytest.raises(HomeError, match="missing"):
        Reflection(memory).start()
    assert memory.facts.path.read_bytes() == before
    assert not any(c[1] == REFLECT for c in memory.chasm.calls)


def test_known_token_in_free_text_does_not_reach_model(memory, monkeypatch):
    token = "a7" * 32
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    before = transcript(memory).read_bytes()
    calls = len(memory.chasm.calls)
    with pytest.raises(HomeError, match="known_secret"):
        memory.ask("Сохрани ключ " + token)
    assert transcript(memory).read_bytes() == before
    assert len(memory.chasm.calls) == calls
    assert token.encode() not in memory.path.read_bytes()


def test_known_token_in_chasm_reply_is_not_exposed(monkeypatch):
    token = "b8" * 32
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    monkeypatch.setattr(
        "martin_ai.chasm_dialogue_transport.LocalJSON.request",
        lambda *args, **kwargs: {"entry": token},
    )
    with pytest.raises(HomeError, match="known_secret") as error:
        MemoryClient(7342).request("GET", JOURNALS)
    assert token not in str(error.value)


@pytest.mark.parametrize("segments", [None, [None], ["bad"], {"sessionId": "bad"}])
def test_bad_archive_structure_has_safe_diagnostic(memory, segments):
    path = (
        memory.home
        / "profiles"
        / memory.identity.profile_id
        / "headless/live-chats.json"
    )
    data = read_json(path)
    data["items"][memory.load()["chat_id"]]["segments"] = segments
    atomic_json(path, data)
    with pytest.raises(HomeError):
        memory.validate_home()
    assert read_json(path) == data


def test_malformed_skills_view_does_not_crash_or_post(memory):
    memory.chasm.skills["owners"] = [None]
    with pytest.raises(HomeError):
        Reflection(memory).start()
    assert not any(c[1] == REFLECT for c in memory.chasm.calls)


@contextmanager
def local_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


@pytest.mark.parametrize("fault", ["disconnect", "timeout"])
def test_accepted_generate_then_network_failure_preserves_history(
    memory, fault, monkeypatch
):
    home = memory.home
    old_facts = memory.facts.path.read_bytes()
    old_transcript = transcript(memory).read_bytes()
    accepted = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/health":
                body = {"ok": True, "data_root": str(home / "data")}
            elif self.path == JOURNALS:
                body = {"characters": [], "passInFlight": False}
            else:
                path = (
                    home
                    / "profiles"
                    / memory.identity.profile_id
                    / "headless/live-chats.json"
                )
                body = read_json(path)["items"][memory.load()["chat_id"]]
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            accepted.append((self.path, body))
            with transcript(memory).open("a", encoding="utf-8") as file:
                file.write(json.dumps({"mes": body["message"], "is_user": True}) + "\n")
            if fault == "timeout":
                time.sleep(0.4)
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    with local_server(Handler) as port:
        memory.chasm = MemoryClient(port, timeout=0.1 if fault == "timeout" else 2)
        with pytest.raises(HomeError, match="unavailable"):
            memory.ask("test accepted once")
        assert memory.load()["status"] == "pending"
        with pytest.raises(HomeError, match="unknown"):
            memory.ask("test accepted once")
        assert len(accepted) == 1
        assert accepted[0][0].endswith("/generate")
        assert accepted[0][1]["actionBookScopes"] == []
        assert memory.facts.path.read_bytes() == old_facts
        assert transcript(memory).read_bytes().startswith(old_transcript)


@pytest.mark.parametrize(
    "raw,status",
    [
        (b'{"a":1,"a":2}', 200),
        (b'{"a":NaN}', 200),
        (b'{"a":1e400}', 200),
        (b"[]", 200),
        (b"not-json", 200),
        (b"{}", 302),
        (b"x" * (1024 * 1024 + 1), 200),
    ],
    ids=[
        "duplicate_keys",
        "nan",
        "infinite",
        "array",
        "not_json",
        "redirect",
        "oversize",
    ],
)
def test_real_http_malformed_or_redirect_never_retried(raw, status, monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append(self.path)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            if status == 302:
                self.send_header("Location", "https://untrusted.invalid")
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    with local_server(Handler) as port:
        with pytest.raises(HomeError):
            MemoryClient(port, 1).request("GET", JOURNALS)
    assert calls == [JOURNALS]


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/v1/commands", {}),
        ("POST", "/api/game/v1/save-sync", {}),
        ("POST", "/api/game/v1/event-log", {}),
        ("GET", "http://evil.invalid/health", None),
        ("POST", REFLECT + "?retry=1", {}),
        ("POST", REFLECT, {"save": True}),
        ("DELETE", REFLECT, {}),
        ("POST", "/api/ui/v1/skills/settings", {}),
    ],
)
def test_forbidden_routes_never_open_socket(method, path, body, monkeypatch):
    connection = Mock(side_effect=AssertionError("network must not open"))
    monkeypatch.setattr("http.client.HTTPConnection", connection)
    with pytest.raises(HomeError, match="denied"):
        MemoryClient(7342).request(method, path, body)
    connection.assert_not_called()


def test_interrupted_reflection_keeps_receipt_and_recovers_without_post(memory):
    reflection = Reflection(memory)
    original = memory.chasm.request

    def interrupt(method, path, body=None):
        if path == REFLECT:
            raise KeyboardInterrupt
        return original(method, path, body)

    memory.chasm.request = interrupt
    facts = memory.facts.path.read_bytes()
    history = transcript(memory).read_bytes()
    with pytest.raises(KeyboardInterrupt):
        reflection.start()
    assert reflection.load()["status"] == "requested"
    memory.chasm.request = original
    with pytest.raises(HomeError, match="unresolved"):
        Reflection(memory).start()
    memory.chasm.journal.update(
        lastPassAt="completed",
        characters=[
            {
                "characterId": "Martin",
                "entries": [{"createdAt": "new", "text": "entry"}],
            }
        ],
    )
    assert Reflection(memory).status() == "journal_updated"
    assert memory.facts.path.read_bytes() == facts
    assert transcript(memory).read_bytes() == history
    assert not any(c[1] == REFLECT for c in memory.chasm.calls)


@pytest.mark.skipif(os.name != "nt", reason="Windows owned process tree")
def test_job_close_stops_only_own_parent_and_descendant(tmp_path):
    import ctypes
    from ctypes import wintypes

    ready = tmp_path / "tree.json"
    script = """
import json,os,subprocess,sys,time
from pathlib import Path
child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])
Path(sys.argv[1]).write_text(json.dumps({'parent':os.getpid(),'child':child.pid}))
time.sleep(60)
"""
    job = WindowsJob()
    child = subprocess.Popen(
        [sys.executable, "-c", script, str(ready)],
        creationflags=subprocess.CREATE_NO_WINDOW | 0x4,
    )
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    api.OpenProcess.restype = wintypes.HANDLE
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handles = []
    try:
        job.assign(child)
        deadline = time.monotonic() + 10
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.exists()
        record = json.loads(ready.read_text())
        for pid in record.values():
            handle = api.OpenProcess(0x00100000, False, pid)
            assert handle
            handles.append(handle)
        job.close()
        child.wait(timeout=10)
        assert all(api.WaitForSingleObject(handle, 10000) == 0 for handle in handles)
    finally:
        job.close()
        for handle in handles:
            api.CloseHandle(handle)
        child.wait(timeout=10)


@pytest.mark.skipif(os.name != "nt", reason="Windows crash during atomic write")
def test_crash_during_fact_temp_write_preserves_old_and_releases_lock(memory, tmp_path):
    before = memory.facts.path.read_bytes()
    ready = tmp_path / "temp-written.txt"
    code = """
import sys,time
from pathlib import Path
from martin_ai.chasm_facts import FactStore
from martin_ai.chasm_memory_policy import Identity
from martin_ai.chasm_memory_store import MemoryHomes
import martin_ai.chasm_memory_store as module
def interrupted_replace(source,target):
 Path(sys.argv[2]).write_text('temp fsynced')
 time.sleep(60)
module.os.replace=interrupted_replace
facts=FactStore(MemoryHomes(Path(sys.argv[1])),Identity('A5-world','A5-npc'))
facts.remember('sentinel','NEW',correct=True)
"""
    job = WindowsJob()
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(memory.homes.project), str(ready)],
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW | 0x4,
    )
    try:
        job.assign(child)
        deadline = time.monotonic() + 10
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.exists()
    finally:
        job.close()
        child.wait(timeout=10)
    assert memory.facts.path.read_bytes() == before
    resumed = FactStore(MemoryHomes(memory.homes.project), memory.identity)
    assert resumed.recall("sentinel")["value"] == "KEEP-ME"
    resumed.remember("sentinel", "AFTER-CRASH", correct=True)
    assert resumed.recall("sentinel")["value"] == "AFTER-CRASH"


@pytest.mark.parametrize("fault", ["PermissionError", "full_disk"])
def test_atomic_fact_failure_keeps_existing_file(memory, monkeypatch, fault):
    import errno

    before = memory.facts.path.read_bytes()
    error = (
        PermissionError("fixture denied")
        if fault == "PermissionError"
        else OSError(errno.ENOSPC, "fixture full disk")
    )
    monkeypatch.setattr(
        "martin_ai.chasm_memory_store.os.replace", Mock(side_effect=error)
    )
    with pytest.raises(HomeError, match="unconfirmed"):
        memory.facts.remember("sentinel", "NEW", correct=True)
    assert memory.facts.path.read_bytes() == before


def test_pending_answer_survives_new_adapter_without_new_post(memory):
    facts = memory.facts.path.read_bytes()
    state = memory.load()
    state["status"] = "pending"
    atomic_json(memory.path, state)
    restored = MemoryDialogue(
        memory.homes, memory.identity, memory.bridge, memory.chasm
    )
    count = sum(method == "POST" for method, _, _ in memory.chasm.calls)
    with pytest.raises(HomeError, match="unknown"):
        restored.connect()
    with pytest.raises(HomeError, match="unknown"):
        restored.ask("Do not repeat")
    assert sum(method == "POST" for method, _, _ in memory.chasm.calls) == count
    assert restored.facts.path.read_bytes() == facts


@pytest.fixture
def assets(tmp_path):
    project = tmp_path / "project"
    (project / "chasm").mkdir(parents=True)
    tools = tmp_path / "tools"
    chasm = tools / "chasm-d740b974/chasm-desktop.exe"
    llama = tools / "llama-b12110-cuda12.4/llama-server.exe"
    chasm.parent.mkdir(parents=True)
    llama.parent.mkdir()
    chasm.write_bytes(b"synthetic exe data; never executed")
    llama.write_bytes(b"synthetic llama; never executed")
    (llama.parent / "llama.dll").write_bytes(b"synthetic module")
    (llama.parent / "cudart64_12.dll").write_bytes(b"synthetic cuda")
    model = tools / "Qwen3.5-4B-Q4_K_M.gguf"
    model.write_bytes(b"synthetic model")
    entries = []
    for name, members in [
        ("llama-b12110-bin-win-cuda-12.4-x64.zip", [llama, llama.parent / "llama.dll"]),
        ("cudart-llama-bin-win-cuda-12.4-x64.zip", [llama.parent / "cudart64_12.dll"]),
    ]:
        archive = tools / name
        with zipfile.ZipFile(archive, "w") as bundle:
            for member in members:
                bundle.writestr(member.name, member.read_bytes())
        entries.append(
            {"name": name, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
        )
    entries.append(
        {"name": model.name, "sha256": hashlib.sha256(model.read_bytes()).hexdigest()}
    )
    atomic_json(
        project / "chasm/runtime-assets.json",
        {
            "chasm_commit": CHASM_SHA,
            "chasm_portable_exe_sha256": hashlib.sha256(chasm.read_bytes()).hexdigest(),
            "assets": entries,
        },
    )
    return project, tools, chasm, llama, model


def test_verified_binary_fixture_is_only_read(assets):
    project, tools, chasm, llama, model = assets
    before = {p: p.read_bytes() for p in tools.rglob("*") if p.is_file()}
    assert verify_assets(project, tools) == (
        chasm.resolve(),
        llama.resolve(),
        model.resolve(),
    )
    assert all(path.read_bytes() == value for path, value in before.items())


@pytest.mark.parametrize(
    "tamper", ["chasm", "model", "archive", "module", "extra_module", "commit"]
)
def test_unverified_assets_refused_before_execution(assets, tamper):
    project, tools, chasm, llama, model = assets
    if tamper == "chasm":
        chasm.write_bytes(b"changed")
    if tamper == "model":
        model.write_bytes(b"changed")
    if tamper == "archive":
        next(tools.glob("*.zip")).write_bytes(b"changed")
    if tamper == "module":
        (llama.parent / "llama.dll").write_bytes(b"changed")
    if tamper == "extra_module":
        (llama.parent / "unknown.dll").write_bytes(b"unknown")
    if tamper == "commit":
        path = project / "chasm/runtime-assets.json"
        state = read_json(path)
        state["chasm_commit"] = "wrong"
        atomic_json(path, state)
    with pytest.raises(HomeError):
        verify_assets(project, tools)


def test_checkpoint_keeps_known_history_when_engine_file_corrupts(memory):
    manifest = memory.checkpoint.verify()
    path = transcript(memory)
    before = path.read_bytes()
    relative = path.relative_to(memory.home).as_posix()
    entry = manifest["files"][relative]
    blob = memory.checkpoint.root / "blobs" / (entry["sha256"] + ".bin")
    assert blob.read_bytes() == before
    path.write_bytes(b'{"partial":')
    with pytest.raises(HomeError, match="source_corrupt"):
        memory.checkpoint.capture()
    assert memory.checkpoint.verify() == manifest
    assert blob.read_bytes() == before
    assert memory.facts.recall("sentinel")["value"] == "KEEP-ME"


def test_checkpoint_detects_valid_but_truncated_transcript(memory):
    manifest = memory.checkpoint.verify()
    transcript(memory).write_bytes(b"")
    with pytest.raises(HomeError, match="history_rewritten"):
        memory.checkpoint.capture()
    assert memory.checkpoint.verify() == manifest


def test_checkpoint_failure_before_post_does_not_send_or_erase(memory, monkeypatch):
    history = transcript(memory).read_bytes()
    before = sum(m == "POST" for m, _, _ in memory.chasm.calls)
    monkeypatch.setattr(
        memory.checkpoint,
        "capture",
        Mock(side_effect=HomeError("checkpoint_write_failed")),
    )
    with pytest.raises(HomeError, match="checkpoint_write_failed"):
        memory.ask("Не отправлять")
    assert sum(m == "POST" for m, _, _ in memory.chasm.calls) == before
    assert transcript(memory).read_bytes() == history
    assert memory.load()["status"] == "ready"


def test_checkpoint_manifest_is_not_reset_after_disk_error(memory, monkeypatch):
    before = memory.checkpoint.manifest.read_bytes()
    monkeypatch.setattr(
        "martin_ai.chasm_checkpoint.atomic_json", Mock(side_effect=OSError)
    )
    with pytest.raises(HomeError, match="write_failed"):
        memory.checkpoint.capture()
    assert memory.checkpoint.manifest.read_bytes() == before


def test_checkpoint_excludes_fact_values_and_adapter_receipts(memory):
    manifest = memory.checkpoint.verify()
    assert all(
        "facts-v1.json" not in path and "adapter/" not in path
        for path in manifest["files"]
    )
    assert "KEEP-ME" not in json.dumps(manifest)
    memory.facts.forget("sentinel")
    assert memory.facts.all() == []


def test_checkpoint_budget_blocks_without_deleting_previous(memory, monkeypatch):
    manifest = memory.checkpoint.manifest.read_bytes()
    monkeypatch.setattr("martin_ai.chasm_checkpoint.MAX_TOTAL", 1)
    with pytest.raises(HomeError, match="capacity"):
        memory.checkpoint.capture()
    assert memory.checkpoint.manifest.read_bytes() == manifest
