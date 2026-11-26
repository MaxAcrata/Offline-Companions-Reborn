"""A7 double-click entry: permanent read-only memory plus existing COMBAT Voice GUI."""

from __future__ import annotations

import argparse
import configparser
import ctypes
import hashlib
import os
import re
import subprocess  # nosec B404
import sys
import time
from ctypes import wintypes
from pathlib import Path

from . import chasm_memory_a4
from .chasm_dialogue_transport import LocalJSON
from .chasm_memory_policy import HomeError, Identity, bound, no_links, read_json
from .chasm_memory_store import (
    MemoryHomes,
    atomic_json,
    card_character_version,
    home_lock,
)
from .chasm_reflection import MemoryClient, MemoryDialogue, Reflection
from .errors import MartinAIError

PROJECT = Path(__file__).resolve().parents[1]
STATE_NAME = ".chasm-memory-a7"
# Opt-in persona-v1 candidate: prepared profile and the card version it carries.
CANDIDATE_PROFILE = "valheim-martin-persona-v1"
CANDIDATE_CARD_VERSION = "2.0-persona-v1"
COMBAT_ROOT = Path("D:/Projects/Ai-character-A13-runtime-v3")
TOOLS = Path(
    "D:/Projects/Offline-Companions-Reborn/TASK CHASM-BRIDGE-01/MartinAI/.runtime-tools"
)


class PermanentHomes(MemoryHomes):
    def __init__(self, project):
        super().__init__(project)
        self.base = self.project / STATE_NAME


def verify_candidate_identity(identity, registry, home):
    """Verify actual card/home/scene identity of a launched candidate home.

    Card: the embedded card is the persona-v1 candidate and is pinned by the
    registry hash.  Home: the registry identity fields match the launch
    identity.  Scene: the world/companion binding matches the same identity.
    """
    png = home / "profiles" / identity.profile_id / "characters/Martin.png"
    if (
        registry.get("namespace") != identity.namespace
        or registry.get("world_uid") != identity.world_uid
        or registry.get("companion_id") != identity.companion_id
        or registry.get("profile_id") != identity.profile_id
        or registry.get("card_initial_sha256")
        != hashlib.sha256(png.read_bytes()).hexdigest()
        or card_character_version(png) != CANDIDATE_CARD_VERSION
    ):
        raise HomeError("candidate_identity_mismatch")


class CandidateHomes(PermanentHomes):
    """Opt-in persona-v1 candidate homes, isolated from the accepted A7 home."""

    def __init__(self, project):
        super().__init__(project)
        self.base = self.project / (STATE_NAME + "-candidate")

    def initialize(self, identity, card=None):
        registry = super().initialize(identity, card=card, profile=CANDIDATE_PROFILE)
        verify_candidate_identity(identity, registry, self.base / identity.namespace)
        return registry


def state_root(project):
    path = bound(project / STATE_NAME, project)
    if path.exists():
        no_links(path)
    path.mkdir(exist_ok=True)
    return path


def default_settings():
    return {
        "schema_version": 1,
        "voice_project": str(COMBAT_ROOT),
        "tools_dir": str(TOOLS),
        "start_voice": True,
        "chasm_port": 7342,
        "llm_port": 5002,
        "gpu_layers": 99,
        "journaling_for_new_profiles": True,
    }


def selected_voice_project(project):
    """Read the selected pinned runtime without creating launcher defaults."""
    path = bound(project / STATE_NAME / "launcher-settings.json", project)
    data = read_json(path) if path.exists() else default_settings()
    value = data.get("voice_project")
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise HomeError("invalid_launcher_settings")
    return Path(value)


def load_settings(project):
    path = state_root(project) / "launcher-settings.json"
    data = read_json(path) if path.exists() else default_settings()
    if (
        set(data) != set(default_settings())
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
    ):
        raise HomeError("invalid_launcher_settings")
    if (
        type(data["start_voice"]) is not bool
        or type(data["journaling_for_new_profiles"]) is not bool
        or type(data["gpu_layers"]) is not int
        or not 0 <= data["gpu_layers"] <= 999
    ):
        raise HomeError("invalid_launcher_settings")
    for key in ("chasm_port", "llm_port"):
        if type(data[key]) is not int or not 1024 <= data[key] <= 65535:
            raise HomeError("invalid_launcher_settings")
    for key in ("voice_project", "tools_dir"):
        if not isinstance(data[key], str) or not Path(data[key]).is_absolute():
            raise HomeError("invalid_launcher_settings")
    if not path.exists():
        atomic_json(path, data)  # No token/credentials accepted in this schema.
    return data


def bridge_credentials(path):
    parser = configparser.ConfigParser(interpolation=None)
    try:
        if path.stat().st_size > 256 * 1024:
            raise ValueError
        with path.open(encoding="utf-8-sig") as stream:
            parser.read_file(stream)
        token = parser.get("Http", "HttpToken", fallback="").strip()
        port = parser.getint("Http", "HttpPort", fallback=8765)
        if re.fullmatch(r"[0-9a-fA-F]{64}", token) is None or not 1024 <= port <= 65535:
            raise ValueError
        return token, port
    except (OSError, UnicodeError, configparser.Error, ValueError):
        raise HomeError("invalid_bridge_cfg") from None


def verify_combat(project, voice_project):
    manifest = read_json(project / "chasm/A7_COMBAT_COMPAT.json")
    if (
        type(manifest.get("schema_version")) is not int
        or manifest.get("schema_version") != 1
        or not isinstance(manifest.get("sha256"), dict)
    ):
        raise HomeError("invalid_combat_manifest")
    if not manifest["sha256"]:
        raise HomeError("invalid_combat_manifest")
    actual = {
        p.relative_to(voice_project).as_posix()
        for folder in (
            voice_project / "MartinVoice/martin_voice",
            voice_project / "MartinAI/martin_ai",
        )
        for p in folder.rglob("*.py")
        if "__pycache__" not in p.parts
    }
    if set(manifest["sha256"]) != actual:
        raise HomeError("combat_version_changed")
    for relative, expected in manifest["sha256"].items():
        if (
            not isinstance(expected, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected) is None
        ):
            raise HomeError("invalid_combat_manifest")
        path = bound(voice_project / relative, voice_project)
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise HomeError("combat_version_changed")
    required = [
        voice_project / "MartinVoice/martin_voice/gui.py",
        voice_project / "MartinAI/martin_ai/client.py",
        voice_project / "MartinVoice/config.json",
    ]
    if not all(path.is_file() for path in required):
        raise HomeError("combat_files_missing")


def voice_present(directory):
    if os.name != "nt":
        raise HomeError("windows_required")
    key = os.path.normcase(str(directory.resolve())).encode("utf-8")
    name = "Local\\MartinVoiceGUI-" + hashlib.sha256(key).hexdigest()[:24]
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    api.OpenMutexW.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = api.OpenMutexW(0x00100000, False, name)
    if handle:
        api.CloseHandle(handle)
        return True
    if ctypes.get_last_error() not in (0, 2):
        raise HomeError("voice_guard_unavailable")
    return False


def any_voice_gui():
    shell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    script = (
        "$ErrorActionPreference='Stop'; "
        "@(Get-CimInstance Win32_Process "
        "-Filter \"Name='python.exe' OR Name='pythonw.exe'\" | "
        "Where-Object { "
        "$_.CommandLine -match '\\-m\\s+martin_voice\\.gui(\\s|$)' }).Count"
    )
    try:
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=10,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )  # nosec B603
        return int(result.stdout.strip()) > 0
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HomeError("voice_guard_unavailable") from None


def voice_environment(voice_project, token):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(
        PYTHONPATH=os.pathsep.join(
            [str(voice_project / "MartinVoice"), str(voice_project / "MartinAI")]
        ),
        PYTHONIOENCODING="utf-8",
        MARTINBRIDGE_TOKEN=token,
    )
    return env


def start_voice(project, settings, token, bridge_port):
    voice_project = Path(settings["voice_project"])
    verify_combat(project, voice_project)
    config = read_json(voice_project / "MartinVoice/config.json")
    if config.get("command_bridge_port", 8765) != bridge_port:
        raise HomeError("voice_bridge_port_mismatch")
    directory = voice_project / "MartinVoice"
    if voice_present(directory):
        print("COMBAT-VOICE уже открыта; второй GUI не запускается.")
        return
    if any_voice_gui():
        raise HomeError("another_voice_gui_open")
    logs = state_root(project)
    with (
        (logs / "voice.stdout.log").open("ab") as out,
        (logs / "voice.stderr.log").open("ab") as error,
    ):
        child = subprocess.Popen(
            [sys.executable, "-m", "martin_voice.gui"],
            cwd=directory,
            env=voice_environment(voice_project, token),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=error,
            creationflags=subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP,
        )  # nosec B603
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if voice_present(directory):
            print("COMBAT-VOICE открыта. ON и PTT включайте в её окне.")
            return
        if child.poll() is not None:
            raise HomeError("voice_launch_failed")
        time.sleep(0.1)
    # Do not kill a potentially opening GUI or its worker on a launch timeout.
    raise HomeError("voice_launch_unconfirmed")


def session_options(homes, identity, bridge, port, *, ask=input):
    dialogue = MemoryDialogue(homes, identity, bridge, MemoryClient(port))
    args = []
    if dialogue.path.exists():
        state = dialogue.load()
        current, _ = bridge.current()
        if state["status"] != "ready":
            prompt = (
                "Ответ отклонён. 1 — новая беседа с архивом, 2 — выход: "
                if state["status"] == "quarantined"
                else "Ответ не подтверждён. 1 — новая беседа с архивом, 2 — выход: "
            )
            choice = ask(prompt)
            if choice != "1":
                return None
            args.append("--new-conversation")
        elif state["epoch"] != current[1]:
            choice = ask("Новая сессия. 1 — продолжить, 2 — новая беседа, 3 — выход: ")
            if choice == "1":
                args.append("--continue-history")
            elif choice == "2":
                args.append("--new-conversation")
            else:
                return None
    receipt = Reflection(dialogue)
    if receipt.path.exists() and receipt.load()["status"] in {
        "requested",
        "running",
        "unknown",
    }:
        choice = ask(
            "Рефлексия не подтверждена. 1 — проверить статус, 2 — принять, 3 — выход: "
        )
        if choice == "2":
            args.append("--acknowledge-reflection")
        elif choice != "1":
            return None
    return args


ERRORS = {
    "invalid_bridge_cfg": "Проверьте Martin.Bridge.cfg профиля New.",
    "state_unavailable": "Войдите в мир New, подойдите к Martin и запустите снова.",
    "local_unavailable_no_retry": "Bridge недоступен. Запустите профиль New.",
    "combat_version_changed": "COMBAT-VOICE изменилась; нужна проверка совместимости.",
    "another_voice_gui_open": "Закройте другую MartinVoice GUI перед запуском A7.",
    "home_busy": "A7 уже запущен. Используйте открытое окно.",
    "invalid_launcher_settings": "Настройки A7 некорректны; файл не сброшен.",
}


def main(argv=None, *, events=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-only", action="store_true")
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument(
        "--candidate",
        action="store_true",
        help="opt-in persona-v1 candidate (isolated home, card 2.0-persona-v1)",
    )
    parser.add_argument(
        "--no-speech", action="store_true", help="A7-compatible text only"
    )
    args = parser.parse_args(argv)
    old_token = os.environ.get("MARTINBRIDGE_TOKEN")
    try:
        project = PROJECT
        root = state_root(project)
        with home_lock(root / "launcher.lock"):
            settings = load_settings(project)
            cfg = (
                Path(os.environ["APPDATA"]) / "r2modmanPlus-local/Valheim/profiles/New/"
                "BepInEx/config/Martin.Bridge.cfg"
            )
            token, port = bridge_credentials(cfg)
            os.environ["MARTINBRIDGE_TOKEN"] = (
                token  # Override a stale inherited value.
            )
            if len({port, settings["chasm_port"], settings["llm_port"]}) != 3:
                raise HomeError("ports_must_differ")
            if settings["start_voice"] and not args.memory_only:
                verify_combat(project, Path(settings["voice_project"]))
            bridge = LocalJSON(port, 2, token)
            stamp, _ = bridge.current()
            homes_factory = CandidateHomes if args.candidate else PermanentHomes
            homes = homes_factory(project)
            identity = Identity(stamp[0], stamp[2])
            if args.candidate:
                print("A7: candidate persona 2.0-persona-v1, isolated home.")
            if args.diagnose:
                print("A7: Bridge и привязка готовы; память read-only.")
                return 0
            is_new = not (homes.base / identity.namespace).exists()
            homes.initialize(identity)
            choices = session_options(homes, identity, bridge, settings["chasm_port"])
            if choices is None:
                return 0
            options = [
                "--bridge-port",
                str(port),
                "--chasm-port",
                str(settings["chasm_port"]),
                "--llm-port",
                str(settings["llm_port"]),
                "--gpu-layers",
                str(settings["gpu_layers"]),
                "--tools",
                settings["tools_dir"],
                *choices,
            ]
            if is_new and settings["journaling_for_new_profiles"]:
                options.append("--enable-journaling")
            print("A7: постоянная память. Данные A3/A6 не переносятся и не изменяются.")
            print(
                "Загружается модель для диалога."
                if args.memory_only
                else "Загружается модель. Затем откроется голосовая GUI."
            )
            hook = (
                (lambda: start_voice(project, settings, token, port))
                if settings["start_voice"] and not args.memory_only
                else None
            )
            speech_options = {}
            if events is not None:
                speech_options["events"] = events
            if not args.no_speech:
                from .dialogue_speech import for_dialogue

                if os.environ.get("MARTIN_A12_REMOTE_SPEECH") == "1":
                    from .remote_speech import for_dialogue

                speech_options["speech_factory"] = lambda dialogue: for_dialogue(
                    project,
                    Path(settings["voice_project"]),
                    dialogue,
                    **({"events": events} if events is not None else {}),
                )
            result = chasm_memory_a4.main(
                options, homes_factory=homes_factory, on_ready=hook, **speech_options
            )
            print("Память закрыта. Голосовую GUI выключите и закройте отдельно.")
            return result
    except (HomeError, MartinAIError) as error:
        code = error.code if isinstance(error, MartinAIError) else str(error)
        if events is not None:
            events("error", code)
        print("A7:", ERRORS.get(code, code), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        if events is not None:
            events("error", "local_runtime_error")
        print(
            "A7: ошибка локального запуска; проверьте файлы/права. Данные не сброшены.",
            file=sys.stderr,
        )
        return 1
    except (KeyboardInterrupt, EOFError):
        return 0
    finally:
        if old_token is None:
            os.environ.pop("MARTINBRIDGE_TOKEN", None)
        else:
            os.environ["MARTINBRIDGE_TOKEN"] = old_token


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
