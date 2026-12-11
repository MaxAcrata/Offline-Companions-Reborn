# MartinBridge — Stage A local HTTP/JSON (0.2.0-a)

Opt-in loopback transport over Stage A-0 rev5. F9/F10, sticky identity, owner checks,
instance/session guards and honest observation levels remain the gameplay path.
HTTP dispatch calls that same path; it does not add an independent NPC controller.
OCRS and MartinVoice sources are unchanged. No DLL is deployed by the build.

The specification is `STAGE_A_HTTP_JSON_SPEC.md` (read-only contract). Decisions and
bounded-storage details are in `STAGE_A_IMPLEMENTATION_NOTES.md`; historical A-0
results remain in `STAGE_A0_REPORT.md`. Independent review and live Valheim smoke
are required before accepting Stage A. Passing unit tests is not gameplay proof.

## Build in the developer worktree

The worktree does not inherit ignored `Environment.props` or the already-built
OCRS output. Supply read-only reference locations explicitly:

```powershell
cd D:\Projects\MartinBridge-Codex
powershell -NoProfile -ExecutionPolicy Bypass -File MartinBridge\build.ps1 `
  -ValheimDir 'D:\Steam\steamapps\common\Valheim' `
  -CompanionsAssemblyPath 'D:\Projects\Offline-Companions-Reborn\src\Companions\bin\Release\net472\Companions.dll'
```

After restore, `-NoRestore` runs offline using the package cache. The plugin targets
net472 and console tests target net8.0. No new NuGet/runtime packages were added.
Do not build Companions.csproj or the full solution: OCRS has a deploy target.
Artifact: `MartinBridge/bin/Release/net472/MartinBridge.dll`. Only after separate
authorization, manually copy **only that DLL** into an experimental profile.
Never copy game, Unity, BepInEx or Companions assemblies beside it.

## Local configuration and secret

HTTP defaults OFF. Configuration is created by BepInEx when the plugin loads.
The audit/developer does not edit the game's profile automatically. In its `[Http]`
section, these startup-only settings are supported:

| Key | Default | Accepted range |
|---|---|---|
| HttpEnabled | false | true opts in |
| HttpHost | 127.0.0.1 | exactly 127.0.0.1 |
| HttpPort | 8765 | 1024..65535 |
| HttpToken | empty | exactly 64 hex characters; generate random 32 bytes |
| HttpQueueCapacity | 16 | 1..16 |
| HttpBodyMaxBytes | 4096 | 1..4096 |

Generate a secret locally (do not paste it into a report, chat, repo or URL):

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
$localSecret = -join ($bytes | ForEach-Object { $_.ToString('x2') })
# Set HttpToken in the local cfg to $localSecret, outside version control.
# Keep the value only in your local environment, then clear it when finished.
```

Protect the profile cfg with your Windows user ACL. Other processes with access
to the secret can issue commands. Invalid settings or port conflicts disable
only HTTP; F9/F10 and OCRS continue. Restart the plugin/game after changes.
No URL ACL, netsh, elevation or LAN binding is performed by the transport.

## API v1

All routes require `Authorization: Bearer <local secret>`. Responses are UTF-8 JSON,
`Cache-Control: no-store`, with no CORS grant. Each connection handles one request
and closes. POST requires Content-Length and `application/json` (optional
`charset=utf-8`). Chunked bodies/Expect are rejected with 400. Four fixed workers,
backlog 8, headers <=8192 bytes, path <=256, body <=4096, finite read/write deadlines.
Host must be `127.0.0.1:<configured port>`; use that literal URL.

| Method | Path | Meaning |
|---|---|---|
| GET | /v1/health | transport and last published session; not gameplay success; includes `legacy_toggle_contract=repeat_cancel_v1` and `perception_contract` |
| GET | /v1/state | last main-thread primitive snapshot; age >2s means stale |
| POST | /v1/commands | enqueue one of 14 command ids (below), optional UUID client_request_id |
| GET | /v1/commands/{command_id} | lifecycle of the HTTP command |

Allowed `command` values (14):

| Group | command_id |
|---|---|
| Follow toggle | `follow_player` |
| Work toggles (legacy, S2.8) | `gather_wood`, `gather_stone`, `repair_restock` |
| Combat stances (SET, not toggle) | `set_combat_mode_melee`, `set_combat_mode_balanced`, `set_combat_mode_ranged` |
| Work toggles (menu) | `toggle_gather_ore`, `toggle_forage`, `toggle_smelt`, `toggle_hunt`, `toggle_farm`, `toggle_fish`, `toggle_cook` |

Unknown ids return `400 invalid_command`. Work toggles use menu semantics (repeat of the active mode cancels to ActionMode 0) and set receipt facts `mode_before` / `mode_after` / `mode_effect`. Stances read back as `stance_0|2|3`. Follow reads back as `follow_on` / `follow_off`.

```powershell
$headers = @{ Authorization = 'Bearer ' + $localSecret }
$base = 'http://127.0.0.1:8765/v1'
Invoke-RestMethod "$base/health" -Headers $headers
Invoke-RestMethod "$base/state" -Headers $headers
$body = @{ command='follow_player'; client_request_id=[guid]::NewGuid().ToString() } | ConvertTo-Json -Compress
$accepted = Invoke-RestMethod "$base/commands" -Method Post -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod ($base + '/commands/' + $accepted.command_id) -Headers $headers
```

202 is queued, not called. Commands are dispatched only on the main thread, <=4 per
frame under a soft 1ms dispatch budget (an individual game call cannot be preempted).
Queue TTL is 2s. An absent/stale enqueue session, changed world/epoch or invalid
NPC produces a terminal refused/aborted record without follow. F9, HTTP, F10 and
session/NPC changes affect the **same** observer. Abort cancels observation, not
the already-set in-game follow target. No successful execution status is returned:
`execution_verified` is always false, `invocation=called` is only a fact of call.
Observation fields distinguish current state and highest historical observation.

Errors: 400 malformed/unknown body, 401 auth, 404 route/expired record, 405 method
(with Allow), 409 UUID content conflict, 413 body limit, 415 media type, 503 queue,
history or UUID capacity. Missing NPC is a terminal command refusal, not HTTP 500.
GET never calls a game API. Nonfinite numeric state fields become JSON null.
Companion is null when identity/authorization cannot be established. Publishing
runs at 4Hz; the existing companion-cache scan policy remains separate.

History: at most 128 queryable records, terminal retention 60s; active records are
not evicted. Within the current session, UUID dedup protects active commands and
continues for 60 monotonic seconds after any terminal outcome. Retries do not
extend TTL. Within that window a repeat returns the original result without a
second invocation, including after GET history eviction. At >=60s after completion,
the UUID expires: reusing it creates a NEW command and can invoke it again. Use a
new UUID for each new intention; do not retry an old intention after its window.
The separate UUID table is capped at 128; active/unexpired entries are protected.
New UUIDs get 503 at capacity until terminal entries expire or the session changes;
known UUID retries still deduplicate. Expired entries are cleaned lazily on store
access, allowing more than 128 commands in one long session. Session changes clear
UUIDs. UUID-less requests still obey queue/history limits.

## Validation and remaining uncertainty

Use `STAGE_A_MANUAL_TEST.md` for live smoke, `STAGE_A_REPORT.md` for baseline automated
results and [R-004/R-008 report](STAGE_A_R004_R008_REPORT.md) for the TTL/CWD fixes (344/0). Tests include raw loopback sockets, malformed requests, auth, queue/history
limits, concurrency, lifecycle and fake-main-thread guards. The net8 test process
is not the Unity/net472 runtime: Mono socket behavior, game timing, multiplayer
ownership, FPS/GC and runtime assembly compatibility still require manual testing.
Transport has no request-body/auth logging; existing local A-0 diagnostics remain
local. Do not publish raw game logs or the profile cfg without sanitizing them.
