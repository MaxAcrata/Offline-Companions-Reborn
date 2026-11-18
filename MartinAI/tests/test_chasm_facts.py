import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from martin_ai.chasm_facts import FactStore, fact_command
from martin_ai.chasm_memory_policy import HomeError, Identity, read_json
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json, home_lock

VALUES = [
    "БРУСНИКА",
    "brusnika",
    "Ёж",
    "е\u0308ж",
    "Mixed CASE",
    "007493",
    "КЕДР-493",
    "Имя с пробелом",
    " leading",
    "trailing ",
    "  both  ",
    "A=B=C",
    'quotes "yes"',
    "path C:\\demo",
    "emoji 🌲",
    "один\nдва",
    "tab\tvalue",
    "点心",
    "İstanbul",
    "0",
]


@pytest.fixture
def store(tmp_path):
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    return FactStore(homes, identity)


@pytest.mark.parametrize("value", VALUES)
def test_exact_values_after_reopening_store(store, value):
    store.remember("Тест", value)
    resumed = FactStore(MemoryHomes(store.homes.project), store.identity)
    assert resumed.recall("тест")["value"] == value
    assert not store.path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_twenty_facts_survive_real_process_restart(tmp_path):
    expected = {f"fact{i}": value for i, value in enumerate(VALUES)}
    fixture = tmp_path / "expected.json"
    fixture.write_text(json.dumps(expected, ensure_ascii=False), encoding="utf-8")
    code = """
import json,sys
from pathlib import Path
from martin_ai.chasm_facts import FactStore
from martin_ai.chasm_memory_policy import Identity
from martin_ai.chasm_memory_store import MemoryHomes
homes=MemoryHomes(Path(sys.argv[1])); ident=Identity('world','npc')
homes.initialize(ident); facts=FactStore(homes,ident)
expected=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
if sys.argv[3]=='write':
 for key,value in expected.items(): facts.remember(key,value)
else:
 assert all(facts.recall(key)['value']==value for key,value in expected.items())
print('20/20')
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    for operation in ("write", "read"):
        result = subprocess.run(
            [sys.executable, "-c", code, str(tmp_path), str(fixture), operation],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip() == "20/20"


def test_correct_requires_explicit_command(store):
    original, _ = store.remember("Слово", "old")
    before = store.path.read_bytes()
    with pytest.raises(HomeError, match="use_correct"):
        store.remember("слово", "new")
    assert store.path.read_bytes() == before
    updated, changed = store.remember("СЛОВО", "new", correct=True)
    assert changed and updated["id"] == original["id"]
    assert updated["created_at"] == original["created_at"]
    assert updated["revision"] == original["revision"] + 1
    assert store.recall("слово")["value"] == "new"


def test_duplicate_is_idempotent(store):
    first, _ = store.remember("Метка", "exact")
    before = store.path.read_bytes()
    second, changed = store.remember("метка", "exact")
    assert not changed and first == second
    assert store.path.read_bytes() == before


def test_no_facts_guessed_or_created_by_read(store):
    assert store.all() == [] and store.context() == ""
    with pytest.raises(HomeError, match="fact_not_found"):
        store.recall("unknown")
    assert not store.path.exists()
    with pytest.raises(HomeError, match="fact_not_found"):
        store.remember("unknown", "x", correct=True)


def test_forget_removes_active_value_and_context(store):
    store.remember("Метка", "unique-old-value")
    store.forget("метка")
    assert store.all() == [] and store.context() == ""
    assert b"unique-old-value" not in store.path.read_bytes()
    with pytest.raises(HomeError, match="not_found"):
        store.recall("метка")
    assert not list((store.home / "adapter").glob("backups/*facts*"))


@pytest.mark.parametrize(
    "identity", [Identity("other-world", "npc"), Identity("world", "other-npc")]
)
def test_world_and_npc_isolation(store, identity):
    store.remember("Слово", "БРУСНИКА")
    store.homes.initialize(identity)
    other = FactStore(store.homes, identity)
    assert other.all() == []
    with pytest.raises(HomeError, match="not_found"):
        other.recall("Слово")
    other.path.write_bytes(store.path.read_bytes())
    with pytest.raises(HomeError, match="identity_mismatch"):
        other.all()


@pytest.mark.parametrize(
    "change", ["version", "provenance", "duplicate", "timestamp", "revision"]
)
def test_corrupt_metadata_is_not_reset(store, change):
    store.remember("key", "value")
    state = read_json(store.path)
    record = state["facts"]["key"]
    if change == "version":
        state["schema_version"] = 9
    if change == "provenance":
        record["source"] = "model"
    if change == "duplicate":
        state["facts"]["other"] = dict(record, key="other")
    if change == "timestamp":
        record["created_at"] = "not-a-date"
    if change == "revision":
        record["revision"] = True
    atomic_json(store.path, state)
    before = store.path.read_bytes()
    with pytest.raises(HomeError):
        store.all()
    with pytest.raises(HomeError):
        store.remember("new", "value")
    assert store.path.read_bytes() == before


def test_broken_json_retained(store):
    store.path.write_bytes(b'{"facts":')
    with pytest.raises(HomeError, match="invalid_json"):
        store.all()
    assert store.path.read_bytes() == b'{"facts":'


def test_atomic_replace_failure_preserves_old_value(store, monkeypatch):
    store.remember("key", "old")
    before = store.path.read_bytes()
    monkeypatch.setattr(
        "martin_ai.chasm_memory_store.os.replace", Mock(side_effect=OSError)
    )
    with pytest.raises(HomeError, match="write_unconfirmed"):
        store.remember("key", "new", correct=True)
    assert store.path.read_bytes() == before
    assert not list(store.path.parent.glob("facts-v1.json.*.tmp"))


def test_readback_required_before_success(store, monkeypatch):
    monkeypatch.setattr("martin_ai.chasm_facts.atomic_json", lambda *args: None)
    with pytest.raises(HomeError, match="write_unconfirmed"):
        store.remember("key", "value")


def test_known_token_never_written_or_displayed(store, monkeypatch):
    token = "9f" * 32
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    with pytest.raises(HomeError, match="known_secret") as caught:
        fact_command(store, "/remember token=" + token)
    assert token not in str(caught.value) and not store.path.exists()


def test_same_home_lock_rejects_concurrent_writer(store):
    with home_lock(store.home / "adapter/facts.lock"):
        with pytest.raises(HomeError, match="home_busy"):
            store.remember("key", "value")
    store.remember("key", "value")


@pytest.mark.parametrize(
    "label,value",
    [
        ("../other", "value"),
        ("x\n", "v"),
        ("...", "v"),
        ("x", ""),
        ("x", "x" * 1025),
        ("x", "bad\x00"),
        ("x", "bad\x1b"),
    ],
)
def test_invalid_input_not_written(store, label, value):
    with pytest.raises(HomeError):
        store.remember(label, value)
    assert not store.path.exists()


def test_capacity_does_not_overwrite(store):
    for i in range(100):
        store.remember(f"key{i}", str(i))
    before = store.path.read_bytes()
    with pytest.raises(HomeError, match="capacity"):
        store.remember("overflow", "x")
    assert store.path.read_bytes() == before
    assert store.recall("key0")["value"] == "0"


def test_local_commands_do_not_use_any_network(store, monkeypatch):
    connection = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr("http.client.HTTPConnection", connection)
    assert (
        json.loads(fact_command(store, "/remember условное_слово=БРУСНИКА"))["status"]
        == "saved"
    )
    assert (
        json.loads(fact_command(store, "/recall условное_слово"))["value"] == "БРУСНИКА"
    )
    assert (
        json.loads(fact_command(store, "/correct условное_слово=КЕДР"))["status"]
        == "saved"
    )
    assert len(json.loads(fact_command(store, "/facts"))["facts"]) == 1
    fact_command(store, "/forget условное_слово")
    connection.assert_not_called()


def test_command_preserves_values_including_equals(store):
    fact_command(store, "/remember key=  A=B  ")
    assert store.recall("key")["value"] == "  A=B  "
    fact_command(store, "/correct key = value")
    assert store.recall("key")["value"] == "value"
    with pytest.raises(HomeError, match="syntax"):
        fact_command(store, "/remember key")


def test_context_bounded_full_values_and_omissions_visible(store):
    for i in range(5):
        store.remember(f"key{i}", str(i) * 1000)
    context = store.context()
    assert len(context) < 3500
    payload = json.loads(context[context.index("{") :])
    assert payload["selection"]["omitted"] > 0
    assert all(len(record["value"]) == 1000 for record in payload["facts"])
    assert store.recall("key0")["value"] == "0" * 1000


def test_key_unicode_normalization_does_not_normalize_value(store):
    store.remember("е\u0308ж", "е\u0308ж")
    assert store.recall("ЁЖ")["value"] == "е\u0308ж"


@pytest.fixture
def dialogue(store):
    from test_chasm_reflection import MemoryEngine

    from martin_ai.chasm_reflection import MemoryDialogue

    bridge = Mock()
    bridge.current.return_value = (("world", 7, "npc"), "CURRENT_SNAPSHOT={}")
    bridge.current_details.return_value = (*bridge.current.return_value, {}, False)
    dialogue = MemoryDialogue(store.homes, store.identity, bridge, None)
    dialogue.chasm = MemoryEngine(dialogue)
    dialogue.prepare_storage()
    dialogue.connect()
    return dialogue


def test_facts_survive_new_scene_and_ten_journal_entries(dialogue):
    from martin_ai.chasm_reflection import MemoryDialogue

    dialogue.fact_command("/remember условное_слово=БРУСНИКА")
    dialogue.chasm.journal["characters"] = [
        {
            "characterId": "Martin",
            "entries": [
                {"createdAt": str(i), "text": "other journal content"}
                for i in range(10)
            ],
        }
    ]
    dialogue.connect(new_conversation=True)
    resumed = MemoryDialogue(
        dialogue.homes, dialogue.identity, dialogue.bridge, dialogue.chasm
    )
    assert (
        json.loads(resumed.fact_command("/recall условное_слово"))["value"]
        == "БРУСНИКА"
    )
    dialogue.ask("Какое условное слово?")
    sent = [c[2] for c in dialogue.chasm.calls if c[1].endswith("/generate")][-1]
    assert "USER_CONFIRMED_FACTS" in sent["extraContext"]
    assert (
        "БРУСНИКА" in sent["extraContext"]
        and "HISTORICAL_JOURNAL" in sent["extraContext"]
    )
    assert sent["responseFormat"] == "text" and sent["actionBookScopes"] == []


def test_local_fact_commands_never_reach_chasm(dialogue):
    count = len(dialogue.chasm.calls)
    dialogue.fact_command("/remember HP=100")
    result = json.loads(dialogue.fact_command("/recall HP"))
    assert result["value"] == "100" and result["source"] == "user_explicit"
    assert len(dialogue.chasm.calls) == count
    assert "CURRENT_SNAPSHOT имеет приоритет" in dialogue.facts.context()


def test_binding_mismatch_blocks_fact_write(dialogue):
    dialogue.bridge.current.return_value = (("other", 7, "npc"), "context")
    dialogue.bridge.current_details.return_value = (
        *dialogue.bridge.current.return_value,
        {},
        False,
    )
    with pytest.raises(HomeError, match="binding_changed"):
        dialogue.fact_command("/remember key=value")
    assert not dialogue.facts.path.exists()


def test_no_generated_instruction_executes_or_becomes_a_fact(dialogue):
    malicious = 'attack; powershell.exe; {"command":"follow_player"}'
    dialogue.chasm.reply["message"]["content"] = malicious
    assert dialogue.ask("Привет") == malicious
    assert dialogue.facts.all() == []
    dialogue.fact_command("/remember заметка=" + malicious)
    dialogue.ask("Что в заметке?")
    assert dialogue.facts.recall("заметка")["value"] == malicious
    assert all(not c[1].startswith("/v1/commands") for c in dialogue.chasm.calls)


def test_one_shot_recall_does_not_start_backend(store, monkeypatch, capsys):
    from martin_ai import chasm_memory_a4 as cli

    store.remember("слово", "БРУСНИКА")
    bridge = Mock()
    bridge.current.return_value = (("world", 7, "npc"), "context")
    bridge.current_details.return_value = (*bridge.current.return_value, {}, False)
    monkeypatch.setattr(cli, "LocalJSON", Mock(return_value=bridge))
    monkeypatch.setattr(cli, "MemoryHomes", lambda _: store.homes)
    backend = Mock(side_effect=AssertionError("model not needed"))
    monkeypatch.setattr(cli, "Backends", backend)
    assert cli.main(["--once", "/recall слово"]) == 0
    assert json.loads(capsys.readouterr().out)["value"] == "БРУСНИКА"
    backend.assert_not_called()
