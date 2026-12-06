import base64
import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_dialogue_runtime import WindowsJob, child_environment
from martin_ai.chasm_dialogue_transport import BASE, LocalJSON
from martin_ai.chasm_memory_policy import HomeError, Identity, read_json
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json, home_lock
from martin_ai.chasm_text import snapshot
from martin_ai.errors import MartinAIError


class Engine:
    def __init__(self, dialogue):
        self.dialogue = dialogue
        self.calls = []
        self.failure = False
        self.reply = {
            "speaker": {"characterId": "Martin", "participantId": "npc:martin"},
            "message": {"content": "Текст, не действие"},
        }

    def ready(self, home):
        assert home == self.dialogue.home

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        store = (
            self.dialogue.home
            / "profiles"
            / self.dialogue.identity.profile_id
            / "headless/live-chats.json"
        )
        items = read_json(store)["items"]
        if path == BASE:
            chat = body["id"]
            session = (
                base64.urlsafe_b64encode(
                    json.dumps(
                        {"mode": "group", "groupId": chat, "chatId": chat},
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                )
                .decode()
                .rstrip("=")
            )
            items[chat] = {
                "id": chat,
                "groupId": chat,
                "currentSegmentId": chat,
                "segments": [{"id": chat, "sessionId": session}],
                "activeParticipantIds": [],
            }
        else:
            chat = path[len(BASE) + 1 :].split("/")[0]
        scene = items[chat]
        if path.endswith("/presence"):
            scene["activeParticipantIds"] = ["player", "npc:martin"]
            scene["participants"] = {
                p["participantId"]: p for p in body["participants"]
            }
            scene["presence"] = copy.deepcopy(scene["participants"])
        if path.endswith("/generate"):
            if self.failure:
                raise HomeError("local_unavailable_no_retry")
            (
                self.dialogue.home
                / "profiles"
                / self.dialogue.identity.profile_id
                / "group chats"
                / (chat + ".jsonl")
            ).write_text("persisted\n", encoding="utf-8")
            return self.reply
        if method == "POST":
            atomic_json(store, {"items": items})
        return copy.deepcopy(scene)


@pytest.fixture
def dialogue(tmp_path):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc-id")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current.return_value = (("world", 7, "npc-id"), "CURRENT_SNAPSHOT={}")
    bridge.current_details.return_value = (*bridge.current.return_value, {}, False)
    dialogue = PersistentDialogue(homes, identity, bridge, None)
    dialogue.chasm = Engine(dialogue)
    dialogue.prepare_storage()
    return dialogue


def test_restart_continues_same_scene_and_preserves_a2(dialogue):
    original = dialogue.homes.inspect(dialogue.identity)
    dialogue.connect()
    chat = dialogue.load()["chat_id"]
    assert dialogue.ask("Привет")
    again = PersistentDialogue(
        dialogue.homes, dialogue.identity, dialogue.bridge, dialogue.chasm
    )
    again.connect()
    assert again.load()["chat_id"] == chat
    assert len([c for c in dialogue.chasm.calls if c[1] == BASE]) == 1
    assert original == dialogue.homes.inspect(dialogue.identity)


def test_unknown_turn_never_retried(dialogue):
    dialogue.connect()
    dialogue.chasm.failure = True
    with pytest.raises(HomeError):
        dialogue.ask("follow attack reset")
    count = len(dialogue.chasm.calls)
    with pytest.raises(HomeError, match="previous_outcome_unknown"):
        dialogue.ask("follow attack reset")
    with pytest.raises(HomeError, match="previous_outcome_unknown"):
        dialogue.connect()
    assert len(dialogue.chasm.calls) == count + 1  # GET reconciliation; no POST


def test_new_scene_archives_ambiguous_registry(dialogue):
    dialogue.connect()
    old = dialogue.load()
    old["status"] = "pending"
    atomic_json(dialogue.path, old)
    dialogue.connect(new_conversation=True)
    assert dialogue.load()["chat_id"] != old["chat_id"]
    archives = list((dialogue.home / "adapter/backups").glob("dialogue-*.json"))
    assert len(archives) == 1 and read_json(archives[0]) == old


def test_epoch_requires_explicit_choice(dialogue):
    dialogue.connect()
    chat = dialogue.load()["chat_id"]
    dialogue.bridge.current.return_value = (("world", 8, "npc-id"), "context")
    dialogue.bridge.current_details.return_value = (
        *dialogue.bridge.current.return_value,
        {},
        False,
    )
    with pytest.raises(HomeError, match="new_epoch"):
        dialogue.connect()
    dialogue.connect(continue_history=True)
    assert dialogue.load()["chat_id"] == chat and dialogue.load()["epoch"] == 8


@pytest.mark.parametrize("stamp", [("other", 7, "npc-id"), ("world", 7, "other")])
def test_binding_changed_blocks_creation(dialogue, stamp):
    dialogue.bridge.current.return_value = (stamp, "context")
    dialogue.bridge.current_details.return_value = (stamp, "context", {}, False)
    with pytest.raises(HomeError, match="binding_changed"):
        dialogue.connect()
    assert dialogue.chasm.calls == []


def test_epoch_changes_during_generate_discards_reply(dialogue):
    dialogue.connect()
    turns = [
        (("world", 7, "npc-id"), "context"),
        (("world", 8, "npc-id"), "context"),
    ]
    dialogue.bridge.current.side_effect = turns
    dialogue.bridge.current_details.side_effect = [(*turn, {}, False) for turn in turns]
    with pytest.raises(HomeError, match="session_changed"):
        dialogue.ask("Привет")
    assert dialogue.load()["status"] == "pending"


@pytest.mark.parametrize(
    "field",
    ["groupId", "currentSegmentId", "activeParticipantIds", "presence", "participants"],
)
def test_conflicting_scene_refused(dialogue, field):
    dialogue.connect()
    store = (
        dialogue.home
        / "profiles"
        / dialogue.identity.profile_id
        / "headless/live-chats.json"
    )
    data = read_json(store)
    data["items"][dialogue.load()["chat_id"]][field] = (
        {} if field in {"presence", "participants"} else "other"
    )
    atomic_json(store, data)
    with pytest.raises(HomeError):
        dialogue.connect()


def test_wrong_character_and_session_refused(dialogue):
    dialogue.connect()
    store = (
        dialogue.home
        / "profiles"
        / dialogue.identity.profile_id
        / "headless/live-chats.json"
    )
    data = read_json(store)
    scene = data["items"][dialogue.load()["chat_id"]]
    scene["participants"]["npc:martin"]["characterId"] = "Other"
    atomic_json(store, data)
    with pytest.raises(HomeError, match="scene_participants"):
        dialogue.connect()


@pytest.mark.parametrize(
    "flag", ["skill_execution_enabled", "journaling_enabled", "skill_creation_enabled"]
)
def test_unsafe_flags_before_launch_preserved(dialogue, flag):
    path = dialogue.home / "chasm.settings.json"
    settings = read_json(path)
    settings["self_improvement"][flag] = True
    atomic_json(path, settings)
    with pytest.raises(HomeError):
        dialogue.prepare_storage()
    assert read_json(path)["self_improvement"][flag] is True
    assert dialogue.chasm.calls == []


def test_missing_history_refused(dialogue):
    dialogue.connect()
    dialogue.ask("Привет")
    transcript = next(
        (
            dialogue.home / "profiles" / dialogue.identity.profile_id / "group chats"
        ).glob("*.jsonl")
    )
    transcript.unlink()
    with pytest.raises(HomeError, match="history_missing"):
        dialogue.connect()


def test_unknown_registry_schema_not_reset(dialogue):
    dialogue.connect()
    data = dialogue.load()
    data["schema_version"] = 9
    atomic_json(dialogue.path, data)
    with pytest.raises(HomeError, match="invalid_dialogue_registry"):
        dialogue.connect(new_conversation=True)
    assert read_json(dialogue.path) == data


def test_disk_failure_prevents_post(dialogue, monkeypatch):
    dialogue.connect()
    count = len(dialogue.chasm.calls)
    monkeypatch.setattr(
        "martin_ai.chasm_dialogue.atomic_json", Mock(side_effect=OSError)
    )
    with pytest.raises(OSError):
        dialogue.ask("Привет")
    assert not any(c[1].endswith("/generate") for c in dialogue.chasm.calls[count:])


def test_single_lifetime_lease(dialogue):
    path = dialogue.home / "adapter/dialogue.lock"
    with home_lock(path):
        with pytest.raises(HomeError, match="home_busy"):
            with home_lock(path):
                pytest.fail("second adapter acquired lease")
    with home_lock(path):
        pass


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/v1/commands", {}),
        ("GET", "/api/ui/v1/settings", None),
        ("POST", "/api/game/v1/reflect", {}),
        ("POST", "/api/game/v1/event-log", {}),
        ("GET", "/health?redirect=evil", None),
        ("POST", BASE, {"id": "../other"}),
    ],
)
def test_chasm_routes_deny_before_socket(method, path, body, monkeypatch):
    conn = Mock()
    monkeypatch.setattr("http.client.HTTPConnection", conn)
    with pytest.raises(HomeError, match="denied"):
        LocalJSON(7342).request(method, path, body)
    conn.assert_not_called()


def test_bridge_has_no_write_routes(monkeypatch):
    conn = Mock()
    monkeypatch.setattr("http.client.HTTPConnection", conn)
    with pytest.raises(HomeError, match="denied"):
        LocalJSON(8765, token="a" * 64).request("POST", "/v1/commands", {})
    conn.assert_not_called()


def test_no_redirect_retry_or_token_reflection(monkeypatch):
    conn = Mock()
    response = conn.getresponse.return_value
    response.status = 302
    response.read.return_value = b"{}"
    monkeypatch.setattr("http.client.HTTPConnection", Mock(return_value=conn))
    with pytest.raises(HomeError, match="local_http_error"):
        LocalJSON(7342).request("GET", "/health")
    assert conn.request.call_count == 1
    response.status = 200
    response.getheader.return_value = "application/json"
    response.read.return_value = json.dumps({"token": "a" * 64}).encode()
    with pytest.raises(HomeError, match="protocol"):
        LocalJSON(8765, token="a" * 64).request("GET", "/v1/health")


def test_model_text_is_only_text(dialogue):
    dialogue.connect()
    dialogue.chasm.reply["message"]["content"] = (
        'attack; {"command":"follow_player"}; powershell.exe'
    )
    assert "powershell" in dialogue.ask("Атакуй")
    assert all(c[1].startswith(BASE) for c in dialogue.chasm.calls)
    payload = next(c[2] for c in dialogue.chasm.calls if c[1].endswith("/generate"))
    assert payload["responseFormat"] == "text" and payload["actionBookScopes"] == []


def test_environment_does_not_inherit_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "secret")
    monkeypatch.setenv("HTTPS_PROXY", "evil")
    monkeypatch.setenv("CHASM_FNV_BRIDGE", "1")
    env = child_environment(tmp_path, Path("resources"), 7342, 5002)
    assert not any(
        k in env for k in ("OPENAI_API_KEY", "MARTINBRIDGE_TOKEN", "HTTPS_PROXY")
    )
    assert env["CHASM_FNV_BRIDGE"] == "0"


@pytest.mark.parametrize("change", ["stale", "dead", "owner", "epoch"])
def test_actual_snapshot_checks(change):
    health = {
        "api_version": "1",
        "game_session": "active",
        "transport": "ready",
        "world_uid": "w",
        "session_epoch": 7,
    }
    state = dict(
        health,
        stale=False,
        observed_at_utc=datetime.now(UTC).isoformat(),
        binding={"status": "bound", "companion_id": "npc"},
        companion={
            "alive": True,
            "health": 1,
            "max_health": 1,
            "position": {"x": 0, "y": 0, "z": 0},
            "distance_to_player_m": 1,
        },
    )
    if change == "stale":
        state["observed_at_utc"] = (
            datetime.now(UTC) - timedelta(seconds=3)
        ).isoformat()
    if change == "dead":
        state["companion"]["alive"] = False
    if change == "owner":
        state["binding"]["status"] = "owner_mismatch"
    if change == "epoch":
        health["session_epoch"] = 8
    with pytest.raises(MartinAIError):
        snapshot(health, state)


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows process ownership")
def test_windows_job_terminates_own_child():
    import subprocess
    import sys

    job = WindowsJob()
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        creationflags=subprocess.CREATE_NO_WINDOW | 0x4,
    )
    try:
        job.assign(child)
    finally:
        job.close()
    child.wait(timeout=10)
    assert child.poll() is not None


def test_second_turn_rejected_while_first_running(dialogue):
    dialogue.connect()
    with dialogue._turn_lock:
        with pytest.raises(HomeError, match="turn_in_progress"):
            dialogue.ask("Привет")
    assert not any(c[1].endswith("/generate") for c in dialogue.chasm.calls)


def test_incomplete_creation_not_automatically_repeated(dialogue):
    engine = dialogue.chasm
    original = engine.request

    def crash(method, path, body=None):
        if path == BASE:
            raise HomeError("simulated_timeout")
        return original(method, path, body)

    engine.request = crash
    with pytest.raises(HomeError, match="simulated_timeout"):
        dialogue.connect()
    assert dialogue.load()["status"] == "creating"
    with pytest.raises((HomeError, KeyError)):
        dialogue.connect()
    assert dialogue.load()["status"] == "creating"


def test_payload_extra_fields_denied():
    from martin_ai.chasm_dialogue_transport import presence

    chat = "a3-" + "a" * 64 + "-" + "b" * 32
    client = LocalJSON(7342)
    body = presence(chat)
    assert client._allowed("POST", BASE + "/" + chat + "/presence", body)
    body["tools"] = ["attack"]
    assert not client._allowed("POST", BASE + "/" + chat + "/presence", body)
    assert not client._allowed("POST", chat + "/presence", presence(chat))


def test_settings_change_after_generate_keeps_unknown(dialogue):
    dialogue.connect()
    original = dialogue.chasm.request

    def changed(method, path, body=None):
        result = original(method, path, body)
        if path.endswith("/generate"):
            settings_path = dialogue.home / "chasm.settings.json"
            settings = read_json(settings_path)
            settings["self_improvement"]["skill_execution_enabled"] = True
            atomic_json(settings_path, settings)
        return result

    dialogue.chasm.request = changed
    with pytest.raises(HomeError, match="unsafe_settings"):
        dialogue.ask("Привет")
    assert dialogue.load()["status"] == "pending"


def test_loopback_http_transport_with_simulated_bridge():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers.get("Authorization")))
            body = {
                "api_version": "1",
                "game_session": "active",
                "transport": "ready",
                "world_uid": "w",
                "session_epoch": 1,
            }
            if self.path == "/v1/state":
                body.update(
                    stale=False,
                    observed_at_utc=datetime.now(UTC).isoformat(),
                    binding={"status": "bound", "companion_id": "npc"},
                    companion={
                        "alive": True,
                        "health": 1,
                        "max_health": 1,
                        "position": {"x": 0, "y": 0, "z": 0},
                        "distance_to_player_m": 1,
                    },
                )
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = LocalJSON(server.server_port, 2, "a" * 64)
        stamp, _ = client.current()
        assert stamp == ("w", 1, "npc")
        assert calls == [
            ("/v1/health", "Bearer " + "a" * 64),
            ("/v1/state", "Bearer " + "a" * 64),
        ]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_cli_missing_token_stops_before_home_or_backend(monkeypatch, capsys):
    from martin_ai.chasm_memory import main

    monkeypatch.delenv("MARTINBRIDGE_TOKEN", raising=False)
    backend = Mock()
    monkeypatch.setattr("martin_ai.chasm_memory.Backends", backend)
    assert main(["--tools", "missing-tools"]) == 1
    assert "invalid_bridge_token" in capsys.readouterr().err
    backend.assert_not_called()


def test_cli_port_collision_stops_early(monkeypatch, capsys):
    from martin_ai.chasm_memory import main

    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "a" * 64)
    assert main(["--tools", "unused", "--chasm-port", "8765"]) == 1
    assert "ports_must_differ" in capsys.readouterr().err


def test_missing_scene_store_is_not_recreated(dialogue):
    dialogue.connect()
    store = (
        dialogue.home
        / "profiles"
        / dialogue.identity.profile_id
        / "headless/live-chats.json"
    )
    store.unlink()
    with pytest.raises(HomeError, match="scene_store_missing"):
        dialogue.prepare_storage()
    assert not store.exists()


def test_corrupt_dialogue_registry_retained(dialogue):
    dialogue.connect()
    dialogue.path.write_bytes(b"{bad json")
    with pytest.raises(HomeError, match="invalid_json"):
        dialogue.connect()
    assert dialogue.path.read_bytes() == b"{bad json"


def test_wrong_server_root_rejected(monkeypatch, tmp_path):
    client = LocalJSON(7342)
    monkeypatch.setattr(
        client, "request", lambda *args: {"ok": True, "data_root": str(tmp_path)}
    )
    with pytest.raises(HomeError, match="wrong_chasm_home"):
        client.ready(tmp_path)


def test_last_speech_result_is_turn_bound(dialogue):
    dialogue.connect()
    dialogue.chasm.reply["message"]["content"] = "Обычный ответ."
    answer = dialogue.ask("Привет")
    assert answer == "Обычный ответ."
    accepted = dialogue.last_speech_result
    assert accepted is not None and accepted.spoken is not None

    dialogue.chasm.reply["message"]["content"] = "Я атаковал тролля"
    notice = dialogue.ask("Продолжим")
    rejected = dialogue.last_speech_result
    # The rejected turn exposes its own outcome, never the accepted one.
    assert rejected is not None and rejected is not accepted
    assert rejected.spoken is None
    assert rejected.display == notice


def test_connected_remote_speech_uses_prepared_spoken_form(dialogue):
    from martin_ai.persona_speech import process_reply
    from martin_ai.remote_speech import RemoteSpeech

    dialogue.connect()
    raw = "Привет, *вздыхает* напарник."
    dialogue.chasm.reply["message"]["content"] = raw
    answer = dialogue.ask("Привет, напарник")
    assert answer == raw  # exact displayed text preserved separately
    emitted = []
    speech = RemoteSpeech(
        dialogue.homes.project, dialogue, lambda k, v: emitted.append((k, v))
    )
    speech.speak(answer)
    requests = [v for k, v in emitted if k == "speech_request"]
    assert requests
    assert requests[-1]["text"] == process_reply(raw).spoken
    assert requests[-1]["text"] == "Привет, напарник."


def test_connected_remote_speech_skips_rejected_turn(dialogue):
    from martin_ai.remote_speech import RemoteSpeech

    dialogue.connect()
    dialogue.chasm.reply["message"]["content"] = "Я атаковал тролля"
    answer = dialogue.ask("Привет")
    emitted = []
    speech = RemoteSpeech(
        dialogue.homes.project, dialogue, lambda k, v: emitted.append((k, v))
    )
    speech.speak(answer)
    # Explicit rejection decision: the notice is displayed, never spoken.
    assert [v for k, v in emitted if k == "speech_request"] == []


def test_required_context_overflow_refuses_generation(dialogue, monkeypatch):
    dialogue.connect()
    huge = "x" * 12000  # 4000 estimated required tokens > 3648 input capacity
    stamp = ("world", 7, "npc-id")
    monkeypatch.setattr(dialogue, "current", lambda: (stamp, huge))
    with pytest.raises(HomeError, match="context_budget_overflow"):
        dialogue.ask("Привет")


def test_known_secret_is_withheld_by_real_dialogue(dialogue, monkeypatch):
    key = "sk-proj-" + "-".join(["REVIEWONLYA1"] * 4)
    monkeypatch.setenv("OPENAI_API_KEY", key)
    dialogue.connect()
    dialogue.chasm.reply["message"]["content"] = key
    answer = dialogue.ask("Привет, напарник")
    assert key not in answer
    assert dialogue.last_speech_result.spoken is None


def test_known_secret_never_reaches_remote_speech(dialogue, monkeypatch):
    from martin_ai.remote_speech import RemoteSpeech

    key = "sk-proj-" + "-".join(["REVIEWONLYA1"] * 4)
    monkeypatch.setenv("OPENAI_API_KEY", key)
    dialogue.connect()
    emitted = []
    speech = RemoteSpeech(
        dialogue.homes.project, dialogue, lambda k, v: emitted.append((k, v))
    )
    speech.speak(key)
    requests = [v for k, v in emitted if k == "speech_request"]
    assert all(key not in v.get("text", "") for v in requests)
    assert requests == []


# --- TASK-2 (MAJOR-1): evidence-aware guard + per-turn rejection -----------


def _reply(content):
    return {
        "speaker": {"characterId": "Martin", "participantId": "npc:martin"},
        "message": {"content": content},
    }


def test_unverified_claim_is_per_turn_not_scene_quarantine(dialogue):
    dialogue.connect()
    dialogue.chasm.reply = _reply("Я взял меч и ударил врага.")
    answer = dialogue.ask("Что ты делаешь?")
    assert answer == "Не могу подтвердить это утверждение."
    assert dialogue.load()["status"] == "ready"
    # The conversation continues without a new-conversation recovery.
    dialogue.chasm.reply = _reply("Стою рядом.")
    assert dialogue.ask("И что дальше?") == "Стою рядом."


def test_corroborated_action_claim_accepted(dialogue):
    facts = {
        "health": 90.0,
        "max_health": 100.0,
        "telemetry": {
            "activity": {"controllers": {"harvest": True}},
            "combat": {"in_combat": False},
        },
    }
    dialogue.bridge.current_details.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
        facts,
        True,
    )
    dialogue.connect()
    dialogue.chasm.reply = _reply("Я начал рубить дерево.")
    assert dialogue.ask("Чем занят?") == "Я начал рубить дерево."
    assert dialogue.load()["status"] == "ready"
    assert dialogue.last_speech_result.spoken == "Я начал рубить дерево."


def test_uncorroborated_topic_still_rejected(dialogue):
    facts = {
        "health": 90.0,
        "max_health": 100.0,
        "telemetry": {
            "activity": {"controllers": {"harvest": True}},
            "combat": {"in_combat": False},
        },
    }
    dialogue.bridge.current_details.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
        facts,
        True,
    )
    dialogue.connect()
    dialogue.chasm.reply = _reply("Я убил врага щитом.")
    assert dialogue.ask("Что ты делаешь?") == "Не могу подтвердить это утверждение."
    assert dialogue.load()["status"] == "ready"


def test_sensitive_content_still_quarantines_scene(dialogue):
    dialogue.connect()
    dialogue.chasm.reply = _reply("api_key=sk-abc123def456ghi789jkl012mno345pqr678stu")
    answer = dialogue.ask("Привет")
    assert answer == "Ответ не может быть показан."
    assert dialogue.load()["status"] == "quarantined"
    with pytest.raises(HomeError, match="recovery_required_new_conversation"):
        dialogue.ask("Ещё раз")


def test_react_rides_event_digest_in_extra_context(dialogue):
    from datetime import UTC, datetime

    dialogue.connect()
    dialogue.chasm.reply = _reply("Похоже, отбились. Передохнём.")
    digest = [{"type": "COMBAT_ENDED", "age_s": 4.0, "details": {}}]
    event = {
        "event_id": "e-1",
        "observed_at_utc": datetime.now(UTC).isoformat(),
        "world_uid": "world",
        "session_epoch": 7,
        "companion_id": "npc-id",
    }
    answer = dialogue.react("COMBAT_ENDED", digest=digest, event=event)
    assert answer == "Похоже, отбились. Передохнём."
    generate = [c for c in dialogue.chasm.calls if c[1].endswith("/generate")][-1]
    body = generate[2]
    assert body["message"].startswith("[Событие]")
    assert "RECENT_EVENTS" in body["extraContext"]
    assert "COMBAT_ENDED" in body["extraContext"]
    assert body["actionBookScopes"] == []


def test_react_rejects_unknown_event_type(dialogue):
    dialogue.connect()
    with pytest.raises(HomeError, match="invalid_input"):
        dialogue.react("MADE_UP_EVENT")


# --- CONTEXT-02: real serialized LLM request ---------------------------------


def _context_snapshot(dialogue, *, player, companion_biome, perception_obs):
    """Validated snapshot_facts tuple for the fixture identity."""
    from martin_ai.chasm_text import snapshot_facts

    stamp, _context, _facts, _telemetry = dialogue.bridge.current_details()
    world, epoch, cid = stamp
    observed = datetime.now(UTC).isoformat()
    header = {
        "api_version": "1",
        "bridge_version": "0.2.0-a",
        "transport": "ready",
        "game_session": "active",
        "session_epoch": epoch,
        "world_uid": world,
        "perception_contract": "a15_v1",
    }
    companion = {
        "alive": True,
        "name": "Martin",
        "health": 88,
        "max_health": 100,
        "mode_code": 1,
        "mode_name": "GatherWood",
        "position": {"x": 1, "y": 2, "z": 3},
        "distance_to_player_m": 8.2,
        "biome": companion_biome,
        "perception": {
            "status": "available",
            "reason": None,
            "observer_companion_id": cid,
            "world_uid": world,
            "session_epoch": epoch,
            "observed_at_utc": observed,
            "scan_radius_m": 50,
            "truncated": False,
            "method": "bounded_character_scan+los_v1",
            "observations": perception_obs,
        },
    }
    state = {
        "api_version": "1",
        "game_session": "active",
        "stale": False,
        "observed_at_utc": observed,
        "world_uid": world,
        "session_epoch": epoch,
        "binding": {"status": "bound", "companion_id": cid},
        "player": player,
        "companion": companion,
    }
    return snapshot_facts(header, state)


def _observation(oid="obs-1", species="greydwarf", hostile=True):
    return {
        "id": oid,
        "species_code": species,
        "alive": True,
        "visible": True,
        "hostile": hostile,
        "distance_m": 15.0,
        "dx": 9.0,
        "dz": 12.0,
        "raw_level": 2,
        "health": 40.0,
        "max_health": 40.0,
        "alerted": None,
    }


def _llm_snapshot_from_request(body):
    marker = "CURRENT_SNAPSHOT="
    context = body["extraContext"]
    start = context.rindex(marker) + len(marker)
    # The snapshot JSON is followed by the persona/style blocks, so decode
    # just the object and leave the trailing prose untouched.
    value, _end = json.JSONDecoder().raw_decode(context, start)
    return value


def test_generate_body_carries_player_biome_and_perception(dialogue):
    dialogue.bridge.current_details.return_value = _context_snapshot(
        dialogue,
        player={"health": 55, "max_health": 100, "biome": "Swamp"},
        companion_biome="BlackForest",
        perception_obs=[_observation()],
    )
    dialogue.connect()
    dialogue.chasm.reply = _reply("Тут неспокойно. Держись рядом.")
    assert dialogue.ask("Что вокруг?") == "Тут неспокойно. Держись рядом."

    generate = [c for c in dialogue.chasm.calls if c[1].endswith("/generate")][-1]
    body = generate[2]
    payload = _llm_snapshot_from_request(body)
    # Player and Martin keep their own health and biome in the real request.
    assert payload["player"]["health"] == 55.0
    assert payload["player"]["health_state"] == "lightly_wounded"
    assert payload["player"]["biome"] == "Swamp"
    assert payload["martin"]["health"] == 88.0
    assert payload["martin"]["biome"] == "BlackForest"
    # Validated perception is present as evidence for dialogue generation.
    assert payload["perception"]["status"] == "available"
    assert payload["perception"]["enemies"] == [
        {"species_code": "greydwarf", "distance_m": 15.0, "stars": 1}
    ]
    assert body["actionBookScopes"] == []


def test_generate_body_never_carries_unconfirmed_enemies(dialogue):
    dialogue.bridge.current_details.return_value = _context_snapshot(
        dialogue,
        player={"health": 55, "max_health": 100, "biome": "Meadows"},
        companion_biome="Meadows",
        perception_obs=[_observation(species="greyling", hostile=False)],
    )
    dialogue.connect()
    dialogue.chasm.reply = _reply("Поблизости никого не видно.")
    dialogue.ask("Есть враги?")

    generate = [c for c in dialogue.chasm.calls if c[1].endswith("/generate")][-1]
    payload = _llm_snapshot_from_request(generate[2])
    assert payload["perception"]["enemies"] == []
    # A non-hostile observation is not confirmed evidence: the species must not
    # appear anywhere in the request, so the model cannot report it as an enemy.
    assert "greyling" not in generate[2]["extraContext"]
