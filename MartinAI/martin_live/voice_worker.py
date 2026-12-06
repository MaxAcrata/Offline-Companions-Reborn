"""A12 owned worker. Bootstrap isolates COMBAT imports from memory's martin_ai."""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import os
import queue
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
COMBAT = Path(
    os.environ.get(
        "MARTIN_VOICE_RUNTIME",
        "D:/Projects/Offline-Companions-Reborn/COMBAT-VOICE-01",
    )
)
MAX_CONTROL = 32768
# STAGE-A (PERCEPTION-AUDIO-01): bounded self-cleanup. A hung close left a
# zombie worker holding the microphone, the global PTT hook and the
# single-instance guard for ~1 hour (observed 2026-11-29); the next launch
# then ran a second live audio session on the same Bluetooth radio, which is
# heard as doubling/stutter of game audio.
CLOSE_MIC_JOIN_S = 3.0
CLOSE_HARD_EXIT_S = 6.0


def _hard_exit():
    logging.getLogger(__name__).critical(
        "Worker cleanup hung; forcing exit to release audio devices"
    )
    os._exit(3)


def bootstrap():
    if not COMBAT.is_absolute() or not COMBAT.is_dir():
        raise ValueError("invalid_voice_runtime")
    manifest = json.loads(
        (PROJECT / "chasm/A7_COMBAT_COMPAT.json").read_text(encoding="utf-8")
    )
    for name, expected in manifest["sha256"].items():
        if hashlib.sha256((COMBAT / name).read_bytes()).hexdigest() != expected:
            raise ValueError("combat_files_changed")
    assets = json.loads(
        (PROJECT / "chasm/A12_ASSETS_LOCK.json").read_text(encoding="utf-8")
    )
    for name, expected in assets.items():
        if hashlib.sha256((COMBAT / name).read_bytes()).hexdigest() != expected:
            raise ValueError("voice_assets_changed")
    # This script is entered by path; no A11 martin_ai has been imported.
    if "martin_ai" in sys.modules:
        raise RuntimeError("mixed_packages")
    sys.path[:0] = [str(COMBAT / "MartinAI"), str(COMBAT / "MartinVoice"), str(PROJECT)]


def identity(client):
    health, state = client.health(), client.state()
    if (
        health.get("transport") != "ready"
        or state.get("stale") is not False
        or any(x.get("game_session") != "active" for x in (health, state))
        or (health.get("world_uid"), health.get("session_epoch"))
        != (state.get("world_uid"), state.get("session_epoch"))
    ):
        raise ValueError("state_unavailable")
    binding, npc = state.get("binding") or {}, state.get("companion") or {}
    age = (
        datetime.now(UTC)
        - datetime.fromisoformat(state["observed_at_utc"].replace("Z", "+00:00"))
    ).total_seconds()
    if (
        binding.get("status") != "bound"
        or npc.get("alive") is not True
        or not -2 <= age <= 2
    ):
        raise ValueError("binding_unavailable")
    world, epoch, cid = (
        state.get("world_uid"),
        state.get("session_epoch"),
        binding.get("companion_id"),
    )
    if (
        not isinstance(world, str)
        or not world
        or type(epoch) is not int
        or not isinstance(cid, str)
        or not cid
    ):
        raise ValueError("binding_unavailable")
    return {"world_uid": world, "session_epoch": str(epoch), "companion_id": cid}


class Backend:
    def __init__(self, synth):
        self.synth = synth
        self.lock = threading.Lock()
        self.ready = False
        self.failed = False

    def load(self):
        with self.lock:
            if self.failed:
                raise RuntimeError("speech_unavailable")
            if not self.ready:
                try:
                    self.synth.load()
                    warmup = getattr(self.synth, "warmup", None)
                    if warmup is not None:
                        warmup()
                except Exception:
                    self.failed = True
                    raise
                self.ready = True

    def synthesize(self, text, language):
        self.load()
        with self.lock:
            return self.synth.synthesize(text, language)

    def close(self):
        close = getattr(self.synth, "close", None)
        if close:
            close()


class Worker:
    def __init__(self, config):
        from martin_voice import command_dispatch as dispatch
        from martin_voice import main as runtime
        from martin_voice.audio_output import WavPlayer
        from martin_voice.config import load_config
        from martin_voice.gui_instance import GuiInstance
        from martin_voice.playback_arbiter import PlaybackArbiter

        from martin_live.live_policy import LivePolicy
        from martin_live.silero import SileroSynthesizer

        self.runtime, self.dispatch = runtime, dispatch
        self.policy = LivePolicy()
        self.mic_stop, self.closed = threading.Event(), threading.Event()
        self.mic_thread = None
        self.mic_request_id = None
        self.mic_selection = None
        self.test_turn = None
        self.speech_queue = queue.Queue(maxsize=1)
        self.output_lock = threading.Lock()
        self.pending_commands = {}
        self.context = threading.local()
        self.captured = (0, None, "unavailable", False)
        self.utterances = {}
        self.guard = GuiInstance(COMBAT / "MartinVoice")
        if not self.guard.acquire():
            raise ValueError("voice_conflict")
        self.cfg = load_config(COMBAT / "MartinVoice/config.json")
        self.cfg.command_enabled = True
        self.cfg.reply_enabled = False
        self.cfg.tts_enabled = True
        self.cfg.tts_backend = "piper"
        self.cfg.combat_voice_enabled = True
        self.cue = False
        self.speech_enabled = True
        self.cfg.llm_base_url = ""
        # Environment variable name; no secret value in source.
        self.cfg.command_bridge_token_env = "MARTINBRIDGE_TOKEN"  # nosec B105
        self.cfg.command_bridge_port = config["port"]
        self.cfg.output_dir = str(PROJECT / ".chasm-memory-a7/dialogue-recordings")
        self.cfg.output_device = config.get("output_device")
        mode = config["tts"]
        if mode == "piper":
            synth = runtime._build_tts(self.cfg)
        elif mode in {"silero", "silero_xenia"}:
            synth = SileroSynthesizer(
                PROJECT,
                speaker="aidar" if mode == "silero" else "xenia",
                profile=config.get("tts_profile", "neutral"),
            )
        else:
            raise ValueError("invalid_tts")
        if synth is None:
            raise ValueError("speech_unavailable")
        self.backend = Backend(synth)
        # Warm native Piper/ONNX on the process main thread, never a helper.
        # GUI stays responsive because it lives in another process.
        try:
            self.backend.load()
        except Exception:
            self.emit("speech", value="error")
        import sounddevice as sd

        from martin_live.audio_identity import verified_player

        player_class = verified_player(
            WavPlayer,
            config.get("output_identity"),
            sd.query_devices,
            sd.query_hostapis,
            lambda actual: self.emit("output_opened", device=actual),
            on_started=lambda: self.emit("speech", value="speaking"),
            on_closed=lambda status: self.emit(
                "speech", value="idle" if status == "completed" else status
            ),
        )
        self.player = PlaybackArbiter(player_class(device=self.cfg.output_device))
        self.player.start()
        self.install()
        # TASK-2: read-only event reactions. Own poller/store; the pinned
        # combat cue keeps its separate poller and HIGH priority untouched.
        from martin_ai.state.poller import StatePoller
        from martin_ai.state.store import GameStateStore

        from martin_live.event_reactions import ReactionEngine

        self.recording = False
        self.reactions = ReactionEngine()
        self.event_store = GameStateStore()
        worker = self

        def on_state(view):
            # AUDIT-REREMEDIATION (R1/R2): the epoch is read BEFORE detection,
            # so a transition captured earlier never borrows a cancellation
            # generation that happened while it was queued; reaction failures
            # surface as bounded diagnostics instead of vanishing silently.
            with worker.policy.lock:
                batch_generation = worker.policy.generation
            try:
                requests = worker.reactions.observe(
                    view,
                    worker.event_store.diagnostic,
                    ptt_held=worker.recording,
                    memory_busy=worker.policy.memory == "busy",
                    capture_generation=batch_generation,
                )
            except Exception as error:
                worker.note_reaction_failure(error)
                return  # reactions must never break the audio worker
            for req in requests:
                req["capture_generation"] = batch_generation
                req["captured_at_utc"] = datetime.now(UTC).isoformat()
                worker.emit("game_event", **req)

        self.event_poller = StatePoller(
            dispatch.BridgeClient(
                os.environ.get("MARTINBRIDGE_TOKEN", ""),
                port=self.cfg.command_bridge_port,
                timeout=2,
            ),
            self.event_store,
            on_state=on_state,
        )
        self.event_poller.start()
        self.speaker = threading.Thread(target=self.speech_loop, daemon=True)
        self.watcher = threading.Thread(target=self.watch, daemon=True)
        self.speaker.start()
        self.watcher.start()
        self.emit("worker_ready")

    def emit(self, stage, **fields):
        from martin_voice.voice_events import emit

        emit(stage, **fields)

    def notify_epoch(self, *, keep_event_id=None):
        # AUDIT-REREMEDIATION (R2): announce the new cancellation generation
        # after every worker-side epoch change so the GUI can enforce it
        # permanently. Best-effort: the audio path never depends on it.
        # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1): a cancellation generation also
        # kills unacked reaction requests — their output is obsolete and any
        # later retry is a NEW, revalidated event, never a blind replay.
        # REV2 (R2-1): keep_event_id is the explicit ownership of the reaction
        # whose own /react forward established this turn — its admission must
        # survive until its own ack/nack resolves it.
        try:
            self.reactions.discard_in_flight(keep_event_id=keep_event_id)
        except Exception:  # nosec B110
            pass
        try:
            self.emit("capture_epoch", capture_generation=self.policy.generation)
        except Exception:  # nosec B110
            pass  # diagnostics must never break the audio path

    def resolve_reaction(self, frame, *, delivered):
        """REV2 (R2-2/R2-3): route one GUI delivery resolution into the engine.

        Strict fail-closed provenance: a malformed frame is dropped (the
        request stays resolvable and the audio loop never crashes); a valid
        ``game_event_nack`` carries a typed resolution — ``release`` (GUI
        admission rejection / cancellation, no failed attempt spent) or
        ``failed`` (genuine child/speech failure, counts against the bound).
        """
        event_id = frame.get("event_id")
        generation = frame.get("capture_generation")
        if not isinstance(event_id, str) or not event_id:
            return
        if type(generation) is not int or generation < 0:
            self.note_reaction_failure(ValueError("invalid_resolution_generation"))
            return
        if delivered:
            # GROUPS-01 audit G1: the ack carries the final approved group's
            # member/tier evidence so only the DELIVERED representation is
            # committed (a regenerated smaller group never marks the missing
            # members delivered).
            self.reactions.ack(event_id, generation, frame.get("delivered_members"))
            return
        resolution = frame.get("resolution")
        if resolution == "release":
            self.reactions.release(event_id, generation)
        elif resolution == "failed":
            self.reactions.nack(event_id, generation)
        else:
            self.note_reaction_failure(ValueError("invalid_nack_resolution"))

    def note_reaction_failure(self, error):
        # AUDIT-REREMEDIATION (R1): bounded diagnostics instead of silence.
        reason = type(error).__name__[:64]
        now = time.monotonic()
        if (
            getattr(self, "_reaction_note_reason", None) != reason
            or now - getattr(self, "_reaction_note_at", 0.0) >= 60.0
        ):
            self._reaction_note_reason = reason
            self._reaction_note_at = now
            try:
                self.emit("reaction_error", reason=reason)
            except Exception:  # nosec B110
                pass  # diagnostics must never break the audio path

    def fresh(self, expected):
        if expected is None or self.closed.is_set():
            return False
        try:
            client = self.raw_client(
                os.environ.get("MARTINBRIDGE_TOKEN", ""),
                port=self.cfg.command_bridge_port,
                timeout=1,
            )
            return identity(client) == expected
        except Exception:
            return False

    def install(self):
        worker = self
        runtime, dispatch = self.runtime, self.dispatch
        self.raw_client = dispatch.BridgeClient
        raw = self.raw_client

        class FencedClient(raw):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.expected = getattr(worker.context, "expected", None)
                self.generation = getattr(worker.context, "generation", None)

            def _request(self, method, path, **kwargs):
                if method == "POST":
                    if not worker.policy.command_valid(
                        self.generation, self.expected
                    ) or not worker.fresh(self.expected):
                        raise dispatch.MartinAIError(
                            "session_changed", "Command blocked by current binding."
                        )
                return super()._request(method, path, **kwargs)

        dispatch.BridgeClient = FencedClient
        original_dispatch = dispatch.CommandDispatcher

        class FencedDispatcher(original_dispatch):
            def _dispatch(self, job):
                expected = worker.pending_commands.pop(job.utterance, None)
                if (
                    expected is None
                    or not worker.policy.command_valid(*expected)
                    or not worker.fresh(expected[1])
                ):
                    worker.emit(
                        "not_sent", utterance=job.utterance, reason="stale_context"
                    )
                    return
                worker.context.generation, worker.context.expected = expected
                super()._dispatch(job)

            @staticmethod
            def _context_still_current(client, receipt):
                return (
                    worker.policy.command_valid(client.generation, client.expected)
                    and worker.fresh(client.expected)
                    and receipt.get("session_epoch")
                    == int(client.expected["session_epoch"])
                )

        runtime.CommandDispatcher = FencedDispatcher
        runtime._build_tts = lambda cfg: self.backend

        # Runtime's mic session borrows the existing output; it never owns/closes it.
        class BorrowedPlayer:
            def __getattr__(self, name):
                return getattr(worker.player, name)

            def offer(self, job):
                if (
                    job.high
                    and not worker.cue
                    or not job.high
                    and not worker.speech_enabled
                ):
                    return False
                if job.high:
                    original_valid = job.valid
                    session = worker.policy.session
                    job.valid = lambda: original_valid() and worker.fresh(session)
                return worker.player.offer(job)

            def start(self):
                pass

            def close(self):
                pass

        import martin_voice.playback_arbiter as arbiter

        runtime.WavPlayer = lambda **kwargs: None
        arbiter.PlaybackArbiter = lambda unused: BorrowedPlayer()

        def stdin_loop(events, **kwargs):
            worker.mic_stop.wait()
            events.put(("cmd", "quit"))

        runtime._stdin_loop = stdin_loop
        original_recorder = runtime.WavRecorder

        def make_recorder(*args, **kwargs):
            recorder = original_recorder(*args, **kwargs)
            prepare = recorder.prepare

            def prepared():
                prepare()
                import sounddevice as sd

                from martin_live.audio_identity import opened_microphone, same_identity

                actual = opened_microphone(
                    recorder, sd.query_devices, sd.query_hostapis
                )
                if not same_identity(actual, worker.mic_selection):
                    raise ValueError("microphone_identity_mismatch")
                worker.emit(
                    "microphone_opened",
                    request_id=worker.mic_request_id,
                    microphone=actual,
                )

            recorder.prepare = prepared
            return recorder

        runtime.WavRecorder = make_recorder
        original_ptt = runtime.PttController

        def controller(*args, **kwargs):
            original = kwargs["on_event"]

            def event(name, payload):
                if name == "recording_started":
                    worker.recording = True
                    worker.captured = worker.policy.begin()
                    worker.player.abort()
                    # AUDIT-REREMEDIATION (R2): carry the post-PTT epoch so
                    # the GUI can permanently invalidate earlier captures.
                    worker.emit(
                        "recording_started",
                        capture_generation=worker.captured[0],
                    )
                elif name == "recording_stopped":
                    worker.recording = False
                    if payload.get("path"):
                        if len(worker.utterances) >= 256:
                            worker.utterances.pop(next(iter(worker.utterances)))
                        worker.utterances[Path(payload["path"]).name] = worker.captured
                        worker.emit("recorded", utterance=Path(payload["path"]).name)
                original(name, payload)

            kwargs["on_event"] = event
            return original_ptt(*args, **kwargs)

        runtime.PttController = controller

        def result(value, reply=None, dispatcher=None):
            if isinstance(value, runtime.TranscriberError) or value.empty:
                worker.emit("recognition_empty")
                return
            captured = worker.utterances.pop(
                value.path.name, (0, None, "unavailable", False)
            )
            decision = worker.policy.route(value, captured)
            worker.emit(
                "route",
                utterance=value.path.name,
                **{k: decision[k] for k in ("route", "reason", "intent")},
            )
            worker.emit(
                "recognized",
                utterance=value.path.name,
                text=value.text,
                language=value.language,
                stt_ms=value.processing_s * 1000,
            )
            if decision["route"] == "command_candidate" and dispatcher is not None:
                if len(worker.pending_commands) >= 256:
                    worker.pending_commands.pop(next(iter(worker.pending_commands)))
                worker.pending_commands[value.path.name] = (captured[0], captured[1])
                dispatcher.submit(value.text, utterance_id=value.path.name)
            elif decision["route"] == "dialogue_candidate":
                worker.emit("dialogue", utterance=value.path.name, text=value.text)

        runtime._on_transcription_result = result

    def mic(self, saved, profile, request_id=None):
        from martin_voice.audio_input import list_input_devices
        from martin_voice.gui_devices import identity as mic_identity
        from martin_voice.gui_devices import resolve
        from martin_voice.speech.transcriber import TranscriptionResult, validate_wav

        from martin_live.ru_quality import RussianTranscriber

        selected = resolve(saved, list_input_devices(16000, 1))
        self.cfg.device = selected.index
        self.mic_selection = mic_identity(selected)
        # Native model modules initialize in the dedicated process, never the GUI.
        import faster_whisper  # noqa: F401

        if profile == "noise":
            from faster_whisper.vad import get_vad_model

            get_vad_model()
        original = self.runtime.SpeechTranscriber
        self.runtime.SpeechTranscriber = lambda **kwargs: RussianTranscriber(
            original,
            validate_wav,
            TranscriptionResult,
            profile,
            lambda stage, *args, **fields: self.emit(
                stage, request_id=self.mic_request_id, **fields
            ),
            **kwargs,
        )
        try:
            self.run_mic_runtime()
        finally:
            self.runtime.SpeechTranscriber = original

    def run_mic_runtime(self):
        if self.runtime.run_app(self.cfg, managed=True) != 0:
            raise RuntimeError("microphone_release_failed")

    def mic_run(self, saved, profile, request_id=None):
        release_failed = False
        try:
            self.mic(saved, profile, request_id)
        except (Exception, SystemExit) as error:
            reason = (
                "microphone_identity_mismatch"
                if str(error) == "microphone_identity_mismatch"
                else "stt_failed"
            )
            self.emit("recording_error", request_id=request_id, reason=reason)
            if str(error) == "microphone_release_failed":
                release_failed = True
                self.emit("worker_error", reason="microphone_release_failed")
        finally:
            if not release_failed:
                self.emit("mic_off", request_id=request_id)

    def stop_mic(self):
        self.policy.invalidate()
        self.player.abort()
        self.mic_stop.set()

    def control(self, frame):
        kind = frame.get("type")
        if kind == "bind":
            self.policy.bind(frame["session"])
            self.player.abort()
            self.notify_epoch()
        elif kind == "status":
            if (
                type(frame.get("commands")) is not bool
                or type(frame.get("cue")) is not bool
                or frame.get("memory") not in {"ready", "busy", "unavailable"}
            ):
                raise ValueError("invalid_status")
            self.policy.commands = frame["commands"]
            self.policy.memory = frame["memory"]
            self.cue = frame["cue"]
            if type(frame.get("speech")) is not bool:
                raise ValueError("invalid_speech_status")
            self.speech_enabled = frame["speech"]
            if not self.speech_enabled:
                self.player.abort()
        elif kind == "mic_on":
            if self.mic_thread is not None and self.mic_thread.is_alive():
                if self.mic_stop.is_set():
                    self.mic_thread.join()
                else:
                    return
            if frame.get("profile") not in {"baseline", "noise"}:
                raise ValueError("invalid_profile")
            import re

            request_id = frame.get("request_id")
            if (
                not isinstance(request_id, str)
                or re.fullmatch(r"[0-9a-f]{32}", request_id) is None
            ):
                raise ValueError("invalid_mic_request")
            self.mic_request_id = request_id
            self.mic_stop.clear()
            self.mic_thread = threading.Thread(
                target=self.mic_run,
                args=(frame["microphone"], frame["profile"], request_id),
                daemon=True,
            )
            self.mic_thread.start()
        elif kind == "mic_off":
            self.stop_mic()
            self.notify_epoch()
        elif kind == "turn":
            turn = frame["turn"]
            if not isinstance(turn, str) or not 1 <= len(turn) <= 128:
                raise ValueError("invalid_turn")
            self.policy.invalidate()
            self.policy.turn = turn
            self.player.abort()
            # REV2 (R2-1): a reaction's own /react forward establishes its
            # speech turn via this frame; that admission is explicitly owned
            # (reaction_event_id) and must survive its own turn. Any other
            # turn (player input) still cancels obsolete reactions.
            self.notify_epoch(keep_event_id=frame.get("reaction_event_id"))
        elif kind == "cancel":
            self.policy.invalidate()
            self.player.abort()
            self.notify_epoch()
        elif kind == "test_speech":
            # Fixed local sample: no caller text, game state, history or LLM call.
            if set(frame) != {"type"}:
                raise ValueError("invalid_sound_test")
            if (
                self.mic_thread is not None and self.mic_thread.is_alive()
            ) or not self.speech_enabled:
                self.emit("sound_test_done", outcome="canceled")
                return
            self.policy.invalidate()
            self.player.abort()
            self.test_turn = "sound-test:" + str(self.policy.generation)
            try:
                self.speech_queue.put_nowait(
                    (
                        (
                            "Проверка голоса Мартина. "
                            "Звук направлен на выбранное устройство."
                        ),
                        self.test_turn,
                        None,
                    )
                )
            except queue.Full:
                self.emit("sound_test_done", outcome="canceled")
        elif kind == "game_event_ack":
            # AUDIT-CODEX-PERCEPTION-AUDIO-01 (F1/REV2 R2-2/R2-3): the GUI's
            # delivery resolution for one reaction request, routed with strict
            # provenance (event id + exact sent capture generation).
            self.resolve_reaction(frame, delivered=True)
        elif kind == "game_event_nack":
            self.resolve_reaction(frame, delivered=False)
        elif kind == "speak":
            text, turn, session = frame["text"], frame["turn"], frame["session"]
            if not isinstance(text, str) or not 1 <= len(text) <= 4000:
                raise ValueError("invalid_text")
            if isinstance(session, dict) and self.policy.speech_valid(turn, session):
                try:
                    self.speech_queue.put_nowait((text, turn, dict(session)))
                except queue.Full:
                    self.emit("speech", value="canceled")
        else:
            raise ValueError("unknown_control")

    def speech_loop(self):
        try:
            self.emit("speech", value="loading")
            self.backend.load()
            self.emit("speech", value="idle")
        except Exception:
            self.emit("speech", value="error")
        while not self.closed.is_set():
            try:
                text, turn, session = self.speech_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            is_test = session is None

            def valid(turn=turn, session=session, is_test=is_test):
                if is_test:
                    return (
                        not self.closed.is_set()
                        and self.speech_enabled
                        and turn == self.test_turn
                        and turn == "sound-test:" + str(self.policy.generation)
                    )
                return (
                    self.speech_enabled
                    and self.policy.speech_valid(turn, session)
                    and self.fresh(session)
                )

            outcome = "canceled"
            try:
                if not valid():
                    continue
                self.emit("speech", value="synthesizing")
                synthesis_started = time.perf_counter()
                audio = self.backend.synthesize(text, "ru")
                self.emit(
                    "speech_metrics",
                    synthesis_ms=round(
                        (time.perf_counter() - synthesis_started) * 1000, 1
                    ),
                )
                if valid():
                    from martin_voice.playback_arbiter import Job

                    job = Job(audio, False, valid)
                    if not self.player.offer(job):
                        self.emit("speech", value="canceled", reason="not_queued")
                        continue
                    job.done.wait()
                    if job.error is not None:
                        raise job.error
                    outcome = (
                        "canceled"
                        if job.cancelled.is_set() or not valid()
                        else "completed"
                    )
                    self.emit(
                        "speech", value="idle" if outcome == "completed" else "canceled"
                    )
                else:
                    self.emit("speech", value="canceled", reason="superseded")
            except Exception as error:
                outcome = "error"
                reason = str(error)
                self.emit(
                    "speech_error",
                    reason=reason
                    if reason
                    in {
                        "silero_worker_failed",
                        "silero_timeout",
                        "silero_invalid_audio",
                        "silero_runtime_missing",
                        "silero_model_changed",
                        "output_device_changed",
                    }
                    else "speech_failed",
                )
                if getattr(error, "stage", None) in {"play-open", "play-write"}:
                    self.emit("output_error")
                self.emit("speech", value="error")
            finally:
                if is_test:
                    self.emit("sound_test_done", outcome=outcome)

    def watch(self):
        while not self.closed.wait(1):
            if self.policy.turn is not None and not self.fresh(self.policy.session):
                self.policy.invalidate()
                self.player.abort()
                self.emit("speech", value="canceled")

    def close(self):
        self.closed.set()
        self.stop_mic()
        if self.event_poller is not None and not self.event_poller.stop():
            logging.getLogger(__name__).warning("Event poller did not stop")
        if self.mic_thread is not None:
            # STAGE-A: bounded — a hung pinned mic runtime must not block the
            # rest of cleanup; main()'s watchdog force-exits if we stall here.
            self.mic_thread.join(CLOSE_MIC_JOIN_S)
            if self.mic_thread.is_alive():
                logging.getLogger(__name__).warning("Mic runtime did not stop")
        self.player.close()
        self.speaker.join()
        self.backend.close()
        self.watcher.join()
        self.guard.close()


def read_frame():
    line = sys.stdin.readline(MAX_CONTROL + 1)
    if not line:
        return None
    if len(line.encode("utf-8")) > MAX_CONTROL or not line.endswith("\n"):
        raise ValueError("oversize_control")
    frame = json.loads(line)
    if not isinstance(frame, dict):
        raise ValueError("invalid_control")
    return frame


def warm_stt_imports():
    """Keep first native STT DLL initialization on the owned process main thread."""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("stt_import_requires_main_thread")
    importlib.import_module("faster_whisper")


def main():
    worker = None
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        bootstrap()
        if sys.argv[1:] == ["--check"]:
            import martin_voice

            import martin_ai

            print(
                json.dumps(
                    {"combat_ai": martin_ai.__file__, "voice": martin_voice.__file__}
                )
            )
            return 0
        # Match the verified native MartinVoice GUI startup path. This must run
        # for every replacement audio owner, including a TTS engine/style change.
        # We warm DLL imports only; model loading stays in the STT load thread.
        warm_stt_imports()
        logging.basicConfig(level=logging.CRITICAL)
        worker = Worker(read_frame())
        while (frame := read_frame()) is not None:
            worker.control(frame)
        return 0
    except Exception:
        print('[VOICE] {"v":1,"stage":"worker_error"}', flush=True)
        return 1
    finally:
        if worker is not None:
            # STAGE-A: absolute bound on self-cleanup. If ANY close step hangs
            # (pinned mic runtime, arbiter, backend), the process still exits
            # so the OS releases the microphone, output, PTT hook and the
            # single-instance guard; the GUI never faces a zombie worker.
            watchdog = threading.Timer(CLOSE_HARD_EXIT_S, _hard_exit)
            watchdog.daemon = True
            watchdog.start()
            try:
                worker.close()
            finally:
                watchdog.cancel()


if __name__ == "__main__":
    raise SystemExit(main())
