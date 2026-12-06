"""MARTIN-PERCEPTION-AUDIO-01 Stage A — bounded shutdown, no zombie workers.

Observed 2026-11-29: after the panel was closed, the memory and voice child
processes stayed alive for ~1 hour holding the microphone, the global PTT
hook and the single-instance guard; PTT recordings appeared an hour after
the window disappeared. The next launch then ran a SECOND live audio session
on the same Bluetooth radio — the user heard game audio doubling/stuttering
and attributed it to the launcher filename, although both launchers execute
identical commands.

These tests cover the bounded guaranteed release:
- release_owned_child: EOF grace → owned-tree terminate → kill, idempotent
  and safe with test doubles that lack wait(timeout=...).
- LocalProcess.stop / UnifiedProcess.shutdown schedule the release
  independently of their (possibly blocked) reader threads.
- UnifiedProcess._write drains queued control frames (mic_off) before EOF.
- voice_worker.Worker.close bounds the mic-runtime join; main() force-exits
  via a watchdog if any cleanup step hangs, so the OS reclaims devices.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import unified_process, voice_dialogue
from martin_ai.unified_process import UnifiedProcess
from martin_ai.voice_dialogue import LocalProcess, release_owned_child
from martin_live import voice_worker

# --- release_owned_child -----------------------------------------------------


def test_release_cooperative_child_never_escalates():
    proc = Mock()
    proc.wait.return_value = 0
    release_owned_child(proc, exit_grace_s=0.01, kill_grace_s=0.01)
    proc.wait.assert_called_once()


def test_release_escalates_terminate_then_kill_on_stubborn_child(monkeypatch):
    proc = Mock()
    proc.wait.side_effect = [
        subprocess.TimeoutExpired("child", 1),
        subprocess.TimeoutExpired("child", 1),
        0,
    ]
    terminated, killed = Mock(), Mock()
    monkeypatch.setattr(voice_dialogue, "_terminate_owned", terminated)
    monkeypatch.setattr(voice_dialogue, "_kill_owned", killed)
    release_owned_child(proc, exit_grace_s=0.01, kill_grace_s=0.01)
    terminated.assert_called_once_with(proc)
    killed.assert_called_once_with(proc)


def test_release_stops_after_successful_terminate(monkeypatch):
    proc = Mock()
    proc.wait.side_effect = [subprocess.TimeoutExpired("child", 1), 0]
    terminated, killed = Mock(), Mock()
    monkeypatch.setattr(voice_dialogue, "_terminate_owned", terminated)
    monkeypatch.setattr(voice_dialogue, "_kill_owned", killed)
    release_owned_child(proc, exit_grace_s=0.01, kill_grace_s=0.01)
    terminated.assert_called_once_with(proc)
    killed.assert_not_called()


def test_release_supports_doubles_without_wait_timeout():
    class Legacy:
        def __init__(self):
            self.calls = []

        def wait(self):
            self.calls.append("wait")
            return 0

    proc = Legacy()
    release_owned_child(proc, exit_grace_s=0.01, kill_grace_s=0.01)
    assert proc.calls == ["wait"]


def test_release_none_process_is_noop():
    release_owned_child(None)


def test_release_terminates_real_stubborn_owned_child():
    # A real child that ignores stdin EOF and just sleeps — the graceful path
    # cannot end it; the bounded escalation must.
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    started = time.monotonic()
    try:
        release_owned_child(proc, exit_grace_s=0.5, kill_grace_s=2.0)
        assert proc.poll() is not None
        assert time.monotonic() - started < 10.0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.skipif(sys.platform != "win32", reason="venv launcher tree: Windows-only")
def test_release_kills_whole_owned_tree_on_windows():
    # Mimic the venv launcher layout: the spawned child spawns a grandchild.
    # A stub-only kill would orphan the grandchild (the real device holder).
    code = (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    grandchild_pid = int(proc.stdout.readline().strip())
    try:
        release_owned_child(proc, exit_grace_s=0.5, kill_grace_s=3.0)
        assert proc.poll() is not None
        deadline = time.monotonic() + 10.0
        alive = True
        while time.monotonic() < deadline:
            listed = subprocess.run(  # nosec B603
                ["tasklist", "/FI", f"PID eq {grandchild_pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            alive = str(grandchild_pid) in listed.stdout
            if not alive:
                break
            time.sleep(0.3)
        assert not alive, "grandchild survived the owned-tree kill"
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        subprocess.run(  # nosec B603
            ["taskkill", "/PID", str(grandchild_pid), "/T", "/F"],
            capture_output=True,
        )


# --- LocalProcess / UnifiedProcess scheduling --------------------------------


def test_local_process_stop_schedules_bounded_release(monkeypatch):
    released = []
    monkeypatch.setattr(
        voice_dialogue, "release_owned_child", lambda p: released.append(p)
    )
    session = LocalProcess("memory", lambda *e: None)
    child = SimpleNamespace(stdin=Mock())
    session.process = child
    session.stop()
    assert session.release_thread is not None
    session.release_thread.join(2)
    assert released == [child]
    child.stdin.close.assert_called_once()
    # Idempotent: a second stop schedules nothing new.
    first = session.release_thread
    session.stop()
    assert session.release_thread is first


def test_unified_shutdown_schedules_release_once(monkeypatch):
    released = []
    monkeypatch.setattr(
        unified_process, "release_owned_child", lambda p: released.append(p)
    )
    owner = UnifiedProcess(Mock(), None, 8765)
    child = Mock()
    owner.process = child
    owner.shutdown(expected=True)
    thread = owner._release_thread
    assert thread is not None
    thread.join(2)
    owner.shutdown()
    assert released == [child]
    assert owner._release_thread is thread


def test_unified_shutdown_without_child_is_noop():
    owner = UnifiedProcess(Mock(), None, 8765)
    owner.shutdown()
    assert owner._release_thread is None
    assert owner.closed.is_set()


def test_schedule_release_is_noop_on_healthy_launch(monkeypatch):
    # REGRESSION (live 2026-11-29): _run calls _schedule_release right after
    # Popen. Without the closed-guard it scheduled release_owned_child on a
    # HEALTHY worker, which taskkill'd it ~8 s after mic ON
    # ("Аудиопроцесс остановился"). A non-closed owner must never schedule.
    scheduled = []
    monkeypatch.setattr(
        unified_process, "release_owned_child", lambda p: scheduled.append(p)
    )
    owner = UnifiedProcess(Mock(), None, 8765)
    owner.process = Mock()  # child exists
    assert not owner.closed.is_set()  # normal launch, no shutdown requested
    owner._schedule_release()
    if owner._release_thread is not None:
        owner._release_thread.join(2)
    assert owner._release_thread is None
    assert scheduled == []
    # After a shutdown request the same call DOES schedule the release.
    owner.shutdown(expected=True)
    thread = owner._release_thread
    assert thread is not None
    thread.join(2)
    assert scheduled == [owner.process]


def test_write_drains_queued_mic_off_before_eof():
    # close() posts mic_off right before shutdown sets closed; the writer must
    # still deliver the managed wind-down frame instead of dropping it.
    owner = UnifiedProcess(Mock(), None, 8765)
    stdin = Mock()
    owner.process = SimpleNamespace(stdin=stdin)
    owner.controls.put_nowait({"type": "mic_off"})
    owner.closed.set()
    owner._write()
    written = "".join(call.args[0] for call in stdin.write.call_args_list)
    assert '"mic_off"' in written
    stdin.close.assert_called_once()


# --- voice_worker bounded self-cleanup ---------------------------------------


def test_worker_close_bounds_hung_mic_runtime_and_finishes_cleanup(monkeypatch):
    monkeypatch.setattr(voice_worker, "CLOSE_MIC_JOIN_S", 0.2)
    worker = voice_worker.Worker.__new__(voice_worker.Worker)
    worker.closed = threading.Event()
    worker.mic_stop = threading.Event()
    worker.policy = Mock()
    worker.event_poller = Mock()
    worker.event_poller.stop.return_value = True
    worker.mic_thread = threading.Thread(target=time.sleep, args=(30,), daemon=True)
    worker.mic_thread.start()
    worker.player = Mock()
    worker.speaker = Mock()
    worker.backend = Mock()
    worker.watcher = Mock()
    worker.guard = Mock()
    started = time.monotonic()
    worker.close()
    elapsed = time.monotonic() - started
    assert elapsed < 2.0, "close() must not wait for a hung mic runtime"
    assert worker.mic_thread.is_alive()
    worker.player.close.assert_called_once()
    worker.speaker.join.assert_called_once()
    worker.backend.close.assert_called_once()
    worker.watcher.join.assert_called_once()
    worker.guard.close.assert_called_once()


def _main_harness(monkeypatch, close_side_effect):
    frames = iter([{"tts": "piper"}, None])
    monkeypatch.setattr(voice_worker.sys, "argv", ["voice_worker.py"])
    monkeypatch.setattr(voice_worker.sys, "stdout", Mock())
    monkeypatch.setattr(voice_worker, "bootstrap", lambda: None)
    monkeypatch.setattr(voice_worker, "read_frame", lambda: next(frames))
    monkeypatch.setattr(voice_worker.logging, "basicConfig", Mock())
    monkeypatch.setattr(voice_worker.importlib, "import_module", Mock())
    worker = Mock()
    worker.close.side_effect = close_side_effect
    monkeypatch.setattr(voice_worker, "Worker", lambda cfg: worker)
    return worker


def test_main_watchdog_forces_exit_when_close_hangs(monkeypatch):
    monkeypatch.setattr(voice_worker, "CLOSE_HARD_EXIT_S", 0.2)
    hard_exit = Mock()
    monkeypatch.setattr(voice_worker, "_hard_exit", hard_exit)
    worker = _main_harness(monkeypatch, lambda: time.sleep(1.0))
    assert voice_worker.main() == 0
    hard_exit.assert_called_once()
    worker.close.assert_called_once()


def test_main_watchdog_stays_silent_on_healthy_close(monkeypatch):
    monkeypatch.setattr(voice_worker, "CLOSE_HARD_EXIT_S", 0.5)
    hard_exit = Mock()
    monkeypatch.setattr(voice_worker, "_hard_exit", hard_exit)
    worker = _main_harness(monkeypatch, lambda: None)
    assert voice_worker.main() == 0
    hard_exit.assert_not_called()
    worker.close.assert_called_once()
