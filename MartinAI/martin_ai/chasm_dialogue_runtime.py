"""Launch pinned local binaries with private environment and owned children."""

from __future__ import annotations

import contextlib
import hashlib
import os
import socket

# Fixed argv and verified local binaries; no shell.
import subprocess  # nosec B404
import time
import uuid
import zipfile
from pathlib import Path

from .chasm_memory_policy import HomeError, no_links, read_json
from .chasm_memory_store import home_lock
from .chasm_text import CHASM_SHA

MAGNITUDE_PORT = 10100
MAGNITUDE_ENDPOINT = f"http://127.0.0.1:{MAGNITUDE_PORT}/inference"


def digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_assets(project: Path, tools: Path, *, local=True):
    """Validate model/exe and executable llama modules against pinned ZIPs."""
    assets = read_json(project / "chasm/runtime-assets.json")
    if assets["chasm_commit"] != CHASM_SHA:
        raise HomeError("unreviewed_chasm_version")
    chasm = tools / "chasm-d740b974/chasm-desktop.exe"
    llama = tools / "llama-b12110-cuda12.4/llama-server.exe"
    model = tools / "Qwen3.5-4B-Q4_K_M.gguf"
    if digest(chasm) != assets["chasm_portable_exe_sha256"]:
        raise HomeError("chasm_hash_mismatch")
    if not local:
        return chasm.resolve(), None, None
    entries = {item["name"]: item for item in assets["assets"]}
    if digest(model) != entries[model.name]["sha256"]:
        raise HomeError("model_hash_mismatch")
    expected = {}
    for name in (
        "llama-b12110-bin-win-cuda-12.4-x64.zip",
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
    ):
        archive = tools / name
        if digest(archive) != entries[name]["sha256"]:
            raise HomeError("llama_archive_hash_mismatch")
        with zipfile.ZipFile(archive) as files:
            for item in files.infolist():
                basename = Path(item.filename).name.lower()
                if basename.endswith((".dll", ".exe")):
                    with files.open(item) as stream:
                        expected[basename] = hashlib.file_digest(
                            stream, "sha256"
                        ).hexdigest()
    no_links(llama.parent)
    for item in llama.parent.iterdir():
        if item.suffix.lower() in {".exe", ".dll"}:
            if expected.get(item.name.lower()) != digest(item):
                raise HomeError("llama_module_hash_mismatch")
    if expected.get(llama.name) != digest(llama):
        raise HomeError("llama_hash_mismatch")
    return chasm.resolve(), llama.resolve(), model.resolve()


def child_environment(home: Path, resource: Path, chasm_port: int, llm_port: int):
    # Inherit no cloud keys, proxies, Python hooks or CHASM overrides.
    env = {
        key: os.environ[key]
        for key in ("SystemRoot", "WINDIR", "COMSPEC")
        if key in os.environ
    }
    env["PATH"] = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32")
    for key, rel in {
        "CHASM_HOME": ".",
        "CHASM_DATA_ROOT": "data",
        "CHASM_SETTINGS": "chasm.settings.json",
        "CHASM_PROFILES_DIR": "profiles",
        "CHASM_BRIDGE_ROOT": "bridge",
        "CHASM_ENGINES_DIR": "engines",
        "CHASM_VOICES_DIR": "voices",
        "CHASM_EMBED_DIR": "embed-cache",
        "CHASM_LLM_MODELS_DIR": "models",
        "CHASM_WHISPER_MODELS_DIR": "models/stt",
        "HF_HOME": "hf",
        "HF_HUB_CACHE": "hf/hub",
        "WEBVIEW2_USER_DATA_FOLDER": "webview2",
        "APPDATA": "appdata",
        "LOCALAPPDATA": "localappdata",
        "TEMP": "tmp",
        "TMP": "tmp",
        "USERPROFILE": "user",
    }.items():
        env[key] = str(home / rel)
    for name in ("tmp", "user", "appdata", "localappdata"):
        (home / name).mkdir(exist_ok=True)
    env.update(
        CHASM_ROOT=str(resource),
        CHASM_FNV_BRIDGE="0",
        CHASM_LLM_ENDPOINT=f"http://127.0.0.1:{llm_port}",
        CHASM_BIND_ADDR=f"127.0.0.1:{chasm_port}",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_XET="1",
        NO_PROXY="127.0.0.1,localhost,::1",
    )
    return env


class WindowsJob:
    """OS releases the entire owned process tree even if the adapter dies."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("time1", ctypes.c_int64),
                ("time2", ctypes.c_int64),
                ("flags", wintypes.DWORD),
                ("min", ctypes.c_size_t),
                ("max", ctypes.c_size_t),
                ("count", wintypes.DWORD),
                ("affinity", ctypes.c_size_t),
                ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD),
            ]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class Limits(ctypes.Structure):
            _fields_ = [
                ("basic", Basic),
                ("io", IO),
                ("pm", ctypes.c_size_t),
                ("jm", ctypes.c_size_t),
                ("pp", ctypes.c_size_t),
                ("pj", ctypes.c_size_t),
            ]

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.resume = ctypes.WinDLL("ntdll").NtResumeProcess
        self.resume.argtypes = [wintypes.HANDLE]
        self.resume.restype = ctypes.c_long
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.api.CreateJobObjectW(None, None)
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.handle or not self.api.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise HomeError("job_creation_failed")

    def assign(self, child):
        if not self.api.AssignProcessToJobObject(self.handle, int(child._handle)):
            child.terminate()
            child.wait(timeout=10)
            raise HomeError("job_assignment_failed")

        if self.resume(int(child._handle)) != 0:
            raise HomeError("job_resume_failed")

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


class Backends:
    def __init__(
        self,
        project: Path,
        home: Path,
        tools: Path,
        chasm,
        llm_port=5001,
        gpu_layers=99,
    ):
        if (
            type(llm_port) is not int
            or not 1024 <= llm_port <= 65535
            or type(gpu_layers) is not int
            or not 0 <= gpu_layers <= 999
        ):
            raise HomeError("invalid_backend_options")
        self.project, self.home, self.tools = project, home, tools
        self.chasm, self.llm_port, self.gpu_layers = chasm, llm_port, gpu_layers
        self.on_notice = None

    @contextlib.contextmanager
    def run(self):
        if os.name != "nt":
            raise HomeError("windows_launcher_required")
        if self.chasm.port == self.llm_port:
            raise HomeError("ports_must_differ")
        with home_lock(self.home.parent / ".backend.lock"):
            from .engine_settings import get_key, load

            engine = load(self.project)
            cloud = engine["mode"] == "openai"
            magnitude = engine["mode"] == "magnitude"
            lora = engine["mode"] == "lora"
            api_key = get_key() if cloud else None
            chasm_exe, llama_exe, model = (
                verify_assets(self.project, self.tools, local=False)
                if cloud or magnitude or lora
                else verify_assets(self.project, self.tools)
            )
            tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
            listing = subprocess.run(
                [
                    str(tasklist),
                    "/FI",
                    "IMAGENAME eq chasm-desktop.exe",
                    "/FO",
                    "CSV",
                    "/NH",
                ],
                capture_output=True,
                check=True,
                timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )  # nosec B603
            if b'"chasm-desktop.exe"' in listing.stdout.lower():
                raise HomeError("another_chasm_running")
            ports = (
                (self.chasm.port,) if magnitude else (self.chasm.port, self.llm_port)
            )
            for port in ports:
                with socket.socket() as probe:
                    probe.bind(("127.0.0.1", port))
            env = child_environment(
                self.home, chasm_exe.parent, self.chasm.port, self.llm_port
            )
            if magnitude:
                env["CHASM_LLM_ENDPOINT"] = MAGNITUDE_ENDPOINT
            logs = self.home / "adapter/runs" / uuid.uuid4().hex
            logs.mkdir(parents=True)
            children = []
            job = WindowsJob()
            with contextlib.ExitStack() as stack:
                try:

                    def start(executable, args, label):
                        out = stack.enter_context(
                            (logs / (label + ".stdout.log")).open("xb")
                        )
                        err = stack.enter_context(
                            (logs / (label + ".stderr.log")).open("xb")
                        )
                        child = subprocess.Popen(
                            [str(executable), *args],
                            cwd=self.home,
                            env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=out,
                            stderr=err,
                            creationflags=subprocess.CREATE_NO_WINDOW | 0x4,
                        )  # nosec B603
                        children.append(child)
                        job.assign(child)
                        return child

                    if cloud:
                        from .openai_relay import OpenAIRelay

                        relay = stack.enter_context(
                            OpenAIRelay(
                                self.llm_port,
                                engine["model"],
                                api_key,
                                protected=(os.environ.get("MARTINBRIDGE_TOKEN", ""),),
                                on_error=self.on_notice,
                            )
                        )
                        env["CHASM_LLM_ENDPOINT"] = relay.endpoint
                    elif magnitude:
                        import http.client

                        deadline = time.monotonic() + 180
                        while True:
                            try:
                                conn = http.client.HTTPConnection(
                                    "127.0.0.1", MAGNITUDE_PORT, timeout=2
                                )
                                try:
                                    conn.request("GET", "/health")
                                    if conn.getresponse().status == 200:
                                        break
                                finally:
                                    conn.close()
                            except (OSError, http.client.HTTPException):
                                pass
                            if time.monotonic() >= deadline:
                                raise HomeError("magnitude_unavailable")
                            time.sleep(0.5)
                    elif lora:
                        # Offline HF base + PEFT adapter served as a loopback
                        # OpenAI-shaped endpoint; no GGUF, no download, no cloud.
                        from .lora_relay import build as build_lora_relay

                        relay = stack.enter_context(
                            build_lora_relay(self.llm_port, on_error=self.on_notice)
                        )
                        env["CHASM_LLM_ENDPOINT"] = relay.endpoint
                    else:
                        llama = start(
                            llama_exe,
                            [
                                "-m",
                                str(model),
                                "--host",
                                "127.0.0.1",
                                "--port",
                                str(self.llm_port),
                                "-c",
                                "4096",
                                "-ngl",
                                str(self.gpu_layers),
                                "--parallel",
                                "1",
                                "-n",
                                "384",
                                "--jinja",
                                "--reasoning",
                                "off",
                                "--chat-template-file",
                                str(self.project / "chasm/qwen35-chasm.jinja"),
                            ],
                            "llama",
                        )
                        from .chasm_dialogue_transport import LocalJSON

                        self.wait(
                            lambda: LocalJSON(self.llm_port, timeout=2).request(
                                "GET", "/health"
                            ),
                            llama,
                        )
                    server = start(chasm_exe, [], "chasm")
                    self.wait(lambda: self.chasm.ready(self.home), server)
                    yield
                finally:
                    # Close only this job and its owned process tree.
                    job.close()
                    for child in children:
                        child.wait(timeout=15)

    @staticmethod
    def wait(check, child):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise HomeError("backend_exited_see_private_logs")
            try:
                check()
                return
            except HomeError as error:
                if str(error) == "wrong_chasm_home":
                    raise
            time.sleep(0.5)
        raise HomeError("backend_start_timeout")
