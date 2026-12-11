using System;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;

namespace MartinBridge.Tests
{
	/// <summary>
	/// Stage A-0 rev5 checks. A4-1/A4-2 (CODEX_STAGE_A0_ACCEPTANCE_REV4.md) plus the restored
	/// guard/session/timeout/RefreshGate regressions. Geometry is physically consistent:
	/// |d0-d| ≤ npcDisp + playerDisp. Exit code 0 = all checks passed.
	/// </summary>
	public static class Program
	{
		private static int _failures;
		private static int _passed;

		public static int Main(string[] args)
		{
			Console.WriteLine("MartinBridge Stage A-0 rev5 automatic checks");
			Console.WriteLine("============================================");

			BinderBaselineTests();
			P1_StickyAndBoundTests();
			CommandGateTests();
			GuardRegressions();
			SessionLifecycleRegressions();
			TimeoutAndTerminalRegressions();
			RefreshGateRegressions();
			A4_1_IndeterminateTransitionTests();
			A4_2_WindowAndScanTests();
			AbortLoggingTests();
			InternalSessionTests();
			BridgeCoreSequenceTests();
			ModeNameTests();
			WiringScan(args);
			ConstraintScan(args);
            TransportTests.Run(Check, args);
            ContextTests.Run(Check);

			Console.WriteLine("============================================");
			Console.WriteLine($"passed: {_passed}, failed: {_failures}");
			return _failures == 0 ? 0 : 1;
		}

		private static void Check(string name, bool condition, string detail = "")
		{
			if (condition)
			{
				_passed++;
				Console.WriteLine($"[PASS] {name}");
			}
			else
			{
				_failures++;
				Console.WriteLine($"[FAIL] {name}{(detail.Length > 0 ? " — " + detail : "")}");
			}
		}

		// ---------------------------------------------------------------- helpers

		private static Candidate Cand(string id, string name, string owner, bool alive = true, bool valid = true, float dist = 5f)
		{
			return new Candidate { CompanionId = id, Name = name, Owner = owner, IsAlive = alive, IsValid = valid, DistanceToPlayer = dist };
		}

		private static BindResult Eval(List<Candidate> c, string boundId, string name, string owner, bool allowNameBind)
		{
			return MartinBinder.Evaluate(c, boundId, name, owner, allowNameBind);
		}

		private static FollowVerifier NewV(float distAtCall = 10f, float windowS = 10f, float movementMinM = 1f, float closeGainM = 2f,
			string commandId = "cmd-1", string companionId = "id-A", long worldUid = 1, int sessionEpoch = 1, string playerId = "p1",
			int npcInstanceId = 100, string npcZdoId = "zdo-1", int playerInstanceId = 200)
		{
			return new FollowVerifier(commandId, companionId, worldUid, sessionEpoch, playerId,
				npcInstanceId, npcZdoId, playerInstanceId, distAtCall, windowS, movementMinM, closeGainM);
		}

		/// <summary>
		/// Physically consistent default: player at x=0 unmoved, NPC x=10 → x=7 (3 m toward).
		/// d0=10, distNow=7, npcDisp=3, npcToward=3, playerDisp=0.
		/// </summary>
		private static VerifyGuard GoodGuard(float distNow = 7f, float npcDisp = 3f, float npcToward = 3f, float playerDisp = 0f, float elapsed = 5f,
			bool held = true, bool fresh = true, int sessionEpoch = 1, long worldUid = 1, bool inSession = true,
			int npcInstanceId = 100, string npcZdoId = "zdo-1", string companionId = "id-A",
			bool ownerOk = true, bool valid = true, bool alive = true, int dup = 1,
			int playerInstanceId = 200, string playerId = "p1", bool playerAlive = true)
		{
			return new VerifyGuard
			{
				SessionEpoch = sessionEpoch, WorldUid = worldUid, InSession = inSession,
				NpcInstanceId = npcInstanceId, NpcZdoId = npcZdoId, CompanionId = companionId,
				OwnerOk = ownerOk, InstanceValid = valid, InstanceAlive = alive,
				DuplicateCount = dup, UniquenessFresh = fresh,
				PlayerInstanceId = playerInstanceId, PlayerId = playerId, PlayerAlive = playerAlive,
				FollowTargetHeld = held,
				DistNow = distNow, NpcDisplacement = npcDisp, NpcMovementTowardPlayer = npcToward,
				PlayerDisplacement = playerDisp, ElapsedS = elapsed
			};
		}

		// ---------------------------------------------------------------- binder / P1 / gate

		private static void BinderBaselineTests()
		{
			Console.WriteLine("-- MartinBinder baseline --");
			const string owner = "12345";

			BindResult r = Eval(new List<Candidate> { Cand("id-A", "Martin", owner) }, "", "Martin", owner, true);
			Check("baseline: single owned match -> Bound", r.State == BindState.Bound && r.CompanionId == "id-A", r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-1", "Martin", owner, dist: 3f), Cand("id-2", "Martin", owner, dist: 9f) }, "", "Martin", owner, true);
			Check("baseline: two owned name matches -> Ambiguous", r.State == BindState.Ambiguous, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "  martin ", owner) }, "", "MaRtIn", owner, true);
			Check("baseline: name ignores case and trims", r.State == BindState.Bound, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "Martin", owner) }, "id-A", "Other", owner, true);
			Check("baseline: bound id wins over stale name hint", r.State == BindState.Bound, r.State.ToString());
		}

		private static void P1_StickyAndBoundTests()
		{
			Console.WriteLine("-- P1 sticky identity + bound validation --");
			const string owner = "12345";

			var withoutA = new List<Candidate> { Cand("id-B", "Martin", owner, dist: 2f) };
			BindResult r = Eval(withoutA, "id-A", "Martin", owner, true);
			Check("P1-1: A unloaded -> InstanceUnloaded, NOT look-alike B",
				r.State == BindState.InstanceUnloaded && r.CompanionId == "id-A" && r.RetainId, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "Martin", owner, alive: false) }, "id-A", "Martin", owner, true);
			Check("P1-1: Dead keeps id", r.State == BindState.Dead && r.RetainId, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "Martin", "foreign") }, "id-A", "Martin", owner, true);
			Check("P1-2: bound id, foreign owner -> OwnerMismatch", r.State == BindState.OwnerMismatch, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "Martin", owner), Cand("id-A", "Martin", owner, dist: 1f) }, "id-A", "Martin", owner, true);
			Check("P1-2: duplicate id -> DuplicateId", r.State == BindState.DuplicateId, r.State.ToString());

			r = Eval(new List<Candidate> { Cand("id-A", "Martin", owner, valid: false) }, "id-A", "Martin", owner, true);
			Check("P1-2: invalid instance -> InstanceInvalid", r.State == BindState.InstanceInvalid, r.State.ToString());
		}

		private static void CommandGateTests()
		{
			Console.WriteLine("-- CommandGate --");
			var bound = new BindResult { State = BindState.Bound, CompanionId = "id-A" };
			Check("gate: Bound + alive + in session -> allow", CommandGate.AllowCommand(bound, true, true, out _));
			Check("gate: not in session -> refuse", !CommandGate.AllowCommand(bound, true, false, out _));
			Check("gate: player dead -> refuse", !CommandGate.AllowCommand(bound, false, true, out _));
			Check("gate: null -> refuse", !CommandGate.AllowCommand(null, true, true, out _));
		}

		// ---------------------------------------------------------------- restored guard regressions

		private static void GuardRegressions()
		{
			Console.WriteLine("-- guard regressions (identity/owner/duplicate/death/player) --");

			var v = NewV();
			FollowStatus s = v.SubmitGuarded(GoodGuard(npcInstanceId: 999), out string d);
			Check("guard: replaced Unity instance -> Aborted", s == FollowStatus.Aborted && d.Contains("instance replaced"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(npcZdoId: "zdo-OTHER"), out d);
			Check("guard: changed ZDOID -> Aborted", s == FollowStatus.Aborted && d.Contains("instance replaced"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(companionId: "id-B"), out d);
			Check("guard: companion id changed -> Aborted", s == FollowStatus.Aborted && d.Contains("id changed"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(fresh: true, dup: 2), out d);
			Check("guard: fresh duplicate id -> Aborted", s == FollowStatus.Aborted && d.Contains("ambiguity"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(ownerOk: false), out d);
			Check("guard: owner changed -> Aborted", s == FollowStatus.Aborted && d.Contains("owner"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(valid: false), out d);
			Check("guard: instance invalid -> Aborted", s == FollowStatus.Aborted, s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(alive: false), out d);
			Check("guard: target died -> Aborted", s == FollowStatus.Aborted && d.Contains("died"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(playerInstanceId: 999), out d);
			Check("guard: player instance changed -> Aborted", s == FollowStatus.Aborted && d.Contains("player"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(playerId: "OTHER"), out d);
			Check("guard: player id changed -> Aborted", s == FollowStatus.Aborted && d.Contains("player"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(playerAlive: false), out d);
			Check("guard: player died -> Aborted", s == FollowStatus.Aborted, s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(sessionEpoch: 99), out d);
			Check("guard: session epoch mismatch -> Aborted", s == FollowStatus.Aborted && d.Contains("session"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(worldUid: 999), out d);
			Check("guard: world uid mismatch -> Aborted", s == FollowStatus.Aborted && d.Contains("session"), s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(inSession: false), out d);
			Check("guard: not in session -> Aborted", s == FollowStatus.Aborted, s.ToString());

			v = NewV();
			s = v.SubmitGuarded(GoodGuard(), out d);
			Check("guard: matching pin proceeds (no abort)", s != FollowStatus.Aborted, s.ToString());
		}

		// ---------------------------------------------------------------- restored session regressions

		private static void SessionLifecycleRegressions()
		{
			Console.WriteLine("-- session lifecycle regressions (loss / re-entry / world change) --");

			var core = new BridgeCore();
			core.UpdateSession(true, 42);
			int epochIn = core.SessionEpoch;
			Check("session: enter world -> Started", core.InSession && core.WorldUid == 42);

			SessionEvent ev = core.UpdateSession(false, 0);
			Check("session: ZNet=null/uid=0 -> Lost + epoch++", ev == SessionEvent.Lost && !core.InSession && core.SessionEpoch == epochIn + 1, ev.ToString());

			ev = core.UpdateSession(true, 42);
			Check("session: re-enter SAME world -> Started + ANOTHER epoch",
				ev == SessionEvent.Started && core.SessionEpoch == epochIn + 2 && core.WorldUid == 42, ev.ToString());

			ev = core.UpdateSession(true, 77);
			Check("session: different world uid -> WorldChanged + epoch++", ev == SessionEvent.WorldChanged && core.SessionEpoch == epochIn + 3, ev.ToString());

			core.Probe(new List<Candidate> { Cand("id-A", "Martin", "p1") }, "Martin", "p1");
			CommandOutcome started = core.TryStartCommand(new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-A", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true,
				WorldUid = core.WorldUid, PlayerInstanceId = 200, PlayerId = "p1",
				NpcInstanceId = 100, NpcZdoId = "zdo-1", DistAtCall = 10f
			});
			Check("session: command started in session", started.Started, started.Refusal);
			core.UpdateSession(false, 0);
			Check("session: session loss aborts the active observation", core.Active == null);
		}

		// ---------------------------------------------------------------- restored timeout/terminal regressions

		private static void TimeoutAndTerminalRegressions()
		{
			Console.WriteLine("-- timeout/terminal regressions --");

			var v = NewV(windowS: 10f);
			FollowStatus s = v.SubmitGuarded(GoodGuard(elapsed: 11f), out string d);
			Check("timeout: late evidence after window -> NotConfirmed (timeout first)",
				s == FollowStatus.NotConfirmed && d.Contains("expired"), s + ": " + d);

			v = NewV(windowS: 10f);
			s = v.SubmitGuarded(GoodGuard(elapsed: 10f), out _);
			Check("timeout: evidence at exactly t==window is still evaluated", s != FollowStatus.NotConfirmed, s.ToString());

			v = NewV(windowS: 10f);
			s = v.SubmitGuarded(GoodGuard(distNow: 4f, npcDisp: 3f, npcToward: 3f, playerDisp: 0f, elapsed: 11f, held: true), out d);
			Check("timeout: huge late displacement never becomes success", s == FollowStatus.NotConfirmed, s.ToString());

			v = NewV();
			s = v.Abort("superseded by new command", out d);
			Check("terminal: Abort -> Aborted with reason", s == FollowStatus.Aborted && d.Contains("superseded"), s.ToString());
			s = v.SubmitGuarded(GoodGuard(), out d);
			Check("terminal: Submit after Abort stays Aborted", s == FollowStatus.Aborted, s.ToString());

			v = NewV();
			v.SubmitGuarded(GoodGuard(elapsed: 11f), out _);
			s = v.Abort("late abort", out d);
			Check("terminal: Abort after NotConfirmed is ignored", s == FollowStatus.NotConfirmed && d.Contains("ignored"), s.ToString());
		}

		// ---------------------------------------------------------------- restored RefreshGate regressions

		private static void RefreshGateRegressions()
		{
			Console.WriteLine("-- RefreshGate regressions --");

			var g = new RefreshGate(1f);
			Check("gate: first call refreshes", g.ShouldRefresh(0f, 1));
			Check("gate: same frame skipped even when forced", !g.ShouldRefresh(0f, 1, true));
			Check("gate: before interval no refresh", !g.ShouldRefresh(0.5f, 2));
			Check("gate: at interval refreshes", g.ShouldRefresh(1.0f, 3));
			Check("gate: force in later frame refreshes and restarts interval", g.ShouldRefresh(1.1f, 4, true));
			Check("gate: after forced scan interval restarts", !g.ShouldRefresh(1.5f, 5));
			Check("gate: interval floor", new RefreshGate(0.01f).IntervalS >= 0.05f);
		}

		// ---------------------------------------------------------------- A4-1

		private static void A4_1_IndeterminateTransitionTests()
		{
			Console.WriteLine("-- A4-1: INDETERMINATE is the CURRENT state after ApproachObserved; history kept --");

			// Repro step 1: fresh approach -> ApproachObserved.
			var v = NewV();
			FollowStatus s = v.SubmitGuarded(GoodGuard(fresh: true, dup: 1), out string d);
			Check("A4-1 step1: fresh approach -> ApproachObserved", s == FollowStatus.ApproachObserved, s + ": " + d);

			// Repro step 2: SAME geometry, stale uniqueness -> CURRENT state must be Indeterminate.
			s = v.SubmitGuarded(GoodGuard(fresh: false, dup: 1, elapsed: 2f), out d);
			Check("A4-1 step2: stale tick AFTER ApproachObserved -> Indeterminate (status changed)",
				s == FollowStatus.Indeterminate && d.Contains("INDETERMINATE"), s + ": " + d);
			Check("A4-1: history survives — HighestObservation stays ApproachObserved",
				v.HighestObservation == FollowStatus.ApproachObserved, v.HighestObservation.ToString());

			// Fresh again -> ApproachObserved returns; history intact.
			s = v.SubmitGuarded(GoodGuard(fresh: true, dup: 1, elapsed: 3f), out d);
			Check("A4-1 step3: fresh approach restores ApproachObserved", s == FollowStatus.ApproachObserved, s.ToString());

			// No approach evidence while stale -> honest movement level, history kept.
			s = v.SubmitGuarded(GoodGuard(distNow: 9f, npcDisp: 3f, npcToward: 0.5f, playerDisp: 0f, elapsed: 4f, fresh: false), out d);
			Check("A4-1: stale WITHOUT approach evidence -> MovementObserved (not hidden Indeterminate)",
				s == FollowStatus.MovementObserved, s.ToString());
			Check("A4-1: HighestObservation still ApproachObserved after demotion",
				v.HighestObservation == FollowStatus.ApproachObserved, v.HighestObservation.ToString());

			// Timeout keeps the history in its detail.
			s = v.SubmitGuarded(GoodGuard(elapsed: 11f), out d);
			Check("A4-1: NotConfirmed detail carries Highest observation: ApproachObserved",
				s == FollowStatus.NotConfirmed && d.Contains("Highest observation: ApproachObserved"), d);

			// Indeterminate is never a terminal/success state.
			Check("A4-1: Indeterminate is non-terminal", !FollowVerifier.IsTerminal(FollowStatus.Indeterminate));

			// Independent scenario: fresh approach first, then stale movement-with-approach repeatedly.
			var v2 = NewV();
			v2.SubmitGuarded(GoodGuard(fresh: true, dup: 1, elapsed: 1f), out _);
			FollowStatus last = v2.SubmitGuarded(GoodGuard(fresh: false, dup: 1, elapsed: 2f), out string d2);
			Check("A4-1 scenario: ApproachObserved -> INDETERMINATE visible in log line",
				last == FollowStatus.Indeterminate && d2.StartsWith("INDETERMINATE", StringComparison.Ordinal), last + ": " + d2);
		}

		// ---------------------------------------------------------------- A4-2

		private static void A4_2_WindowAndScanTests()
		{
			Console.WriteLine("-- A4-2: effective window normalization + global-scan counting --");

			Check("A4-2: window 0 -> effective 10 s", Math.Abs(NewV(windowS: 0f).WindowS - 10f) < 0.001f);
			Check("A4-2: window -5 -> effective 10 s", Math.Abs(NewV(windowS: -5f).WindowS - 10f) < 0.001f);
			Check("A4-2: window 5 -> effective 5 s", Math.Abs(NewV(windowS: 5f).WindowS - 5f) < 0.001f);

			// Config change during observation: the verifier keeps its effective window.
			var v = NewV(windowS: 10f);
			FollowStatus s = v.SubmitGuarded(GoodGuard(elapsed: 2f), out _);
			Check("A4-2: mid-observation at t=2 still running (effective window pinned)",
				!FollowVerifier.IsTerminal(s), s.ToString());
			s = v.SubmitGuarded(GoodGuard(elapsed: 11f), out string d);
			Check("A4-2: expiry follows the pinned window (not a shrunken live config)",
				s == FollowStatus.NotConfirmed && d.Contains("window 10"), d);

			// Scan counting at 60 FPS over 2 s with a BROKEN raw-config policy (window=0):
			// the defect forces a scan on every frame. The fixed policy must not.
			int broken = SimulateScans(configWindowS: 0f, frames: 120, fps: 60f, approaching: true, useFixedPolicy: false);
			int fixedCount = SimulateScans(configWindowS: 0f, frames: 120, fps: 60f, approaching: true, useFixedPolicy: true);
			Check("A4-2 repro: broken raw-window policy scans nearly every frame", broken >= 100, "scans=" + broken);
			Check("A4-2: fixed policy with window 0 stays far from per-frame scanning",
				fixedCount <= 8, "scans=" + fixedCount + " of 120 frames");

			int normal = SimulateScans(configWindowS: 10f, frames: 120, fps: 60f, approaching: true, useFixedPolicy: true);
			Check("A4-2: normal window keeps the same low scan budget", normal <= 8, "scans=" + normal);

			int idle = SimulateScans(configWindowS: 10f, frames: 120, fps: 60f, approaching: false, useFixedPolicy: true);
			Check("A4-2: non-approaching window adds no verdict scans", idle <= 6, "scans=" + idle);

			// Policy unit rules.
			var p = new VerdictPolicy();
			Check("A4-2 policy: one forced upgrade scan before first ApproachObserved",
				p.ShouldForceScan(FollowStatus.FollowTargetSet, true, 1f, 10f) && !p.ShouldForceScan(FollowStatus.FollowTargetSet, true, 1.1f, 10f));
			p.OnStatus(FollowStatus.ApproachObserved);
			Check("A4-2 policy: no forced scans after ApproachObserved was reached",
				!p.ShouldForceScan(FollowStatus.Indeterminate, true, 5f, 10f));
			Check("A4-2 policy: timeout tick forces the final verdict scan", p.ShouldForceScan(FollowStatus.Indeterminate, true, 11f, 10f));
		}

		/// <summary>
		/// Simulates the shell's cache-refresh + observation loop (60 FPS). useFixedPolicy=false
		/// reproduces the A4-2 defect (raw config window decides the forced scan).
		/// </summary>
		private static int SimulateScans(float configWindowS, int frames, float fps, bool approaching, bool useFixedPolicy)
		{
			var gate = new RefreshGate(1f);
			var policy = new VerdictPolicy();
			var v = NewV(windowS: configWindowS);
			int scans = 0;
			float dt = 1f / fps;

			for (int frame = 1; frame <= frames; frame++)
			{
				float t = frame * dt;
				var guard = GoodGuard(distNow: 7f, npcDisp: 3f, npcToward: approaching ? 3f : 0.5f, playerDisp: 0f, elapsed: t, fresh: false);

				bool force;
				if (useFixedPolicy)
				{
					force = policy.ShouldForceScan(v.Status, v.Approaching(guard), t, v.WindowS);
				}
				else
				{
					// Defect: raw config window (0 => "elapsed > 0" every frame).
					force = (v.Status != FollowStatus.ApproachObserved && v.Approaching(guard)) || t > configWindowS;
				}

				bool scanned = gate.ShouldRefresh(t, frame, force);
				if (scanned)
				{
					scans++;
				}

				guard.UniquenessFresh = scanned;
				FollowStatus st = v.SubmitGuarded(guard, out _);
				policy.OnStatus(st);
				if (FollowVerifier.IsTerminal(st))
				{
					break;
				}
			}

			return scans;
		}

		// ---------------------------------------------------------------- R3-3 / R3-4

		private static void AbortLoggingTests()
		{
			Console.WriteLine("-- abort logging (CommandId + reason; observation vs action) --");

			var aborts = new List<string>();
			var core = new BridgeCore(null, aborts.Add);
			core.UpdateSession(true, 42);
			core.Probe(new List<Candidate> { Cand("id-A", "Martin", "p1") }, "Martin", "p1");

			StartCommandRequest Req() => new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-A", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true,
				WorldUid = core.WorldUid, PlayerInstanceId = 200, PlayerId = "p1",
				NpcInstanceId = 100, NpcZdoId = "zdo-1", DistAtCall = 10f
			};

			CommandOutcome o1 = core.TryStartCommand(Req());
			CommandOutcome o2 = core.TryStartCommand(Req());
			Check("abort log: supersede carries the OLD command id",
				aborts.Count == 1 && aborts[0].Contains("#" + o1.CommandId) && aborts[0].Contains("superseded"), string.Join(" | ", aborts));

			aborts.Clear();
			core.Reset("F10");
			Check("abort log: F10 carries CommandId + reset reason",
				aborts.Count == 1 && aborts[0].Contains("#" + o2.CommandId) && aborts[0].Contains("reset"), string.Join(" | ", aborts));

			aborts.Clear();
			core.TryStartCommand(Req());
			core.UpdateSession(false, 0);
			Check("abort log: session loss carries CommandId",
				aborts.Count == 1 && aborts[0].Contains("#") && aborts[0].Contains("session lost"), string.Join(" | ", aborts));

			aborts.Clear();
			core.UpdateSession(true, 42);
			CommandOutcome o5 = core.TryStartCommand(Req());
			core.TickVerify(GoodGuard(worldUid: 42, sessionEpoch: core.SessionEpoch, npcInstanceId: 999), out _);
			Check("abort log: instance replacement carries CommandId",
				aborts.Count == 1 && aborts[0].Contains("#" + o5.CommandId) && aborts[0].Contains("instance replaced"), string.Join(" | ", aborts));

			var v = NewV();
			v.Abort("test", out string detail);
			Check("abort wording: observation cancelled, in-game action NOT undone",
				detail.Contains("observation cancelled") && detail.Contains("NOT undone"), detail);
		}

		private static void InternalSessionTests()
		{
			Console.WriteLine("-- TryStartCommand trusts core state --");

			var core = new BridgeCore();
			CommandOutcome o = core.TryStartCommand(new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-A", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true, InSession = true,
				WorldUid = 0, PlayerInstanceId = 1, PlayerId = "p1", NpcInstanceId = 1, NpcZdoId = "z", DistAtCall = 5f
			});
			Check("core session: request InSession=true cannot bypass core state", !o.Started && o.Refusal.Contains("session"), o.Refusal);

			core.UpdateSession(true, 42);
			o = core.TryStartCommand(new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-A", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true, InSession = true,
				WorldUid = 999, PlayerInstanceId = 1, PlayerId = "p1", NpcInstanceId = 1, NpcZdoId = "z", DistAtCall = 5f
			});
			Check("core session: request WorldUid mismatch refused", !o.Started && o.Refusal.Contains("world uid"), o.Refusal);

			o = core.TryStartCommand(new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-A", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true, InSession = false,
				WorldUid = 42, PlayerInstanceId = 1, PlayerId = "p1", NpcInstanceId = 1, NpcZdoId = "z", DistAtCall = 5f
			});
			Check("core session: request InSession=false is ignored — core state wins", o.Started, o.Refusal);
		}

		// ---------------------------------------------------------------- BridgeCore sequences

		private static void BridgeCoreSequenceTests()
		{
			Console.WriteLine("-- BridgeCore sequences --");

			var persisted = new List<string>();
			var core = new BridgeCore(id => persisted.Add(id));
			core.UpdateSession(true, 42);

			BindResult r = core.Probe(new List<Candidate> { Cand("id-A", "Martin", "p1") }, "Martin", "p1");
			Check("seq: initial pick -> Bound + persisted", r.State == BindState.Bound && persisted.Count == 1, r.State.ToString());

			r = core.Probe(new List<Candidate> { Cand("id-B", "Martin", "p1", dist: 1f) }, "Martin", "p1");
			Check("seq: unload -> InstanceUnloaded keeps id-A", r.State == BindState.InstanceUnloaded && core.BoundId == "id-A", r.State.ToString());

			core.Reset("F10");
			Check("seq: reset clears id + persists cleared", core.BoundId == "" && persisted.Count == 2 && persisted[1] == "");

			r = core.Probe(new List<Candidate> { Cand("id-B", "Martin", "p1", dist: 1f) }, "Martin", "p1");
			Check("seq: after reset name pick works again", r.State == BindState.Bound && core.BoundId == "id-B", r.State.ToString());

			var req = new StartCommandRequest
			{
				Candidates = new List<Candidate> { Cand("id-B", "Martin", "p1") },
				ExpectedName = "Martin", LocalOwner = "p1", PlayerAlive = true,
				WorldUid = core.WorldUid, PlayerInstanceId = 200, PlayerId = "p1",
				NpcInstanceId = 100, NpcZdoId = "zdo-1", DistAtCall = 10f
			};
			CommandOutcome o1 = core.TryStartCommand(req);
			FollowVerifier old = core.Active;
			CommandOutcome o2 = core.TryStartCommand(req);
			Check("seq: repeat F9 supersedes — previous verifier really Aborted",
				o2.Started && old != null && old.Status == FollowStatus.Aborted && core.Active.CommandId == o2.CommandId);

			core.Reset("F10");
			req.Candidates = new List<Candidate> { Cand("id-C", "Martin", "p1") };
			CommandOutcome o3 = core.TryStartCommand(req);
			Check("seq: F10 then immediate F9 re-binds by name and starts", o3.Started && core.BoundId == "id-C", o3.Refusal);

			core.UpdateSession(true, 77);
			Check("seq: world change aborts observation and keeps id-C", core.Active == null && core.BoundId == "id-C");

			var core2 = new BridgeCore();
			core2.Restore("id-RESTORED");
			r = core2.Probe(new List<Candidate> { Cand("id-X", "Martin", "p1") }, "Martin", "p1");
			Check("seq: restored id never falls back to name picks", r.State == BindState.InstanceUnloaded && core2.BoundId == "id-RESTORED", r.State.ToString());
		}

		private static void ModeNameTests()
		{
			Console.WriteLine("-- ModeNames --");
			Check("mode 0 = Follow", ModeNames.Describe(0) == "Follow");
			Check("mode 17 = Cook", ModeNames.Describe(17) == "Cook");
			Check("unknown mode stays explicit", ModeNames.Describe(42) == "Unknown(42)");
		}

		// ---------------------------------------------------------------- scans

		private static void WiringScan(string[] args)
		{
			Console.WriteLine("-- wiring scan --");
			string srcDir = args.Length > 0 ? args[0] : FindPluginSourceDir();
			if (srcDir == null)
			{
				Check("plugin source dir found", false);
				return;
			}

			string text = File.ReadAllText(Path.Combine(srcDir, "MartinBridgePlugin.cs"));
			string[] requiredCalls =
			{
				"_core.Probe(", "_core.TryStartCommand(", "_core.TickVerify(", "_core.UpdateSession(",
				"_core.Reset(", "_core.Restore(", "GetFollowTarget(", "RefreshCacheIfDue(",
				"FindByInstanceId(", "GetZdoId(", "CompanionOrders.OrderFollowToggle(", "CompanionOrders.TryReadFollow(", "CompanionOrders.OrderWorkMode(",
				"CompanionOrders.OrderWorkModeToggle(", "SetModeFacts(",
				"CompanionOrders.OrderCombatStance(", "StanceCommands.RecordOutcome(", "UniquenessFresh", "BuildGuard(",
				"_verdictPolicy.ShouldForceScan(", "_verdictPolicy.OnStatus(", "v.WindowS"
			};
			foreach (string call in requiredCalls)
			{
				Check($"plugin uses {call}", text.IndexOf(call, StringComparison.Ordinal) >= 0);
			}
		}

		private static void ConstraintScan(string[] args)
		{
			Console.WriteLine("-- constraint smoke scan (plugin sources) --");
			string srcDir = args.Length > 0 ? args[0] : FindPluginSourceDir();
			if (srcDir == null || !Directory.Exists(srcDir))
			{
				Check("plugin source dir found", false, "pass the dir as the first argument");
				return;
			}

			string[] files = Directory.GetFiles(srcDir, "*.cs", SearchOption.TopDirectoryOnly);
			Check("plugin source files found", files.Length >= 9, $"{files.Length} files in {srcDir}");

			string[] forbidden = { "System.Reflection", "BindingFlags", "HarmonyLib", "HarmonyPatch", "HttpListener", "System.Net.Sockets", "NamedPipe", "authoritative" };
			var zdoWrite = new Regex(@"GetZDO\(\)\s*\??\s*\.\s*Set\s*\(", RegexOptions.Compiled);

			foreach (string file in files)
			{
				string text = File.ReadAllText(file);
				string name = Path.GetFileName(file);
				foreach (string token in forbidden)
				{
					Check($"{name}: no '{token}'", text.IndexOf(token, StringComparison.Ordinal) < 0);
				}

				Check($"{name}: no ZDO writes (GetZDO().Set)", !zdoWrite.IsMatch(text));
			}
		}

		private static string FindPluginSourceDir()
		{
			var dir = new DirectoryInfo(AppContext.BaseDirectory);
			while (dir != null)
			{
				string candidate = Path.Combine(dir.FullName, "MartinBridge");
				if (File.Exists(Path.Combine(candidate, "MartinBridgePlugin.cs")))
				{
					return candidate;
				}

				dir = dir.Parent;
			}

			return null;
		}
	}
}
