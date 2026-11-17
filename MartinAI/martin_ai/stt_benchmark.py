"""Offline paired RU STT evaluation; no microphone, Bridge, dialogue or playback."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import statistics
import sys
import time
from importlib.metadata import version
from pathlib import Path

from .character_launcher import load_settings, verify_combat
from .chasm_memory_policy import HomeError, bound, read_json
from .chasm_memory_store import atomic_json
from .stt_quality import PROFILES, RussianTranscriber, options_for
from .voice_dialogue import VoiceAdmission

PROJECT = Path(__file__).resolve().parents[1]
CONDITIONS = {"unlabelled", "quiet", "tv", "noise", "silence", "unaddressed", "other"}


def words(text):
    return re.findall(r"\w+", text.casefold().replace("ё", "е"))


def edit_distance(reference, hypothesis):
    previous = list(range(len(hypothesis) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, actual in enumerate(hypothesis, 1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[column] + 1,
                    previous[column - 1] + (expected != actual),
                )
            )
        previous = current
    return previous[-1]


def make_manifest(directory, output):
    directory = directory.resolve()
    if output.exists() or output.parent.resolve() != directory:
        raise HomeError("manifest_must_be_new_and_next_to_wavs")
    cases = [
        {
            "id": p.stem,
            "file": p.name,
            "reference": None,
            "expected_send": None,
            "condition": "unlabelled",
        }
        for p in sorted(directory.glob("*.wav"))
        if p.is_file()
    ]
    if not 1 <= len(cases) <= 200:
        raise HomeError("invalid_case_count")
    atomic_json(output, {"schema_version": 1, "cases": cases})
    return len(cases)


def load_manifest(path):
    data = read_json(path)
    if (
        set(data) != {"schema_version", "cases"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
    ):
        raise HomeError("invalid_stt_manifest")
    cases = data["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= 200:
        raise HomeError("invalid_case_count")
    seen, result = set(), []
    for item in cases:
        if (
            not isinstance(item, dict)
            or set(item) != {"id", "file", "reference", "expected_send", "condition"}
            or not isinstance(item["id"], str)
            or not 1 <= len(item["id"]) <= 100
            or item["id"] in seen
            or not isinstance(item["file"], str)
            or Path(item["file"]).is_absolute()
            or (
                item["reference"] is not None
                and (
                    not isinstance(item["reference"], str)
                    or len(item["reference"]) > 4000
                )
            )
            or (
                item["expected_send"] is not None
                and type(item["expected_send"]) is not bool
            )
            or not isinstance(item["condition"], str)
            or item["condition"] not in CONDITIONS
        ):
            raise HomeError("invalid_stt_case")
        audio = bound(path.parent / item["file"], path.parent)
        if (
            not audio.is_file()
            or audio.suffix.casefold() != ".wav"
            or audio.stat().st_size > 32 * 1024 * 1024
        ):
            raise HomeError("invalid_stt_wav")
        seen.add(item["id"])
        result.append(dict(item, path=audio))
    return result


def sent_to_dialogue(result):
    admission = VoiceAdmission()
    admission.ready = True
    return (
        admission.event(
            {
                "stage": "recognized",
                "utterance": "evaluation",
                "language": result.language,
                "text": result.text,
            }
        )
        is not None
    )


def observation(case, profile, result, metrics, raw_text, include_text=False):
    reference = case["reference"]
    normalized = None if reference is None else words(reference)
    raw_errors = (
        None if normalized is None else edit_distance(normalized, words(raw_text))
    )
    retained_errors = (
        None if normalized is None else edit_distance(normalized, words(result.text))
    )
    row = dict(
        metrics,
        id=case["id"],
        profile=profile,
        condition=case["condition"],
        expected_send=case["expected_send"],
        would_send=sent_to_dialogue(result),
        reference_words=None if normalized is None else len(normalized),
        raw_word_errors=raw_errors,
        retained_word_errors=retained_errors,
    )
    if include_text:
        row.update(reference=reference, raw_text=raw_text, retained_text=result.text)
    return row


def summarize(rows):
    if not rows:
        return {"count": 0}
    references = [r for r in rows if r["reference_words"] is not None]
    denominator = sum(r["reference_words"] for r in references)
    positives = [r for r in rows if r["expected_send"] is True]
    negatives = [r for r in rows if r["expected_send"] is False]
    times = sorted(r["wall_ms"] for r in rows)
    return {
        "count": len(rows),
        "reference_cases": len(references),
        "wer_raw": sum(r["raw_word_errors"] for r in references) / denominator
        if denominator
        else None,
        "wer_retained": sum(r["retained_word_errors"] for r in references) / denominator
        if denominator
        else None,
        "positive_cases": len(positives),
        "negative_cases": len(negatives),
        "false_accept_rate": sum(r["would_send"] for r in negatives) / len(negatives)
        if negatives
        else None,
        "false_reject_rate": sum(not r["would_send"] for r in positives)
        / len(positives)
        if positives
        else None,
        "would_send_count": sum(r["would_send"] for r in rows),
        "quality_reject_count": sum(r["decision"] == "reject" for r in rows),
        "median_wall_ms": round(statistics.median(times), 2),
        "p95_wall_ms": round(times[math.ceil(0.95 * len(times)) - 1], 2),
    }


def run_evaluation(cases, profiles, repeats=1, include_text=False, progress=print):
    settings = load_settings(PROJECT)
    combat = Path(settings["voice_project"])
    verify_combat(PROJECT, combat)
    sys.path.insert(0, str(combat / "MartinVoice"))
    from faster_whisper import WhisperModel
    from martin_voice.speech.transcriber import (
        SpeechTranscriber,
        TranscriptionResult,
        validate_wav,
    )

    started = time.monotonic()
    model = WhisperModel(
        "small",
        device="cpu",
        compute_type="int8",
        download_root=str(combat / "MartinVoice/models/whisper"),
        local_files_only=True,
    )
    load_s = time.monotonic() - started
    pipelines = {
        p: RussianTranscriber(
            SpeechTranscriber,
            validate_wav,
            TranscriptionResult,
            p,
            lambda *a, **k: None,
            model_factory=lambda *a, **k: model,
            download_root=combat / "MartinVoice/models/whisper",
        )
        for p in profiles
    }
    for pipeline in pipelines.values():
        pipeline.load()
    warm = max(cases, key=lambda c: c["path"].stat().st_size)
    for pipeline in pipelines.values():
        pipeline.transcribe(warm["path"])
    rows = []
    for repeat in range(repeats):
        for number, case in enumerate(cases):
            order = (
                list(profiles)
                if (number + repeat) % 2 == 0
                else list(reversed(profiles))
            )
            for profile in order:
                pipeline = pipelines[profile]
                result = pipeline.transcribe(case["path"])
                row = observation(
                    case,
                    profile,
                    result,
                    pipeline.last,
                    pipeline.last_text,
                    include_text,
                )
                row["repeat"] = repeat + 1
                rows.append(row)
            progress(
                f"STT evaluation: {repeat + 1}/{repeats}, {number + 1}/{len(cases)}"
            )
    return {
        "schema_version": 1,
        "model": "small/cpu/int8/ru/local-only",
        "faster_whisper": version("faster-whisper"),
        "ctranslate2": version("ctranslate2"),
        "model_load_s": round(load_s, 3),
        "repeats": repeats,
        "warmup_excluded": True,
        "profile_options": {p: options_for(p) for p in profiles},
        "summary": {
            p: summarize([r for r in rows if r["profile"] == p]) for p in profiles
        },
        "by_condition": {
            p: {
                condition: summarize(
                    [
                        r
                        for r in rows
                        if r["profile"] == p and r["condition"] == condition
                    ]
                )
                for condition in sorted({r["condition"] for r in rows})
            }
            for p in profiles
        },
        "rows": rows,
        "accuracy_claim": "requires_human_references_and_noise_labels",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--make-manifest", type=Path, metavar="WAV_DIRECTORY")
    mode.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--profiles", nargs="+", choices=list(PROFILES), default=list(PROFILES)
    )
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=1)
    parser.add_argument(
        "--include-text",
        action="store_true",
        help="Opt-in local report with transcript text",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    try:
        if args.output.exists():
            raise HomeError("report_exists_no_overwrite")
        if args.make_manifest:
            print("Manifest cases:", make_manifest(args.make_manifest, args.output))
            return 0
        cases = load_manifest(args.manifest.resolve())
        report = run_evaluation(
            cases, list(dict.fromkeys(args.profiles)), args.repeats, args.include_text
        )
        atomic_json(args.output, report)
        print(json.dumps(report["summary"], ensure_ascii=False))
        return 0
    except Exception:  # CLI boundary: native/decoder errors must not expose data.
        print(
            "STT evaluation failed: check local WAV/manifest/model. "
            "Existing files unchanged.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
