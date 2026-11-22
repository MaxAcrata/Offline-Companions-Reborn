import json
import wave

import pytest

from martin_ai.a14_benchmark import main, measure, select_wavs
from martin_ai.latency_stats import summarize, summarize_stages


def test_percentiles_require_twenty_successes():
    assert summarize(range(1, 21)) == dict(
        n=20, median_ms=10.5, p95_ms=19, min_ms=1, max_ms=20
    )
    assert summarize([2, 4])["p95_ms"] is None
    assert summarize([])["median_ms"] is None


@pytest.mark.parametrize("value", [True, -1, float("nan"), float("inf"), "secret"])
def test_invalid_samples(value):
    with pytest.raises(ValueError):
        summarize([value])


def test_failed_measurement_keeps_type_without_sensitive_message():
    samples = []

    def fail():
        raise RuntimeError("private-token-and-path")

    with pytest.raises(RuntimeError):
        measure(samples, "test", fail)
    assert "private-token" not in json.dumps(samples)
    assert summarize_stages(samples)["test"]["n"] == 0
    assert summarize_stages(samples)["test"]["errors"] == 1


def test_wav_selection_rejects_wrong_format_and_short_audio(tmp_path):
    for name, rate, frames in [
        ("ok", 16000, 8000),
        ("short", 16000, 100),
        ("wrong", 8000, 8000),
    ]:
        with wave.open(str(tmp_path / (name + ".wav")), "wb") as f:
            f.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            f.writeframes(b"\0\0" * frames)
    assert select_wavs(tmp_path, 1) == [tmp_path / "ok.wav"]
    with pytest.raises(ValueError, match="insufficient"):
        select_wavs(tmp_path, 2)


def test_cli_refuses_existing_output_before_runtime(tmp_path):
    output = tmp_path / "result.json"
    output.write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit):
        main(["--runtime", str(tmp_path), "--output", str(output)])
    assert output.read_text() == "keep"


def test_cli_minimum_sample_count(tmp_path):
    with pytest.raises(SystemExit):
        main(
            [
                "--runtime",
                str(tmp_path),
                "--count",
                "19",
                "--output",
                str(tmp_path / "out.json"),
            ]
        )


def test_backend_primes_once_before_ready_and_never_plays():
    from unittest.mock import Mock

    from martin_live.voice_worker import Backend

    synth = Mock()
    backend = Backend(synth)
    backend.load()
    backend.load()
    assert backend.ready
    synth.load.assert_called_once_with()
    synth.warmup.assert_called_once_with()
    synth.synthesize.assert_not_called()


def test_warmup_failure_never_claims_readiness_or_retries():
    from unittest.mock import Mock

    from martin_live.voice_worker import Backend

    synth = Mock()
    synth.warmup.side_effect = RuntimeError("warmup-failed")
    backend = Backend(synth)
    with pytest.raises(RuntimeError):
        backend.load()
    assert not backend.ready and backend.failed
    with pytest.raises(RuntimeError, match="speech_unavailable"):
        backend.load()
    synth.load.assert_called_once()
    synth.warmup.assert_called_once()


def test_silero_warmup_only_synthesizes_fixed_local_text():
    from unittest.mock import Mock

    from martin_live.silero import SileroSynthesizer

    synth = object.__new__(SileroSynthesizer)
    synth.synthesize = Mock()
    synth.warmup()
    synth.synthesize.assert_called_once_with(
        "Проверка задержки. Я готов продолжать разговор.", "ru"
    )
