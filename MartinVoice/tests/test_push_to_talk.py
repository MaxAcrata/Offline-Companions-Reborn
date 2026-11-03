"""Тесты стейт-машины push-to-talk (без клавиатуры и микрофона)."""

from __future__ import annotations

import queue

from pynput.keyboard import Key, KeyCode

from martin_voice.push_to_talk import PTT_KEYS, PttController, PttState, key_to_name
from tests.conftest import FakeClock, FakeRecorder


def make_controller(
    recorder: FakeRecorder,
    clock: FakeClock,
    events: list,
    max_duration_s: float = 60.0,
    ptt_key: str = "ctrl_l",
) -> PttController:
    return PttController(
        recorder=recorder,
        ptt_key=ptt_key,
        max_duration_s=max_duration_s,
        on_event=lambda name, payload: events.append((name, payload)),
        clock=clock,
    )


def test_press_starts_recording_once(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    assert ctrl.state is PttState.RECORDING
    assert recorder.start_calls == 1


def test_key_repeat_does_not_restart(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    ctrl.on_key_down("ctrl_l")
    ctrl.on_key_down("ctrl_l")
    assert recorder.start_calls == 1


def test_release_stops_once(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    ctrl.on_key_up("ctrl_l")
    ctrl.on_key_up("ctrl_l")
    assert ctrl.state is PttState.IDLE
    assert recorder.stop_calls == 1
    stopped = [e for e in events if e[0] == "recording_stopped"]
    assert stopped == [
        ("recording_stopped", {"path": "take_1.wav", "duration_s": 0.0, "reason": "released"})
    ]


def test_quick_tap_saves_one_recording(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    ctrl.on_key_up("ctrl_l")
    assert (recorder.start_calls, recorder.stop_calls) == (1, 1)


def test_other_keys_ignored(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_r")
    ctrl.on_key_down("shift_l")
    ctrl.on_key_up("ctrl_r")
    assert recorder.start_calls == 0
    assert recorder.stop_calls == 0
    assert ctrl.state is PttState.IDLE


def test_max_duration_autostop_and_hold_guard(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events, max_duration_s=60.0)
    ctrl.on_key_down("ctrl_l")
    clock.advance(59.0)
    ctrl.tick()
    assert recorder.stop_calls == 0
    clock.advance(2.0)
    ctrl.tick()
    assert recorder.stop_calls == 1
    assert ctrl.state is PttState.IDLE
    # клавиша ещё удерживается: повторные down не стартуют новую запись
    ctrl.on_key_down("ctrl_l")
    ctrl.tick()
    assert recorder.start_calls == 1
    # а после отпускания новое удержание работает
    ctrl.on_key_up("ctrl_l")
    ctrl.on_key_down("ctrl_l")
    assert recorder.start_calls == 2


def test_start_failure_keeps_idle_and_reports(recorder: FakeRecorder, clock: FakeClock) -> None:
    recorder.fail_start = True
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    assert ctrl.state is PttState.IDLE
    assert ("error", {"message": "нет микрофона"}) in events
    ctrl.on_key_up("ctrl_l")
    assert recorder.stop_calls == 0


def test_shutdown_finalizes_recording(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    ctrl.on_key_down("ctrl_l")
    ctrl.shutdown()
    assert ctrl.state is PttState.IDLE
    assert recorder.stop_calls == 1
    stopped = [e for e in events if e[0] == "recording_stopped"]
    assert stopped[0][1]["reason"] == "shutdown"


def test_two_holds_two_recordings(recorder: FakeRecorder, clock: FakeClock) -> None:
    events: list = []
    ctrl = make_controller(recorder, clock, events)
    for _ in range(2):
        ctrl.on_key_down("ctrl_l")
        ctrl.on_key_up("ctrl_l")
    assert (recorder.start_calls, recorder.stop_calls) == (2, 2)


def test_key_to_name_distinguishes_sides() -> None:
    assert key_to_name(Key.ctrl_l) == "ctrl_l"
    assert key_to_name(Key.ctrl_r) == "ctrl_r"
    assert key_to_name(Key.shift_l) == "shift_l"
    assert key_to_name(Key.shift_r) == "shift_r"
    assert key_to_name(KeyCode.from_char("a")) is None
    assert key_to_name(KeyCode.from_vk(0x100)) is None


def test_key_to_name_shift_l_alias_maps_to_config_name() -> None:
    """Key.shift_l — alias Key.shift в pynput Windows; маппинг должен вернуть shift_l."""
    assert key_to_name(Key.shift) == "shift_l"  # alias
    assert key_to_name(Key.shift_l) == "shift_l"


def test_key_to_name_alt_gr_maps_to_alt_r() -> None:
    """Windows backend отдаёт Key.alt_gr для VK_RMENU; маппинг должен вернуть alt_r."""
    assert key_to_name(Key.alt_gr) == "alt_r"
    assert key_to_name(Key.alt_r) == "alt_r"


def test_all_ptt_keys_round_trip() -> None:
    """Каждая заявленная PTT-клавиша корректно проходит цепочку key_to_name → on_key_down."""
    from martin_voice.push_to_talk import make_handlers

    for config_name in PTT_KEYS:
        events: queue.Queue = queue.Queue()
        on_press, _ = make_handlers(events)
        on_press(PTT_KEYS[config_name])
        kind, name = events.get_nowait()
        assert kind == "down"
        assert name == config_name

        recorder = FakeRecorder()
        clock = FakeClock()
        ctrl = make_controller(recorder, clock, [], ptt_key=config_name)
        ctrl.on_key_down(name)
        assert recorder.start_calls == 1, f"PTT key {config_name!r} не запустил запись"


def test_handlers_enqueue_events_only() -> None:
    from martin_voice.push_to_talk import make_handlers

    events: queue.Queue = queue.Queue()
    on_press, on_release = make_handlers(events)
    on_press(Key.ctrl_l)
    on_press(Key.ctrl_l)  # автоповтор тоже попадает в очередь
    on_release(Key.ctrl_l)
    on_press(KeyCode.from_char("a"))  # посторонние клавиши не попадают
    assert events.get_nowait() == ("down", "ctrl_l")
    assert events.get_nowait() == ("down", "ctrl_l")
    assert events.get_nowait() == ("up", "ctrl_l")
    assert events.empty()
