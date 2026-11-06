# Stage A manual smoke (not executed by developer)

Use only a copy of a test world/character and experimental local profile New.
Installation and game launch require user authorization; no build performs them.
Do not record the token or player IDs in evidence. Record DLL version/hash, time,
short sanitized log, observed behavior and PASS/FAIL for every item.

- [ ] HTTP off: no port listener; run the existing A-0 CHECKLIST F9/F10/identity checks.
- [ ] HTTP on with a locally generated secret: health/state work on 127.0.0.1 only;
      missing/wrong secret fails for every route. Invalid host/port/secret fails closed.
- [ ] POST follow -> queued, then called/observations and not_confirmed (never success).
      Compare state HP/position/mode/alive/distance with the live NPC.
- [ ] Unknown command/field, wrong UUID/body/type, excessive body -> error and no NPC call.
- [ ] Missing/foreign/duplicate/dead NPC: refusal, no substitution or action; retained ID.
- [ ] F9 then HTTP, HTTP then F9, repeat HTTP, F10: one observer; old CommandId is aborted.
- [ ] POST then immediate menu/world transition: old DTO never runs after re-entry.
- [ ] Repeated UUID returns the original ID and never makes a second follow call.
- [ ] Disconnect slow client/stop game/restart: no hang, port freed and can rebind.
- [ ] 10 minutes local play; measure frame time/FPS/GC with several NPCs and requests.
- [ ] Multiplayer is separate: local target read-back does not prove authoritative execution.

Manual game smoke and independent MiMo review are pending; this checklist is not a
claim of runtime acceptance. Keep original A-0 checklist and historical report intact.
