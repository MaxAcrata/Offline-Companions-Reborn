# Stage A change log

- Add disabled-by-default, authenticated IPv4-loopback HTTP/JSON endpoints for health,
  state, enqueue and command lifecycle. No new runtime dependencies.
- Add bounded queue/history/UUID dedup, read/write limits, fixed worker pool and teardown.
- Integrate main-thread dispatcher and primitive publication with the existing F9 core;
  retain F10, sticky ID, session and instance guards, no successful-execution assertion.
- Add protocol, real local-socket, concurrency and lifecycle tests without launching Valheim.
- Add explicit read-only build reference parameters for isolated worktrees; no deploy.
