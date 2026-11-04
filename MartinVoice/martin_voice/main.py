"""Запуск MartinVoice: выбор микрофона, PTT-цикл, корректное завершение."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import logging
import queue
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from martin_voice import __version__
from martin_voice.applog import setup_logging
from martin_voice.audio_input import format_device_table, list_input_devices
from martin_voice.audio_storage import WavRecorder
from martin_voice.config import Config, config_path, load_config, save_config
from martin_voice.push_to_talk import PTT_KEYS, PttController, make_listener
from martin_voice.speech.transcriber import (
    SpeechTranscriber,
    TranscriberError,
    TranscriptionResult,
    TranscriptionWorker,
)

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


def _stdin_loop(event_queue: queue.Queue) -> None:
    try:
        for line in sys.stdin:
            event_queue.put(("cmd", line.strip()))
    except (OSError, ValueError):
        pass


def _on_transcription_result(result: TranscriptionResult | TranscriberError) -> None:
    """Вывод результата STT в консоль (вызывается из worker-потока)."""
    if isinstance(result, TranscriberError):
        log.error("STT: %s", result)
        return
    if result.empty:
        print(f"[STT] {result.path.name}: (речь не распознана)")
    else:
        print(f"[STT] {result.path.name} ({result.language or '?'}): {result.text}")


def _shutdown_worker(worker: TranscriptionWorker) -> None:
    """Корректная остановка STT-worker; WAV не удаляются."""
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


def run_app(cfg: Config) -> int:
    config_file = config_path(BASE_DIR)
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
    transcriber = SpeechTranscriber(download_root=BASE_DIR / "models" / "whisper")
    worker = TranscriptionWorker(transcriber, on_result=_on_transcription_result)

    def _on_ptt_event(name: str, payload: dict) -> None:
        """Из control-потока PTT: только enqueue готового WAV, без блокировки записи."""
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
        """Загрузка модели вне control-потока: PTT работает и до готовности STT."""
        try:
            transcriber.load()
            log.info("STT активирован (is_ready=True)")
        except TranscriberError as exc:
            log.error("STT отключён, PTT продолжает работу: %s", exc)
        except Exception as exc:  # защита фонового потока
            log.error("Неожиданная ошибка загрузки STT (%s): %s", "load", exc)

    try:
        try:
            recorder.prepare()
        except Exception as exc:
            log.error("%s", exc)
            raise SystemExit(1) from exc
        _install_console_handler(emergency_finalize)
        listener.start()
        worker.start()
        threading.Thread(target=_stt_load_thread, name="stt-load", daemon=True).start()
        threading.Thread(target=_stdin_loop, args=(event_queue,), name="stdin", daemon=True).start()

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
        cleanup_ok = True

        def cleanup_stt() -> None:
            _shutdown_worker(worker)

        for cleanup in (cleanup_stt, controller.shutdown, recorder.close, listener.stop):
            try:
                cleanup()
            except Exception as exc:
                log.warning("Ошибка при очистке %s: %s", cleanup.__name__, exc)
                cleanup_ok = False
        if cleanup_ok:
            log.info("MartinVoice остановлен, аудиоресурсы освобождены")
        else:
            log.warning("MartinVoice остановлен, очистка завершилась с ошибками")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="martin_voice",
        description="MartinVoice Stage 1: запись речи по удержанию Left Ctrl.",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="показать аудиоустройства ввода и выйти",
    )
    parser.add_argument("--version", action="version", version=f"MartinVoice {__version__}")
    return parser.parse_args(argv)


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

    setup_logging(cfg.log_level, log_dir=BASE_DIR / "logs")
    return run_app(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
