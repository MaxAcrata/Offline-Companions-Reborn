# Independent audit — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius). Reviewer: Codex. Review cycle: 1 for this task.

**Verdict: NOT READY.** The reported test results are reproducible, but the pre-attack warning pipeline loses undelivered sightings and mishandles incomplete scans. Audio remains unaccepted on real hardware. Source completion and live acceptance must remain separate.

## 1. Scope and snapshot

Reviewed the implementation report, task, handoff, final manifest, relevant Python implementation/tests, and C# perception enrichment in the donor worktree.

- Python worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`.
- Branch: `codex/martin-perception-audio-01`; HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b`. The implementation is dirty/uncommitted; HEAD alone is insufficient.
- Bridge worktree: `D:/Projects/Offline-Companions-Reborn/A15-PERCEPTION`.
- Final manifest SHA-256: `c0d6d10d8e8f37696b3ee1f728d98adef61f4e7d45afbb9bae293c5473f606e4`.
- All 18 hash-bearing file entries in continuation/carried/report groups match their bytes and hashes. The staged DLL also matches: `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`, 79,872 bytes, including after the independent build.
- All 11 frozen C# donor copies match the historical donor manifest. This verifies the listed snapshot; it does not make the manifest an exhaustive hash of every runtime dependency.
- Additional reviewer fingerprint of all 134 Python files under MartinAI: `9adcdb931f9d1b0c5fe8a5cc8429a9ccda9ad89702514e62c90c507f507fedf7`. Algorithm: sort paths; hash each relative POSIX path, NUL, raw content, NUL.

No implementation files were edited. No game profile was deployed, no application/microphone session was started, and no commit or push was made. This audit is a new file.

## 2. Findings

### F1 — P1: an undelivered sighting is permanently consumed

Locations: `MartinAI/martin_live/event_reactions.py:430`, `:655`, `:725`; downstream rejection in `MartinAI/martin_ai/unified_gui.py:622` onward.

The detector sets `rec["announced"] = True` when it emits an event, before ReactionPolicy decides whether it can be sent. If PTT is held or memory is busy on the confirming sample, the policy rejects the event, but the detector never retries while that same enemy remains present. Even after admission, GUI turn fences, failed sends, stale-state rejection or cancellation have no delivery acknowledgement that can restore the pending sighting. Cooldown accounting is also committed at policy admission rather than successful delivery.

Independent reproduction used the actual ReactionEngine and existing Stage B fixture builders: keep the same fresh, visible hostile troll within 15 m for six samples, with `in_combat=False`; set either `ptt_held=True` or `memory_busy=True` only on sample 2. Both runs produced:

```text
requests per sample: [[], [], [], [], [], []]
detector._enemies['c:1']['announced']: True
```

Impact: the user can miss the only pre-attack warning simply by speaking when the enemy is confirmed. This directly contradicts task section 5: rejected/canceled output must not consume a delivery acknowledgement. The existing 29 delivery tests do not establish this contract.

Required correction: distinguish observed/pending/in-flight/delivered state, retain a bounded pending sighting on admission rejection, and commit announcement/cooldown only on an explicit acknowledgement at a documented successful delivery boundary. Correlate acknowledgements with the originating identity, instance, tier and capture generation. Revalidate current visibility/range/combat before retry; cancellation, disappearance or identity change must discard obsolete output rather than replay it blindly.

Required regressions: PTT and memory busy at confirmation followed by release; GUI turn pending; failed send; child/speech rejection; cancellation between admission and speech; multiple nearby instances with one delivery owner. Verify actual outgoing speech frames and exactly-once acknowledgement.

### F2 — P2: missing observations in a partial scan erase an announced enemy

Location: `MartinAI/martin_live/event_reactions.py:386–391`.

Available and partial blocks both reach the same absence loop. Every tracked instance missing from `present` gains a miss, and is deleted after four misses (`>` the threshold of 3). A truncated scan proves only the observations it contains; it cannot establish that an omitted instance disappeared. This also differs from the report's wording of three consecutive misses.

Independent reproduction: announce one troll; supply four fresh `status="partial", truncated=True` blocks with empty observations; restore the same troll for two fresh samples. The tracker forgot the troll. With a fake monotonic clock advanced beyond the eight-second cooldown, emitted events were:

```text
sample 2: ENEMY_SPOTTED
samples 3–6: partial scans, no events, tracked enemy deleted
sample 8: ENEMY_SPOTTED again for the same continuously present instance
```

Impact: dense scenes or budget truncation can repeatedly reannounce the same enemy, defeating instance deduplication and producing unnecessary speech. No actual loss/reacquisition was proven.

Required correction: do not infer negative presence from omitted observations in partial/truncated scans. Define loss evidence separately from incomplete/unknown coverage; align the documented threshold and comparison. Add regressions for repeated partial omissions, subsequent reappearance, complete-scan loss, and identity reset.

### F3 — P2: valid enemy HP above 100 is silently discarded

Location: `MartinAI/martin_live/perception.py:240–241`, using `_distance` with `MAX_DISTANCE_M=100.0`.

Enemy `health` and `max_health` are validated with the distance validator. Consequently valid values above 100 become None. The C# producer accepts finite nonnegative HP without that distance ceiling. Independent validation of a hostile troll observation with `health=600.0, max_health=600.0` returned `health=None, max_health=None` while retaining the enemy observation.

Impact: the B-ii health enrichment is lost for stronger creatures, precisely where future deterministic threat assessment needs it. Current warning text does not use HP, so this does not prevent the species warning itself.

Required correction: use a separate finite nonnegative health validator and a justified health-specific bound if needed. Test ordinary, high-HP and starred creatures, as well as bool/NaN/infinity/negative rejection. Preserve nullable unknown values without inventing HP.

## 3. Report and operational corrections

1. Replace “Python pipeline complete and verified end to end” in the report/handoff with PARTIAL until F1/F2 are fixed. Existing tests verify selected paths, not delivery completion under contention. Do not describe an emitted event as delivered speech.
2. Audio section 3.1 states a reproducible root cause connecting an orphaned worker to Bluetooth echo. The supplied snapshot contains shutdown fixes and tests, but no captured controlled A/B process/device evidence proving that causal link. Treat it as a supported lifecycle hypothesis unless the recorded observations can be supplied. The report correctly keeps real audible acceptance OPEN; retain that boundary.
3. Section 4.1 says “deployed Bridge capability” while the same report says this DLL was not deployed. Describe the reviewed source/staged artifact contract and independently record the running Bridge capability before a live test.
4. The isolated-profile instructions are incomplete: `MartinAI/martin_ai/dialogue_gui.py:97` and `martin_ai/character_launcher.py:360` default to the Bridge configuration under profile `New`. Selecting another game profile and running the unchanged launcher does not establish that Martin uses that profile's endpoint/token. Document and verify the effective config/endpoint, loaded DLL hash and session identity for the isolated profile before enabling warnings. Do not silently point the test at the primary profile.
5. Preserve the existing T2 relative-health-reference finding as OPEN. This audit does not waive it or declare it repaired.

## 4. Independent verification

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`.

| Check | Independent result |
| --- | --- |
| Full pytest, `-B -m pytest -q -p no:cacheprovider` | **2060 passed**, 55.03 s, exit 0 |
| Ruff check: martin_ai, martin_live, tests, martin_integration | PASS |
| Ruff format --check on the same roots | PASS, 134 files |
| Bandit: martin_ai, martin_live | PASS |
| MartinBridge.Tests Release build, --no-restore | PASS, zero warnings/errors |
| MartinBridge.Tests executable against the Bridge source directory | **514 passed, 0 failed**, exit 0 |
| MartinBridge Release/net472 build, --no-restore | PASS, zero warnings/errors; staged hash unchanged |
| Extra F1/F2/F3 behavioral probes using real modules | Reproduced findings above |
| Audio hardware, game, live stars, actual isolated deployment | NOT RUN; remain OPEN |

The first C# executable run hit environment socket denial (10013) during loopback transport checks. Repeating it with the required local execution permission completed all 514 checks. The denial was not classified as a product regression. Existing restored assets were used; no dependency installation or NuGet repair was attempted.

Probe method: import `v`, `diag`, `block`, `obs`, and `FakeCombat` from `tests/test_perception_stage_b_delivery.py`; exercise ReactionEngine directly with fresh sequence/timestamp values. F1 sets the relevant busy flag only at sample 2. F2 advances an injected monotonic clock beyond cooldown and provides four partial omissions. F3 calls validate_perception on a 600/600 HP observation. No source modifications or permanent test files were needed for these reproductions.

## 5. Acceptance and next handoff

| Area | Status |
| --- | --- |
| Shutdown/lifecycle code and automated regressions | Automated checks PASS; audio symptom acceptance OPEN |
| Pre-attack perception admission and delivery | **NOT READY — F1** |
| Partial-scan tracking / deduplication | **NOT READY — F2** |
| HP enrichment | **PARTIAL — F3** |
| Raw level to displayed stars | Unit checks PASS; live acceptance OPEN |
| Compact health response | Covered by passing suite; no change requested here |
| Prior T2 grounding | OPEN, carried finding |
| Deployment / feature enablement | Not approved by this audit |

MiMo should fix F1–F3 with the specified regressions, correct the report claims and isolated-profile procedure, rerun the existing required checks, and create a new immutable manifest/handoff/report revision without changing historical snapshots. Keep audio audible acceptance blocking before live automatic perception warnings. A new independent review is required before treating this task as ready.