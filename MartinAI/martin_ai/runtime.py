"""Owned local llama-server process plus the chat engine used for one turn."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import socket
import subprocess  # nosec B404
import time
import uuid
import zipfile
from pathlib import Path

from . import chat_engine
from .state_policy import HomeError, no_links, read_json
from .state_store import STATE_NAME, home_lock

LEGACY_TOOLS = Path(
    "D:/Projects/Offline-Companions-Reborn/TASK CHASM-BRIDGE-01/MartinAI/.runtime-tools"
)
CONTEXT_SIZE = 4096
MAX_OUTPUT_TOKENS = 384
SAFETY_MARGIN = 64
START_TIMEOUT_S = 180
# Magnitude runs outside this project; only its OpenAI-shaped loopback surface
# is used, so no Magnitude process is ever started or owned here.
MAGNITUDE_PORT = 10100
MAGNITUDE_PREFIX = "/inference"
MAGNITUDE_MODEL_ENV = "MARTIN_MAGNITUDE_MODEL"


def digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def default_tools(project: Path) -> Path:
    for candidate in (project / ".runtime-tools", LEGACY_TOOLS):
        if candidate.is_dir():
            return candidate
    return project / ".runtime-tools"


def verify_assets(project: Path, tools: Path):
    """Validate the pinned model and llama.cpp modules against the manifest."""
    assets = read_json(project / "runtime-assets.json")
    llama = tools / "llama-b12110-cuda12.4/llama-server.exe"
    model = tools / "Qwen3.5-4B-Q4_K_M.gguf"
    entries = {item["name"]: item for item in assets["assets"]}
    expected_model = entries.get(model.name)
    if expected_model is None or digest(model) != expected_model["sha256"]:
        raise HomeError("model_hash_mismatch")
    expected = {}
    for name in (
        "llama-b12110-bin-win-cuda-12.4-x64.zip",
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
    ):
        archive = tools / name
        entry = entries.get(name)
        if entry is None or digest(archive) != entry["sha256"]:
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
    return llama, model


def child_environment():
    env = {
        key: os.environ[key]
        for key in ("SystemRoot", "WINDIR", "COMSPEC")
        if key in os.environ
    }
    env["PATH"] = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32")
    env["NO_PROXY"] = "127.0.0.1,localhost,::1"
    return env


class WindowsJob:
    """OS releases the entire owned process tree even if this process dies."""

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


class Engine:
    """One local/cloud engine selected for this process; one reply per call."""

    def __init__(self, project, *, llm_port=5002, gpu_layers=99, tools=None):
        if type(llm_port) is not int or not 1024 <= llm_port <= 65535:
            raise HomeError("invalid_backend_options")
        if type(gpu_layers) is not int or not 0 <= gpu_layers <= 999:
            raise HomeError("invalid_backend_options")
        self.project = Path(project)
        self.llm_port = llm_port
        self.gpu_layers = gpu_layers
        self.tools = Path(tools) if tools is not None else default_tools(self.project)
        from .engine_settings import load

        self.mode = load(self.project)["mode"]
        self.on_notice = None
        self._lora = None
        self._magnitude_model = None
        #: Set while a started engine may be used for a turn. A refused start
        #: keeps the session alive for local commands and Bridge facts, and every
        #: chat turn then fails with the startup code instead of a transport error.
        self.ready = False
        self.start_error = None

    @property
    def cloud(self) -> bool:
        return self.mode == "openai"

    @property
    def magnitude(self) -> bool:
        return self.mode == "magnitude"

    @property
    def lora(self) -> bool:
        return self.mode == "lora"

    @contextlib.contextmanager
    def run(self):
        with contextlib.ExitStack() as stack:
            try:
                stack.enter_context(self._active())
            except HomeError as error:
                self.start_error = str(error)
                raise
            except FileNotFoundError:
                self.start_error = "backend_asset_missing"
                raise HomeError(self.start_error) from None
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                subprocess.SubprocessError,
                zipfile.BadZipFile,
            ):
                self.start_error = "backend_start_failed"
                raise HomeError(self.start_error) from None
            self.ready = True
            self.start_error = None
            try:
                yield
            finally:
                self.ready = False

    def _active(self):
        if self.cloud:
            from .engine_settings import get_key

            get_key()  # Fail before the user types anything if the key is missing.
            return contextlib.nullcontext()
        if self.magnitude:
            self._magnitude_model = self._wait_magnitude()
            return contextlib.nullcontext()
        if self.lora:
            return self._run_lora()
        return self._run_local()

    @contextlib.contextmanager
    def _run_local(self):
        if os.name != "nt":
            raise HomeError("windows_launcher_required")
        (self.project / STATE_NAME).mkdir(parents=True, exist_ok=True)
        with home_lock(self.project / STATE_NAME / ".backend.lock"):
            llama, model = verify_assets(self.project, self.tools)
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", self.llm_port))
                except OSError as error:
                    if getattr(error, "winerror", None) == 10048:
                        raise HomeError("backend_port_in_use") from None
                    raise
            logs = self.project / STATE_NAME / "logs" / uuid.uuid4().hex
            logs.mkdir(parents=True)
            job = WindowsJob()
            child = None
            try:
                with (
                    (logs / "llama.stdout.log").open("xb") as out,
                    (logs / "llama.stderr.log").open("xb") as error,
                ):
                    child = subprocess.Popen(
                        [
                            str(llama),
                            "-m",
                            str(model),
                            "--host",
                            "127.0.0.1",
                            "--port",
                            str(self.llm_port),
                            "-c",
                            str(CONTEXT_SIZE),
                            "-ngl",
                            str(self.gpu_layers),
                            "--parallel",
                            "1",
                            "-n",
                            str(MAX_OUTPUT_TOKENS),
                            "--jinja",
                            "--reasoning",
                            "off",
                        ],
                        cwd=logs,
                        env=child_environment(),
                        stdin=subprocess.DEVNULL,
                        stdout=out,
                        stderr=error,
                        creationflags=subprocess.CREATE_NO_WINDOW | 0x4,
                    )  # nosec B603
                job.assign(child)
                self._wait(child)
                yield
            finally:
                job.close()
                if child is not None:
                    child.wait(timeout=15)

    @contextlib.contextmanager
    def _run_lora(self):
        """Base + adapter are loaded in this process; a refusal leaves no engine."""
        from .lora_engine import load_engine

        runtime = load_engine()
        self._lora = runtime
        try:
            yield
        finally:
            self._lora = None
            runtime.close()

    def _wait_magnitude(self):
        deadline = time.monotonic() + START_TIMEOUT_S
        requested = os.environ.get(MAGNITUDE_MODEL_ENV, "").strip()
        while time.monotonic() < deadline:
            try:
                connection = http.client.HTTPConnection(
                    "127.0.0.1", MAGNITUDE_PORT, timeout=2
                )
                try:
                    connection.request("GET", MAGNITUDE_PREFIX + "/v1/models")
                    response = connection.getresponse()
                    if response.status == 200:
                        raw = response.read(chat_engine.MAX_BYTES + 1)
                        if len(raw) > chat_engine.MAX_BYTES:
                            raise HomeError("magnitude_unavailable")
                        try:
                            rows = json.loads(raw)["data"]
                            if not isinstance(rows, list):
                                raise ValueError
                            models = {row["id"] for row in rows}
                            if any(
                                not isinstance(model, str) or not model
                                for model in models
                            ):
                                raise ValueError
                        except (ValueError, KeyError, TypeError):
                            raise HomeError("magnitude_unavailable") from None
                        if requested and requested in models:
                            return requested
                        if not requested and len(models) == 1:
                            return models.pop()
                        raise HomeError("magnitude_model_required")
                finally:
                    connection.close()
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.5)
        raise HomeError("magnitude_unavailable")

    def _wait(self, child):
        deadline = time.monotonic() + START_TIMEOUT_S
        connection = http.client.HTTPConnection("127.0.0.1", self.llm_port, timeout=2)
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise HomeError("backend_exited_see_private_logs")
            try:
                connection.request("GET", "/health")
                if connection.getresponse().status == 200:
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(0.5)
        raise HomeError("backend_start_timeout")

    def reply(self, messages, max_tokens=MAX_OUTPUT_TOKENS) -> str:
        if not self.ready:
            raise HomeError(self.start_error or "local_unavailable_no_retry")
        protected = (os.environ.get("MARTINBRIDGE_TOKEN", ""),)
        if self.cloud:
            from .engine_settings import get_key, load

            settings = load(self.project)
            if not settings["cloud_consent"]:
                raise HomeError("openai_payload_denied")
            key = get_key()
            return chat_engine.chat(
                messages,
                model=settings["model"],
                max_tokens=max_tokens,
                key=key,
                protected=(*protected, key),
            )
        if self.lora:
            if self._lora is None:
                raise HomeError("lora_runtime_failed")
            return self._lora.chat(messages, max_tokens=max_tokens)
        if self.magnitude:
            return chat_engine.chat(
                messages,
                model=self._magnitude_model,
                max_tokens=max_tokens,
                port=MAGNITUDE_PORT,
                route=MAGNITUDE_PREFIX + chat_engine.ROUTE,
                protected=protected,
            )
        return chat_engine.chat(
            messages,
            model=chat_engine.LOCAL_MODEL,
            max_tokens=max_tokens,
            port=self.llm_port,
            protected=protected,
        )

    @property
    def context_size(self) -> int:
        """Tokens the running model accepts, answer included."""
        return CONTEXT_SIZE

    @property
    def answer_reserve(self) -> int:
        """Output budget plus the template margin the server adds itself."""
        return MAX_OUTPUT_TOKENS + SAFETY_MARGIN

    def count_tokens(self, messages) -> int:
        """Rendered-prompt size: exact for the local server, estimated otherwise."""
        if not self.ready:
            # Sizing a prompt for an engine that never started would report a
            # budget failure instead of the real reason the chat is unavailable.
            raise HomeError(self.start_error or "local_unavailable_no_retry")
        if self.lora:
            # The profile ships its own tokenizer, so the size is exact here too.
            exact = self._lora.count_tokens(messages)
            if exact > 0:
                return exact
            return chat_engine.estimate_tokens(messages)
        if not self.cloud and not self.magnitude:
            exact = chat_engine.local_token_count(self.llm_port, messages)
            if exact > 0:
                return exact
            # Older builds without /apply-template: keep a conservative estimate.
        return chat_engine.estimate_tokens(messages)
