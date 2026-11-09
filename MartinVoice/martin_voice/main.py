"""Запуск MartinVoice: PTT-цикл, STT, голосовой ответ (STT→LLM→TTS), завершение."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import importlib
import logging
import os
import queue
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from martin_voice import __version__
from martin_voice.applog import setup_logging
from martin_voice.audio_input import format_device_table, list_input_devices
from martin_voice.audio_output import WavPlayer
from martin_voice.audio_storage import WavRecorder
from martin_voice.command_dispatch import CommandDispatcher
from martin_voice.config import Config, config_path, load_config, save_config
from martin_voice.llm.client import OpenAiChatClient, default_persona_path
from martin_voice.push_to_talk import PTT_KEYS, PttController, make_listener
from martin_voice.reply import ReplyError, ReplyResult, ReplyWorker
from martin_voice.speech.transcriber import (
    SpeechTranscriber,
    TranscriberError,
    TranscriptionResult,
    TranscriptionWorker,
)
from martin_voice.tts import TtsBackend, TtsError
from martin_voice.voice_events import emit

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent

# Windows Console Control Events
_CTRL_C = 0
_CTRL_BREAK = 1
_CTRL_CLOSE = 2

_handler_keepalive: list = []


def _install_console_handler(on_exit: Callable[[], None]) -> None:
    """Ctrl+C / Ctrl+Break / закрытие окна консоли → корректная финализация."""

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
    def handler(ctrl_type: int) -> bool:
        if ctrl_type in (_CTRL_C, _CTRL_BREAK, _CTRL_CLOSE):
            on_exit()
            return True
        return False

    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    _handler_keepalive.append(handler)


def _prompt_for_device(devices) -> int:
    while True:
        raw = input("Введите индекс микрофона: ").strip()
        try:
            index = int(raw)
        except ValueError:
            print("Нужно целое число — индекс из таблицы.")
            continue
        selected = next((d for d in devices if d.index == index), None)
        if selected is None:
            print(f"Устройства с индексом {index} нет в списке.")
            continue
        if selected.supports_target_format is False:
            print(
                "Это устройство не поддерживает формат записи. Выберите другой индекс "
                "(подходящие отмечены «ok» в колонке target — обычно MME/DirectSound)."
            )
            continue
        return index


def _select_device(cfg: Config, path: Path) -> None:
    try:
        devices = list_input_devices(cfg.sample_rate, cfg.channels)
    except Exception as exc:
        log.error("Не удалось получить список аудиоустройств: %s", exc)
        raise SystemExit(1) from exc
    if not devices:
        log.error(
            "Аудиоустройства ввода не найдены. Проверьте микрофон и разрешение доступа "
            "(Параметры → Конфиденциальность → Микрофон)."
        )
        raise SystemExit(1)
    saved = next((d for d in devices if d.index == cfg.device), None)
    if saved is not None and saved.supports_target_format is not False:
        log.info("Микрофон: #%d %s", saved.index, saved.name)
        return
    if cfg.device is not None:
        log.warning(
            "Сохранённое устройство #%s недоступно или не подходит — выберите заново", cfg.device
        )
    print(format_device_table(devices))
    cfg.device = _prompt_for_device(devices)
    if save_config(path, cfg):
        log.info("Микрофон сохранён: #%d", cfg.device)
    else:
        log.warning("Не удалось сохранить выбор микрофона в конфиг")


def _handle_command(
    command: str,
    cfg: Config,
    path: Path,
    recorder: WavRecorder,
) -> bool:
    """Обработка консольной команды. Возвращает False, если пора выходить."""
    command = command.strip().lower()
    if command in ("quit", "q", "exit"):
        return False
    if command == "list":
        try:
            print(format_device_table(list_input_devices(cfg.sample_rate, cfg.channels)))
        except Exception as exc:
            log.error("Не удалось получить список устройств: %s", exc)
        return True
    if command.startswith("use "):
        try:
            index = int(command.removeprefix("use ").strip())
        except ValueError:
            print("Формат: use <индекс> (см. команду list)")
            return True
        try:
            devices = list_input_devices(cfg.sample_rate, cfg.channels)
        except Exception as exc:
            log.warning("Не удалось получить список устройств: %s", exc)
            return True
        selected = next((d for d in devices if d.index == index), None)
        if selected is None:
            log.warning("Устройство с индексом %d не найдено", index)
            return True
        if selected.supports_target_format is False:
            log.warning("Устройство #%d не поддерживает формат записи", index)
            return True
        try:
            recorder.set_device(index)
        except RuntimeError as exc:
            log.warning("%s", exc)
            return True
        cfg.device = index
        if save_config(path, cfg):
            log.info("Микрофон переключён на #%d", index)
        else:
            log.warning("Не удалось сохранить выбор микрофона в конфиг")
        return True
    if command:
        print("Команды: list — устройства; use N — выбрать микрофон; quit — выход")
    return True


def _stdin_loop(event_queue: queue.Queue, quit_on_eof: bool = False) -> None:
    try:
        for line in sys.stdin:
            event_queue.put(("cmd", line.strip()))
    except (OSError, ValueError):
        pass
    finally:
        if quit_on_eof:
            event_queue.put(("cmd", "quit"))


def _on_transcription_result(
    result: TranscriptionResult | TranscriberError,
    reply_worker: ReplyWorker | None = None,
    command_dispatcher: CommandDispatcher | None = None,
) -> None:
    """Результат STT: печать + игровая команда или submit в reply (из STT-потока)."""
    if isinstance(result, TranscriberError):
        log.error("STT: %s", result)
        return
    if result.empty:
        print(f"[STT] {result.path.name}: (речь не распознана)")
        return
    print(f"[STT] {result.path.name} ({result.language or '?'}): {result.text}")
    emit(
        "recognized",
        result.path.name,
        text=result.text,
        language=result.language,
        stt_ms=result.processing_s * 1000,
        audio_ms=result.duration_s * 1000,
    )
    if command_dispatcher is not None and command_dispatcher.submit(
        result.text, utterance_id=result.path.name
    ):
        log.info("Game command queued: %s", result.path.name)
        return
    if reply_worker is not None and not reply_worker.submit(result):
        log.info("Ответ не поставлен в очередь: %s", result.path.name)


def _on_reply_result(result: ReplyResult | ReplyError) -> None:
    """Итог ответа (из reply-worker): печать/лог."""
    if isinstance(result, ReplyError):
        log.error("Reply: %s", result)
        return
    print(
        f"[REPLY] {result.reply_text} "
        f"(llm={result.llm_s:.2f}с tts={result.tts_s:.2f}с play={result.play_s:.2f}с)"
    )


def _build_llm_backend(cfg: Config) -> OpenAiChatClient | None:
    """Cloud opt-in: reply_enabled ∧ base_url ∧ ключ из env. Ключ не логируем [У3]."""
    if not cfg.reply_enabled:
        log.info("llm-config: reply_enabled=false — ответы отключены")
        return None
    if not cfg.llm_base_url:
        log.info("llm-config: llm_base_url пуст — LLM отключён, работает только STT")
        return None
    api_key = os.environ.get(cfg.llm_api_key_env, "")
    if not api_key:
        log.warning(
            "llm-config: env-переменная %s пуста — LLM отключён "
            "(значение ключа не хранится в конфиге)",
            cfg.llm_api_key_env,
        )
        return None
    backend = OpenAiChatClient(
        base_url=cfg.llm_base_url,
        model=cfg.llm_model,
        api_key=api_key,
        timeout_s=cfg.llm_timeout_s,
        persona_path=default_persona_path(),
    )
    log.info("llm-endpoint: %s/v1/chat/completions (model=%s)", cfg.llm_base_url, cfg.llm_model)
    return backend


def _build_tts(cfg: Config) -> TtsBackend | None:
    """TTS по cfg.tts_backend: piper (локально) | mimo (облако, тест)."""
    if cfg.tts_backend == "mimo":
        base = cfg.tts_base_url or cfg.llm_base_url
        api_key = os.environ.get(cfg.llm_api_key_env, "")
        from martin_voice.tts.mimo_tts import MimoTtsSynthesizer

        tts = MimoTtsSynthesizer(
            base_url=base,
            api_key=api_key,
            voice=cfg.mimo_tts_voice,
            timeout_s=30.0,
        )
        log.info(
            "TTS backend=mimo (MiMo-V2.5-TTS), base=%s, voice=%s",
            base or "<пусто>",
            cfg.mimo_tts_voice,
        )
        return tts
    from martin_voice.tts.piper_synth import PiperSynthesizer

    log.info("TTS backend=piper (локально), voice=%s", cfg.tts_voice)
    return PiperSynthesizer(
        model_dir=BASE_DIR / "models" / "piper",
        voice=cfg.tts_voice,
        voice_en=cfg.tts_voice_en,
        speed=cfg.tts_speed,
    )


def _shutdown_worker(worker: TranscriptionWorker) -> None:
    """Корректная остановка STT-worker; WAV не удаляются."""
    report = worker.shutdown(timeout=5.0)
    while not report.thread_stopped:
        log.warning("STT inference is still finishing; waiting without killing it")
        report = worker.shutdown(timeout=5.0)
    if report.thread_stopped:
        log.info(
            "STT worker остановлен; осталось заданий: %d",
            report.remaining_tasks,
        )
    else:
        log.warning(
            "STT worker НЕ подтвердил остановку; осталось заданий: %d, в работе: %s",
            report.remaining_tasks,
            report.in_progress,
        )


def _shutdown_reply(reply_worker: ReplyWorker | None) -> None:
    if reply_worker is None:
        return
    report = reply_worker.shutdown(timeout=10.0)
    if report.thread_stopped:
        log.info("Reply worker остановлен; осталось заданий: %d", report.remaining_tasks)
    else:
        log.warning(
            "Reply worker НЕ подтвердил остановку; осталось заданий: %d (возможен активный запрос)",
            report.remaining_tasks,
        )


def run_app(cfg: Config, *, managed: bool = False) -> int:
    config_file = config_path(BASE_DIR)
    if not managed:
        _select_device(cfg, config_file)

    if cfg.ptt_key not in PTT_KEYS:
        log.warning("Неизвестная PTT-клавиша %r, используется ctrl_l", cfg.ptt_key)
        cfg.ptt_key = "ctrl_l"

    out_dir = BASE_DIR / cfg.output_dir
    recorder = WavRecorder(
        device=cfg.device,
        samplerate=cfg.sample_rate,
        channels=cfg.channels,
        out_dir=out_dir,
        tail_ms=cfg.tail_ms,
        max_duration_s=cfg.max_duration_s,
    )
    transcriber = SpeechTranscriber(
        download_root=BASE_DIR / "models" / "whisper", language="ru" if managed else None
    )

    # --- Stage 3: LLM backend (opt-in) + TTS (фон) + player + reply-worker ---
    backend = _build_llm_backend(cfg)
    tts: TtsBackend | None = None
    if cfg.reply_enabled and cfg.tts_enabled:
        tts = _build_tts(cfg)
    player = WavPlayer(device=cfg.output_device)
    reply_worker: ReplyWorker | None = None
    if cfg.reply_enabled and backend is not None:
        reply_worker = ReplyWorker(
            backend=backend,
            tts=tts,
            player=player,
            on_result=_on_reply_result,
        )

    command_dispatcher: CommandDispatcher | None = None
    if cfg.command_enabled:
        if CommandDispatcher.available():
            command_dispatcher = CommandDispatcher(
                port=cfg.command_bridge_port,
                token_env=cfg.command_bridge_token_env,
            )
            command_dispatcher.start()
        else:
            log.warning(
                "command_enabled=true, but martin_ai is not importable (%s) — "
                "voice commands are disabled",
                CommandDispatcher.import_error(),
            )

    stopping = False

    def _stt_on_result(result: TranscriptionResult | TranscriberError) -> None:
        if not stopping:
            _on_transcription_result(result, reply_worker, command_dispatcher)

    worker = TranscriptionWorker(transcriber, on_result=_stt_on_result)

    def _on_ptt_event(name: str, payload: dict) -> None:
        """Из control-потока PTT: enqueue WAV / отмена устаревшего ответа; не блокирует [У6]."""
        if name == "recording_started":
            if reply_worker is not None:
                reply_worker.cancel_pending()  # У4: новый PTT отменяет ответ
            return
        if name != "recording_stopped":
            return
        path_str = payload.get("path")
        if not path_str:
            return
        if not worker.enqueue(Path(path_str)):
            log.info("WAV не поставлен в очередь STT: %s", path_str)

    controller = PttController(
        recorder=recorder,
        ptt_key=cfg.ptt_key,
        max_duration_s=cfg.max_duration_s,
        on_event=_on_ptt_event,
    )
    event_queue: queue.Queue = queue.Queue()
    stop_event = threading.Event()

    def emergency_finalize() -> None:
        stop_event.set()
        event_queue.put(("cmd", "quit"))
        with contextlib.suppress(Exception):
            controller.shutdown()

    listener = make_listener(event_queue)

    def _stt_load_thread() -> None:
        """Загрузка модели вне control-потока: PTT работает и до готовности STT [У6]."""
        try:
            transcriber.load()
            log.info("STT активирован (is_ready=True)")
            if managed and not stopping:
                print("[CONTROL] stt-ready", flush=True)
        except TranscriberError as exc:
            log.error("STT отключён, PTT продолжает работу: %s", exc)
        except Exception as exc:  # защита фонового потока
            log.error("Неожиданная ошибка загрузки STT (%s): %s", "load", exc)

    def _tts_load_thread() -> None:
        """Загрузка/проверка TTS вне control-потока [У6]; ошибка → text-only ответы."""
        if tts is None:
            return
        try:
            tts.load()
            log.info("TTS активирован (is_ready=True)")
        except TtsError as exc:
            log.error("TTS отключён, ответы будут текстом: %s", exc)
        except Exception as exc:
            log.error("Неожиданная ошибка загрузки TTS (%s): %s", "tts-load", exc)

    load_thread = None
    try:
        try:
            recorder.prepare()
        except Exception as exc:
            log.error("%s", exc)
            raise SystemExit(1) from exc
        _install_console_handler(emergency_finalize)
        listener.start()
        worker.start()
        if reply_worker is not None:
            reply_worker.start()
        load_thread = threading.Thread(target=_stt_load_thread, name="stt-load", daemon=True)
        load_thread.start()
        if tts is not None:
            threading.Thread(target=_tts_load_thread, name="tts-load", daemon=True).start()
        threading.Thread(
            target=_stdin_loop,
            args=(event_queue,),
            kwargs={"quit_on_eof": managed},
            name="stdin",
            daemon=True,
        ).start()

        log.info(
            "MartinVoice %s запущен: PTT=%s, %d Гц, %d кан., лимит %.0f с, выход: %s",
            __version__,
            cfg.ptt_key,
            cfg.sample_rate,
            cfg.channels,
            cfg.max_duration_s,
            out_dir,
        )
        log.info("Удерживайте %s для записи. Команды: list / use N / quit", cfg.ptt_key)
        log.info("STT: загрузка модели в фоне; распознавание после ready")
        if reply_worker is not None:
            log.info("Reply: LLM+TTS в фоне; новый PTT отменяет устаревший ответ")
        else:
            log.info("Reply отключён — работает только STT (как в Этапе 2)")

        while not stop_event.is_set():
            try:
                kind, payload = event_queue.get(timeout=0.05)
            except queue.Empty:
                controller.tick()
                continue
            if kind == "down":
                controller.on_key_down(payload)
            elif kind == "up":
                controller.on_key_up(payload)
            elif kind == "cmd" and not _handle_command(payload, cfg, config_file, recorder):
                stop_event.set()
            controller.tick()
    except KeyboardInterrupt:
        log.info("Ctrl+C — выход")
    finally:
        stopping = True
        cleanup_ok = True

        def cleanup_stt() -> None:
            _shutdown_worker(worker)

        def cleanup_reply() -> None:
            _shutdown_reply(reply_worker)

        def cleanup_commands() -> None:
            if command_dispatcher is not None:
                command_dispatcher.close()

        def cleanup_load() -> None:
            if load_thread is not None:
                load_thread.join()

        for cleanup in (
            controller.shutdown,
            recorder.close,
            listener.stop,
            cleanup_commands,
            cleanup_stt,
            cleanup_load,
            cleanup_reply,
        ):
            try:
                cleanup()
            except Exception as exc:
                log.warning("Ошибка при очистке %s: %s", cleanup.__name__, exc)
                cleanup_ok = False
        if cleanup_ok:
            log.info("MartinVoice остановлен, аудиоресурсы освобождены")
        else:
            log.warning("MartinVoice остановлен, очистка завершилась с ошибками")
            if managed:
                return 1
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="martin_voice",
        description="MartinVoice: запись PTT, локальный STT и голосовой ответ (Stage 3).",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="показать аудиоустройства ввода и выйти",
    )
    parser.add_argument(
        "--mode",
        choices=("voice", "text", "stt"),
        default=None,
        help=(
            "вариант голосового ответа на этот запуск (не пишется в config.json): "
            "voice — STT+LLM+озвучка (по умолчанию); "
            "text — STT+LLM, ответ текстом без озвучки; "
            "stt — только распознавание (как Этап 2)"
        ),
    )
    parser.add_argument(
        "--tts",
        choices=("piper", "mimo"),
        default=None,
        help="TTS-бэкенд на этот запуск: piper (локально) | mimo (MiMo-V2.5-TTS, облако)",
    )
    parser.add_argument(
        "--mock-llm",
        action="store_true",
        help=(
            "поднять локальный мок OpenAI-совместимого LLM внутри процесса "
            "(проверка цепочки без внешнего API и ключа)"
        ),
    )
    parser.add_argument("--gui-device", help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"MartinVoice {__version__}")
    return parser.parse_args(argv)


def apply_mode(cfg: Config, mode: str | None, tts: str | None = None) -> Config:
    """Переопределяет reply/tts по режиму запуска (только в памяти, config.json не трогаем)."""
    if mode == "voice":
        cfg.reply_enabled = True
        cfg.tts_enabled = True
    elif mode == "text":
        cfg.reply_enabled = True
        cfg.tts_enabled = False
    elif mode == "stt":
        cfg.reply_enabled = False
    if tts in ("piper", "mimo"):
        cfg.tts_backend = tts
    return cfg


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    args = parse_args(argv)
    cfg = load_config(config_path(BASE_DIR))
    if args.list_devices:
        setup_logging("INFO")
        try:
            print(format_device_table(list_input_devices(cfg.sample_rate, cfg.channels)))
        except Exception as exc:
            log.error("Не удалось получить список аудиоустройств: %s", exc)
            return 1
        return 0

    if args.gui_device is not None:
        import json

        from martin_voice.gui_devices import resolve

        try:
            saved = json.loads(args.gui_device)
            if not isinstance(saved, dict):
                raise ValueError("Invalid microphone identity")
            cfg.device = resolve(saved, list_input_devices(cfg.sample_rate, cfg.channels)).index
        except (ValueError, OSError):
            print("[CONTROL] ERROR: Микрофон недоступен. Обновите список устройств.", flush=True)
            return 1
        cfg.command_enabled = True
        cfg.reply_enabled = False
        cfg.tts_enabled = False
    cfg = apply_mode(cfg, args.mode, args.tts)
    setup_logging(cfg.log_level, log_dir=BASE_DIR / "logs")

    mock_server = None
    if args.mock_llm:
        from martin_voice.llm.mock_server import start_mock_llm

        cfg.reply_enabled = True
        cfg.tts_enabled = True
        mock_server, base_url = start_mock_llm()
        cfg.llm_base_url = base_url
        if not os.environ.get(cfg.llm_api_key_env):
            os.environ[cfg.llm_api_key_env] = "mock-key"  # только в этом процессе
        log.info("Mock LLM: %s (ключ env подставлен для теста)", cfg.llm_api_key_env)
    try:
        if args.gui_device is not None:
            log.info("Управляемый STT: runtime PID=%d, модуль martin_voice (не GUI)", os.getpid())
            # Windows native NumPy DLL initialization can hang on first import
            # from stt-load with CREATE_NO_WINDOW. Warm imports in the CHILD main
            # thread; model loading stays in the existing background worker.
            try:
                importlib.import_module("faster_whisper")
            except ImportError:
                log.error("STT: faster-whisper недоступен в выбранном окружении")
                return 1
            return run_app(cfg, managed=True)
        return run_app(cfg)
    finally:
        if mock_server is not None:
            from martin_voice.llm.mock_server import stop_mock_llm

            stop_mock_llm(mock_server)


if __name__ == "__main__":
    raise SystemExit(main())
