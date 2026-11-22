# A14.4 — offline baseline and Silero first-answer warmup

Developer: Codex. No reviewer assigned; no self-approval. Branch codex/a14-latency-baseline.
Base 8ecabeef; uncommitted source bundle SHA256 `faf672d4cea0f40de8f99beca03c108860b333f7e7b52cffc235197c12f4317f`.
Canonical evidence: docs/A14_LATENCY_BASELINE_RU.md.

1428 pytest passed (59.45 s); Ruff check/format and Bandit PASS.
20 WAV STT trials, 20 warm TTS trials, 20 GET health/state trials;
20 alternating fresh-process Silero startup pairs completed with no errors.
First synthesis after readiness median 1072.745 -> 122.083 ms.
Preparation median 2188.319 -> 3306.300 ms; combined preparation+first inference
median 3258.839 -> 3427.746 ms. This shifts cold work to readiness, not a total startup win.

Changed source files: MartinAI/martin_live/silero.py, MartinAI/martin_live/voice_worker.py, MartinAI/martin_ai/a14_benchmark.py, MartinAI/martin_ai/latency_stats.py, MartinAI/tests/test_a14_latency.py.
Statistics reject invalid/non-finite values; error messages and recognized text are not exported.
Raw numeric samples/corpus hashes remain ignored in MartinAI/.a14-latency.
No mic capture, playback, model/cloud questions, game POST, installs, commit or deployment.
Accepted A13/runtime/profile/user state preserved.

Full PTT-to-sound, LLM, recording/finalization/queues, output readiness/cancel/OFF
are NOT VERIFIED live. Do not mark all A14.4 complete or claim general conversation speedup.
Optional live-test question is pending; no dependent actions were taken.

## Live follow-up 2026-11-22

User completed local/OpenAI manual voice/sound probes and OFF/close.
No owned GUI/STT/TTS/Chasm/llama processes remained. Valheim/Git Map left running.
See docs/A14_LIVE_ACCEPTANCE_RU.md for exact samples and limitations.
This supersedes the earlier pending-live remarks, not the missing full-chain timing.
Production source unchanged; source bundle identity and previous tests still apply.
No commit, independent approval, merge or deployment.

## Stage timing follow-up

Current uncommitted source bundle supersedes the previous warmup-only bundle.
Added turn_timing.py and test_turn_timing.py; instrumented chasm_dialogue,
chasm_reflection, chasm_memory_a4, voice_dialogue and unified_gui.
Existing turn_metrics wire shape unchanged; separate bounded turn_stage_metrics.
No change to call ordering, pending/ready writes, freshness checks or game commands.
1441 tests passed in 58.96 s; Ruff check/format 101 files, Bandit and diff check PASS.
Tests use deterministic clocks to attribute 100 ms to each checkpoint with no
nested double count, validate model/factual paths and malformed numeric events.
No live probe has yet exercised the new timing events. Prior accepted voice/sound
checks cover the earlier warmup build; do not claim they prove these new source changes.
No new optimization, external request, commit, merge, deployment or independent review.

## Detailed timing live follow-up

New timing events exercised in GUI: 3 local and 1 OpenAI manual sample.
Final OFF/close verified: no owned runtime/worker remained; Valheim preserved.
Supersedes prior pending-live remarks for these timing events, not for full-chain timing.
Observed a 661.9 ms snapshot_safety outlier; no root cause assigned inside safe().
Numeric evidence and small-sample limitations: docs/A14_LIVE_ACCEPTANCE_RU.md.
Source unchanged since 1441-test run; no further optimization or commit.

## User acceptance and next assignment

2026-11-22: user explicitly accepted delivered A14.4 with known limitations retained.
No commit/merge/deploy requested. Prepared English MiMo task:
docs/A15_DANGER_AWARENESS_MIMO_TASK_EN.md. Not dispatched and not implemented.
The accepted A14 source is still an uncommitted overlay; the next task must preserve
it explicitly instead of starting from bare HEAD 8ecabeef. Active developer/reviewer
roles for the A14 checkout are not reassigned by creating this document.

2026-11-22: user explicitly authorized the local A14.4 commit. Source bundle
verified unchanged from the 1441-test run. A15 task document excluded from this commit.
No push, merge or deployment authorized.
