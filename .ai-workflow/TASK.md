# A14.4 — latency measurement first

User explicitly selected A14.4 on 2026-11-21, overriding the proposed stage order.
Develop separately from accepted 8ecabeef. Do not modify active A13/runtime/profile.
Measure approved local models and existing WAV without mic/playback/game POST/cloud.
Build reproducible bounded metrics/statistics and document stage boundaries honestly.
Only optimize a measured bottleneck; do not assume LLM, warmup or freshness checks
are the cause. Cloud batches and live captures require concrete user coordination.
No dependencies/downloads/commit/push requested. Codex developer; no reviewer assigned.

Follow-up 2026-11-22: user completed manual local/OpenAI voice tests and final close.
Continue A14.4 with bounded numeric per-stage ask() diagnostics to identify the
0.5–1.5 s outside generation. Preserve legacy metrics, check order, pending writes,
freshness/binding guards and both factual/model paths. No optimization without new
measurement. No new dependencies, model downloads, automated cloud batch or deploy.
