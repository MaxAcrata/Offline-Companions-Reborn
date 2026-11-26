import hashlib
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from martin_ai import character_launcher as launch
from martin_ai.chasm_dialogue_transport import LocalJSON
from martin_ai.chasm_memory_policy import HomeError, Identity, read_json
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json, home_lock
from martin_ai.chasm_reflection import MemoryClient

TOKEN = "cd" * 32


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "chasm").mkdir(parents=True)
    return root


def cfg(tmp_path, text=None):
    path = tmp_path / "Martin.Bridge.cfg"
    path.write_text(
        text
        if text is not None
        else "[Http]\nHttpToken = " + TOKEN + "\nHttpPort = 8765\n",
        encoding="utf-8-sig",
    )
    return path


def test_token_and_port_read_without_bom_problem(tmp_path):
    assert launch.bridge_credentials(cfg(tmp_path)) == (TOKEN, 8765)


@pytest.mark.parametrize(
    "text",
    [
        "[Http]\nHttpToken = invalid",
        "[Http]\nHttpToken = " + TOKEN + "\nHttpToken = " + TOKEN,
        "[Http]\nHttpToken = " + TOKEN + "\nHttpPort = 1",
        "invalid " + TOKEN,
    ],
)
def test_cfg_errors_do_not_disclose_token(tmp_path, text):
    with pytest.raises(HomeError) as caught:
        launch.bridge_credentials(cfg(tmp_path, text))
    assert TOKEN not in str(caught.value)


def test_settings_have_no_token_and_are_persistent(project):
    first = launch.load_settings(project)
    assert launch.load_settings(project) == first
    path = project / launch.STATE_NAME / "launcher-settings.json"
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert not any("token" in k.lower() or "key" in k.lower() for k in first)
    first["start_voice"] = False
    atomic_json(path, first)
    assert launch.load_settings(project)["start_voice"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("HttpToken", TOKEN),
        ("schema_version", True),
        ("chasm_port", 80),
        ("start_voice", 1),
        ("voice_project", "relative"),
    ],
)
def test_bad_settings_retained(project, field, value):
    settings = launch.load_settings(project)
    settings[field] = value
    path = project / launch.STATE_NAME / "launcher-settings.json"
    atomic_json(path, settings)
    before = path.read_bytes()
    with pytest.raises(HomeError, match="settings"):
        launch.load_settings(project)
    assert path.read_bytes() == before


def test_permanent_home_does_not_reuse_control_A3(project):
    ident = Identity("world", "npc")
    old = MemoryHomes(project)
    old.initialize(ident)
    original = (old.base / ident.namespace / "adapter/registry.json").read_bytes()
    new = launch.PermanentHomes(project)
    new.initialize(ident)
    assert old.base != new.base
    assert new.base.parent == old.base.parent == project
    assert (
        old.base / ident.namespace / "adapter/registry.json"
    ).read_bytes() == original
    assert (
        old.inspect(ident)["conversation_id"] != new.inspect(ident)["conversation_id"]
    )


@pytest.fixture
def existing(project):
    homes = launch.PermanentHomes(project)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current.return_value = (("world", 8, "npc"), "context")
    from martin_ai.chasm_reflection import MemoryDialogue

    d = MemoryDialogue(homes, identity, bridge, MemoryClient(7342))
    state = {
        "schema_version": 1,
        "namespace": identity.namespace,
        "chat_id": "a3-" + identity.namespace + "-" + "a" * 32,
        "epoch": 7,
        "status": "ready",
        "turn_id": "",
    }
    atomic_json(d.path, state)
    return homes, identity, bridge, d


@pytest.mark.parametrize(
    "choice,expected",
    [("1", ["--continue-history"]), ("2", ["--new-conversation"]), ("3", None)],
)
def test_epoch_choice_is_explicit(existing, choice, expected):
    homes, identity, bridge, d = existing
    before = d.path.read_bytes()
    assert (
        launch.session_options(homes, identity, bridge, 7342, ask=lambda _: choice)
        == expected
    )
    assert d.path.read_bytes() == before


def test_pending_not_reset_without_explicit_new_choice(existing):
    homes, identity, bridge, d = existing
    state = d.load()
    state["status"] = "pending"
    atomic_json(d.path, state)
    assert (
        launch.session_options(homes, identity, bridge, 7342, ask=lambda _: "2") is None
    )
    assert d.load()["status"] == "pending"
    assert launch.session_options(homes, identity, bridge, 7342, ask=lambda _: "1") == [
        "--new-conversation"
    ]


def test_quarantined_scene_prompt_distinguishes_and_offers_archive(existing):
    homes, identity, bridge, d = existing
    state = d.load()
    state["status"] = "quarantined"
    atomic_json(d.path, state)
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return "1"

    assert launch.session_options(homes, identity, bridge, 7342, ask=ask) == [
        "--new-conversation"
    ]
    assert prompts and prompts[0].startswith("Ответ отклонён.")


def test_unknown_schema_not_reset(existing):
    homes, identity, bridge, d = existing
    state = read_json(d.path)
    state["schema_version"] = 9
    atomic_json(d.path, state)
    with pytest.raises(HomeError):
        launch.session_options(homes, identity, bridge, 7342, ask=lambda _: "1")
    assert read_json(d.path) == state


def test_voice_environment_uses_combat_modules_and_fresh_token(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "wrong-client")
    monkeypatch.setenv("PYTHONHOME", "wrong-runtime")
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "old")
    env = launch.voice_environment(tmp_path, TOKEN)
    assert env["MARTINBRIDGE_TOKEN"] == TOKEN and "PYTHONHOME" not in env
    assert env["PYTHONPATH"] == os.pathsep.join(
        [str(tmp_path / "MartinVoice"), str(tmp_path / "MartinAI")]
    )
    assert "wrong-client" not in env["PYTHONPATH"]


@pytest.fixture
def combat(project, tmp_path):
    voice = tmp_path / "combat"
    files = [
        voice / "MartinVoice/martin_voice/gui.py",
        voice / "MartinAI/martin_ai/client.py",
    ]
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# synthetic source", encoding="utf-8")
    atomic_json(voice / "MartinVoice/config.json", {"command_bridge_port": 8765})
    manifest = {
        "schema_version": 1,
        "combat_commit": "fixture",
        "sha256": {
            p.relative_to(voice).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files
        },
    }
    atomic_json(project / "chasm/A7_COMBAT_COMPAT.json", manifest)
    return voice


def test_modified_combat_code_refuses_launch(project, combat, monkeypatch):
    (combat / "MartinVoice/martin_voice/gui.py").write_text(
        "# changed", encoding="utf-8"
    )
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    with pytest.raises(HomeError, match="combat_version_changed"):
        launch.start_voice(project, dict(voice_project=str(combat)), TOKEN, 8765)
    popen.assert_not_called()


def test_extra_unpinned_source_refuses(project, combat):
    (combat / "MartinVoice/martin_voice/new.py").write_text("# extra")
    with pytest.raises(HomeError, match="combat_version_changed"):
        launch.verify_combat(project, combat)


def test_already_running_combat_does_not_start_second_gui(project, combat, monkeypatch):
    monkeypatch.setattr(launch, "voice_present", lambda _: True)
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    launch.start_voice(project, {"voice_project": str(combat)}, TOKEN, 8765)
    popen.assert_not_called()


def test_old_voice_gui_blocks_launch(project, combat, monkeypatch):
    monkeypatch.setattr(launch, "voice_present", lambda _: False)
    monkeypatch.setattr(launch, "any_voice_gui", lambda: True)
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    with pytest.raises(HomeError, match="another_voice"):
        launch.start_voice(project, {"voice_project": str(combat)}, TOKEN, 8765)
    popen.assert_not_called()


def test_main_passes_fresh_token_and_permanent_factory(project, combat, monkeypatch):
    settings = launch.load_settings(project)
    settings["voice_project"] = str(combat)
    atomic_json(project / launch.STATE_NAME / "launcher-settings.json", settings)
    monkeypatch.setattr(launch, "PROJECT", project)
    monkeypatch.setattr(launch, "bridge_credentials", lambda _: (TOKEN, 8765))
    monkeypatch.setenv("APPDATA", str(project))
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", "stale")
    bridge = Mock()
    bridge.current.return_value = (("world", 1, "npc"), "context")
    monkeypatch.setattr(launch, "LocalJSON", lambda *a: bridge)
    start = Mock()
    monkeypatch.setattr(launch, "start_voice", start)

    def run(options, *, homes_factory, on_ready, speech_factory):
        assert os.environ["MARTINBRIDGE_TOKEN"] == TOKEN
        assert callable(speech_factory)
        assert homes_factory is launch.PermanentHomes
        assert "--enable-journaling" in options
        on_ready()
        return 0

    monkeypatch.setattr(launch.chasm_memory_a4, "main", run)
    assert launch.main([]) == 0
    assert os.environ["MARTINBRIDGE_TOKEN"] == "stale"
    start.assert_called_once()


def test_second_launcher_does_not_start_voice_or_model(project, monkeypatch):
    monkeypatch.setattr(launch, "PROJECT", project)
    root = launch.state_root(project)
    run = Mock()
    monkeypatch.setattr(launch.chasm_memory_a4, "main", run)
    with home_lock(root / "launcher.lock"):
        assert launch.main([]) == 1
    run.assert_not_called()


def test_memory_client_never_gains_combat_commands():
    for client in (LocalJSON(8765, token=TOKEN), MemoryClient(7342)):
        assert not client._allowed("POST", "/v1/commands", {"command": "combat_melee"})


def test_root_bat_uses_module_without_token_or_downloads():
    path = Path(__file__).resolve().parents[2] / "Start-Ai-Character.bat"
    text = path.read_text(encoding="ascii").lower()
    assert "-m martin_ai.character_launcher" in text
    assert (
        "martinbridge_token" not in text
        and "pip install" not in text
        and "http" not in text
    )


def test_candidate_home_uses_versioned_card_and_isolated_base(project):
    from martin_ai.chasm_memory_store import card_character_version

    ident = Identity("world", "npc")
    accepted = launch.PermanentHomes(project)
    accepted.initialize(ident)
    accepted_registry = (
        accepted.base / ident.namespace / "adapter/registry.json"
    ).read_bytes()

    candidate = launch.CandidateHomes(project)
    registry = candidate.initialize(ident)
    home = candidate.base / ident.namespace
    png = home / "profiles" / ident.profile_id / "characters/Martin.png"
    # Candidate card identity: the launched home consumes version 2.0-persona-v1.
    assert card_character_version(png) == "2.0-persona-v1"
    assert (
        registry["card_initial_sha256"] == hashlib.sha256(png.read_bytes()).hexdigest()
    )
    assert registry["namespace"] == ident.namespace
    # Isolated from the accepted home, which stays intact.
    assert candidate.base != accepted.base
    assert candidate.base == project / (launch.STATE_NAME + "-candidate")
    assert (
        accepted.base / ident.namespace / "adapter/registry.json"
    ).read_bytes() == accepted_registry


def test_default_home_keeps_accepted_card_version(project):
    from martin_ai.chasm_memory_store import card_character_version

    ident = Identity("world", "npc")
    homes = launch.PermanentHomes(project)
    homes.initialize(ident)
    png = (
        homes.base
        / ident.namespace
        / "profiles"
        / ident.profile_id
        / "characters/Martin.png"
    )
    assert card_character_version(png) == "1"


def test_candidate_verification_rejects_default_card(project):
    ident = Identity("world", "npc")
    homes = launch.PermanentHomes(project)
    homes.initialize(ident)
    registry = homes.inspect(ident)
    with pytest.raises(HomeError, match="candidate_identity_mismatch"):
        launch.verify_candidate_identity(ident, registry, homes.base / ident.namespace)


def test_candidate_verification_rejects_tampered_card_hash(project):
    ident = Identity("world", "npc")
    homes = launch.CandidateHomes(project)
    homes.initialize(ident)
    path = homes.base / ident.namespace / "adapter/registry.json"
    registry = read_json(path)
    registry["card_initial_sha256"] = "0" * 64
    atomic_json(path, registry)
    with pytest.raises(HomeError, match="candidate_identity_mismatch"):
        homes.initialize(ident)


def test_main_uses_candidate_factory_when_selected(project, combat, monkeypatch):
    settings = launch.load_settings(project)
    settings["voice_project"] = str(combat)
    settings["start_voice"] = False
    atomic_json(project / launch.STATE_NAME / "launcher-settings.json", settings)
    monkeypatch.setattr(launch, "PROJECT", project)
    monkeypatch.setattr(launch, "bridge_credentials", lambda _: (TOKEN, 8765))
    monkeypatch.setenv("APPDATA", str(project))
    bridge = Mock()
    bridge.current.return_value = (("world", 1, "npc"), "context")
    monkeypatch.setattr(launch, "LocalJSON", lambda *a: bridge)

    def run(options, *, homes_factory, on_ready, speech_factory):
        assert homes_factory is launch.CandidateHomes
        return 0

    monkeypatch.setattr(launch.chasm_memory_a4, "main", run)
    assert launch.main(["--candidate", "--memory-only"]) == 0
