# Independent audit REV3 — MARTIN-PERCEPTION-AUDIO-01

Date: 2026-11-29 (Europe/Vilnius). Reviewer: Codex. Review cycle: **3 of 3**.

**Overall verdict: INCOMPLETE — live acceptance remains open.** The source fixes for R2-1, R2-2 and R2-3 are accepted within the tested protocol scope. No new actionable source finding was identified in this revision. This is a positive code-review recommendation, not deployment authorization or proof of audible/gameplay correctness.

## 1. Scope and snapshot

Reviewed the REV3 implementation report, handoff, immutable manifest, actual runtime changes and regression coverage against the REV2 audit. Worktree: `D:/Projects/MARTIN-CONTEXT-GROUNDING-01`; branch: `codex/martin-perception-audio-01`; HEAD: `6afad4108b1e191520558cf19b99f4926739dd7b`. The implementation remains dirty/uncommitted; HEAD alone does not identify it.

The effective hash-bearing file set was reconstructed by overlaying REV1, REV2 and REV3 manifest entries. **All 25 effective source/report entries match their recorded sizes and SHA-256 hashes.** The staged DLL also matches. Historical manifests remain unchanged:

| Manifest | SHA-256 |
| --- | --- |
| REV1 FINAL | `c0d6d10d8e8f37696b3ee1f728d98adef61f4e7d45afbb9bae293c5473f606e4` |
| REV2 | `45ea05e3c134fbfd6ae9d6b13f20ffd18f10b1bb37fde6f1f6bf1d9a7b33175a` |
| REV3 | `8bdb6e0b280179fdd2ca5182a3096dc1e3ae500bc7c55a96b59a479ce3dc38e6` |

Bridge worktree: `D:/Projects/Offline-Companions-Reborn/A15-PERCEPTION`. Staged DLL SHA-256: `8783607fac4000f67bb303ff34f7ceb92ba7c21ffced414a54780fd4c4b87d5d`.

Generic workflow STATE/config/TASK continue to identify the separate MARTIN-PERSONA-A14-INTEGRATION task; they were left untouched. The user's review request and task-specific REV3 handoff govern this audit. No implementation source was edited, no game/audio session or deployment was started, and no commit/push was made. This audit is a new file.

## 2. Disposition of previous findings

| Finding | Result | Independent evidence |
| --- | --- | --- |
| R2-1 / HIGH: own turn discarded its reaction admission | **FIXED in reviewed source** | A reaction-owned turn preserves only its correlated in-flight event. Through actual GUI and Worker handlers, the later exact-generation ack marks it delivered and commits pacing. Continuous sightings remain silent. |
| R2-2 / HIGH: busy GUI exhausted warning budget | **FIXED in reviewed source** | Typed release and failed resolutions are distinct. Six consecutive GUI turn-pending rejections left state observed with failures=0; after idle the same confirmed enemy delivered once. Genuine failed resolutions/timeouts remain bounded. |
| R2-3 / MEDIUM: malformed/missing generation accepted | **FIXED in reviewed source** | Runtime ack/nack require exact nonnegative int generation equal to the stored sent generation. Missing, boolean, string, negative and foreign generations fail closed; a subsequent exact-generation resolution still succeeds. |
| Original F2: partial omissions proved absence | **FIXED, retained** | Complete-scan-only loss logic remains; partial-scan regressions pass. |
| Original F3: health above 100 discarded | **FIXED, retained** | Separate health validator remains; high-HP and invalid-value regressions pass. |
| Prior T2 relative-health-reference grounding | **OPEN, carried** | This revision does not remediate or waive that separate finding. |

The new full-control-stream regressions address the REV2 test gap: turn frames are now exercised through Worker.control rather than excluded from the integration check. Unrelated turns, cancel, mic_off, bind and PTT supersession remain covered as cancellation/release paths.

## 3. Additional independent protocol probes

Beyond running the submitted regressions, the reviewer connected Panel audio controls to the real Worker.control, using real ReactionEngine and LivePolicy. For the positive path the actual base Panel.send was also used, with only its memory transport replaced by an accepting mock. Hardware/model initialization was omitted; the player and event output were mocked, and child answer/speech_request frames were supplied explicitly. These probes verify protocol behavior, not audible playback or a running child process.

### Reaction's own turn and successful acknowledgement

Using the worker's actual generation, one confirmed hostile troll at 15 m produced:

```text
forward=True; admission survives own turn
outgoing frames: turn, speak, game_event_ack
tracker state: delivered
worker speech queue: 1 job
next fresh sample of the same continuously present enemy: []
```

The acknowledgement remains correlated to the original sent generation while the owned speech turn advances the worker generation. An unrelated cancellation still discards the admission; the exception is scoped to the explicitly owned event.

### Repeated GUI admission release

Six consecutive pending-turn rejections through real GUI/worker handlers produced:

```text
state: observed; failures: 0
GUI becomes idle, same confirmed enemy remains present:
  state after speech/ack: delivered; worker speech queue: 1 job
```

### Strict provenance on both resolution paths

For both game_event_ack and game_event_nack, None, True, a string generation, -1 and a foreign int were rejected without consuming the in-flight request. An exact-generation ack delivered once; an exact-generation release returned the sighting to observed. Submitted regressions also cover duplicate acknowledgement and malformed resolution names.

## 4. Independent verification

Interpreter: `C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe`. Python checks ran from the worktree's MartinAI directory.

| Check | Result |
| --- | --- |
| `-B -m pytest -q -p no:cacheprovider` | **2092 passed in 54.61 s**, exit 0 |
| Ruff check: martin_ai, martin_live, tests, martin_integration | PASS |
| Ruff format --check on the same roots | PASS, 135 files |
| Bandit: martin_ai, martin_live | PASS |
| MartinBridge.Tests Release build --no-restore | PASS, zero warnings/errors |
| MartinBridge.Tests executable against the Bridge source directory | **514 passed, 0 failed** |
| MartinBridge Release/net472 build --no-restore | PASS, zero warnings/errors |
| Independent positive, busy-GUI and malformed-provenance probes | PASS, results above |
| Real microphone/headphones, running child/model, in-game perception/stars | NOT RUN |
| Deployment / effective isolated runtime profile | NOT PERFORMED |

Existing .NET restore assets were used; no dependencies were installed. No Tk or loopback-test failure occurred in this run.

## 5. Acceptance boundaries and next actions

1. **Audio acceptance remains blocking.** The shutdown code is tested, but the Bluetooth echo/distortion explanation remains a supported lifecycle hypothesis. Record the controlled device/process A/B and audible checks from the existing checklist. Automated lifecycle tests do not establish clean game audio.
2. **Keep runtime isolation explicit.** Follow REV2 report section 6: verify the effective Bridge config/endpoint/token, loaded DLL hash, running capability and session identity. The launcher's hardcoded New config path still prevents assuming isolation solely from another game profile name.
3. **Live perception and stars remain unaccepted.** After audio acceptance and a separate authorized isolated deployment, verify detection before attack with in_combat=False, correct species/raw-level normalization, silence for unknown/neutral creatures, and PTT/rebind cancellation.
4. **T2 remains open.** This review does not expand the earlier limited smoke-test acceptance into a general grounding approval.

No unresolved HIGH finding from the PERCEPTION-AUDIO source review remains to escalate at this third cycle. Source remediation does not need another automatic review loop on the evidence inspected. Any new source change needs a fresh snapshot and appropriately scoped review; do not reset the existing cycle count to hide unresolved work. The remaining work is recorded manual/runtime acceptance and the separately carried T2 issue, not a claim that the user has already accepted either.