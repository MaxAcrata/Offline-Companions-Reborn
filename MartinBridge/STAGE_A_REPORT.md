# Stage A developer test report — TASK-002

Date: 2026-11-06 (Europe/Moscow). Plugin: 0.2.0-a. Developer: codex.
Worktree: D:\Projects\MartinBridge-Codex, branch feature/martinbridge-codex.
Implementation base: 29fdef530965ea0eef2e005727731ac1864d84c4 (specification commit over
A-0 rev5 gameplay baseline 144994f0643b2ce958bd3b2247b2c8a38f3157b2).

## Delivered

- Four authenticated loopback routes: GET /v1/health, GET /v1/state,
  POST /v1/commands, GET /v1/commands/{command_id}.
- Disabled-by-default startup, 64-hex secret format, fixed-time content comparison,
  strict flat JSON input, finite framing limits/timeouts, four fixed workers.
- 16-entry maximum queue, 2s wait TTL, 128 queryable records, 60s terminal retention;
  separately bounded 128 session UUIDs prevent duplicate execution after GET eviction.
- Main-thread session/owner/identity guard and the SAME StartFollowTest/BridgeCore as
  F9; F10/supersede/session/player changes terminate the mapped HTTP observation.
- Primitive main-thread state publication, no Unity/game objects on HTTP workers;
  stale/no-session/no-snapshot enqueue fails closed, nonfinite JSON numbers become null.
- Honest invocation/observation/history/terminal fields; execution_verified always false.
- Safe worktree build parameters and documentation. No new runtime package dependency.

## Actual commands and outcomes

Initial full restore/build/test/check:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File MartinBridge/build.ps1 `
  -ValheimDir 'D:\Steam\steamapps\common\Valheim' `
  -CompanionsAssemblyPath 'D:\Projects\Offline-Companions-Reborn\src\Companions\bin\Release\net472\Companions.dll'
```

PASS, exit 0. The initial restore used the existing package set; no new package was added.
After additional boundary tests/fixes, the final command added `-NoRestore` with the same
paths. PASS: **306 checks, 0 failed**; plugin compilation **0 warnings, 0 errors**;
assembly metadata check PASS. The former A-0 tests remain intact; the additional
root adapter adds source checks and TransportTests adds protocol/behavior/socket checks.

Actual tested scenarios: disabled/invalid secret/non-loopback configuration, all-route auth,
strict malformed/unknown/duplicate fields and UUIDs, invalid UTF-8, 400/401/404/405/409/413/415/503,
Content-Type, queue overflow/TTL, no-session/stale/no-snapshot enqueue, changed world/epoch,
bounded UUID/history and terminal TTL, same UUID after eviction, ru-RU/nonfinite JSON,
HTTP-to-shared-core dispatch on fake main thread, F9↔HTTP supersede, F10, player replacement,
negative NPC guards, real local TCP GET/POST, actual port conflict, malformed framing,
concurrent GET/POST, disconnected/idle clients, stop/rebind. Test tokens are generated at
runtime and not written to logs/docs. No Valheim objects are used by the test process.

`git diff --check`: PASS. No OCRS/MartinVoice changes and no spec changes.
Specification SHA-256: AF74D5879E8C5BE2AAA02C4F9E57952FFE53AE581EBC27518DAB01BF16256F5C.
Reference Companions.dll SHA-256: 0E4E258D2BD04B875C562A94D21790362AC5AA16B46E7E4B04BA664ADC96299B.
Final DLL SHA-256: F8E3A225F350DDECE61959D198D7018E5CFDA4AC4F9A02AEC8D8733A20175E70.
No Companions/Unity/BepInEx DLL copies next to MartinBridge.dll.

## Not executed / not claimed

- Valheim/Unity runtime, live F9/F10, real recording/game state/owner transfer.
- Deployment, profile config edits, world/save edits, merge/cherry-pick/push.
- Independent MiMo review or acceptance. Developer does NOT approve this implementation.

The console tests run on net8; compiling the plugin for net472 does not verify Unity Mono
socket behavior, runtime assembly compatibility, FPS/GC or actual follow behavior. Live
smoke in STAGE_A_MANUAL_TEST.md and independent review remain mandatory before Stage A
acceptance. HTTP does not prove execution on the authoritative network peer.

## Review focus and tradeoffs

- Custom HTTP subset: HTTP/1.1, one request per connection, strict literal Host,
  Content-Length required for POST; chunked/Expect rejected. No URL ACL/elevation.
- UUID dedup capacity is session-long and bounded. At 128 unique UUIDs, new UUID POSTs
  receive 503 until session change; retry still returns the original record even when
  GET history expired. This resolves retention vs session-long idempotency without an
  unbounded map; clients must handle capacity errors.
- Shutdown closes active sockets and joins workers with a shared 500ms budget; no
  indefinite main-thread wait. Dispatch budget is soft 1ms and <=4 tasks/frame; one
  game call cannot be preempted and needs live profiling.
- State publisher re-evaluates cached membership and reads the selected instance fresh.
  Membership can be <=1s old by existing cache policy; command dispatch forces a fresh
  scan independently. Session/player boundaries clear the cache and publish unavailable
  state before new data. No stale snapshot is used as the actual game authorization.
- A-0 local diagnostics are retained. HTTP diagnostics never log request bodies,
  authorization or the secret; do not distribute the existing raw local game logs.
- Requested manual game smoke and MiMo acceptance are pending; the task is being handed
  off for review, not declared complete or production-ready.
