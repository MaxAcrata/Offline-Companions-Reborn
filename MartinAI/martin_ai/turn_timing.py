"""Bounded numeric dialogue timings; no text, credentials or extra requests."""

import math
import time

STAGES = frozenset(
    {
        "routing",
        "snapshot_registry_read",
        "snapshot_safety",
        "snapshot_context",
        "snapshot_scene",
        "checkpoint_before",
        "checkpoint_after",
        "registry_read",
        "pre_safety",
        "pre_scene",
        "pre_context",
        "pending_write",
        "generation",
        "post_safety",
        "post_scene",
        "post_context",
        "reply_write",
        "other",
    }
)


def valid_stage_metrics(value):
    def number(x):
        return type(x) in (int, float) and 0 <= x <= 3_600_000 and math.isfinite(x)

    return (
        isinstance(value, dict)
        and set(value) == {"source", "total_ms", "stages_ms"}
        and isinstance(value["source"], str)
        and value["source"] in {"model", "bridge"}
        and number(value["total_ms"])
        and isinstance(value["stages_ms"], dict)
        and set(value["stages_ms"]) <= STAGES
        and "other" in value["stages_ms"]
        and all(number(x) for x in value["stages_ms"].values())
        # Allow only the rounding error of the bounded set of stage values.
        and abs(sum(value["stages_ms"].values()) - value["total_ms"]) <= 1
    )


class StageTimer:
    def __init__(self, started=None, *, clock=None):
        self.clock = time.perf_counter if clock is None else clock
        self.started = self.clock() if started is None else started
        self.elapsed = {}

    def call(self, name, action, *args):
        if name not in STAGES - {"other"}:
            raise ValueError("invalid_timing_stage")
        started = self.clock()
        try:
            return action(*args)
        finally:
            self.elapsed[name] = self.elapsed.get(name, 0) + self.clock() - started

    def finish(self, source):
        total = self.clock() - self.started
        stages = {k: round(v * 1000, 1) for k, v in self.elapsed.items()}
        stages["other"] = round(max(0, total - sum(self.elapsed.values())) * 1000, 1)
        return {
            "source": source,
            "total_ms": round(total * 1000, 1),
            "stages_ms": stages,
        }
