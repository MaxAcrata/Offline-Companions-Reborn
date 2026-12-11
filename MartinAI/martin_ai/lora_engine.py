"""Opt-in offline engine: Qwen3.5-4B (local base) + the Martin PEFT LoRA adapter.

The profile is *read-only*: the base weights and the adapter are opened, never
modified, copied or downloaded. Everything here is a preflight plus a loader:

* :func:`inspect` checks the files that must exist, the adapter metadata and the
  Python runtime, and returns a single actionable blocker instead of guessing;
* :func:`load_engine` loads base + adapter through PEFT ``inference_mode`` and
  proves the adapter is really attached (LoRA layers must be present) — a reply
  from the bare base model is never accepted as "LoRA works";
* :func:`smoke` runs one short synthetic generation in a child process, so a
  model that cannot fit in memory cannot take the GUI down with it.

No network access, no automatic download, no cloud fallback, no sampling
surprises: greedy decoding only.
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .state_policy import HomeError

ENGINE_MODE = "lora"
PROFILE_LABEL = "Qwen3.5-4B + Martin LoRA"

#: Verified read-only runtime locations (overridable per machine, never guessed).
DEFAULT_BASE_DIR = Path(r"D:\Projects\Martin-Model-Training\models\Qwen3.5-4B-BF16")
DEFAULT_ADAPTER_DIR = Path(
    r"D:\Projects\Martin-Model-Training\outputs\bf16-lora-correction-01"
    r"\20261206-180502-da98444f\adapter"
)
ENV_BASE_DIR = "MARTIN_LORA_BASE_DIR"
ENV_ADAPTER_DIR = "MARTIN_LORA_ADAPTER_DIR"

EXPECTED_BASE_MODEL = "Qwen/Qwen3.5-4B"
EXPECTED_PEFT_TYPE = "LORA"
EXPECTED_TASK_TYPE = "CAUSAL_LM"
EXPECTED_RANK = 8
EXPECTED_ALPHA = 16
EXPECTED_ADAPTER_FILE = "adapter_model.safetensors"
ADAPTER_CONFIG_FILE = "adapter_config.json"
#: One of these must exist for the base directory to be a usable local model.
BASE_WEIGHT_SUFFIXES = (".safetensors", ".bin")
BASE_REQUIRED_FILES = ("config.json",)

SMOKE_PROMPT = "Ответь одним словом: готово"
SMOKE_MAX_TOKENS = 16
GENERATION_MAX_TOKENS = 320
SMOKE_TIMEOUT_S = 900


@dataclass(frozen=True)
class Profile:
    """Where the offline engine reads its weights from."""

    base_dir: Path = DEFAULT_BASE_DIR
    adapter_dir: Path = DEFAULT_ADAPTER_DIR

    def describe(self) -> str:
        return f"база: {self.base_dir} · адаптер: {self.adapter_dir}"


def default_profile() -> Profile:
    """Configured profile: documented defaults, optionally overridden by env."""
    import os

    base = os.environ.get(ENV_BASE_DIR, "").strip()
    adapter = os.environ.get(ENV_ADAPTER_DIR, "").strip()
    return Profile(
        base_dir=Path(base) if base else DEFAULT_BASE_DIR,
        adapter_dir=Path(adapter) if adapter else DEFAULT_ADAPTER_DIR,
    )


@dataclass(frozen=True)
class Preflight:
    """Result of a read-only compatibility check; never raises for a bad profile."""

    profile: Profile
    ok: bool
    code: str | None = None
    detail: str = ""
    base_files: dict[str, bool] = field(default_factory=dict)
    adapter_files: dict[str, bool] = field(default_factory=dict)
    adapter: dict[str, Any] = field(default_factory=dict)
    dependencies: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "detail": self.detail,
            "label": PROFILE_LABEL,
            "base_dir": str(self.profile.base_dir),
            "adapter_dir": str(self.profile.adapter_dir),
            "base_files": dict(self.base_files),
            "adapter_files": dict(self.adapter_files),
            "adapter": dict(self.adapter),
            "dependencies": dict(self.dependencies),
        }


def read_adapter_config(adapter_dir: Path) -> dict[str, Any]:
    """Strict, minimal JSON read of ``adapter_config.json`` (metadata only)."""
    path = Path(adapter_dir) / ADAPTER_CONFIG_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise HomeError("lora_adapter_missing") from None
    except ValueError:
        raise HomeError("lora_adapter_config_invalid") from None
    if not isinstance(data, dict):
        raise HomeError("lora_adapter_config_invalid")
    return data


def _peft_type(config: dict[str, Any]) -> str:
    value = config.get("peft_type")
    return str(getattr(value, "value", value) or "").upper()


def validate_adapter_config(config: dict[str, Any]) -> dict[str, Any]:
    """Prove the directory is a PEFT LoRA adapter for the expected base."""
    if _peft_type(config) != EXPECTED_PEFT_TYPE:
        raise HomeError("lora_adapter_config_invalid")
    if str(config.get("task_type", "")).upper() != EXPECTED_TASK_TYPE:
        raise HomeError("lora_adapter_config_invalid")
    if config.get("r") != EXPECTED_RANK or config.get("lora_alpha") != EXPECTED_ALPHA:
        raise HomeError("lora_adapter_config_invalid")
    base = str(config.get("base_model_name_or_path") or "")
    if base.rstrip("/").lower() != EXPECTED_BASE_MODEL.lower():
        raise HomeError("lora_adapter_base_mismatch")
    return {
        "peft_type": EXPECTED_PEFT_TYPE,
        "task_type": EXPECTED_TASK_TYPE,
        "base_model": EXPECTED_BASE_MODEL,
        "rank": EXPECTED_RANK,
        "alpha": EXPECTED_ALPHA,
        "inference_mode": bool(config.get("inference_mode", False)),
    }


def inspect(
    profile: Profile | None = None,
    *,
    find_spec: Any = None,
) -> Preflight:
    """Check base files, adapter files/metadata and the Python runtime, in order."""
    profile = profile or default_profile()
    base_files = {
        name: (profile.base_dir / name).is_file() for name in BASE_REQUIRED_FILES
    }
    base_files["weights"] = any(
        _has_suffix(profile.base_dir, suffix) for suffix in BASE_WEIGHT_SUFFIXES
    )
    adapter_weight = profile.adapter_dir / EXPECTED_ADAPTER_FILE
    adapter_files = {
        ADAPTER_CONFIG_FILE: (profile.adapter_dir / ADAPTER_CONFIG_FILE).is_file(),
        EXPECTED_ADAPTER_FILE: adapter_weight.is_file()
        and adapter_weight.stat().st_size > 0,
    }
    adapter: dict[str, Any] = {}
    blocker: str | None = None
    detail = ""

    if not profile.base_dir.is_dir():
        blocker, detail = "lora_base_missing", str(profile.base_dir)
    elif not all(base_files.values()):
        blocker = "lora_base_incomplete"
        detail = "нет файлов: " + ", ".join(
            name for name, present in base_files.items() if not present
        )
    elif not profile.adapter_dir.is_dir():
        blocker, detail = "lora_adapter_missing", str(profile.adapter_dir)
    elif not all(adapter_files.values()):
        blocker = "lora_adapter_incomplete"
        detail = "нет файлов: " + ", ".join(
            name for name, present in adapter_files.items() if not present
        )
    else:
        try:
            adapter = validate_adapter_config(read_adapter_config(profile.adapter_dir))
        except HomeError as error:
            blocker, detail = str(error), str(profile.adapter_dir)

    dependencies = _dependencies(find_spec)
    if blocker is None and not all(dependencies.values()):
        blocker = "lora_runtime_missing"
        detail = "нет модулей: " + ", ".join(
            name for name, present in dependencies.items() if not present
        )
    return Preflight(
        profile=profile,
        ok=blocker is None,
        code=blocker,
        detail=detail,
        base_files=base_files,
        adapter_files=adapter_files,
        adapter=adapter,
        dependencies=dependencies,
    )


def _has_suffix(directory: Path, suffix: str) -> bool:
    try:
        return any(
            item.is_file() and item.suffix.lower() == suffix
            for item in directory.iterdir()
        )
    except OSError:
        return False


def _dependencies(find_spec: Any = None) -> dict[str, bool]:
    if find_spec is None:
        from importlib.util import find_spec as resolved

        find_spec = resolved
    result = {}
    for name in ("torch", "transformers", "peft"):
        try:
            result[name] = find_spec(name) is not None
        except (ImportError, ValueError):  # pragma: no cover - broken environment
            result[name] = False
    return result


# -- runtime ---------------------------------------------------------------
class LoraRuntime:
    """Loaded base + adapter. One instance owns the model; close() releases it."""

    def __init__(
        self, model: Any, tokenizer: Any, torch: Any, evidence: dict[str, Any]
    ):
        self.model, self.tokenizer, self._torch = model, tokenizer, torch
        self.evidence = dict(evidence)

    def __enter__(self) -> LoraRuntime:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.model = None
        self.tokenizer = None

    def chat(
        self, messages: list[dict[str, str]], max_tokens: int = GENERATION_MAX_TOKENS
    ) -> str:
        """Greedy generation from the adapted model; empty output is an error."""
        if self.model is None or self.tokenizer is None:
            raise HomeError("lora_runtime_failed")
        prompt = self._render(messages)
        encoded = self.tokenizer(prompt, return_tensors="pt")
        encoded = {key: value.to(self.model.device) for key, value in encoded.items()}
        with self._torch.inference_mode():
            output = self.model.generate(
                **encoded,
                max_new_tokens=max_tokens,
                do_sample=False,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        generated = output[0][encoded["input_ids"].shape[-1] :]
        text = self.tokenizer.decode(generated, skip_special_tokens=True).strip()
        if not text or "<think>" in text or "</think>" in text:
            raise HomeError("lora_generation_empty")
        return text

    def _render(self, messages: list[dict[str, str]]) -> str:
        try:
            return self.tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=False,
            )
        except (AttributeError, ValueError):  # pragma: no cover - template-less base
            return (
                "\n".join(f"{item['role']}: {item['content']}" for item in messages)
                + "\n"
            )

    def count_tokens(self, messages: list[dict[str, str]]) -> int:
        """Exact rendered-prompt size: the profile ships its own tokenizer."""
        if self.model is None or self.tokenizer is None:
            raise HomeError("lora_runtime_failed")
        encoded = self.tokenizer(self._render(messages))
        tokens = encoded.get("input_ids")
        return len(tokens) if isinstance(tokens, list) else -1


def adapter_evidence(model: Any, profile: Profile) -> dict[str, Any]:
    """Proof that the LoRA adapter is attached — not merely that the base answers."""
    lora_layers = sum(
        1
        for module in model.modules()
        if "default" in getattr(module, "lora_A", {})
        and "default" in getattr(module, "lora_B", {})
    )
    if lora_layers <= 0:
        raise HomeError("lora_adapter_not_applied")
    configs = getattr(model, "peft_config", None) or {}
    config = next(iter(configs.values()), None) if hasattr(configs, "values") else None
    peft_type = getattr(config, "peft_type", None)
    return {
        "adapter_loaded": True,
        "lora_modules": lora_layers,
        "peft_type": str(getattr(peft_type, "value", peft_type) or EXPECTED_PEFT_TYPE),
        "rank": int(getattr(config, "r", EXPECTED_RANK) or EXPECTED_RANK),
        "alpha": int(getattr(config, "lora_alpha", EXPECTED_ALPHA) or EXPECTED_ALPHA),
        "base_model": EXPECTED_BASE_MODEL,
        "base_dir": str(profile.base_dir),
        "adapter_dir": str(profile.adapter_dir),
    }


def load_engine(profile: Profile | None = None, *, loader: Any = None) -> LoraRuntime:
    """Load the offline engine; ``loader`` is the test seam for the real weight load."""
    profile = profile or default_profile()
    if loader is not None:
        return loader(profile)
    return HuggingFaceLoader()(profile)


class HuggingFaceLoader:
    """Offline PEFT loader: local files only, inference mode, no fallback."""

    def __call__(self, profile: Profile) -> LoraRuntime:
        check = inspect(profile)
        if not check.ok:
            raise HomeError(check.code or "lora_runtime_missing")
        try:
            import torch
            from peft import PeftModel
            from transformers import AutoModelForImageTextToText, AutoTokenizer
        except ImportError:  # pragma: no cover - depends on the GUI environment
            raise HomeError("lora_runtime_missing") from None
        try:
            tokenizer = AutoTokenizer.from_pretrained(  # nosec B615 - local dir only
                str(profile.base_dir), local_files_only=True
            )
            # The trained adapter targets the full model's language_model.layers.
            base = AutoModelForImageTextToText.from_pretrained(
                str(profile.base_dir), local_files_only=True, torch_dtype="auto"
            )  # nosec B615 - same local directory, no download path
            model = PeftModel.from_pretrained(
                base,
                str(profile.adapter_dir),
                is_trainable=False,
                local_files_only=True,
            )
            model.eval()
        except HomeError:
            raise
        except Exception:  # noqa: BLE001 - a broken adapter must not leak a traceback
            raise HomeError("lora_runtime_failed") from None
        evidence = adapter_evidence(model, profile)
        evidence["device"] = str(model.device)
        return LoraRuntime(model, tokenizer, torch, evidence)


# -- smoke test ------------------------------------------------------------
def run_smoke(profile: Profile | None = None, loader: Any = None) -> dict[str, Any]:
    """Load the engine and generate one short synthetic reply."""
    profile = profile or default_profile()
    with load_engine(profile, loader=loader) as runtime:
        reply = runtime.chat(
            [{"role": "user", "content": SMOKE_PROMPT}], max_tokens=SMOKE_MAX_TOKENS
        )
        if reply.strip().casefold().rstrip(".!") != "готово":
            raise HomeError("lora_smoke_unexpected_reply")
        return {
            "ok": True,
            "reply_chars": len(reply),
            **runtime.evidence,
        }


def smoke(
    profile: Profile | None = None,
    *,
    timeout: float = SMOKE_TIMEOUT_S,
    runner: Any = None,
) -> dict[str, Any]:
    """Run the smoke test in an owned child process (a crash or OOM stays there)."""
    if runner is not None:
        return runner(profile)
    from .voice_dialogue import PROJECT, child_environment, runtime_python

    profile = profile or default_profile()
    env = child_environment()
    env.update(
        {
            ENV_BASE_DIR: str(profile.base_dir),
            ENV_ADAPTER_DIR: str(profile.adapter_dir),
        }
    )
    command = [runtime_python(), "-u", "-m", "martin_ai.lora_engine", "--smoke"]
    try:
        completed = subprocess.run(  # nosec B603 - fixed argv, no shell
            command,
            cwd=PROJECT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = _last_json_object(completed.stdout)
    except subprocess.TimeoutExpired:
        raise HomeError("lora_smoke_timeout") from None
    except (OSError, subprocess.SubprocessError):
        raise HomeError("lora_runtime_failed") from None
    if payload is None or not isinstance(payload.get("ok"), bool):
        raise HomeError("lora_runtime_failed")
    if not payload["ok"]:
        raise HomeError(str(payload.get("code") or "lora_runtime_failed"))
    return payload


def _last_json_object(text: str) -> dict[str, Any] | None:
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--smoke", action="store_true", help="load base+adapter and generate"
    )
    parser.add_argument("--inspect", action="store_true", help="preflight only")
    args = parser.parse_args(argv)
    if args.inspect:
        print(json.dumps(inspect().to_dict(), ensure_ascii=True))
        return 0
    if not args.smoke:
        parser.print_help()
        return 2
    try:
        payload = run_smoke()
    except HomeError as error:
        print(json.dumps({"ok": False, "code": str(error)}, ensure_ascii=True))
        return 1
    except (OSError, ValueError, RuntimeError, MemoryError):
        print(
            json.dumps({"ok": False, "code": "lora_runtime_failed"}, ensure_ascii=True)
        )
        return 1
    print(json.dumps(payload, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
