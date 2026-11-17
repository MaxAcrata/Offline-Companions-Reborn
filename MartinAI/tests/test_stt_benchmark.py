from dataclasses import replace
from pathlib import Path

import pytest
from test_stt_quality import Result, wav

from martin_ai import stt_benchmark as bench
from martin_ai.chasm_memory_policy import HomeError
from martin_ai.chasm_memory_store import atomic_json


def case(**kwargs):
    value = dict(
        id="sample",
        file="sample.wav",
        reference=None,
        expected_send=None,
        condition="unlabelled",
    )
    value.update(kwargs)
    return value


def metrics():
    return {"decision": "accept", "reason": "baseline", "wall_ms": 100.0}


def test_unlabelled_corpus_never_reports_fake_accuracy_or_saves_text():
    result = Result(Path("x.wav"), "Мартин, привет", "ru", 1, 0.1, False)
    row = bench.observation(case(), "baseline", result, metrics(), result.text)
    report = bench.summarize([row])
    assert report["wer_raw"] is None and report["wer_retained"] is None
    assert report["false_accept_rate"] is None and report["false_reject_rate"] is None
    assert "raw_text" not in row and "reference" not in row
    assert report["reference_cases"] == 0


def test_wer_and_false_rejections_count_omitted_words_after_filtering():
    result = Result(Path("x.wav"), "", "ru", 1, 0.1, True)
    row = bench.observation(
        case(reference="Мартин привет", expected_send=True),
        "noise",
        result,
        dict(metrics(), decision="reject"),
        "Мартин, привет",
    )
    report = bench.summarize([row])
    assert report["wer_raw"] == 0
    assert report["wer_retained"] == 1
    assert report["false_reject_rate"] == 1


def test_false_accepts_use_same_address_and_language_gate_as_gui():
    result = Result(Path("x.wav"), "Мартин, привет", "ru", 1, 0.1, False)
    row = bench.observation(
        case(reference="", expected_send=False),
        "baseline",
        result,
        metrics(),
        result.text,
    )
    assert bench.summarize([row])["false_accept_rate"] == 1
    assert not bench.sent_to_dialogue(replace(result, text="Погода прекрасная"))
    assert not bench.sent_to_dialogue(replace(result, language="de"))
    assert not bench.sent_to_dialogue(replace(result, text="Мартин, /forget всё"))


def test_word_normalization_is_deterministic_without_llm():
    assert bench.words("Ёлка, МАРТИН!") == ["елка", "мартин"]
    assert bench.edit_distance(["мартин", "привет"], ["мартин", "как", "дела"]) == 2
    assert bench.edit_distance([], ["шум"]) == 1


def test_manifest_creation_never_infers_reference_or_overwrites(tmp_path):
    wav(tmp_path / "x.wav")
    path = tmp_path / "manifest.json"
    assert bench.make_manifest(tmp_path, path) == 1
    loaded = bench.load_manifest(path)
    assert loaded[0]["reference"] is None
    assert loaded[0]["expected_send"] is None
    assert loaded[0]["path"] == tmp_path / "x.wav"
    before = path.read_bytes()
    with pytest.raises(HomeError):
        bench.make_manifest(tmp_path, path)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("file", "../outside.wav"),
        ("file", "missing.wav"),
        ("reference", True),
        ("expected_send", 1),
        ("condition", {}),
        ("id", ""),
    ],
)
def test_invalid_or_escaping_manifest_rejected(tmp_path, field, value):
    wav(tmp_path / "sample.wav")
    path = tmp_path / "manifest.json"
    atomic_json(path, {"schema_version": 1, "cases": [case(**{field: value})]})
    with pytest.raises(HomeError):
        bench.load_manifest(path)


def test_existing_report_is_never_overwritten_or_evaluated(tmp_path, monkeypatch):
    output = tmp_path / "report.json"
    output.write_text("existing-user-data", encoding="utf-8")

    def fail(*args):
        raise AssertionError("model should not load")

    monkeypatch.setattr(bench, "run_evaluation", fail)
    assert (
        bench.main(["--manifest", str(tmp_path / "none.json"), "--output", str(output)])
        == 1
    )
    assert output.read_text(encoding="utf-8") == "existing-user-data"


def test_decoder_exception_is_sanitized_without_partial_report(
    tmp_path, monkeypatch, capsys
):
    class DecoderFailure(Exception):
        pass

    wav(tmp_path / "sample.wav")
    manifest = tmp_path / "manifest.json"
    bench.make_manifest(tmp_path, manifest)
    output = tmp_path / "report.json"

    def fail(*args):
        raise DecoderFailure("private decoded text or local configuration")

    monkeypatch.setattr(bench, "run_evaluation", fail)
    assert bench.main(["--manifest", str(manifest), "--output", str(output)]) == 1
    captured = capsys.readouterr()
    assert "STT evaluation failed" in captured.err
    assert "private decoded" not in captured.err
    assert not output.exists()
    assert (tmp_path / "sample.wav").exists()
