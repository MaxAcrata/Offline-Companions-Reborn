"""Распознавание WAV через faster-whisper и фоновый обработчик очереди.

Этапы ошибок (TranscriberError.stage): load | validate | transcribe | worker | shutdown.
PTT и запись не зависят от STT: ошибка load только отключает распознавание.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

EXPECTED_SAMPWIDTH_BYTES = 2  # PCM 16-bit
EXPECTED_CHANNELS = 1  # mono
EXPECTED_FRAMERATE = 16000  # 16 kHz

QUEUE_MAX_SIZE = 8
SENTINEL: object = object()  # маркер завершения worker (отличается от Path)

STAGE_LOAD = "load"
STAGE_VALIDATE = "validate"
STAGE_TRANSCRIBE = "transcribe"
STAGE_WORKER = "worker"
STAGE_SHUTDOWN = "shutdown"


class TranscriberError(Exception):
    """Ошибка STT с указанием этапа обработки."""

    def __init__(self, stage: str, message: str) -> None:
        self.stage = stage
        super().__init__(f"[{stage}] {message}")


@dataclass(frozen=True)
class TranscriptionResult:
    """Результат распознавания одного WAV."""

    path: Path
    text: str
    language: str | None
    duration_s: float
    processing_s: float
    empty: bool


@dataclass(frozen=True)
class ShutdownReport:
    """Итог остановки worker: без ложного «остановлен» при join-timeout."""

    thread_stopped: bool
    remaining_tasks: int
    in_progress: str | None  # путь WAV, который распознаётся на момент timeout
    timed_out: bool


def validate_wav(path: Path) -> float:
    """Строгая проверка WAV: PCM 16-bit, mono, 16 kHz, nframes > 0.

    Returns:
        Длительность аудио в секундах.

    Raises:
        TranscriberError: файл отсутствует, битый или не соответствует формату.
    """
    if not path.exists():
        raise TranscriberError(STAGE_VALIDATE, f"WAV отсутствует: {path}")
    try:
        with wave.open(str(path), "rb") as wf:
            sampwidth = wf.getsampwidth()
            channels = wf.getnchannels()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
    except wave.Error as exc:
        raise TranscriberError(STAGE_VALIDATE, f"WAV повреждён или не WAV: {path}: {exc}") from exc
    except OSError as exc:
        raise TranscriberError(STAGE_VALIDATE, f"Не удалось прочитать WAV {path}: {exc}") from exc

    problems: list[str] = []
    if sampwidth != EXPECTED_SAMPWIDTH_BYTES:
        problems.append(f"sampwidth={sampwidth} (ожидается {EXPECTED_SAMPWIDTH_BYTES}, PCM 16-bit)")
    if channels != EXPECTED_CHANNELS:
        problems.append(f"channels={channels} (ожидается {EXPECTED_CHANNELS}, mono)")
    if framerate != EXPECTED_FRAMERATE:
        problems.append(f"framerate={framerate} (ожидается {EXPECTED_FRAMERATE}, 16 kHz)")
    if nframes <= 0:
        problems.append(f"nframes={nframes} (ожидается > 0)")
    if problems:
        raise TranscriberError(STAGE_VALIDATE, f"Некорректный WAV {path}: " + "; ".join(problems))
    return nframes / framerate


class SpeechTranscriber:
    """Управление моделью faster-whisper: однократная загрузка и распознавание WAV.

    load() не вызывается из control-потока PTT. is_ready становится True
    только после успешной загрузки.
    """

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        download_root: Path | None = None,
        local_files_only: bool = False,
        model_factory: Callable[..., object] | None = None,
        language: str | None = None,
    ) -> None:
        self._language = language
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._download_root = download_root
        self._local_files_only = local_files_only
        self._model_factory = model_factory
        self._model: object | None = None
        self._ready = False
        self._load_seconds: float | None = None
        self._lock = threading.Lock()

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def load_seconds(self) -> float | None:
        return self._load_seconds

    def load(self) -> None:
        """Однократная загрузка модели. Ошибка → TranscriberError(stage='load'), is_ready=False."""
        with self._lock:
            if self._ready:
                return
            started = time.monotonic()
            try:
                if self._model_factory is not None:
                    self._model = self._model_factory(
                        self._model_size,
                        device=self._device,
                        compute_type=self._compute_type,
                        download_root=str(self._download_root) if self._download_root else None,
                        local_files_only=self._local_files_only,
                    )
                else:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        self._model_size,
                        device=self._device,
                        compute_type=self._compute_type,
                        download_root=str(self._download_root) if self._download_root else None,
                        local_files_only=self._local_files_only,
                    )
            except Exception as exc:
                self._model = None
                self._ready = False
                log.error("Ошибка загрузки модели STT (%s): %s", STAGE_LOAD, exc)
                raise TranscriberError(STAGE_LOAD, f"Не удалось загрузить модель: {exc}") from exc
            self._load_seconds = time.monotonic() - started
            self._ready = True
            log.info(
                "Модель STT загружена: %s, device=%s, compute_type=%s, %.2f с",
                self._model_size,
                self._device,
                self._compute_type,
                self._load_seconds,
            )

    def transcribe(self, wav_path: Path) -> TranscriptionResult:
        """Распознавание WAV. Строгая валидация до вызова модели.

        Raises:
            TranscriberError: STT не ready, некорректный WAV или ошибка распознавания.
        """
        if not self._ready or self._model is None:
            raise TranscriberError(STAGE_TRANSCRIBE, "STT не готов (модель не загружена)")
        duration_s = validate_wav(wav_path)
        started = time.monotonic()
        try:
            segments_iter, info = self._model.transcribe(
                str(wav_path),
                language=self._language,
                log_progress=False,
                **(
                    {"task": "transcribe", "temperature": 0, "condition_on_previous_text": False}
                    if self._language == "ru"
                    else {}
                ),
            )
            segments = list(segments_iter)
        except TranscriberError:
            raise
        except Exception as exc:
            log.error("Ошибка распознавания %s (%s): %s", wav_path, STAGE_TRANSCRIBE, exc)
            raise TranscriberError(
                STAGE_TRANSCRIBE, f"Ошибка faster-whisper для {wav_path}: {exc}"
            ) from exc
        processing_s = time.monotonic() - started
        text = "".join(seg.text for seg in segments).strip()
        language = getattr(info, "language", None) if info is not None else None
        empty = not text
        if empty:
            log.info("Речь не распознана: %s (%.2f с)", wav_path, duration_s)
        else:
            log.info(
                "Распознано (%s, %.2f с аудио, %.2f с обработки): %s",
                language or "?",
                duration_s,
                processing_s,
                text,
            )
        return TranscriptionResult(
            path=wav_path,
            text=text,
            language=language,
            duration_s=duration_s,
            processing_s=processing_s,
            empty=empty,
        )


class TranscriptionWorker:
    """Один фоновый поток + bounded queue. Последовательная обработка WAV.

    shutdown() честен: thread_stopped=True только при подтверждённом join.
    Не прерывает выполняющийся inference принудительно. WAV не удаляет.
    """

    def __init__(
        self,
        transcriber: SpeechTranscriber,
        maxsize: int = QUEUE_MAX_SIZE,
        on_result: Callable[[TranscriptionResult | TranscriberError], None] | None = None,
    ) -> None:
        self._transcriber = transcriber
        self._queue: queue.Queue[Path | object] = queue.Queue(maxsize=maxsize)
        self._on_result = on_result
        self._thread: threading.Thread | None = None
        self._stop_requested = threading.Event()
        self._current: str | None = None  # путь WAV в текущем inference
        self._current_lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def pending_count(self) -> int:
        return self._queue.qsize()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._thread = threading.Thread(target=self._run, name="stt-worker", daemon=True)
        self._thread.start()

    def enqueue(self, wav_path: Path) -> bool:
        """Ставит WAV в очередь. False — очередь полна или worker не запущен."""
        if not self._transcriber.is_ready:
            log.warning("STT не готов, запись %s пропущена (%s)", wav_path, STAGE_TRANSCRIBE)
            return False
        if self._thread is None or not self._thread.is_alive():
            log.warning("Worker STT не запущен, запись %s пропущена (%s)", wav_path, STAGE_WORKER)
            return False
        try:
            self._queue.put_nowait(wav_path)
        except queue.Full:
            log.warning(
                "Очередь STT переполнена (maxsize=%d), запись %s отклонена (%s)",
                self._queue.maxsize,
                wav_path,
                STAGE_WORKER,
            )
            return False
        return True

    def shutdown(self, timeout: float = 5.0) -> ShutdownReport:
        """Останавливает worker. Не утверждает остановку без подтверждённого join.

        - учитывает заполненную очередь при отправке sentinel;
        - не прерывает текущий inference принудительно;
        - логирует оставшиеся задания и незавершённое распознавание;
        - не удаляет WAV.
        """
        if self._thread is None:
            return ShutdownReport(
                thread_stopped=True, remaining_tasks=0, in_progress=None, timed_out=False
            )
        self._stop_requested.set()
        sentinel_queued = self._put_sentinel(timeout)
        self._thread.join(timeout=timeout)
        alive = self._thread.is_alive()
        remaining = self._queue.qsize()
        with self._current_lock:
            in_progress = self._current
        timed_out = alive
        if remaining:
            log.warning(
                "Shutdown STT: в очереди осталось заданий: %d (%s)",
                remaining,
                STAGE_SHUTDOWN,
            )
        if in_progress is not None:
            log.warning(
                "Shutdown STT: распознавание не завершено: %s (%s); принудительно не прерывается",
                in_progress,
                STAGE_SHUTDOWN,
            )
        if alive:
            log.warning(
                "Shutdown STT: поток НЕ завершился за %.1f с (thread_stopped=False) (%s)",
                timeout,
                STAGE_SHUTDOWN,
            )
        elif not sentinel_queued and remaining >= 0:
            # sentinel мог не встать, но поток мог завершиться по stop_requested
            log.debug("Shutdown STT: поток завершён, sentinel=%s", sentinel_queued)
        if not alive:
            log.info(
                "Shutdown STT: поток остановлен, осталось заданий: %d (%s)",
                remaining,
                STAGE_SHUTDOWN,
            )
        return ShutdownReport(
            thread_stopped=not alive,
            remaining_tasks=remaining,
            in_progress=in_progress,
            timed_out=timed_out,
        )

    def _put_sentinel(self, timeout: float) -> bool:
        """Доставляет sentinel в очередь с учётом возможного переполнения.

        Returns True, если sentinel гарантированно поставлен.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self._queue.put_nowait(SENTINEL)
                return True
            except queue.Full:
                # очередь полна: worker ещё ест задания; не теряем sentinel молча
                time.sleep(0.01)
                continue
        log.warning(
            "Не удалось поставить sentinel в очередь STT за %.1f с (очередь полна) (%s)",
            timeout,
            STAGE_SHUTDOWN,
        )
        return False

    def _run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                if self._stop_requested.is_set():
                    # очередь пуста и остановка запрошена — выходим без sentinel
                    break
                continue
            if item is SENTINEL:
                break
            if self._stop_requested.is_set():
                # остановка запрошена: можно не обрабатывать остаток, но логируем
                log.info(
                    "Shutdown STT: задание пропущено при остановке: %s (%s)",
                    item,
                    STAGE_SHUTDOWN,
                )
                self._queue.task_done()
                continue
            if not isinstance(item, Path):
                log.warning("Неожиданный тип задания в очереди STT: %r (%s)", item, STAGE_WORKER)
                self._queue.task_done()
                continue
            with self._current_lock:
                self._current = str(item)
            try:
                result = self._transcriber.transcribe(item)
            except TranscriberError as exc:
                log.error("Остановка задания STT %s: %s", item, exc)
                self._notify(exc)
            except Exception as exc:  # worker не должен падать
                log.error("Неожиданная ошибка worker STT %s (%s): %s", item, STAGE_WORKER, exc)
                self._notify(TranscriberError(STAGE_WORKER, str(exc)))
            else:
                self._notify(result)
            finally:
                with self._current_lock:
                    self._current = None
                self._queue.task_done()

    def _notify(self, result: TranscriptionResult | TranscriberError) -> None:
        if self._on_result is None:
            return
        try:
            self._on_result(result)
        except Exception as exc:
            log.warning("Ошибка on_result callback (%s): %s", STAGE_WORKER, exc)
