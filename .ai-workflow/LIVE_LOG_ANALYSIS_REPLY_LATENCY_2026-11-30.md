# Live log analysis — reply latency and rejected event reactions

Date: 2026-11-30 (Europe/Vilnius). Analyst: Codex.

The user clarified that the problem is **delayed Martin replies**, not measured game-frame stutter. Inspected actual latest backend logs and the relevant private chat records for the reported session, plus the actual routing, event and guard code. No source/configuration/audio changes were made.

## 1. Confirmed findings

### A. The nearby-enemies answer has the intended deterministic route

The reported `Вижу двух троллей. Источник: Bridge, проверка 17:33:32 UTC.` is consistent with the factual enemies renderer. The exact question `Мартин, сколько врагов рядом?` classifies as enemies and bypasses LLM generation.

The backend chat history contains an earlier recognized input `Марте, сколько врагов рядом?` at 17:30:44.278 UTC. Direct replay of the current classifier returns None for that input, while the canonical Martin form returns enemies. That turn therefore falls through to free dialogue, explaining why equivalent spoken questions can have different speed and grounding behavior. This does not prove that every delayed question was misrecognized.

### B. The HEALTH_DROP reaction takes a model round trip and is then rejected

Correlated the event from the user's pasted diagnostic frame with the actual latest candidate-profile chat record and llama.stderr.log (backend run 0f0652818ed84c59a94795d653bffbd8):

| Boundary | UTC / duration |
| --- | --- |
| HEALTH_DROP observed | 17:33:37.809771 |
| Worker capture stamp | 17:33:37.878037 |
| Internal event prompt stored in Chasm chat | 17:33:39.606 |
| Raw model answer stored | 17:33:42.607 |
| Observation -> stored model answer | **4.797 seconds** |
| Stored internal prompt -> stored model answer | **3.001 seconds** |
| Model computation for matching task 225 | **2.386 seconds**, included within the interval above |
| Model prompt evaluation | 1.889 seconds / 1,374 tokens |
| Model generation | 0.498 seconds / 20 tokens |

The raw model answer was `Здоровье упало до 56. Осторожнее, если он снова появится.` The user-facing replacement was `Не могу подтвердить это утверждение.`

Direct replay through process_reply with the supplied health snapshot (56.88 / 109.19) reproduced rejected_unverified_claim. The numeric-health guard requires explicit Martin ownership and corroborated values; the sentence lacks the required ownership and is not an approved deterministic outcome. This is not evidence that the event itself was unconfirmed. Do not weaken the global guard to make model-generated event text pass.

The measured delay is before user-visible guard replacement/TTS completion. TTS startup/playback and STT durations are not recoverable from these persisted logs, so this is not a full mouth-to-ear latency measurement. The voice-worker stderr log is empty; that is not proof that all audio stages were instantaneous.

### C. Automatic event requests are exposed as player chat messages

forward_game_event calls Panel.send, whose base implementation displays the entire submitted string under `Вы`. This explains the large /react JSON in the user interface. It is an internal event, not actual player speech.

The digest includes recent historical events. For example, age_s around 138 seconds is the age of a history entry, **not evidence of a 138-second request queue**. The reported active event's capture stamp was only about 68 ms after observation. The large displayed request is noisy and adds UI work, but UI rendering cost was not profiled here and cannot be assigned the measured delay.

### D. Additional unnecessary model requests come from bad recognized input

The latest chat records contain unrelated/repetitive subtitle-like inputs around 17:31:03.944 and 17:35:04.146 UTC, followed by model replies. They were real submitted user-channel inputs in this session. Their audio cause is not established: silence hallucination, capture/noise or another source requires STT evidence. Do not attribute them conclusively to headset echo.

The current factual question classifier is exact-phrase based, and the ordinary STT profile can accept text the stricter noise profile would assess differently. Filtering/gating should precede expensive dialogue submission; changing profiles automatically was not part of this analysis and was not done.

## 2. Backend observations and limits

The actual model is Qwen3.5-4B-Q4_K_M, with six configured inference threads, one slot and a 4,096-token slot context. Recorded model task totals in the inspected run ranged approximately **0.79–4.08 seconds**. Generation speed varied substantially across turns. This supports variable inference latency, but does not establish CPU/GPU contention with Valheim without simultaneous resource measurements.

No context-truncation failure was identified in the inspected matching task. No process or device was restarted during inspection. At the time of the process inventory, no matching Python/Valheim process was returned; the timing conclusions come from persisted session records, not a currently observed live process.

## 3. Recommended correction order (not implemented)

1. **Deterministic HEALTH_DROP reaction.** Use validated event/snapshot data to produce a short bound line, e.g. `Меня ранили.` or a correctly rounded current-health statement when fresh evidence supports it. Keep event age/identity, capture provenance, cancellation and exactly-once delivery checks. This removes the unnecessary model round trip for a numeric event and avoids spending seconds on a reply that the guard then rejects.
2. **Separate internal event submission from user-message display.** Keep full diagnostic payloads in bounded debug logging; show a short event label when useful. Do not display /react JSON under the player name. Preserve normal real-player input handling.
3. **Improve factual routing for bounded STT variants.** For example, recognize the observed address variant only when the rest is an exact known factual question. Do not introduce broad fuzzy command recognition or loosen action safety.
4. **Reject obvious STT artifacts before model submission.** Add regressions for the observed repetitive/subtitle-like classes without embedding unrelated personal text. Verify genuine similar utterances are not suppressed accidentally.
5. **Measure remaining latency by stage.** Persist bounded numeric timestamps/durations for PTT release -> STT -> routing -> Bridge context -> LLM -> TTS -> playback, with event/turn correlation and no private prompt/audio dumps. Current reaction handling emits total turn metrics but not the same full stage-metric event exposed for ordinary ask; close that diagnostic gap before assigning the residual delay to a specific subsystem.

A reasonable measurable target for deterministic reactions is zero LLM calls and no model-round-trip wait; actual end-to-end audio latency still needs measurement. Do not promise a specific hardware latency from these logs.

## 4. Evidence and verification

Read: latest candidate-profile adapter/runs backend logs and selected records of its most recent group-chat JSONL, restricted to this live test's question/event/answer timings. No full private conversation or raw event-history dump is copied here. Inspected actual factual_queries, persona_speech, chasm_dialogue, chasm_memory_a4, event_reactions and GUI submission paths.

Executed only read-only diagnostics and direct pure-function replays of guard/classifier behavior. No full regression suite was rerun because no implementation changed. Existing GROUPS review findings, residual echo status and carried T2 remain unchanged by this performance diagnosis.