"""A14 stage attribution and privacy without game, model or wall-clock sleeps."""

import copy
import json
from unittest.mock import Mock

import pytest
from test_factual_a133 import session as session
from test_panel_a132 import panel

from martin_ai import chasm_dialogue
from martin_ai.turn_timing import StageTimer, valid_stage_metrics
from martin_ai.voice_dialogue import accept_memory_event


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_timer_attributes_repeated_calls_and_unmeasured_time():
    clock = Clock()
    timer = StageTimer(clock=clock)

    def action(seconds):
        clock.now += seconds
        return "private text stays local"

    assert timer.call("pre_context", action, 0.02) == "private text stays local"
    timer.call("pre_context", action, 0.03)
    clock.now += 0.01
    metrics = timer.finish("model")
    assert metrics == dict(
        source="model", total_ms=60.0, stages_ms=dict(pre_context=50.0, other=10.0)
    )
    assert valid_stage_metrics(metrics)
    assert "private text" not in json.dumps(metrics)


def test_timer_records_failure_without_error_content_or_retry():
    clock = Clock()
    timer = StageTimer(clock=clock)

    def fail():
        clock.now += 0.1
        raise RuntimeError("private credential")

    with pytest.raises(RuntimeError):
        timer.call("pre_safety", fail)
    assert timer.finish("model")["stages_ms"]["pre_safety"] == 100
    assert "credential" not in json.dumps(timer.finish("model"))


@pytest.mark.parametrize("bad", [True, -1, float("inf"), float("nan"), "private", {}])
def test_transport_rejects_bad_stage_numbers(bad):
    metrics = dict(source="model", total_ms=5, stages_ms=dict(other=bad))
    assert not accept_memory_event(dict(kind="turn_stage_metrics", value=metrics))


def test_transport_rejects_unknown_fields_stages_and_inconsistent_sum():
    valid = dict(source="model", total_ms=5, stages_ms=dict(other=5))
    assert accept_memory_event(dict(kind="turn_stage_metrics", value=valid))
    for change in (
        dict(secret="private"),
        dict(stages_ms=dict(path=5, other=0)),
        dict(stages_ms=dict(other=0)),
    ):
        invalid = copy.deepcopy(valid)
        invalid.update(change)
        assert not accept_memory_event(dict(kind="turn_stage_metrics", value=invalid))


@pytest.mark.parametrize(
    "text,source", [("как дела", "model"), ("сколько у тебя здоровья", "bridge")]
)
def test_real_dialogue_emits_finite_stage_numbers_and_preserves_legacy_metrics(
    session, text, source
):
    dialogue, _ = session
    dialogue.ask(text)
    stages = dialogue.last_stage_metrics
    assert valid_stage_metrics(stages)
    assert stages["source"] == source
    assert set(dialogue.last_turn_metrics) == {"source", "total_ms", "generation_ms"}
    assert text not in json.dumps(stages, ensure_ascii=False)
    if source == "bridge":
        assert "generation" not in stages["stages_ms"]
        assert "checkpoint_before" not in stages["stages_ms"]
    else:
        assert {"checkpoint_before", "checkpoint_after", "generation"} <= stages[
            "stages_ms"
        ].keys()


def test_checkpoint_cost_is_attributed_without_double_counting(session, monkeypatch):
    dialogue, _ = session
    clock = Clock()
    monkeypatch.setattr(chasm_dialogue.time, "perf_counter", clock)
    original = dialogue.checkpoint.capture

    def capture():
        clock.now += 0.1
        return original()

    dialogue.checkpoint.capture = Mock(side_effect=capture)
    dialogue.ask("как дела")
    metrics = dialogue.last_stage_metrics
    assert metrics["total_ms"] == 200
    assert metrics["stages_ms"]["checkpoint_before"] == 100
    assert metrics["stages_ms"]["checkpoint_after"] == 100
    assert sum(metrics["stages_ms"].values()) == 200
    assert dialogue.checkpoint.capture.call_count == 2


def test_gui_displays_only_numeric_stage_event():
    p = panel()
    metrics = dict(source="model", total_ms=5, stages_ms=dict(other=5))
    p.handle(("memory", p.memory_generation), "turn_stage_metrics", metrics)
    p.write.assert_called_once()
    assert "stages_ms" in p.write.call_args.args[0]
