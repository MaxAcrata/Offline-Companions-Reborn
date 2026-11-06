# Stage A implementation decisions — TASK-002

Base implementation: A-0 rev5 (144994f); developer worktree feature/martinbridge-codex currently includes specification commit 29fdef5. The shared workflow files stay in the coordinator project; source changes stay in this worktree.

- JSON: small explicit UTF-8 JSON codec over dictionaries/primitives; strict parser accepts only a flat object of string values for commands, rejects duplicate/unknown fields and nested values. No new runtime package/DLL or polymorphic deserialization.
- Listener: TcpListener bound to IPAddress.Loopback only, four fixed workers, backlog 8, bounded headers/path/body, absolute read deadline plus socket timeouts. One request per connection; Connection: close; no chunked request bodies. This avoids HTTP.sys URL ACL and adds no netsh/privileged setup. Chunked transfer requests receive 400; clients must send Content-Length.
- Immutable boundary: main thread publishes serialized primitive state plus a session stamp atomically. HTTP never receives a Unity reference/delegate. Transport store uses one short lock over at most 128 records and a 16-entry queue; Unity never waits for network I/O.
- Enqueue stamps epoch/world/session and snapshot age. Dispatch validates against current core session and a 2-second monotonic queue TTL, at most four per frame with a time budget. Missing/stale enqueue session fails closed.
- F9 and HTTP share StartFollowTest, existing BridgeCore and FollowVerifier. A single HTTP-to-core mapping tracks the same observer; abort callback finalizes it before replacement by F9/HTTP/F10/world teardown. Main-thread publication maps observations explicitly; execution_verified is always false.
- Tracker: process-unique random command IDs, bounded history, terminal TTL 60 seconds, dedup within current session. Duplicate request IDs with different commands are conflicts; unknown commands without a prior ID remain 400. No gameplay cancellation endpoint.
- State: map all binder states to the specified vocabulary, safe reason codes only; companion is null when authorization/identity cannot be established. Nonfinite floats serialize as null. Session end publishes no companion and stale=true. Snapshot older than two seconds is marked stale by HTTP without Unity reads.
- Existing A-0 smoke scan will continue scanning A-0-only files for the old no-HTTP constraint; separate transport tests enforce the new loopback/auth/thread boundary. This is a scope update for Stage A, not a weakening of A-0 game-layer invariants.
- No deploy, game launch, OCRS/MartinVoice source changes, or runtime config edits. Manual game smoke and independent MiMo acceptance remain pending at handoff.


Additional bounded-history decision: retain up to 128 UUID idempotency entries for the session independently of the 128 queryable records / 60-second terminal retention. Repeated POST can return the original terminal record even after GET becomes 404; it never executes again. Once the UUID table is full, new UUIDs receive 503 until the session changes (UUID-less commands can still use bounded record capacity). This resolves session-long dedup versus finite memory; no unbounded cache is used.

The developer worktree intentionally has no ignored Environment.props or Companions build output. build.ps1 now accepts explicit -ValheimDir and -CompanionsAssemblyPath (read-only references), plus -NoRestore; no files are copied into a profile. These are build-time settings only.

Local player object changes also advance the core session epoch when the networking layer still reports the same world. This invalidates queued stamps across fast reload/respawn without clearing the permanent NPC binding; it is enabled only with the HTTP adapter. A fresh publication is withheld at the boundary.
