"""Finite latency statistics. Raw text/audio/credentials are never required."""

from __future__ import annotations

import math
import statistics


def summarize(values):
    samples = list(values)
    if any(
        type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in samples
    ):
        raise ValueError("invalid_latency_sample")
    if not samples:
        return {
            "n": 0,
            "median_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
        }
    ordered = sorted(samples)
    return {
        "n": len(samples),
        "median_ms": round(statistics.median(ordered), 3),
        # Nearest rank describes this sample, not a reliable tail SLA.
        "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 3)
        if len(ordered) >= 20
        else None,
        "min_ms": round(ordered[0], 3),
        "max_ms": round(ordered[-1], 3),
    }


def summarize_stages(samples):
    stages = {}
    for sample in samples:
        stage = sample["stage"]
        if stage not in stages:
            stages[stage] = {"ok": [], "errors": 0}
        if sample["outcome"] == "ok":
            stages[stage]["ok"].append(sample["elapsed_ms"])
        elif sample["outcome"] == "error":
            stages[stage]["errors"] += 1
        else:
            raise ValueError("invalid_sample_outcome")
    return {
        name: dict(summarize(data["ok"]), errors=data["errors"])
        for name, data in stages.items()
    }
